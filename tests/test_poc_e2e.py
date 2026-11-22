"""End-to-end PoC harness regression baseline.

Monkeypatches the 5 agent ``get_structured_llm`` factories so each scenario's
LLM returns the **ground truth** recorded in ``manifest.jsonl``. The graph
itself, the harness, and the aggregator are all real — only the chat-model
calls are stubbed.

Split into two tiers:

* ``test_e2e_representative_*`` — a handful of scenarios, runs in the default
  suite, catches agent↔state contract and metric-math regressions.
* ``test_e2e_full_100_*`` — the whole manifest, marked ``slow`` (~3 min). Run
  with ``pytest -m slow``. This used to be the *only* test and ate ~66% of
  suite wall-clock for assertions that could not fail.

Both tiers assert::

    material_pass_rate == thickness_pass_rate == process_steps_pass_rate == 1.0
    avg_error_recall == avg_error_precision == 1.0
    final_status == "success" for every scenario

If this drifts, either the harness's metric math or the agent↔state contracts
broke. Fix the harness, not the agents.

The synthetic PDFs are **gitignored** (``fixtures/ng_drawings/*.pdf``); they are
regenerated with ``python scripts/generate_ng_drawings.py``. Both tiers skip
when they are absent, so a fresh clone is green instead of red.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from deepdraw.agents.bom_generator import BOMItemLLM, BOMLLMResult
from deepdraw.agents.chief_verifier import VerificationNote, VerificationResult
from deepdraw.agents.drawing_auditor import DrawingErrorItem, DrawingErrorsResult
from deepdraw.agents.process_recommender import (
    ProcessPlanLLMResult,
    ProcessStepLLM,
)
from deepdraw.agents.spec_interpreter import SpecLLMResult
from deepdraw.tools.poc import (
    PoCScenario,
    aggregate,
    load_scenarios,
    run_poc,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
# Manifest lives at the repo root (fixtures/ng_drawings/), not under tests/.
REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST = REPO_ROOT / "fixtures" / "ng_drawings" / "manifest.jsonl"

# Scenarios chosen to span the manifest's shape: differing materials,
# thicknesses, and process-step counts.
REPRESENTATIVE_INDICES = [0, 17, 34, 61, 88]


def _skip_without_drawings(scenarios: list[PoCScenario]) -> None:
    """Skip when the gitignored synthetic PDFs have not been generated.

    The manifest is committed but its drawings are not, so on a fresh clone the
    manifest loads fine and every scenario then fails on a missing file. Callers
    must check the manifest exists before loading it.
    """
    missing = [s.pdf_path for s in scenarios if not Path(s.pdf_path).exists()]
    if missing:
        pytest.skip(
            f"{len(missing)} synthetic drawing(s) missing (e.g. {missing[0]}); "
            "run scripts/generate_ng_drawings.py"
        )


class _GroundTruthLLM:
    """Returns ground-truth payload, looked up by scenario name in the prompt.

    Each agent's spec_interpreter / drawing_auditor / etc. node passes
    either a string or a list-of-messages prompt. The graph sets
    ``drawing_path`` per scenario, so we resolve the scenario by reading
    the prompt's file path. Falls back to first manifest row if not found.
    """

    def __init__(
        self,
        agent_name: str,
        schema: type,
        payload_factory,
        ground_truth: dict[str, dict],
    ) -> None:
        self.agent_name = agent_name
        self.schema = schema
        self._payload_factory = payload_factory
        self._ground_truth = ground_truth

    async def ainvoke(self, prompt) -> object:
        # The drawing_path is in state, not prompt. Async nodes pass `state`
        # through prompt sometimes? No, agents only see prompt. Resolve
        # ground truth from the most recently-patched state — agent nodes
        # don't pass state to LLM, so we can't bind it here. Instead, the
        # caller (the e2e harness) sets the active scenario via _ActiveScenario.
        scenario = _ActiveScenario.current
        gt = self._ground_truth.get(scenario.name, {}) if scenario else {}
        return self._payload_factory(gt)


class _ActiveScenario:
    """Tracks the current scenario during run_scenario execution."""

    current: PoCScenario | None = None


def _spec_payload(gt: dict) -> SpecLLMResult:
    return SpecLLMResult(
        material=gt.get("expected_material"),
        thickness_mm=gt.get("expected_thickness"),
        batch_size=gt.get("expected_batch_size"),
        surface_treatment=gt.get("expected_surface_treatment"),
        raw_requirements={},
    )


def _auditor_payload(gt: dict) -> DrawingErrorsResult:
    errors = gt.get("expected_errors") or []
    items = [
        DrawingErrorItem(
            error_type=e["error_type"],
            location="synthetic",
            severity="major",
            description=f"synthetic ground truth: {e['error_type']}",
        )
        for e in errors
        if "error_type" in e
    ]
    return DrawingErrorsResult(errors=items)


def _bom_payload(gt: dict) -> BOMLLMResult:
    material = gt.get("expected_material") or "UNKNOWN"
    return BOMLLMResult(
        items=[
            BOMItemLLM(
                part_number=f"SYN-{gt.get('expected_thickness', 0):g}mm",
                name=material,
                quantity=1,
                unit="件",
            ),
        ]
    )


def _process_payload(gt: dict) -> ProcessPlanLLMResult:
    min_steps = max(int(gt.get("expected_process_steps_min") or 1), 1)
    steps = [
        ProcessStepLLM(
            sequence=i + 1,
            operation="laser_cut",
            machine="synthetic",
            tooling="synthetic",
            parameters={"step": i + 1},
        )
        for i in range(min_steps)
    ]
    return ProcessPlanLLMResult(steps=steps)


def _verifier_payload(gt: dict) -> VerificationResult:
    return VerificationResult(
        notes=[
            VerificationNote(
                severity="minor",
                category="material_compat",
                description=f"synthetic match: {gt.get('expected_material', '?')}",
                recommendation="none",
            ),
        ],
        status="success",
    )


def _load_scenarios_or_skip() -> list[PoCScenario]:
    """Load the manifest, skipping cleanly when it or its PDFs are absent."""
    if not MANIFEST.exists():
        pytest.skip(f"{MANIFEST} not generated; run scripts/generate_ng_drawings.py")
    scenarios = load_scenarios(MANIFEST.resolve())
    _skip_without_drawings(scenarios)
    return scenarios


@pytest.fixture
def ground_truth_lookup():
    """Index manifest.jsonl by scenario name."""
    return {s.name: s.__dict__ for s in _load_scenarios_or_skip()}


@pytest.fixture
def patch_agents(monkeypatch, ground_truth_lookup):
    """Replace every agent's get_structured_llm with a ground-truth LLM."""
    factories = {
        "spec_interpreter": _spec_payload,
        "drawing_auditor": _auditor_payload,
        "bom_generator": _bom_payload,
        "process_recommender": _process_payload,
        "chief_verifier": _verifier_payload,
    }
    payloads_by_agent = {name: [] for name in factories}

    def make_factory(agent_name: str):
        def factory(agent_arg: str, schema: type):
            fake = _GroundTruthLLM(agent_arg, schema, factories[agent_arg], ground_truth_lookup)
            payloads_by_agent[agent_arg].append(fake)
            return fake

        return factory

    for agent_name in factories:
        monkeypatch.setattr(
            f"deepdraw.agents.{agent_name}.get_structured_llm", make_factory(agent_name)
        )

    return {
        "factories": factories,
        "payloads_by_agent": payloads_by_agent,
    }


