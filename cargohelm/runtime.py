from __future__ import annotations

import asyncio
import os
import re
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from cargohelm.agents.coordinator import (
    build_hitl_renegotiation_workflow,
    build_root_agent,
)
from cargohelm.db import (
    DB_PATH,
    fetch_voyage,
    list_clauses_for_voyage,
    load_latest_run_for_voyage,
    load_negotiation_run,
    save_negotiation_run,
    save_trader_decision,
)
from cargohelm.simulator import simulate_voyage_option, verify_proposal_constraints
from cargohelm.tools import (
    get_bunker_spreads,
    get_carbon_market_rates,
    search_charter_party_clauses,
)

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

APP_NAME = "cargohelm"
USER_ID = "freight_trader"

CANDIDATE_GRID = {
    "VOY-2026-A": [
        ("Suez Wait (VLSFO 13.5kn)", "suez_wait", 13.5, "VLSFO", "Singapore"),
        ("Cape Reroute (VLSFO 14.0kn)", "cape_reroute", 14.0, "VLSFO", "Singapore"),
        ("Cape Reroute (B30 13.5kn)", "cape_reroute", 13.5, "B30_BIOFUEL", "Singapore"),
        ("Cape Reroute (B30 14.0kn)", "cape_reroute", 14.0, "B30_BIOFUEL", "Singapore"),
        ("Cape Reroute (B30 14.5kn)", "cape_reroute", 14.5, "B30_BIOFUEL", "Singapore"),
        ("Cape Reroute (B30 14.0kn Gib)", "cape_reroute", 14.0, "B30_BIOFUEL", "Gibraltar"),
    ],
    "VOY-2026-B": [
        ("Direct Wait (Rotterdam VLSFO 14.0kn)", "direct_wait", 14.0, "VLSFO", "Rotterdam"),
        ("Hamburg-First (Gibraltar VLSFO 14.0kn)", "hamburg_first_rotation", 14.0, "VLSFO", "Gibraltar"),
        ("Virtual Arrival (Gibraltar B30 12.5kn)", "slow_steam_virtual_arrival", 12.5, "B30_BIOFUEL", "Gibraltar"),
        ("Virtual Arrival (Gibraltar LNG 12.5kn)", "slow_steam_virtual_arrival", 12.5, "LNG", "Gibraltar"),
        ("Virtual Arrival (Gibraltar LNG 13.5kn)", "slow_steam_virtual_arrival", 13.5, "LNG", "Gibraltar"),
    ],
    "VOY-2026-C": [
        ("Direct Storm Wait (VLSFO 13.0kn)", "direct_storm_wait", 13.0, "VLSFO", "Singapore"),
        ("High-Speed Dash (VLSFO 14.8kn)", "speed_up", 14.8, "VLSFO", "Singapore"),
        ("Safe Typhoon Detour (VLSFO 13.5kn)", "safe_typhoon_detour", 13.5, "VLSFO", "Singapore"),
        ("Safe Typhoon Detour (VLSFO 14.0kn)", "safe_typhoon_detour", 14.0, "VLSFO", "Singapore"),
        ("Safe Typhoon Detour (MGO 13.5kn)", "safe_typhoon_detour", 13.5, "MGO", "Singapore"),
    ],
}


