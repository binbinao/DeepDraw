"""PoC validation harness (Phase 7)."""

from __future__ import annotations

import json
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from deepdraw.graph import graph


@dataclass
class PoCScenario:
    """Single test scenario with ground truth annotations."""

    name: str
    pdf_path: str
    expected_material: str | None = None
    expected_thickness: float | None = None
    expected_surface_treatment: str | None = None
    expected_batch_size: int | None = None
    expected_errors: list[dict] = field(default_factory=list)
    expected_process_steps_min: int = 0


@dataclass
class PoCResult:
    """Result of running one scenario through the pipeline.

    ``None`` in a match/recall/precision field means **not scorable** — the
    scenario has no ground truth for that dimension, or the score has a zero
    denominator. It never means "passed". Aggregate rates are computed over the
    scorable subset only.
    """

    scenario: str
    pdf_path: str
    duration_sec: float
    reflection_iterations: int
    final_status: str
    detected_material: str | None
    detected_thickness: float | None
    detected_errors: list[dict]
    detected_process_steps: int
    rag_chunks_retrieved: int
    material_match: bool | None = None
    thickness_match: bool | None = None
    error_recall: float | None = None
    error_precision: float | None = None
    process_steps_match: bool | None = None


def _score_errors(expected: list[dict], detected: list[dict]) -> tuple[float | None, float | None]:
    """Instance-level recall / precision over error_type multisets.

    Scoring the *set* of distinct error_type strings hides under-detection: a
    drawing with 3 expected findings of the same type counts the same whether
    the auditor found 1 or 30. Counting instances (multiset intersection) makes
    that visible.

    Returns ``(None, None)`` whenever the denominator is 0. An undefined score is
    reported as undefined — never as a perfect 1.0, which would credit a
    pipeline that detected nothing at all.
    """
    exp = Counter(e.get("error_type") for e in expected)
    det = Counter(e.get("error_type") for e in detected)
    matched = sum((exp & det).values())
    recall = matched / sum(exp.values()) if exp else None
    precision = matched / sum(det.values()) if det else None
    return recall, precision


def ground_truth_coverage(scenario: PoCScenario) -> list[str]:
    """Return the ground-truth dimensions missing from a scenario.

    Used by `poc validate` to distinguish full ground truth (all four
    scoreable dimensions declared) from partial ground truth. A partial
    scenario can still be run — its missing dimensions simply score `n/a`
    — but the caller must warn that PRD success criteria cannot be claimed.
    """
    problems: list[str] = []
    if scenario.expected_material is None:
        problems.append("expected_material")
    if scenario.expected_thickness is None:
        problems.append("expected_thickness")
    if scenario.expected_process_steps_min <= 0:
        problems.append("expected_process_steps_min > 0")
    if not scenario.expected_errors:
        problems.append("expected_errors")
    return problems


def load_scenarios(json_path: str | Path) -> list[PoCScenario]:
    """Load scenarios from JSON or JSONL file.

    Format is selected by file suffix:

    - ``.jsonl`` / ``.ndjson``: one scenario per line, ``#`` comments skipped,
      blank lines ignored. Easier to grow incrementally (each line is its own
      record, no array bracket framing).
    - ``.json``: a top-level JSON list. The ``Expected list`` ValueError
      contract is preserved for non-list top-level values.

    Both formats must already be valid for downstream schema validation
    (``PoCScenario(**item)``), which surfaces field-shape problems.
    """
    p = Path(json_path)
    if not p.exists():
        raise FileNotFoundError(p)
    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() in {".jsonl", ".ndjson"}:
        records: list[dict] = []
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            records.append(json.loads(stripped))
        return [PoCScenario(**item) for item in records]
    raw = json.loads(text)
    if not isinstance(raw, list):
        raise ValueError(f"Expected list of scenarios, got {type(raw).__name__}")
    return [PoCScenario(**item) for item in raw]


