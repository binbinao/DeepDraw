"""🛡️ Chief Verifier — cross-agent consistency check via LLM (Phase 4)."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel

from deepdraw.llm import get_structured_llm
from deepdraw.prompts import load_prompt
from deepdraw.state import AgentState


class VerificationNote(BaseModel):
    severity: Literal["critical", "major", "minor"]
    category: Literal[
        "material_compat",
        "tooling_size",
        "batch_cost",
        "standard_consistency",
        "surface_treat",
        "thickness_bend",
    ]
    description: str
    recommendation: str = ""


class VerificationResult(BaseModel):
    notes: list[VerificationNote] = []
    status: Literal["success", "needs_human", "conflict"] = "needs_human"


def _format_note(n: VerificationNote) -> str:
    icon = {"critical": "❌", "major": "⚠️", "minor": "ℹ️"}[n.severity]
    base = f"{icon} [{n.category}] {n.description}"
    return base + (f" → {n.recommendation}" if n.recommendation else "")


async def chief_verifier_node(state: AgentState) -> dict:
    """Read spec/errors/bom/process_plan → LLM (Claude) → return notes + status."""
    spec = state.get("spec", {}) or {}
    errors = state.get("errors", []) or []
    bom = state.get("bom", []) or []
    process_plan = state.get("process_plan", []) or []

    round_no = state.get("reflection_iterations", 0) + 1
    # Full artifacts, not counts: count-only context let the verifier invent
    # step numbers and parameters that were never in the plan.
    context = {
        "spec": spec,
        "errors": errors,
        "bom": bom,
        "process_plan": process_plan,
    }
    context_text = json.dumps(context, ensure_ascii=False, default=str)
    if len(context_text) > 12000:
        context_text = context_text[:12000] + "\n…(truncated)"

    notes: list[str] = []
    status = "needs_human"

    try:
        llm = get_structured_llm("chief_verifier", VerificationResult)
        prompt = (
            load_prompt("chief_verifier").safe_substitute()
            + f"\n\n## 第 {round_no} 轮校验输入\n"
            + context_text
        )
        result = await llm.ainvoke(prompt)
        notes.extend(f"R{round_no} {_format_note(n)}" for n in result.notes)
        status = result.status
    except Exception as e:
        notes.append(f"R{round_no} [Phase4] Chief Verifier LLM failed: {e!s}")
        status = "needs_human"

    return {
        "verification_notes": notes,
        "latest_verification_notes": notes,
        "reflection_iterations": round_no,
        "status": status,
    }
