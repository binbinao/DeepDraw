"""⚙️ Process Recommender — RAG-augmented LLM (Phase 5)."""

from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from pydantic import BaseModel, Field

from deepdraw.llm import get_structured_llm
from deepdraw.prompts import load_prompt
from deepdraw.state import AgentState
from deepdraw.tools.rag import (
    COLLECTION_MANUALS,
    format_results,
    get_client,
    get_or_create_collection,
    query,
)


class ProcessStepLLM(BaseModel):
    sequence: int
    operation: Literal[
        "laser_cut",
        "bend",
        "mill",
        "drill",
        "weld",
        "surface_treat",
        "press_brake",
        "plasma_cut",
        "shear",
        "punch",
    ]
    machine: str = "TBD"
    tooling: str = "TBD"
    parameters: dict = Field(default_factory=dict)


class ProcessPlanLLMResult(BaseModel):
    """Structured output for Process Recommender LLM call."""

    steps: list[ProcessStepLLM] = []


# Chroma's Rust client and ONNX session are not safe to hop between arbitrary
# pool threads. Pin every RAG call to one OS thread so the cached client and
# embedding instance are only ever touched by the thread that built them.
_RAG_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="deepdraw-rag")


def _rag_query_sync(query_text: str, n_results: int = 3) -> tuple[str, list[str]]:
    """Sync RAG query. Returns (formatted_context, raw_texts_list).

    Raises on failure — the caller records a note so a degraded retrieval is
    visible in ``verification_notes`` instead of silently becoming an empty
    context the LLM treats as "nothing to go on".
    """
    client = get_client(persist=True)
    coll = get_or_create_collection(client, COLLECTION_MANUALS)
    results = query(coll, query_text, n_results=n_results)
    return format_results(results), [r["text"] for r in results]


async def process_recommender_node(state: AgentState) -> dict:
    """Read spec + entities → RAG query → LLM with RAG context → return process_plan."""
    spec = state.get("spec", {}) or {}
    errors = state.get("errors", []) or []
    bom = state.get("bom", []) or []
    intermediate = state.get("intermediate", {}) or {}
    entities = intermediate.get("entities", [])

    # Build RAG query from spec
    query_parts = [
        str(spec.get("material", "")),
        f"{spec.get('thickness_mm', '')}mm",
        str(spec.get("surface_treatment", "")),
        str(spec.get("batch_size", "")),
    ]
    query_text = " ".join(p for p in query_parts if p and p != "Nonemm")
    if not query_text:
        query_text = "钣金加工"

    notes: list[str] = []
    rag_raw: list[str] = []
    try:
        loop = asyncio.get_running_loop()
        rag_context, rag_raw = await loop.run_in_executor(
            _RAG_EXECUTOR, _rag_query_sync, query_text
        )
    except Exception as e:
        rag_context = ""
        notes.append(f"[Phase5] RAG 召回失败，降级为通用工艺知识: {e!s}")

    previous_plan = state.get("process_plan", []) or []
    feedback = state.get("latest_verification_notes", []) or []
    context = {
        "spec": spec,
        "errors": errors,
        "bom": bom,
        "entities": entities,
        "previous_process_plan": previous_plan,
        "latest_verification_notes": feedback,
    }
    context_text = json.dumps(context, ensure_ascii=False, default=str)
    if len(context_text) > 12000:
        context_text = context_text[:12000] + "\n…(truncated)"

    try:
        llm = get_structured_llm("process_recommender", ProcessPlanLLMResult)
        # process_recommender.md has no $placeholders, so safe_substitute
        # returns the raw template as a string.
        prompt = (
            load_prompt("process_recommender").safe_substitute()
            + "\n\n## 企业工艺知识（RAG 召回）\n"
            + (rag_context or "（无匹配，使用通用知识）")
            + "\n\n## 当前输入\n"
            + context_text
        )
        result = await llm.ainvoke(prompt)
        steps = [s.model_dump() for s in result.steps]
        return {
            # process_plan carries no reducer: each round replaces the last.
            "process_plan": steps,
            "process_plan_history": [steps],
            "rag_context": rag_raw,
            "verification_notes": notes,
        }
    except Exception as e:
        # Deliberately does NOT write process_plan — a failed revision must not
        # wipe the last good plan. The empty history entry records the attempt.
        return {
            "process_plan_history": [[]],
            "rag_context": rag_raw,
            "verification_notes": [
                *notes,
                f"[Phase5] Process Recommender failed: {e!s}",
            ],
        }
