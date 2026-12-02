"""DeepDraw CLI — entry point for `deepdraw <drawing.pdf>` and `python -m deepdraw`."""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path

import typer
from rich.console import Console
from rich.json import JSON
from rich.table import Table

from deepdraw.graph import graph
from deepdraw.tools.poc import (
    PoCScenario,
    aggregate,
    ground_truth_coverage,
    load_scenarios,
    run_poc,
)
from deepdraw.tools.poc_report import render_report

app = typer.Typer(help="DeepDraw — DFM-Copilot Squad CLI")
console = Console()

# Sub-app for PoC validation harness (Phase 7).
poc_app = typer.Typer(help="Phase 7 PoC validation harness", no_args_is_help=True)
app.add_typer(poc_app, name="poc")


@app.command()
def run(
    drawing: Path = typer.Argument(  # noqa: B008
        ...,
        help="Path to PDF/DXF drawing file",
        exists=True,
    ),
    thread_id: str | None = typer.Option(  # noqa: B008
        None,
        help=(
            "LangGraph thread ID for checkpointing. Defaults to a fresh ID per run. "
            "Pass a stable value to resume a previous thread — note that reusing one "
            "accumulates state (errors, BOM, process plan) across runs."
        ),
    ),
    output: Path | None = typer.Option(  # noqa: B008
        None,
        help="Optional output JSON file",
    ),
) -> None:
    """Run the 5-Agent DFM-Copilot workflow on a single drawing."""
    initial_state = {"drawing_path": str(drawing.absolute())}
    # A fresh thread per invocation: reusing one silently accumulates state, and
    # after MAX_REFLECTION_ITERATIONS the reflection loop is skipped outright.
    resolved_thread = thread_id or f"run-{uuid.uuid4().hex[:12]}"
    config = {"configurable": {"thread_id": resolved_thread}}
    console.print(f"[bold green]▶ DeepDraw:[/bold green] processing {drawing}")
    final_state = asyncio.run(graph.ainvoke(initial_state, config=config))

    intermediate = final_state.get("intermediate") or {}
    report = {
        "spec": final_state.get("spec", {}),
        "intermediate": {
            "file_type": intermediate.get("file_type"),
            "text_block_count": len(intermediate.get("text_blocks", [])),
            "image_count": len(intermediate.get("images_b64", [])),
            "entity_count": len(intermediate.get("entities", [])),
            "parsed_path": intermediate.get("parsed_path"),
        },
        "errors": final_state.get("errors", []),
        "bom": final_state.get("bom", []),
        "process_plan": final_state.get("process_plan", []),
        "process_plan_history": [
            {"round": i + 1, "step_count": len(plan)}
            for i, plan in enumerate(final_state.get("process_plan_history", []))
        ],
        "verification_notes": final_state.get("verification_notes", []),
        "reflection_iterations": final_state.get("reflection_iterations", 0),
        "status": final_state.get("status", "unknown"),
        "rag_context_chunks": len(final_state.get("rag_context", [])),
    }

    if output:
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False))
        console.print(f"[green]✓[/green] Report written to {output}")
    else:
        console.print(JSON(json.dumps(report, indent=2, ensure_ascii=False)))


@app.command()
def index() -> None:
    """Ingest PoC mock manuals + historical drawings into ChromaDB."""
    from deepdraw.tools.seed import seed_all

    console.print("[bold blue]▶ Indexing PoC data...[/bold blue]")
    result = seed_all()
    console.print(f"[green]✓[/green] Seeded: {result}")


@app.command()
def search(
    query: str = typer.Argument(..., help="Search query"),
    n: int = typer.Option(3, help="Number of results"),
) -> None:
    """Search the enterprise_manuals ChromaDB collection."""
    # Aliased import: a bare `query` would shadow the command's own `query`
    # parameter and pass the function object in as the search text.
    from deepdraw.tools.rag import (
        COLLECTION_MANUALS,
        format_results,
        get_client,
        get_or_create_collection,
    )
    from deepdraw.tools.rag import query as rag_query

    client = get_client(persist=True)
    coll = get_or_create_collection(client, COLLECTION_MANUALS)
    results = rag_query(coll, query, n_results=n)
    if not results:
        console.print("[yellow]No results. Run `deepdraw index` first.[/yellow]")
        return
    console.print(f"[bold]Found {len(results)} chunks:[/bold]\n")
    console.print(format_results(results))


