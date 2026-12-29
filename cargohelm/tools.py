from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext

from cargohelm.db import (
    fetch_clause_by_number,
    fetch_disruption_alerts,
    fetch_port_condition,
    fetch_vessel,
    fetch_voyage,
    list_bunker_prices,
    list_port_conditions,
    search_clauses_fts,
)
from cargohelm.simulator import (
    EUA_PRICE_EUR_PER_TCO2E,
    EUR_TO_USD,
    FUELEU_BASELINE_GCO2E_MJ,
    FUELEU_PENALTY_EUR_PER_VLSFO_EQ_MT,
    FUELEU_TARGET_GCO2E_MJ,
    simulate_voyage_option as _simulate_voyage_option,
    verify_proposal_constraints as _verify_proposal_constraints,
)


def get_voyage_status(voyage_id: str) -> dict[str, Any]:
    """Fetch full voyage, vessel capability, route distance, and Charter Party cost-allocation flags."""
    voyage = fetch_voyage(voyage_id)
    if voyage is None:
        return {"error": f"Unknown voyage_id: {voyage_id}"}
    vessel = fetch_vessel(voyage["vessel_id"])
    return {"voyage": voyage, "vessel": vessel}


def query_port_conditions(port_name: str = "") -> dict[str, Any]:
    """Query anchorage queue days, congestion severity, weather alerts, and available bunker fuels."""
    if port_name.strip():
        port = fetch_port_condition(port_name.strip())
        if port is None:
            return {"error": f"Unknown port: {port_name}"}
        return {"port": port}
    return {"ports": list_port_conditions()}


def find_alternative_bunkering_ports(voyage_id: str, fuel_type: str = "") -> dict[str, Any]:
    """List viable bunkering ports and detour penalties for a voyage, optionally filtered by fuel type."""
    voyage = fetch_voyage(voyage_id)
    if voyage is None:
        return {"error": f"Unknown voyage_id: {voyage_id}"}
    vessel = fetch_vessel(voyage["vessel_id"])
    allowed_fuels = set(vessel["capable_fuels"]) if vessel else set()
    ports = list_port_conditions()
    target_fuel = fuel_type.strip().upper()
    candidates: list[dict[str, Any]] = []
    for p in ports:
        fuels = [f for f in p["available_fuels"] if f in allowed_fuels]
        if target_fuel and target_fuel not in fuels:
            continue
        if not fuels:
            continue
        prices = [
            b for b in list_bunker_prices(port_name=p["port_name"]) if b["fuel_type"] in fuels
        ]
        if target_fuel:
            prices = [b for b in prices if b["fuel_type"] == target_fuel]
        candidates.append(
            {
                "port_name": p["port_name"],
                "region": p["region"],
                "congestion_severity": p["congestion_severity"],
                "bunker_stop_detour_nm": p["bunker_stop_detour_nm"],
                "bunker_stop_extra_days": p["bunker_stop_extra_days"],
                "available_vessel_fuels": fuels,
                "prices": prices,
            }
        )
    return {"voyage_id": voyage_id, "candidates": candidates}


def get_disruption_alerts(voyage_id: str = "") -> dict[str, Any]:
    """Retrieve active maritime disruption alerts (chokepoints, weather, port congestion, bunker spikes)."""
    alerts = fetch_disruption_alerts(voyage_id.strip() or None)
    return {"alerts": alerts, "count": len(alerts)}


def search_charter_party_clauses(voyage_id: str, query: str, limit: int = 5) -> dict[str, Any]:
    """Search indexed Charter Party PDF clauses using SQLite FTS5 and return page/clause provenance."""
    hits = search_clauses_fts(voyage_id=voyage_id, query=query, limit=limit)
    return {"voyage_id": voyage_id, "query": query, "matches": hits}


def get_clause_by_number(voyage_id: str, clause_number: str) -> dict[str, Any]:
    """Fetch a specific Charter Party clause (e.g. 'Clause 7' or '7') with exact PDF page citation."""
    clause = fetch_clause_by_number(voyage_id=voyage_id, clause_number=clause_number)
    if clause is None:
        return {"error": f"Clause {clause_number} not found for {voyage_id}"}
    return {"clause": clause}


def get_bunker_spreads(voyage_id: str = "", fuel_type: str = "") -> dict[str, Any]:
    """Compare bunker prices and well-to-wake GHG intensities across global bunkering hubs."""
    rows = list_bunker_prices(fuel_type=fuel_type.strip() or None)
    voyage = fetch_voyage(voyage_id.strip()) if voyage_id.strip() else None
    vessel = fetch_vessel(voyage["vessel_id"]) if voyage else None
    return {
        "voyage_id": voyage_id or None,
        "vessel_capable_fuels": vessel["capable_fuels"] if vessel else None,
        "bunker_prices": rows,
    }


