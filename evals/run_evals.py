from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

import pymupdf
from google.adk.agents import LoopAgent, ParallelAgent, SequentialAgent

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from cargohelm.agent import root_agent
from cargohelm.db import (
    CONTRACTS_DIR,
    list_clauses_for_voyage,
    list_trader_decisions,
    load_latest_run_for_voyage,
    load_negotiation_run,
)
from cargohelm.runtime import is_live_mode_available, run_cargohelm, submit_trader_decision
from cargohelm.simulator import simulate_voyage_option, verify_proposal_constraints
from cargohelm.tools import approve_and_exit_loop
from data.seed_data import seed_all


class _FakeActions:
    def __init__(self) -> None:
        self.escalate = False


class _FakeToolContext:
    def __init__(self) -> None:
        self.state: dict = {}
        self.actions = _FakeActions()


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def check_deterministic_simulator() -> None:
    s1 = simulate_voyage_option("VOY-2026-A", "cape_reroute", 12.0, "VLSFO", "Singapore")
    s2 = simulate_voyage_option("VOY-2026-A", "cape_reroute", 14.4, "VLSFO", "Singapore")
    expected_ratio = (14.4 / 12.0) ** 3
    actual_ratio = s2.daily_fuel_burn_mt / s1.daily_fuel_burn_mt
    _assert(abs(actual_ratio - expected_ratio) < 0.01, f"Cubic law mismatch: {actual_ratio} vs {expected_ratio}")

    a_vlsfo = simulate_voyage_option("VOY-2026-A", "cape_reroute", 14.0, "VLSFO", "Singapore")
    _assert(a_vlsfo.ets_sea_scope_factor == 0.5, "Scenario A EU ETS sea scope must be 0.5")
    _assert(a_vlsfo.ets_berth_scope_factor == 1.0, "Scenario A EU ETS berth scope must be 1.0")
    _assert(a_vlsfo.owner_ets_cost_usd == 0.0 and a_vlsfo.charterer_ets_cost_usd > 0.0, "Scenario A Charterer must pay EU ETS")
    _assert(a_vlsfo.owner_fueleu_penalty_usd > 0.0, "Scenario A Owner must absorb FuelEU penalty on VLSFO")

    a_b30 = simulate_voyage_option("VOY-2026-A", "cape_reroute", 14.0, "B30_BIOFUEL", "Singapore")
    _assert(a_b30.owner_fueleu_penalty_usd == 0.0, "Scenario A B30_BIOFUEL must yield $0 FuelEU penalty")

    b_vlsfo = simulate_voyage_option("VOY-2026-B", "direct_wait", 14.0, "VLSFO", "Rotterdam")
    _assert(b_vlsfo.ets_sea_scope_factor == 1.0 and b_vlsfo.ets_berth_scope_factor == 1.0, "Scenario B must be 100% intra-EU")
    _assert(b_vlsfo.owner_ets_cost_usd > 0.0 and b_vlsfo.owner_fueleu_penalty_usd > 0.0, "Scenario B Owner must bear EU ETS & FuelEU")

    c_detour = simulate_voyage_option("VOY-2026-C", "safe_typhoon_detour", 13.5, "VLSFO", "Singapore")
    _assert(c_detour.ets_sea_scope_factor == 0.0 and c_detour.ets_berth_scope_factor == 0.0, "Scenario C must have 0 EU scope")
    _assert(c_detour.total_ets_cost_usd == 0.0 and c_detour.owner_ets_cost_usd == 0.0, "Scenario C EU ETS must be $0")
    _assert(c_detour.total_fueleu_penalty_usd == 0.0 and c_detour.owner_fueleu_penalty_usd == 0.0, "Scenario C FuelEU must be $0")

    c_bad = verify_proposal_constraints("VOY-2026-C", "direct_storm_wait", 13.0, "VLSFO", "Singapore")
    _assert(not c_bad.approved, "Direct typhoon storm transit must be rejected")
    _assert(any(v.code == "TYPHOON_SAFETY_PROHIBITION" for v in c_bad.violations), "Missing typhoon violation")


def check_charter_party_provenance() -> None:
    expected_pdfs = {
        "VOY-2026-A": "CP_VOY-2026-A_Pacific_Meridian.pdf",
        "VOY-2026-B": "CP_VOY-2026-B_Northern_Star.pdf",
        "VOY-2026-C": "CP_VOY-2026-C_Strait_Pioneer.pdf",
    }
    for vid, filename in expected_pdfs.items():
        pdf_path = CONTRACTS_DIR / filename
        _assert(pdf_path.exists(), f"Missing synthetic PDF: {pdf_path}")
        with pymupdf.open(str(pdf_path)) as doc:
            page_texts = [doc[i].get_text("text") for i in range(len(doc))]
        clauses = list_clauses_for_voyage(vid)
        _assert(len(clauses) >= 8, f"Expected >= 8 indexed clauses for {vid}")
        clause_lookup = {(c["clause_number"], c["page_number"]) for c in clauses}
        for c in clauses:
            pnum = c["page_number"]
            _assert(1 <= pnum <= len(page_texts), f"Invalid page number {pnum} for {vid}")
            _assert(c["clause_number"] in page_texts[pnum - 1], f"{c['clause_number']} missing from page {pnum} of {filename}")
        run = load_latest_run_for_voyage(vid, mode="CACHED_REPLAY")
        _assert(run is not None, f"Missing cached run for {vid}")
        for cite in run["clause_citations"]:
            _assert(
                (cite["clause_number"], cite["page_number"]) in clause_lookup,
                f"Cited clause {cite} not found in indexed PDF for {vid}",
            )