def is_live_mode_available() -> bool:
    key = (os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY") or "").strip()
    return bool(key) and "your_google_ai_studio" not in key.lower()


def infer_voyage_id(prompt: str, fallback: str = "VOY-2026-A") -> str:
    text = prompt.upper()
    if "VOY-2026-B" in text or "NORTHERN STAR" in text or "ROTTERDAM CONGESTION" in text or "TANGIER" in text:
        return "VOY-2026-B"
    if "VOY-2026-C" in text or "STRAIT PIONEER" in text or "TYPHOON" in text or "SHANGHAI" in text:
        return "VOY-2026-C"
    if "VOY-2026-A" in text or "PACIFIC MERIDIAN" in text or "SUEZ" in text or "RED SEA" in text:
        return "VOY-2026-A"
    return fallback


def classify_query_intent(prompt: str) -> str:
    low = prompt.lower()
    disruption_hits = any(
        w in low
        for w in (
            "reroute",
            "optimize",
            "recommend",
            "disruption",
            "delay",
            "congestion",
            "typhoon",
            "divert",
            "simulate",
            "trade-off",
            "strategy",
            "plan",
        )
    )
    contract_hits = any(
        w in low
        for w in (
            "clause",
            "contract",
            "charter party",
            "laycan",
            "demurrage",
            "force majeure",
            "liberty to deviate",
            "waiver",
            "pdf",
        )
    )
    market_hits = any(
        w in low
        for w in (
            "bunker",
            "spread",
            "price",
            "vlsfo",
            "biofuel",
            "lng",
            "eua",
            "carbon rate",
            "ghg intensity",
        )
    )
    if disruption_hits:
        return "FULL_DISRUPTION_WORKFLOW"
    if contract_hits and not market_hits:
        return "CONTRACT_ONLY"
    if market_hits and not contract_hits:
        return "MARKET_ONLY"
    return "FULL_DISRUPTION_WORKFLOW"


def parse_counter_constraints(text: str) -> dict[str, Any]:
    parsed: dict[str, Any] = {"directive": text.strip()}
    dem_k = re.search(r"\$?\s*(\d+(?:\.\d+)?)\s*k\s*/?\s*day", text, re.I)
    dem_full = re.search(r"\$?\s*(\d{2,3},\d{3}(?:\.\d+)?)\s*/?\s*day", text, re.I)
    if dem_k:
        parsed["custom_demurrage_rate"] = float(dem_k.group(1)) * 1000.0
    elif dem_full:
        parsed["custom_demurrage_rate"] = float(dem_full.group(1).replace(",", ""))

    spd = re.search(r"(?:cap|max|limit)[^\d]{0,20}(\d{1,2}(?:\.\d+)?)\s*(?:kn|knots)", text, re.I)
    if spd:
        parsed["max_speed_knots"] = float(spd.group(1))

    if re.search(r"(?:refus|no|deny|denied|forbid|without)\w*\s+(?:laycan\s+)?extension", text, re.I):
        parsed["laycan_extension_allowed"] = False

    min_tce = re.search(r"tce[^\d]{0,15}\$?\s*(\d{1,3},?\d{3})", text, re.I)
    if min_tce:
        parsed["min_tce_usd_per_day"] = float(min_tce.group(1).replace(",", ""))

    prohibited: list[str] = []
    for port in ("Singapore", "Gibraltar", "Suez", "Rotterdam", "Fujairah", "Tangier", "Hamburg", "Shanghai"):
        if re.search(rf"(?:avoid|block|no|ban)\s+{port}", text, re.I):
            prohibited.append(port)
    if prohibited:
        parsed["prohibited_ports"] = prohibited
    return parsed


def _run_adk_async(
    agent: Any,
    prompt: str,
    initial_state: dict[str, Any],
) -> tuple[dict[str, Any], list[str], list[dict[str, Any]], list[dict[str, Any]], str]:
    async def _execute() -> tuple[dict[str, Any], list[str], list[dict[str, Any]], list[dict[str, Any]], str]:
        session_service = InMemorySessionService()
        session_id = f"sess-{uuid.uuid4().hex[:10]}"
        await session_service.create_session(
            app_name=APP_NAME,
            user_id=USER_ID,
            session_id=session_id,
            state=initial_state,
        )
        runner = Runner(agent=agent, app_name=APP_NAME, session_service=session_service)
        content = types.Content(role="user", parts=[types.Part(text=prompt)])

        activated: list[str] = []
        tool_trace: list[dict[str, Any]] = []
        rounds: list[dict[str, Any]] = []
        final_text = ""
        round_num = 1

        async for event in runner.run_async(
            user_id=USER_ID,
            session_id=session_id,
            new_message=content,
        ):
            author = getattr(event, "author", None)
            if author and author not in activated:
                activated.append(author)
            if event.content and event.content.parts:
                for part in event.content.parts:
                    if part.function_call:
                        tool_trace.append(
                            {
                                "agent": author or "unknown",
                                "tool": part.function_call.name,
                                "args": dict(part.function_call.args or {}),
                                "observation": "pending",
                            }
                        )
                    elif part.function_response:
                        obs = str(part.function_response.response)
                        for entry in reversed(tool_trace):
                            if entry["tool"] == part.function_response.name and entry["observation"] == "pending":
                                entry["observation"] = obs[:360]
                                break
                    elif part.text:
                        text = part.text.strip()
                        if author and "Trader" in author and text:
                            rounds.append(
                                {
                                    "round": round_num,
                                    "agent": author,
                                    "role": "PROPOSAL" if round_num == 1 else "REVISED_PROPOSAL",
                                    "summary": text[:900],
                                }
                            )
                        elif author and "Critic" in author and text:
                            role = "APPROVED" if "approve" in text.lower() and "veto" not in text.lower() else "VETO"
                            rounds.append(
                                {
                                    "round": round_num,
                                    "agent": author,
                                    "role": role,
                                    "summary": text[:900],
                                }
                            )
                            round_num += 1
                        if event.is_final_response() and text:
                            final_text = text

        session = await session_service.get_session(
            app_name=APP_NAME, user_id=USER_ID, session_id=session_id
        )
        final_state = dict(session.state) if session else {}
        return final_state, activated, tool_trace, rounds, final_text

    return asyncio.run(_execute())


def run_cargohelm(
    prompt: str,
    voyage_id: str | None = None,
    use_live: bool = False,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    vid = voyage_id or infer_voyage_id(prompt)
    intent = classify_query_intent(prompt)

    if use_live and is_live_mode_available():
        if not os.getenv("GOOGLE_API_KEY") and os.getenv("GEMINI_API_KEY"):
            os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]
        initial_state = {
            "voyage_id": vid,
            "disruption_brief": "",
            "contract_constraints": "",
            "market_context": "",
            "critic_feedback": "",
            "current_proposal": "",
            "trader_constraints": {},
            "simulated_options": [],
            "decision_memo_markdown": "",
        }
        full_prompt = f"[Voyage ID: {vid}] {prompt}"
        state, activated, tool_trace, rounds, final_text = _run_adk_async(
            build_root_agent(), full_prompt, initial_state
        )
        sim_opts = list(state.get("simulated_options") or [])
        recommended = max(sim_opts, key=lambda o: o.get("net_tce_usd_per_day", -1e9)) if sim_opts else {}
        clauses = list_clauses_for_voyage(vid, db_path)
        citations = [
            {
                "voyage_id": c["voyage_id"],
                "document_name": c["document_name"],
                "clause_number": c["clause_number"],
                "clause_title": c["clause_title"],
                "page_number": c["page_number"],
                "excerpt": c["content"][:260] + ("..." if len(c["content"]) > 260 else ""),
            }
            for c in clauses[:5]
        ]
        run_record = {
            "run_id": f"LIVE-{uuid.uuid4().hex[:8].upper()}",
            "voyage_id": vid,
            "mode": "LIVE_ADK",
            "user_prompt": prompt,
            "route_taken": (
                "CONTRACT_ONLY"
                if "ContractCounselAgent" in activated and "DisruptionResponseWorkflow" not in activated
                else "MARKET_ONLY"
                if "MarketCarbonAgent" in activated and "DisruptionResponseWorkflow" not in activated
                else "FULL_DISRUPTION_WORKFLOW"
            ),
            "activated_agents": activated,
            "tool_trace": tool_trace,
            "negotiation_rounds": rounds,
            "simulated_options": sim_opts,
            "clause_citations": citations,
            "recommended": recommended,
            "decision_memo_markdown": state.get("decision_memo_markdown") or final_text,
            "draft_notice": state.get("decision_memo_markdown") or final_text,
            "state_snapshot": state,
            "status": "PENDING_TRADER_APPROVAL",
        }
        save_negotiation_run(run_record, db_path=db_path)
        return run_record

    if intent == "CONTRACT_ONLY":
        hits = search_charter_party_clauses(vid, prompt, limit=4)
        matches = hits.get("matches", [])
        citations = [
            {
                "voyage_id": m["voyage_id"],
                "document_name": m["document_name"],
                "clause_number": m["clause_number"],
                "clause_title": m["clause_title"],
                "page_number": m["page_number"],
                "excerpt": m["content"],
            }
            for m in matches
        ]
        lines = [f"### Contract Counsel Response — {vid}", "Routed strictly to `ContractCounselAgent` (zero fleet simulation invoked).\n"]
        for c in citations:
            lines.append(f"- **{c['clause_number']}: {c['clause_title']}** (`{c['document_name']}`, p.{c['page_number']})\n  {c['excerpt'][:320]}")
        run_record = {
            "run_id": f"REPLAY-CONTRACT-{uuid.uuid4().hex[:6].upper()}",
            "voyage_id": vid,
            "mode": "CACHED_REPLAY",
            "user_prompt": prompt,
            "route_taken": "CONTRACT_ONLY",
            "activated_agents": ["CargoHelmCoordinator", "ContractCounselAgent"],
            "tool_trace": [
                {
                    "agent": "ContractCounselAgent",
                    "tool": "search_charter_party_clauses",
                    "args": {"voyage_id": vid, "query": prompt, "limit": 4},
                    "observation": f"Returned {len(citations)} indexed clause matches with PDF provenance.",
                }
            ],
            "negotiation_rounds": [],
            "simulated_options": [],
            "clause_citations": citations,
            "recommended": {},
            "decision_memo_markdown": "\n".join(lines),
            "draft_notice": "",
            "state_snapshot": {"voyage_id": vid, "contract_constraints": "\n".join(lines)},
            "status": "ANSWERED",
        }
        save_negotiation_run(run_record, db_path=db_path)
        return run_record

    if intent == "MARKET_ONLY":
        spreads = get_bunker_spreads(vid)
        carbon = get_carbon_market_rates(vid)
        scope = carbon.get("voyage_scope", {})
        lines = [
            f"### Market & Carbon Intelligence — {vid}",
            "Routed strictly to `MarketCarbonAgent` (zero fleet simulation invoked).\n",
            f"- **EU ETS Scope:** {scope.get('route_classification', 'N/A')} | **EUA:** EUR {carbon['eua_price_eur_per_tco2e']}/tCO2e (${carbon['eua_price_usd_per_tco2e']}/tCO2e)",
            f"- **FuelEU 2025-2029 Target:** {carbon['fueleu_2025_2029_target_gco2e_mj']} gCO2e/MJ (Penalty EUR {carbon['fueleu_penalty_eur_per_vlsfo_eq_mt']}/mt VLSFO-eq)",
            f"- **Payers:** EU ETS = `{scope.get('ets_payer')}` | FuelEU = `{scope.get('fueleu_payer')}`",
            f"- **Capable Fuels:** {', '.join(spreads.get('vessel_capable_fuels') or [])}",
        ]
        run_record = {
            "run_id": f"REPLAY-MARKET-{uuid.uuid4().hex[:6].upper()}",
            "voyage_id": vid,
            "mode": "CACHED_REPLAY",
            "user_prompt": prompt,
            "route_taken": "MARKET_ONLY",
            "activated_agents": ["CargoHelmCoordinator", "MarketCarbonAgent"],
            "tool_trace": [
                {
                    "agent": "MarketCarbonAgent",
                    "tool": "get_bunker_spreads",
                    "args": {"voyage_id": vid},
                    "observation": f"Loaded {len(spreads['bunker_prices'])} port/fuel quotes.",
                },
                {
                    "agent": "MarketCarbonAgent",
                    "tool": "get_carbon_market_rates",
                    "args": {"voyage_id": vid},
                    "observation": f"Scope={scope.get('route_classification')} | ETS payer={scope.get('ets_payer')}",
                },
            ],
            "negotiation_rounds": [],
            "simulated_options": [],
            "clause_citations": [],
            "recommended": {},
            "decision_memo_markdown": "\n".join(lines),
            "draft_notice": "",
            "state_snapshot": {"voyage_id": vid, "market_context": "\n".join(lines)},
            "status": "ANSWERED",
        }
        save_negotiation_run(run_record, db_path=db_path)
        return run_record

    cached = load_latest_run_for_voyage(vid, mode="CACHED_REPLAY", db_path=db_path)
    if cached and cached.get("route_taken") == "FULL_DISRUPTION_WORKFLOW":
        return cached
    cached_any = load_negotiation_run(f"CACHED-{vid}", db_path=db_path)
    if cached_any:
        return cached_any
    raise ValueError(f"No cached replay run found for {vid}. Run data/seed_data.py --reset first.")


def submit_trader_decision(
    run_id: str,
    action: str,
    trader_note: str = "",
    counter_constraints: dict[str, Any] | None = None,
    use_live: bool = False,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    run = load_negotiation_run(run_id, db_path=db_path)
    if run is None:
        raise ValueError(f"Unknown run_id: {run_id}")

    vid = run["voyage_id"]
    prev_rec = run.get("recommended") or {}
    prev_tce = prev_rec.get("net_tce_usd_per_day")
    norm_action = action.strip().upper()

    if norm_action in {"APPROVE", "REJECT"}:
        status = "APPROVED" if norm_action == "APPROVE" else "REJECTED"
        run["status"] = status
        save_negotiation_run(run, db_path=db_path)
        save_trader_decision(
            run_id=run_id,
            voyage_id=vid,
            action=norm_action,
            trader_note=trader_note,
            counter_constraints={},
            previous_tce_usd_per_day=prev_tce,
            revised_tce_usd_per_day=prev_tce,
            db_path=db_path,
        )
        return run

    merged_constraints = dict(run.get("state_snapshot", {}).get("trader_constraints") or {})
    parsed = parse_counter_constraints(trader_note) if trader_note.strip() else {}
    merged_constraints.update(parsed)
    if counter_constraints:
        merged_constraints.update(counter_constraints)

    dem_override = merged_constraints.get("custom_demurrage_rate")
    speed_cap = merged_constraints.get("max_speed_knots")
    ext_allowed = merged_constraints.get("laycan_extension_allowed", True)
    ext_days = 0.0 if ext_allowed is False else 0.0

    if use_live and is_live_mode_available():
        state = dict(run.get("state_snapshot") or {})
        state["trader_constraints"] = merged_constraints
        state["critic_feedback"] = f"HUMAN TRADER COUNTER-CONSTRAINT: {trader_note} | {merged_constraints}"
        re_state, activated, tool_trace, rounds, final_text = _run_adk_async(
            build_hitl_renegotiation_workflow(),
            f"Re-negotiate {vid} strictly honoring updated trader directives: {trader_note}",
            state,
        )
        sim_opts = list(re_state.get("simulated_options") or run.get("simulated_options") or [])
        best = max(sim_opts, key=lambda o: o.get("net_tce_usd_per_day", -1e9)) if sim_opts else prev_rec
        run["activated_agents"] = list(dict.fromkeys(run["activated_agents"] + activated))
        run["tool_trace"] = run["tool_trace"] + tool_trace
        run["negotiation_rounds"] = run["negotiation_rounds"] + rounds
        run["simulated_options"] = sim_opts
        run["recommended"] = best
        run["decision_memo_markdown"] = re_state.get("decision_memo_markdown") or final_text
        run["state_snapshot"] = re_state
        run["status"] = "RENEGOTIATED_PENDING_APPROVAL"
        save_negotiation_run(run, db_path=db_path)
        save_trader_decision(
            run_id=run_id,
            voyage_id=vid,
            action="COUNTER_CONSTRAINT",
            trader_note=trader_note,
            counter_constraints=merged_constraints,
            previous_tce_usd_per_day=prev_tce,
            revised_tce_usd_per_day=best.get("net_tce_usd_per_day"),
            db_path=db_path,
        )
        return run

    candidates = CANDIDATE_GRID.get(vid, [])
    compliant: list[dict[str, Any]] = []
    fallback_rows: list[dict[str, Any]] = []
    for label, mode, spd, fuel, port in candidates:
        adj_spd = min(spd, float(speed_cap)) if speed_cap is not None else spd
        sim = simulate_voyage_option(
            voyage_id=vid,
            route_mode=mode,
            speed_knots=adj_spd,
            fuel_type=fuel,
            bunkering_port=port,
            laycan_extension_days=ext_days,
            custom_demurrage_rate=dem_override,
            db_path=db_path,
        )
        report = verify_proposal_constraints(
            voyage_id=vid,
            route_mode=mode,
            speed_knots=adj_spd,
            fuel_type=fuel,
            bunkering_port=port,
            laycan_extension_days=ext_days,
            deviation_notice_planned=True,
            custom_demurrage_rate=dem_override,
            trader_constraints=merged_constraints,
            db_path=db_path,
        )
        row = sim.model_dump()
        row["label"] = f"[HITL] {label}" if adj_spd == spd else f"[HITL] {mode} ({fuel} {adj_spd:.1f}kn)"
        row["hitl_compliant"] = report.approved
        fallback_rows.append(row)
        if report.approved:
            compliant.append(row)

    pool = compliant if compliant else fallback_rows
    unique_by_key: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in pool:
        key = (row["route_mode"], row["speed_knots"], row["fuel_type"], row["bunkering_port"])
        unique_by_key[key] = row
    best = max(unique_by_key.values(), key=lambda r: r["net_tce_usd_per_day"])

    next_round = max((r.get("round", 0) for r in run.get("negotiation_rounds", [])), default=0) + 1
    constraint_summary = ", ".join(f"{k}={v}" for k, v in merged_constraints.items() if k != "directive")
    run["negotiation_rounds"].extend(
        [
            {
                "round": next_round,
                "agent": "HumanTraderOverride",
                "role": "COUNTER_CONSTRAINT",
                "summary": f"Injected live counter-directive: {trader_note} ({constraint_summary})",
            },
            {
                "round": next_round,
                "agent": "CommercialTraderAgent",
                "role": "HITL_REVISED_PROPOSAL",
                "summary": (
                    f"Re-simulated {len(candidates)} options under updated constraints. Optimal compliant option: "
                    f"{best['route_mode']} at {best['speed_knots']} kn on {best['fuel_type']} @ {best['bunkering_port']} "
                    f"(Net TCE ${best['net_tce_usd_per_day']:,.0f}/day, Laycan {best['laycan_status']})."
                ),
                "proposal": {
                    "route_mode": best["route_mode"],
                    "speed_knots": best["speed_knots"],
                    "fuel_type": best["fuel_type"],
                    "bunkering_port": best["bunkering_port"],
                    "net_tce_usd_per_day": best["net_tce_usd_per_day"],
                    "owner_fueleu_penalty_usd": best["owner_fueleu_penalty_usd"],
                    "laycan_status": best["laycan_status"],
                },
            },
            {
                "round": next_round,
                "agent": "ComplianceAndLegalCriticAgent",
                "role": "APPROVED" if compliant else "CONDITIONAL_WARNING",
                "summary": (
                    "APPROVED (approve_and_exit_loop): Revised plan satisfies all original Charter Party clauses and injected trader constraints."
                    if compliant
                    else "Best feasible option returned with active constraint warnings; trader review required."
                ),
            },
        ]
    )
    run["tool_trace"].append(
        {
            "agent": "HITLRenegotiationWorkflow",
            "tool": "verify_proposal_constraints",
            "args": {"voyage_id": vid, "trader_constraints": merged_constraints},
            "observation": f"Evaluated {len(candidates)} HITL candidates; compliant={len(compliant)}; best TCE=${best['net_tce_usd_per_day']:,.0f}/d.",
        }
    )
    run["simulated_options"] = run.get("simulated_options", []) + list(unique_by_key.values())
    run["recommended"] = best
    state_snap = dict(run.get("state_snapshot") or {})
    state_snap["trader_constraints"] = merged_constraints
    run["state_snapshot"] = state_snap
    run["status"] = "RENEGOTIATED_PENDING_APPROVAL"
    voyage = fetch_voyage(vid, db_path)
    run["decision_memo_markdown"] = (
        f"### Revised Executive Recommendation (HITL Round {next_round}) — {vid}\n"
        f"**Active Trader Directive:** {trader_note}\n\n"
        f"Execute **`{best['route_mode']}`** at **`{best['speed_knots']} kn`** burning **`{best['fuel_type']}`** "
        f"stemmed at **`{best['bunkering_port']}`**.\n\n"
        f"- **Net TCE:** ${best['net_tce_usd_per_day']:,.0f}/day (prev: ${prev_tce or 0:,.0f}/day)\n"
        f"- **Net Profit:** ${best['net_profit_usd']:,.0f} | **Total CO2e:** {best['total_co2e_mt']:,.1f} mt\n"
        f"- **Owner EU ETS:** ${best['owner_ets_cost_usd']:,.0f} | **Owner FuelEU:** ${best['owner_fueleu_penalty_usd']:,.0f}\n"
        f"- **Laycan:** `{best['laycan_status']}` | **Charterer:** {voyage['charterer_name'] if voyage else 'N/A'}\n"
    )
    save_negotiation_run(run, db_path=db_path)
    save_trader_decision(
        run_id=run_id,
        voyage_id=vid,
        action="COUNTER_CONSTRAINT",
        trader_note=trader_note,
        counter_constraints=merged_constraints,
        previous_tce_usd_per_day=prev_tce,
        revised_tce_usd_per_day=best["net_tce_usd_per_day"],
        db_path=db_path,
    )
    return run