def _activate_scenario(monkeypatch) -> None:
    """Wrap run_scenario so each scenario is marked active during execution."""
    from deepdraw.tools import poc as poc_mod

    original_run_scenario = poc_mod.run_scenario

    async def tracked(scenario: PoCScenario):
        _ActiveScenario.current = scenario
        try:
            return await original_run_scenario(scenario)
        finally:
            _ActiveScenario.current = None

    monkeypatch.setattr(poc_mod, "run_scenario", tracked)


def _assert_full_pass(results, agg) -> None:
    """Shared contract: ground-truth LLMs must reproduce ground truth exactly."""
    assert agg["material_pass_rate"] == 1.0, agg
    assert agg["thickness_pass_rate"] == 1.0, agg
    assert agg["process_steps_pass_rate"] == 1.0, agg
    assert agg["avg_error_recall"] == 1.0, agg
    assert agg["avg_error_precision"] == 1.0, agg
    # Nothing may fall through as unscorable while every agent is stubbed.
    assert agg["material_scored"] == len(results), agg
    assert agg["avg_error_precision_scored"] == len(results), agg
    success = [r for r in results if r.final_status == "success"]
    assert len(success) == len(results), f"only {len(success)}/{len(results)} reached success"


def _install_silent_agents(monkeypatch) -> None:
    """Stub every agent so the auditor finds zero errors.

    Each agent still gets the payload type it expects -- only the ground truth
    is emptied -- so this isolates "the auditor found nothing" from "an agent
    blew up on the wrong response type".
    """
    empty_ground_truth: dict[str, dict] = {}
    payloads = {
        "spec_interpreter": _spec_payload,
        "drawing_auditor": _auditor_payload,
        "bom_generator": _bom_payload,
        "process_recommender": _process_payload,
        "chief_verifier": _verifier_payload,
    }

    def make_factory(factory):
        def build(agent_arg: str, schema: type):
            return _GroundTruthLLM(agent_arg, schema, factory, empty_ground_truth)

        return build

    for agent_name, factory in payloads.items():
        monkeypatch.setattr(
            f"deepdraw.agents.{agent_name}.get_structured_llm", make_factory(factory)
        )