async def run_scenario(scenario: PoCScenario) -> PoCResult:
    """Run one scenario through the pipeline; collect metrics.

    Failures inside the graph (missing PDF, LLM error, parser crash) are
    caught and recorded as a ``needs_human`` ``PoCResult`` so one broken
    scenario can't poison the entire batch. The error message is surfaced
    via ``detected_errors`` with ``error_type="pipeline_failure"`` so the
    Markdown report makes the failure obvious.

    A failed run scores False against every ground truth it could have matched
    (the pipeline produced nothing) but leaves recall/precision unscorable —
    with nothing detected those ratios have no denominator.
    """
    pdf = Path(scenario.pdf_path)
    initial_state = {"drawing_path": str(pdf.absolute())}
    # A fresh thread per invocation. A stable id (e.g. f"poc:{name}") would let
    # LangGraph replay checkpointed state from a previous run of the same
    # scenario — errors, BOM and process plan accumulate, and after
    # MAX_REFLECTION_ITERATIONS the reflection loop is skipped outright.
    config = {"configurable": {"thread_id": f"poc:{scenario.name}:{uuid.uuid4().hex[:12]}"}}

    start = time.perf_counter()
    try:
        final = await graph.ainvoke(initial_state, config=config)
    except Exception as exc:  # graph retries already exhausted
        duration = time.perf_counter() - start
        return PoCResult(
            scenario=scenario.name,
            pdf_path=scenario.pdf_path,
            duration_sec=round(duration, 2),
            reflection_iterations=0,
            final_status="pipeline_failure",
            detected_material=None,
            detected_thickness=None,
            detected_errors=[
                {"error_type": "pipeline_failure", "message": str(exc)},
            ],
            detected_process_steps=0,
            rag_chunks_retrieved=0,
            material_match=False,
            thickness_match=False,
            error_recall=None,
            error_precision=None,
            process_steps_match=False,
        )
    duration = time.perf_counter() - start

    spec = final.get("spec", {}) or {}
    detected_errors = final.get("errors", []) or []
    process_plan = final.get("process_plan", []) or []
    rag = final.get("rag_context", []) or []

    material_match = (
        spec.get("material") == scenario.expected_material
        if scenario.expected_material is not None
        else None
    )
    thickness_match = (
        abs((spec.get("thickness_mm") or 0) - scenario.expected_thickness) < 0.1
        if scenario.expected_thickness is not None
        else None
    )
    recall, precision = _score_errors(scenario.expected_errors, detected_errors)
    process_steps_match = (
        len(process_plan) >= scenario.expected_process_steps_min
        if scenario.expected_process_steps_min > 0
        else None
    )

    return PoCResult(
        scenario=scenario.name,
        pdf_path=scenario.pdf_path,
        duration_sec=round(duration, 2),
        reflection_iterations=final.get("reflection_iterations", 0),
        final_status=final.get("status", "unknown"),
        detected_material=spec.get("material"),
        detected_thickness=spec.get("thickness_mm"),
        detected_errors=detected_errors,
        detected_process_steps=len(process_plan),
        rag_chunks_retrieved=len(rag),
        material_match=material_match,
        thickness_match=thickness_match,
        error_recall=round(recall, 3) if recall is not None else None,
        error_precision=round(precision, 3) if precision is not None else None,
        process_steps_match=process_steps_match,
    )


def _mean(values: list[float | None]) -> tuple[float | None, int]:
    """Average over the scorable values only. Returns (average, n_scored)."""
    scored = [v for v in values if v is not None]
    if not scored:
        return None, 0
    return round(sum(scored) / len(scored), 3), len(scored)


def _rate(values: list[bool | None]) -> tuple[float | None, int]:
    """Pass rate over the scorable values only. Returns (rate, n_scored)."""
    scored = [v for v in values if v is not None]
    if not scored:
        return None, 0
    return round(sum(scored) / len(scored), 3), len(scored)


def aggregate(results: list[PoCResult]) -> dict:
    """Compute aggregate stats.

    Every rate is computed over the **scorable subset** only: a scenario with no
    ground truth is excluded from the denominator instead of being counted as a
    pass, and the matching ``*_scored`` count is published alongside so the
    denominator is never hidden.
    """
    if not results:
        return {}
    n = len(results)

    material_rate, material_scored = _rate([r.material_match for r in results])
    thickness_rate, thickness_scored = _rate([r.thickness_match for r in results])
    steps_rate, steps_scored = _rate([r.process_steps_match for r in results])
    recall_avg, recall_scored = _mean([r.error_recall for r in results])
    precision_avg, precision_scored = _mean([r.error_precision for r in results])

    return {
        "scenarios_run": n,
        "avg_duration_sec": round(sum(r.duration_sec for r in results) / n, 2),
        "total_duration_sec": round(sum(r.duration_sec for r in results), 2),
        "material_pass_rate": material_rate,
        "material_scored": material_scored,
        "thickness_pass_rate": thickness_rate,
        "thickness_scored": thickness_scored,
        "avg_error_recall": recall_avg,
        "avg_error_recall_scored": recall_scored,
        "avg_error_precision": precision_avg,
        "avg_error_precision_scored": precision_scored,
        "process_steps_pass_rate": steps_rate,
        "process_steps_scored": steps_scored,
        "avg_reflection_iterations": round(sum(r.reflection_iterations for r in results) / n, 1),
        "status_distribution": dict(_status_dist(results)),
    }


def _status_dist(results: list[PoCResult]) -> Any:
    from collections import Counter

    return Counter(r.final_status for r in results).items()


async def run_poc(scenarios: list[PoCScenario]) -> list[PoCResult]:
    """Run all scenarios sequentially."""
    return [await run_scenario(s) for s in scenarios]  # sequential; Phase 7.5 adds concurrency
