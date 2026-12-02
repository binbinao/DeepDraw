"""LangGraph State Schema for DeepDraw's 5-Agent workflow.

Designed for Sequential + Reflection Loop topology.
Phase 1 only needs the schema; Phase 3+ fills in real values.
"""

from __future__ import annotations

import operator
from typing import Annotated

from typing_extensions import TypedDict


class DrawingSpec(TypedDict, total=False):
    """Output of 👓 Spec Interpreter."""

    material: str
    thickness_mm: float
    batch_size: int
    surface_treatment: str
    raw_requirements: dict


class DrawingError(TypedDict):
    """Output of 🔍 Drawing Auditor (list element)."""

    error_type: str
    location: str
    severity: str  # "critical" | "major" | "minor"
    description: str


class BOMItem(TypedDict):
    """Output of 📒 BOM Generator (list element)."""

    part_number: str
    name: str
    quantity: int
    unit: str


class ProcessStep(TypedDict):
    """Output of ⚙️ Process Recommender (list element)."""

    sequence: int
    operation: str
    machine: str
    tooling: str
    parameters: dict


class DrawingIntermediate(TypedDict, total=False):
    """Output of Phase 2 file parsers (PDF/DXF).

    Populated by Spec Interpreter; consumed by Drawing Auditor.
    """

    file_type: str  # "pdf" | "dxf"
    text_blocks: list[str]  # PDF: per-page text
    images_b64: list[str]  # PDF: per-page PNG as base64 (Vision-LLM ready)
    entities: list[dict]  # DXF: serialized entity list
    parsed_path: str  # absolute path that was parsed


class AgentState(TypedDict, total=False):
    """Top-level state for the 5-Agent LangGraph workflow."""

    # Inputs
    drawing_path: str
    # Phase 2 — parsed file intermediate representation
    intermediate: DrawingIntermediate
    # Phase 5 — RAG-retrieved context chunks (for LLM context)
    rag_context: list[str]
    # Accumulator outputs (use operator.add reducer for list fields)
    spec: DrawingSpec
    errors: Annotated[list[DrawingError], operator.add]
    bom: Annotated[list[BOMItem], operator.add]
    # NO reducer on purpose: the process plan is the *latest* round's output,
    # not an accumulation. With operator.add the reflection loop appends each
    # revision, so a plan of N steps reported round after round grows to 2N, 3N
    # and any step-count metric is silently inflated. Per-round revisions are
    # preserved in process_plan_history instead.
    process_plan: list[ProcessStep]
    # Reflection state (used by Chief Verifier ↔ Process Recommender loop)
    verification_notes: Annotated[list[str], operator.add]
    # Latest round only (no reducer): the optimizer's input contract. The
    # cumulative log above is for humans; feeding it back would make every
    # round re-litigate findings that were already fixed.
    latest_verification_notes: list[str]
    reflection_iterations: int
    # Phase 6 — Self-play reflection: each round's process_plan preserved
    process_plan_history: Annotated[list[list[ProcessStep]], operator.add]
    # Terminal state
    final_report: dict
    status: str  # "success" | "needs_human" | "conflict"