@app.command()
def wipe() -> None:
    """Wipe the ChromaDB persistence directory (irreversible)."""
    import shutil

    from deepdraw.tools.rag import PERSIST_DIR

    if PERSIST_DIR.exists():
        shutil.rmtree(PERSIST_DIR)
        console.print(f"[green]✓[/green] Wiped {PERSIST_DIR}")
    else:
        console.print(f"[yellow]No DB at {PERSIST_DIR}[/yellow]")


# ---------------------------------------------------------------------------
# Phase 7 — PoC validation harness
# ---------------------------------------------------------------------------


def _validate_scenario_for_validation(scenario: PoCScenario) -> list[str]:
    """Human-readable ground-truth problems for `poc validate`.

    Delegates to `ground_truth_coverage` so the partial-data warning and the
    strict-mode rejection use one source of truth.
    """
    return [f"missing {p}" for p in ground_truth_coverage(scenario)]


def _cell(value: bool | float | None) -> str:
    """Render a score cell. ``None`` means not scorable — never a pass."""
    if value is None:
        return "[dim]n/a[/dim]"
    if isinstance(value, bool):
        return "[green]✓[/green]" if value else "[red]✗[/red]"
    return f"{value:.3f}"


def _print_per_scenario_table(results) -> None:
    """Pretty-print per-scenario results as a Rich table."""
    table = Table(title="Per-Scenario Detail", show_lines=False)
    table.add_column("Scenario", style="bold")
    table.add_column("Status")
    table.add_column("Duration (s)", justify="right")
    table.add_column("Iter", justify="right")
    table.add_column("Material", justify="center")
    table.add_column("Thickness", justify="center")
    table.add_column("Recall", justify="right")
    table.add_column("Precision", justify="right")
    table.add_column("Steps", justify="right")
    for r in results:
        table.add_row(
            r.scenario,
            r.final_status,
            f"{r.duration_sec:.2f}",
            str(r.reflection_iterations),
            _cell(r.material_match),
            _cell(r.thickness_match),
            _cell(r.error_recall),
            _cell(r.error_precision),
            str(r.detected_process_steps),
        )
    console.print(table)


def _print_aggregate(agg: dict) -> None:
    table = Table(title="Aggregate Metrics", show_lines=False)
    table.add_column("Metric", style="bold")
    table.add_column("Value", justify="right")
    for key in (
        "scenarios_run",
        "avg_duration_sec",
        "total_duration_sec",
        "avg_reflection_iterations",
        "material_pass_rate",
        "material_scored",
        "thickness_pass_rate",
        "thickness_scored",
        "avg_error_recall",
        "avg_error_recall_scored",
        "avg_error_precision",
        "avg_error_precision_scored",
        "process_steps_pass_rate",
        "process_steps_scored",
    ):
        if key in agg:
            value = agg[key]
            table.add_row(key, "[dim]n/a[/dim]" if value is None else str(value))
    console.print(table)
    status_dist = agg.get("status_distribution") or {}
    if status_dist:
        dist_table = Table(title="Status Distribution")
        dist_table.add_column("Status", style="bold")
        dist_table.add_column("Count", justify="right")
        for status, count in status_dist.items():
            dist_table.add_row(status, str(count))
        console.print(dist_table)


def _run_scenarios_and_render(
    scenarios: list[PoCScenario], title: str, *, markdown_output: Path | None = None
) -> list:
    """Shared runner: load scenarios, run, print aggregate + per-scenario."""
    console.print(f"[bold blue]▶ Running {len(scenarios)} scenario(s)...[/bold blue]")
    results = asyncio.run(run_poc(scenarios))
    agg = aggregate(results)
    _print_aggregate(agg)
    _print_per_scenario_table(results)
    if markdown_output is not None:
        markdown_output.write_text(render_report(results, title=title), encoding="utf-8")
        console.print(f"[green]✓[/green] Markdown report written to {markdown_output}")
    return results