@pytest.mark.asyncio
async def test_e2e_representative_scenarios_hit_full_pass(monkeypatch, patch_agents) -> None:
    """Default-suite tier: a representative slice must hit a 100% pass rate."""
    scenarios = _load_scenarios_or_skip()
    subset = [scenarios[i] for i in REPRESENTATIVE_INDICES]
    _activate_scenario(monkeypatch)

    results = await run_poc(subset)
    _assert_full_pass(results, aggregate(results))


@pytest.mark.asyncio
async def test_e2e_representative_detected_steps_not_inflated(monkeypatch, patch_agents) -> None:
    """Regression guard for the process_plan reducer bug.

    process_plan carries no reducer, so a ground-truth plan of N steps must
    report exactly N -- never 2N or 3N after reflection rounds. Under
    operator.add the same plan reported 3 steps/round and inflated into the
    teens while the step-count metric still reported PASS.
    """
    scenarios = _load_scenarios_or_skip()
    subset = [scenarios[i] for i in REPRESENTATIVE_INDICES]
    _activate_scenario(monkeypatch)

    results = await run_poc(subset)
    by_name = {r.scenario: r for r in results}
    for s in subset:
        expected_steps = max(s.expected_process_steps_min, 1)
        assert by_name[s.name].detected_process_steps == expected_steps, (
            f"{s.name}: reported {by_name[s.name].detected_process_steps} steps "
            f"for a {expected_steps}-step ground truth -- the plan reducer is "
            "accumulating again"
        )


@pytest.mark.asyncio
async def test_e2e_no_detected_errors_is_not_a_perfect_precision(monkeypatch) -> None:
    """Regression guard: detecting nothing must never score precision 1.0.

    Every agent stub is replaced by one that finds zero errors. Recall must drop
    to 0 and precision must be unscorable (None) -- a pipeline that found
    nothing has no precision to claim, and reporting 1.0 is exactly what made
    the harness look green while detecting nothing.
    """
    _install_silent_agents(monkeypatch)

    scenarios = _load_scenarios_or_skip()
    subset = [scenarios[i] for i in REPRESENTATIVE_INDICES]
    _activate_scenario(monkeypatch)

    results = await run_poc(subset)

    for r in results:
        assert r.error_recall == 0.0, f"{r.scenario}: expected recall 0.0, got {r.error_recall}"
        assert r.error_precision is None, (
            f"{r.scenario}: precision must be unscorable when nothing is "
            f"detected, got {r.error_precision}"
        )

    agg = aggregate(results)
    assert agg["avg_error_precision"] is None, agg
    assert agg["avg_error_precision_scored"] == 0, agg


@pytest.mark.slow
@pytest.mark.asyncio
async def test_e2e_full_100_scenarios_hit_full_pass(monkeypatch, patch_agents) -> None:
    """Slow tier: ground-truth LLMs drive all 100 scenarios to 100% pass rate."""
    scenarios = _load_scenarios_or_skip()
    assert len(scenarios) == 100, "manifest must contain exactly 100 scenarios"
    _activate_scenario(monkeypatch)

    results = await run_poc(scenarios)
    agg = aggregate(results)

    assert agg["scenarios_run"] == 100
    _assert_full_pass(results, agg)


@pytest.mark.slow
@pytest.mark.asyncio
async def test_e2e_partial_ground_truth_drops_recall(
    monkeypatch, patch_agents, ground_truth_lookup
) -> None:
    """Sanity: mutating one scenario's expected_errors is a precision-walker.

    Recall drops proportionally; other 99 scenarios still hit 100%.
    """
    scenarios = _load_scenarios_or_skip()
    # Pick scenario #0 and add a phantom expected error.
    target = scenarios[0]
    target.expected_errors = [
        {"error_type": "missing_dimension"},
        {"error_type": "tolerance_conflict"},  # synthetic extra
    ]

    _activate_scenario(monkeypatch)

    results = await run_poc(scenarios)
    agg = aggregate(results)

    # 99 scenarios hit recall=1.0; the mutated one hits recall=0.5
    # (one matched instance out of two expected).
    expected_recall = (99 * 1.0 + 0.5) / 100
    assert agg["avg_error_recall"] == pytest.approx(expected_recall, abs=1e-3)


def test_ground_truth_lookup_indexes_correctly(ground_truth_lookup) -> None:
    """The lookup fixture covers every scenario in the manifest."""
    scenarios = _load_scenarios_or_skip()
    assert len(ground_truth_lookup) == len(scenarios) == 100
    # Spot-check one entry
    s = scenarios[0]
    gt = ground_truth_lookup[s.name]
    assert gt["expected_material"] == s.expected_material
    assert gt["expected_thickness"] == s.expected_thickness