def check_adk_graph_patterns() -> None:
    _assert(root_agent.name == "CargoHelmCoordinator", "Unexpected root_agent name")
    _assert(len(root_agent.sub_agents) == 3, "Coordinator must expose 3 sub_agents")
    workflow = next(a for a in root_agent.sub_agents if isinstance(a, SequentialAgent))
    _assert(any(isinstance(a, ParallelAgent) for a in workflow.sub_agents), "Missing ParallelAgent")
    loop = next((a for a in workflow.sub_agents if isinstance(a, LoopAgent)), None)
    _assert(loop is not None and loop.max_iterations == 4, "Missing LoopAgent(max_iterations=4)")
    for agent in [root_agent, *root_agent.sub_agents]:
        for t in getattr(agent, "tools", None) or []:
            _assert(not hasattr(t, "sub_agents"), f"Agent object passed into tools on {agent.name}")
    ctx = _FakeToolContext()
    res = approve_and_exit_loop("All checks pass", ctx)
    _assert(ctx.actions.escalate is True and res["escalated"] is True, "approve_and_exit_loop must set actions.escalate=True")


def check_routing_and_convergence(use_live: bool = False) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_db = Path(tmp) / "eval_cargohelm.db"
        seed_all(reset=True, db_path=tmp_db)

        for vid in ("VOY-2026-A", "VOY-2026-B", "VOY-2026-C"):
            run = run_cargohelm(
                prompt=f"Optimize disruption response for {vid} and verify Charter Party clauses.",
                voyage_id=vid,
                use_live=use_live and is_live_mode_available(),
                db_path=tmp_db,
            )
            _assert(run["route_taken"] == "FULL_DISRUPTION_WORKFLOW", f"{vid} did not trigger full workflow")
            _assert(any(t["tool"] == "simulate_voyage_option" for t in run["tool_trace"]), f"{vid} missing simulate_voyage_option trace")
            _assert(len(run["negotiation_rounds"]) >= 2, f"{vid} negotiation did not record debate rounds")
            _assert(len(run["negotiation_rounds"]) <= 12, f"{vid} negotiation exceeded max bounds")

        contract_run = run_cargohelm(
            prompt="What is Clause 7 liberty to deviate and demurrage rate for VOY-2026-A?",
            voyage_id="VOY-2026-A",
            use_live=use_live and is_live_mode_available(),
            db_path=tmp_db,
        )
        _assert(contract_run["route_taken"] == "CONTRACT_ONLY", f"Expected CONTRACT_ONLY, got {contract_run['route_taken']}")
        _assert("ContractCounselAgent" in contract_run["activated_agents"], "ContractCounselAgent not activated")
        _assert(not any(t["tool"] == "simulate_voyage_option" for t in contract_run["tool_trace"]), "Contract-only query must not run fleet simulation")


def check_hitl_persistence() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_db = Path(tmp) / "eval_hitl.db"
        seed_all(reset=True, db_path=tmp_db)

        base_run = load_latest_run_for_voyage("VOY-2026-A", mode="CACHED_REPLAY", db_path=tmp_db)
        _assert(base_run is not None, "Missing base cached run for HITL eval")

        revised = submit_trader_decision(
            run_id=base_run["run_id"],
            action="COUNTER_CONSTRAINT",
            trader_note="Charterer refused laycan extension — re-negotiate assuming $45k/day demurrage and cap speed at 14 knots",
            db_path=tmp_db,
        )
        _assert(revised["status"] == "RENEGOTIATED_PENDING_APPROVAL", "HITL status not updated")
        _assert(revised["recommended"]["speed_knots"] <= 14.0, "HITL speed cap (<=14.0 kn) not honored")
        persisted = load_negotiation_run(base_run["run_id"], db_path=tmp_db)
        _assert(persisted is not None and persisted["state_snapshot"]["trader_constraints"]["custom_demurrage_rate"] == 45000.0, "Demurrage override missing in persisted state")

        approved = submit_trader_decision(
            run_id=base_run["run_id"],
            action="APPROVE",
            trader_note="Approved revised plan.",
            db_path=tmp_db,
        )
        _assert(approved["status"] == "APPROVED", "Approve status not persisted")
        decisions = list_trader_decisions(run_id=base_run["run_id"], db_path=tmp_db)
        _assert(len(decisions) == 2, f"Expected 2 persisted trader decisions, got {len(decisions)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run CargoHelm automated evaluation suite.")
    parser.add_argument("--live", action="store_true", help="Include live Gemini ADK execution when API key is configured.")
    args = parser.parse_args()

    checks = [
        ("Deterministic Simulator & 2026 Carbon Economics", check_deterministic_simulator),
        ("Charter Party PDF & FTS5 RAG Provenance", check_charter_party_provenance),
        ("Google ADK Graph & Native Patterns", check_adk_graph_patterns),
        ("Dynamic Routing & Negotiation Convergence", lambda: check_routing_and_convergence(use_live=args.live)),
        ("HITL State Persistence & Counter-Constraints", check_hitl_persistence),
    ]
    for name, fn in checks:
        fn()
        print(f"[PASS] {name}")
    print(f"\nAll {len(checks)} CargoHelm evaluation suites passed.")


if __name__ == "__main__":
    main()