@poc_app.command("run")
def poc_run(
    scenarios: Path = typer.Option(  # noqa: B008
        "fixtures/ng_drawings/manifest.jsonl",
        "--scenarios",
        "-s",
        help="Path to scenarios .json (list) or .jsonl (one per line)",
        exists=True,
        readable=True,
    ),
) -> None:
    """Run PoC scenarios and print aggregate + per-scenario metrics to stdout."""
    loaded = load_scenarios(scenarios)
    _run_scenarios_and_render(loaded, title="DeepDraw PoC Run")


@poc_app.command("report")
def poc_report(
    scenarios: Path = typer.Option(  # noqa: B008
        "fixtures/ng_drawings/manifest.jsonl",
        "--scenarios",
        "-s",
        help="Path to scenarios .json or .jsonl",
        exists=True,
        readable=True,
    ),
    output: Path = typer.Option(  # noqa: B008
        Path("poc-report.md"),
        "--output",
        "-o",
        help="Where to write the Markdown report",
    ),
    title: str = typer.Option("DeepDraw PoC Report", help="Report title"),
) -> None:
    """Run PoC scenarios, print to stdout, and additionally write a Markdown report."""
    loaded = load_scenarios(scenarios)
    _run_scenarios_and_render(loaded, title=title, markdown_output=output)


@poc_app.command("validate")
def poc_validate(
    scenarios: Path = typer.Option(  # noqa: B008
        "fixtures/ng_drawings/manifest.jsonl",
        "--scenarios",
        "-s",
        help="Path to scenarios .json or .jsonl with full ground truth",
        exists=True,
        readable=True,
    ),
    output: Path = typer.Option(  # noqa: B008
        Path("poc-validation.md"),
        "--output",
        "-o",
        help="Where to write the validation Markdown report",
    ),
    allow_partial: bool = typer.Option(  # noqa: B008
        False,
        "--allow-partial",
        help=(
            "Run with partial ground truth (small-N real drawings). Missing "
            "dimensions score n/a; PRD success criteria cannot be claimed."
        ),
    ),
) -> None:
    """Run PoC scenarios with strict ground-truth checks by default.

    Rejects any scenario missing expected_material / expected_thickness /
    expected_process_steps_min / expected_errors so the resulting metrics
    are meaningful for PRD Phase 7 success criteria. With --allow-partial,
    incomplete scenarios run with n/a for the missing dimensions and an
    explicit warning — for early real-data validation when only a handful
    of annotated drawings exist.
    """
    loaded = load_scenarios(scenarios)
    incomplete: list[tuple[str, list[str]]] = []
    for s in loaded:
        problems = _validate_scenario_for_validation(s)
        if problems:
            incomplete.append((s.name, problems))
    if incomplete and not allow_partial:
        console.print(f"[red]✗ {len(incomplete)} scenario(s) lack ground-truth coverage:[/red]")
        for name, problems in incomplete:
            console.print(f"  - [bold]{name}[/bold]: {', '.join(problems)}")
        console.print("[yellow]Tip: use --allow-partial to run with n/a metrics for missing dimensions[/yellow]")
        raise typer.Exit(code=2)

    if incomplete:
        console.print(
            f"[yellow]⚠ PARTIAL ground truth: {len(incomplete)}/{len(loaded)} scenario(s) "
            "omit one or more dimensions. Unscorable metrics render as n/a (never a pass).[/yellow]"
        )
        for name, problems in incomplete:
            console.print(f"  - [bold]{name}[/bold]: {', '.join(problems)}")
        console.print(
            "[bold red]Do NOT claim PRD Phase 7 criteria (>95% coverage / >50% "
            "miss reduction) from a partial-ground-truth run. The 100-drawing "
            "hypothesis remains pending full real-data ground truth.[/bold red]"
        )
    else:
        console.print(f"[green]✓[/green] All {len(loaded)} scenarios have full ground truth")
    _run_scenarios_and_render(loaded, title="DeepDraw PoC Validation", markdown_output=output)


if __name__ == "__main__":
    app()