def get_carbon_market_rates(voyage_id: str = "") -> dict[str, Any]:
    """Return 2026 EU ETS and FuelEU Maritime regulatory parameters and applicability for a voyage."""
    scope: dict[str, Any] = {}
    if voyage_id.strip():
        voyage = fetch_voyage(voyage_id.strip())
        if voyage:
            origin_eu = int(voyage["origin_eu"]) == 1
            dest_eu = int(voyage["destination_eu"]) == 1
            if origin_eu and dest_eu:
                sea_scope, berth_scope, label = 1.0, 1.0, "100% intra-EU"
            elif origin_eu or dest_eu:
                sea_scope, berth_scope, label = 0.5, 1.0, "50% sea / 100% EU berth (EU <-> non-EU)"
            else:
                sea_scope, berth_scope, label = 0.0, 0.0, "0% non-EU <-> non-EU (Exempt)"
            scope = {
                "voyage_id": voyage["voyage_id"],
                "route_classification": label,
                "ets_sea_scope_factor": sea_scope,
                "ets_berth_scope_factor": berth_scope,
                "ets_payer": voyage["ets_payer"],
                "fueleu_payer": voyage["fueleu_payer"],
            }
    return {
        "eua_price_eur_per_tco2e": EUA_PRICE_EUR_PER_TCO2E,
        "eur_to_usd": EUR_TO_USD,
        "eua_price_usd_per_tco2e": round(EUA_PRICE_EUR_PER_TCO2E * EUR_TO_USD, 2),
        "fueleu_baseline_gco2e_mj": FUELEU_BASELINE_GCO2E_MJ,
        "fueleu_2025_2029_target_gco2e_mj": round(FUELEU_TARGET_GCO2E_MJ, 2),
        "fueleu_penalty_eur_per_vlsfo_eq_mt": FUELEU_PENALTY_EUR_PER_VLSFO_EQ_MT,
        "voyage_scope": scope,
    }


def simulate_voyage_option(
    voyage_id: str,
    route_mode: str,
    speed_knots: float,
    fuel_type: str,
    bunkering_port: str,
    laycan_extension_days: float = 0.0,
    custom_demurrage_rate: float = -1.0,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Deterministically simulate voyage physics, cubic burn, demurrage, EU ETS 2026, FuelEU penalty, and Net TCE."""
    dem_override = custom_demurrage_rate if custom_demurrage_rate >= 0.0 else None
    if dem_override is None and tool_context is not None:
        tc = tool_context.state.get("trader_constraints") or {}
        if tc.get("custom_demurrage_rate") is not None:
            dem_override = float(tc["custom_demurrage_rate"])
    result = _simulate_voyage_option(
        voyage_id=voyage_id,
        route_mode=route_mode,
        speed_knots=speed_knots,
        fuel_type=fuel_type,
        bunkering_port=bunkering_port,
        laycan_extension_days=laycan_extension_days,
        custom_demurrage_rate=dem_override,
    )
    payload = result.model_dump()
    if tool_context is not None:
        history = list(tool_context.state.get("simulated_options") or [])
        payload["label"] = (
            f"{payload['route_mode']} | {payload['fuel_type']} @ {payload['bunkering_port']} ({payload['speed_knots']}kn)"
        )
        history.append(payload)
        tool_context.state["simulated_options"] = history
    return payload


def verify_proposal_constraints(
    voyage_id: str,
    route_mode: str,
    speed_knots: float,
    fuel_type: str,
    bunkering_port: str,
    laycan_extension_days: float = 0.0,
    deviation_notice_planned: bool = True,
    custom_demurrage_rate: float = -1.0,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Audit a proposed voyage plan against Charter Party clauses, safety rules, carbon traps, and trader directives."""
    dem_override = custom_demurrage_rate if custom_demurrage_rate >= 0.0 else None
    trader_constraints = (
        dict(tool_context.state.get("trader_constraints") or {})
        if tool_context is not None
        else {}
    )
    report = _verify_proposal_constraints(
        voyage_id=voyage_id,
        route_mode=route_mode,
        speed_knots=speed_knots,
        fuel_type=fuel_type,
        bunkering_port=bunkering_port,
        laycan_extension_days=laycan_extension_days,
        deviation_notice_planned=deviation_notice_planned,
        custom_demurrage_rate=dem_override,
        trader_constraints=trader_constraints,
    )
    return report.model_dump()


def approve_and_exit_loop(reason: str, tool_context: ToolContext) -> dict[str, Any]:
    """Signal consensus in the AdversarialNegotiationLoop and exit cleanly by escalating to the workflow parent."""
    tool_context.state["negotiation_status"] = "APPROVED"
    tool_context.state["approval_reason"] = reason
    tool_context.actions.escalate = True
    return {"approved": True, "reason": reason, "escalated": True}
