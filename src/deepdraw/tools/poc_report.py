"""PoC report generator: Markdown summary + per-scenario detail (Phase 7)."""

from __future__ import annotations

from deepdraw.tools.poc import PoCResult, aggregate

UNSCORED = "n/a"


def _rate_cell(value) -> str:
    """Render a 0..1 rate; unscorable metrics render as ``n/a``, never 0 or 1."""
    if value is None:
        return UNSCORED
    return f"{value:.3f}"


def _pct_cell(value) -> str:
    if value is None:
        return UNSCORED
    return f"{value * 100:.1f}%"


def _mark_cell(value: bool | None) -> str:
    if value is None:
        return UNSCORED
    return "✓" if value else "✗"


def render_report(results: list[PoCResult], title: str = "DeepDraw PoC Report") -> str:
    """Generate Markdown report."""
    agg = aggregate(results)
    n = agg.get("scenarios_run", 0)
    lines = [
        f"# {title}",
        "",
        f"_Generated from {n} scenarios._",
        "",
        "## Aggregate Metrics",
        "",
        "Rates are computed over the scorable subset only; `n/a` means no scenario "
        "had ground truth for that dimension.",
        "",
        "| Metric | Value | Scored / Total |",
        "| --- | --- | --- |",
        f"| Scenarios run | {n} | — |",
        f"| Avg duration (sec) | {agg.get('avg_duration_sec', 0)} | — |",
        f"| Total duration (sec) | {agg.get('total_duration_sec', 0)} | — |",
        f"| Avg reflection iterations | {agg.get('avg_reflection_iterations', 0)} | — |",
        f"| Material pass rate | {_rate_cell(agg.get('material_pass_rate'))} "
        f"| {agg.get('material_scored', 0)} / {n} |",
        f"| Thickness pass rate | {_rate_cell(agg.get('thickness_pass_rate'))} "
        f"| {agg.get('thickness_scored', 0)} / {n} |",
        f"| Avg error recall | {_rate_cell(agg.get('avg_error_recall'))} "
        f"| {agg.get('avg_error_recall_scored', 0)} / {n} |",
        f"| Avg error precision | {_rate_cell(agg.get('avg_error_precision'))} "
        f"| {agg.get('avg_error_precision_scored', 0)} / {n} |",
        f"| Process steps pass rate | {_rate_cell(agg.get('process_steps_pass_rate'))} "
        f"| {agg.get('process_steps_scored', 0)} / {n} |",
        "",
        "### Status Distribution",
        "",
    ]
    status_dist = agg.get("status_distribution", {})
    if status_dist:
        for status, count in status_dist.items():
            lines.append(f"- **{status}**: {count}")
    else:
        lines.append("- (no results)")

    lines += [
        "",
        "## Per-Scenario Detail",
        "",
        "| Scenario | Status | Duration (s) | Iter | Material | Thickness | Recall | Precision | Steps |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        lines.append(
            f"| {r.scenario} | {r.final_status} | {r.duration_sec} | "
            f"{r.reflection_iterations} | {_mark_cell(r.material_match)} | "
            f"{_mark_cell(r.thickness_match)} | {_rate_cell(r.error_recall)} | "
            f"{_rate_cell(r.error_precision)} | {r.detected_process_steps} |"
        )

    lines += [
        "",
        "## PRD Phase 7 Key Metrics",
        "",
        "| Target | Required | Achieved |",
        "| --- | --- | --- |",
        f"| AI 审核覆盖率 | > 95% | {_pct_cell(agg.get('avg_error_precision'))} |",
        f"| 相对漏检率降低 | > 50% | {_pct_cell(agg.get('avg_error_recall'))} |",
        f"| BOM 准确率 | > 98% | {_pct_cell(agg.get('material_pass_rate'))} |",
        f"| 端到端延迟 | < 300s | {agg.get('avg_duration_sec', 0)}s avg |",
        "",
        "`n/a` in the Achieved column means the metric was not measurable — either "
        "no scenario had ground truth for it, or no errors were detected at all. "
        "It is never a pass.",
        "",
        "_Note: AI coverage / recall metrics require API key + real drawings._",
        "",
    ]
    return "\n".join(lines)
