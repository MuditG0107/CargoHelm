from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from cargohelm.db import (
    DB_PATH,
    fetch_bunker_price,
    fetch_disruption_alerts,
    fetch_port_condition,
    fetch_vessel,
    fetch_voyage,
)
from cargohelm.schemas import (
    ConstraintViolation,
    VerificationReport,
    VoyageSimulationResult,
)

EUA_PRICE_EUR_PER_TCO2E = 78.0
EUR_TO_USD = 1.09
FUELEU_BASELINE_GCO2E_MJ = 91.16
FUELEU_TARGET_GCO2E_MJ = FUELEU_BASELINE_GCO2E_MJ * 0.98
FUELEU_PENALTY_EUR_PER_VLSFO_EQ_MT = 2400.0
VLSFO_EQ_MJ_PER_MT = 41000.0

ROUTE_MODE_ALIASES = {
    "baseline": "baseline",
    "wait": "baseline",
    "suez_wait": "suez_wait",
    "direct_wait": "direct_wait",
    "direct_storm_wait": "direct_storm_wait",
    "reroute": "reroute",
    "cape_reroute": "cape_reroute",
    "safe_typhoon_detour": "safe_typhoon_detour",
    "hamburg_first_rotation": "hamburg_first_rotation",
    "slow_steam_virtual_arrival": "slow_steam_virtual_arrival",
    "slow_steam_gibraltar_bunker": "slow_steam_gibraltar_bunker",
    "speed_up": "speed_up",
}

REROUTE_MODES = {
    "reroute",
    "cape_reroute",
    "safe_typhoon_detour",
    "hamburg_first_rotation",
}
WAIT_MODES = {"baseline", "suez_wait", "direct_wait", "direct_storm_wait"}
VIRTUAL_ARRIVAL_MODES = {"slow_steam_virtual_arrival", "slow_steam_gibraltar_bunker"}

CLAUSE_MAP = {
    "VOY-2026-A": {"deviation": "Clause 7", "carbon": "Clause 9", "laycan": "Clause 4"},
    "VOY-2026-B": {"deviation": "Clause 6", "carbon": "Clause 8", "laycan": "Clause 3"},
    "VOY-2026-C": {"deviation": "Clause 7", "carbon": "Clause 9", "laycan": "Clause 4"},
}


def normalize_route_mode(route_mode: str) -> str:
    key = route_mode.strip().lower().replace("-", "_").replace(" ", "_")
    return ROUTE_MODE_ALIASES.get(key, key)


def _split_carbon_cost(total_usd: float, payer: str) -> tuple[float, float]:
    norm = payer.strip().upper()
    if norm == "OWNER":
        return total_usd, 0.0
    if norm == "CHARTERER":
        return 0.0, total_usd
    if norm == "SHARED_50_50":
        return total_usd * 0.5, total_usd * 0.5
    return 0.0, 0.0


def simulate_voyage_option(
    voyage_id: str,
    route_mode: str,
    speed_knots: float,
    fuel_type: str,
    bunkering_port: str,
    laycan_extension_days: float = 0.0,
    custom_demurrage_rate: float | None = None,
    db_path: Path = DB_PATH,
) -> VoyageSimulationResult:
    voyage = fetch_voyage(voyage_id, db_path)
    if voyage is None:
        raise ValueError(f"Unknown voyage_id: {voyage_id}")
    vessel = fetch_vessel(voyage["vessel_id"], db_path)
    if vessel is None:
        raise ValueError(f"Unknown vessel_id: {voyage['vessel_id']}")

    mode = normalize_route_mode(route_mode)
    fuel_key = fuel_type.strip().upper()
    speed = max(8.0, float(speed_knots))

    bunker = fetch_bunker_price(bunkering_port, fuel_key, db_path)
    if bunker is None:
        fallback = fetch_bunker_price(bunkering_port, "VLSFO", db_path)
        raise ValueError(
            f"Fuel {fuel_key} unavailable at {bunkering_port}"
            + (f" (available fallback: VLSFO at ${fallback['price_usd_per_mt']}/mt)" if fallback else "")
        )

    dest_port = fetch_port_condition(voyage["destination_port"], db_path)
    bunker_port_info = fetch_port_condition(bunkering_port, db_path)
    alerts = fetch_disruption_alerts(voyage_id, db_path)

    transit_alert_delay = sum(
        float(a["estimated_delay_days"])
        for a in alerts
        if a["alert_type"] in {"CHOKEPOINT", "WEATHER"}
    )
    congestion_alert_delay = sum(
        float(a["estimated_delay_days"])
        for a in alerts
        if a["alert_type"] == "CONGESTION"
    )
    base_dest_queue = float(dest_port["queue_days"]) if dest_port else 0.0
    dest_queue = max(base_dest_queue, congestion_alert_delay)

    notes: list[str] = []
    if mode in REROUTE_MODES:
        distance_nm = float(voyage["reroute_distance_nm"])
        canal_dues = float(voyage["reroute_canal_dues_usd"])
        transit_delay_days = 0.0
        if voyage_id == "VOY-2026-B" and mode == "hamburg_first_rotation":
            port_wait_days = 1.8
            notes.append("Reversed Rotterdam/Hamburg rotation trims berth queue to 1.8 days.")
        else:
            port_wait_days = base_dest_queue
            notes.append(f"Reroute avoids primary disruption ({voyage['reroute_route_label']}).")
    elif mode in VIRTUAL_ARRIVAL_MODES:
        distance_nm = float(voyage["baseline_distance_nm"])
        canal_dues = float(voyage["baseline_canal_dues_usd"])
        transit_delay_days = transit_alert_delay * 0.5
        if speed <= 13.5:
            port_wait_days = dest_queue * 0.30
            notes.append("Virtual Arrival speed profile cuts destination anchorage queue by 70%.")
        else:
            port_wait_days = dest_queue
            notes.append("Speed above 13.5 kn disqualifies Virtual Arrival queue reduction.")
    elif mode == "speed_up":
        distance_nm = float(voyage["baseline_distance_nm"]) + 70.0
        canal_dues = float(voyage["baseline_canal_dues_usd"])
        if speed >= 14.5:
            transit_delay_days = 0.5 if transit_alert_delay > 0 else 0.0
            notes.append("High-speed dash clears ahead of peak storm core (0.5d residual delay).")
        else:
            transit_delay_days = min(transit_alert_delay, 2.5)
            notes.append("Insufficient speed (<14.5 kn) to outrun storm window; 2.5d delay retained.")
        port_wait_days = dest_queue
    else:
        distance_nm = float(voyage["baseline_distance_nm"])
        canal_dues = float(voyage["baseline_canal_dues_usd"])
        transit_delay_days = transit_alert_delay
        port_wait_days = dest_queue
        notes.append(f"Baseline route retains full disruption exposure ({voyage['baseline_route_label']}).")

    bunker_stop_days = 0.0
    if bunkering_port.strip().lower() != voyage["origin_port"].strip().lower() and bunker_port_info:
        distance_nm += float(bunker_port_info["bunker_stop_detour_nm"])
        bunker_stop_days = float(bunker_port_info["bunker_stop_extra_days"])
        notes.append(
            f"Off-route bunker call at {bunkering_port} adds {bunker_port_info['bunker_stop_detour_nm']:.0f} nm / {bunker_stop_days:.2f} d."
        )

    sailing_days = distance_nm / (speed * 24.0)
    total_voyage_days = sailing_days + transit_delay_days + bunker_stop_days + port_wait_days

    design_speed = float(vessel["design_speed_knots"])
    design_burn = float(vessel["design_burn_mt_per_day"])
    daily_fuel_burn_mt = design_burn * ((speed / design_speed) ** 3)
    sea_fuel_burn_mt = daily_fuel_burn_mt * sailing_days
    port_fuel_burn_mt = float(vessel["aux_port_burn_mt_per_day"]) * (
        port_wait_days + bunker_stop_days + transit_delay_days * 0.4
    )
    total_fuel_mt = sea_fuel_burn_mt + port_fuel_burn_mt

    fuel_price = float(bunker["price_usd_per_mt"])
    bunker_cost_usd = total_fuel_mt * fuel_price

    anchorage_fee_rate = float(dest_port["anchorage_fee_usd_per_day"]) if dest_port else 0.0
    port_and_canal_dues_usd = (
        float(voyage["port_dues_usd"]) + canal_dues + anchorage_fee_rate * port_wait_days
    )

    demurrage_rate = (
        float(custom_demurrage_rate)
        if custom_demurrage_rate is not None
        else float(voyage["demurrage_rate_usd"])
    )
    despatch_rate = float(voyage["despatch_rate_usd"])
    allowed_laytime = float(voyage["allowed_laytime_days"])
    total_waiting_time = port_wait_days + transit_delay_days
    if total_waiting_time > allowed_laytime:
        demurrage_days = total_waiting_time - allowed_laytime
        demurrage_cost_usd = demurrage_days * demurrage_rate
        despatch_credit_usd = 0.0
    else:
        demurrage_days = 0.0
        demurrage_cost_usd = 0.0
        despatch_credit_usd = (allowed_laytime - total_waiting_time) * despatch_rate

    departure_dt = datetime.fromisoformat(voyage["departure_iso"])
    laycan_end_dt = datetime.fromisoformat(voyage["laycan_end_iso"])
    eta_dt = departure_dt + timedelta(days=(sailing_days + transit_delay_days + bunker_stop_days))
    effective_laycan_end = laycan_end_dt + timedelta(days=max(0.0, laycan_extension_days))
    laycan_delta_days = (eta_dt - effective_laycan_end).total_seconds() / 86400.0
    if laycan_delta_days > 0.0:
        laycan_status = "BREACH"
        laycan_breach_days = laycan_delta_days
        laycan_breach_penalty_usd = laycan_breach_days * float(
            voyage["laycan_breach_penalty_per_day_usd"]
        )
    elif laycan_delta_days > -0.75:
        laycan_status = "AT_RISK"
        laycan_breach_days = 0.0
        laycan_breach_penalty_usd = 0.0
    else:
        laycan_status = "ON_TIME"
        laycan_breach_days = 0.0
        laycan_breach_penalty_usd = 0.0

    origin_eu = int(voyage["origin_eu"]) == 1
    destination_eu = int(voyage["destination_eu"]) == 1
    if origin_eu and destination_eu:
        ets_sea_scope = 1.0
        ets_berth_scope = 1.0
    elif origin_eu or destination_eu:
        ets_sea_scope = 0.5
        ets_berth_scope = 1.0
    else:
        ets_sea_scope = 0.0
        ets_berth_scope = 0.0

    ttw_factor = float(bunker["ttw_co2e_factor"])
    total_co2e_mt = total_fuel_mt * ttw_factor
    ets_covered_co2e_mt = (
        sea_fuel_burn_mt * ttw_factor * ets_sea_scope
        + port_fuel_burn_mt * ttw_factor * ets_berth_scope
    )
    total_ets_cost_usd = ets_covered_co2e_mt * EUA_PRICE_EUR_PER_TCO2E * EUR_TO_USD
    owner_ets_cost_usd, charterer_ets_cost_usd = _split_carbon_cost(
        total_ets_cost_usd, voyage["ets_payer"]
    )

    lcv_mj_per_kg = float(bunker["lcv_mj_per_kg"])
    actual_wtw = float(bunker["wtw_intensity_gco2e_mj"])
    scoped_fuel_mt = sea_fuel_burn_mt * ets_sea_scope + port_fuel_burn_mt * ets_berth_scope
    scoped_energy_mj = scoped_fuel_mt * 1000.0 * lcv_mj_per_kg
    compliance_balance_gco2e = (FUELEU_TARGET_GCO2E_MJ - actual_wtw) * scoped_energy_mj
    fueleu_compliance_balance_tco2e = compliance_balance_gco2e / 1_000_000.0
    if scoped_energy_mj > 0.0 and compliance_balance_gco2e < 0.0:
        penalty_eur = (
            abs(compliance_balance_gco2e) / (actual_wtw * VLSFO_EQ_MJ_PER_MT)
        ) * FUELEU_PENALTY_EUR_PER_VLSFO_EQ_MT
        total_fueleu_penalty_usd = penalty_eur * EUR_TO_USD
    else:
        total_fueleu_penalty_usd = 0.0
    owner_fueleu_penalty_usd, charterer_fueleu_penalty_usd = _split_carbon_cost(
        total_fueleu_penalty_usd, voyage["fueleu_payer"]
    )

    gross_freight_usd = float(voyage["gross_freight_usd"])
    net_profit_usd = (
        gross_freight_usd
        + despatch_credit_usd
        - bunker_cost_usd
        - port_and_canal_dues_usd
        - demurrage_cost_usd
        - laycan_breach_penalty_usd
        - owner_ets_cost_usd
        - owner_fueleu_penalty_usd
    )
    net_tce_usd_per_day = net_profit_usd / total_voyage_days

    return VoyageSimulationResult(
        voyage_id=voyage_id,
        vessel_name=vessel["name"],
        route_mode=mode,
        speed_knots=round(speed, 2),
        fuel_type=fuel_key,
        bunkering_port=bunkering_port,
        distance_nm=round(distance_nm, 1),
        sailing_days=round(sailing_days, 2),
        transit_delay_days=round(transit_delay_days, 2),
        bunker_stop_days=round(bunker_stop_days, 2),
        port_wait_days=round(port_wait_days, 2),
        total_voyage_days=round(total_voyage_days, 2),
        daily_fuel_burn_mt=round(daily_fuel_burn_mt, 2),
        sea_fuel_burn_mt=round(sea_fuel_burn_mt, 2),
        port_fuel_burn_mt=round(port_fuel_burn_mt, 2),
        total_fuel_mt=round(total_fuel_mt, 2),
        fuel_price_usd_per_mt=round(fuel_price, 2),
        gross_freight_usd=round(gross_freight_usd, 2),
        bunker_cost_usd=round(bunker_cost_usd, 2),
        port_and_canal_dues_usd=round(port_and_canal_dues_usd, 2),
        demurrage_days=round(demurrage_days, 2),
        demurrage_cost_usd=round(demurrage_cost_usd, 2),
        despatch_credit_usd=round(despatch_credit_usd, 2),
        laycan_breach_days=round(laycan_breach_days, 2),
        laycan_breach_penalty_usd=round(laycan_breach_penalty_usd, 2),
        ets_sea_scope_factor=ets_sea_scope,
        ets_berth_scope_factor=ets_berth_scope,
        total_co2e_mt=round(total_co2e_mt, 2),
        ets_covered_co2e_mt=round(ets_covered_co2e_mt, 2),
        total_ets_cost_usd=round(total_ets_cost_usd, 2),
        owner_ets_cost_usd=round(owner_ets_cost_usd, 2),
        charterer_ets_cost_usd=round(charterer_ets_cost_usd, 2),
        actual_wtw_intensity_gco2e_mj=round(actual_wtw, 2),
        target_wtw_intensity_gco2e_mj=round(FUELEU_TARGET_GCO2E_MJ, 2),
        fueleu_compliance_balance_tco2e=round(fueleu_compliance_balance_tco2e, 2),
        total_fueleu_penalty_usd=round(total_fueleu_penalty_usd, 2),
        owner_fueleu_penalty_usd=round(owner_fueleu_penalty_usd, 2),
        charterer_fueleu_penalty_usd=round(charterer_fueleu_penalty_usd, 2),
        net_profit_usd=round(net_profit_usd, 2),
        net_tce_usd_per_day=round(net_tce_usd_per_day, 2),
        eta_iso=eta_dt.replace(microsecond=0).isoformat(),
        laycan_end_iso=effective_laycan_end.replace(microsecond=0).isoformat(),
        laycan_status=laycan_status,
        notes=notes,
    )


def verify_proposal_constraints(
    voyage_id: str,
    route_mode: str,
    speed_knots: float,
    fuel_type: str,
    bunkering_port: str,
    laycan_extension_days: float = 0.0,
    deviation_notice_planned: bool = True,
    custom_demurrage_rate: float | None = None,
    trader_constraints: dict[str, Any] | None = None,
    db_path: Path = DB_PATH,
) -> VerificationReport:
    constraints = trader_constraints or {}
    voyage = fetch_voyage(voyage_id, db_path)
    if voyage is None:
        raise ValueError(f"Unknown voyage_id: {voyage_id}")
    vessel = fetch_vessel(voyage["vessel_id"], db_path)
    if vessel is None:
        raise ValueError(f"Unknown vessel_id: {voyage['vessel_id']}")

    eff_demurrage = (
        custom_demurrage_rate
        if custom_demurrage_rate is not None
        else constraints.get("custom_demurrage_rate")
    )
    sim = simulate_voyage_option(
        voyage_id=voyage_id,
        route_mode=route_mode,
        speed_knots=speed_knots,
        fuel_type=fuel_type,
        bunkering_port=bunkering_port,
        laycan_extension_days=laycan_extension_days,
        custom_demurrage_rate=eff_demurrage,
        db_path=db_path,
    )

    refs = CLAUSE_MAP.get(
        voyage_id, {"deviation": "Clause 7", "carbon": "Clause 9", "laycan": "Clause 4"}
    )
    violations: list[ConstraintViolation] = []
    warnings: list[str] = []

    if sim.speed_knots < float(vessel["min_speed_knots"]) or sim.speed_knots > float(
        vessel["max_speed_knots"]
    ):
        violations.append(
            ConstraintViolation(
                code="SPEED_ENVELOPE",
                severity="CRITICAL",
                clause_ref="Vessel Specs",
                message=f"Speed {sim.speed_knots} kn is outside {vessel['name']} envelope ({vessel['min_speed_knots']}-{vessel['max_speed_knots']} kn).",
                required_fix=f"Set speed between {vessel['min_speed_knots']} and {vessel['max_speed_knots']} kn.",
            )
        )

    hitl_speed_cap = constraints.get("max_speed_knots")
    if hitl_speed_cap is not None and sim.speed_knots > float(hitl_speed_cap):
        violations.append(
            ConstraintViolation(
                code="HITL_SPEED_CAP",
                severity="CRITICAL",
                clause_ref="Trader Directive",
                message=f"Proposed speed {sim.speed_knots} kn exceeds trader speed cap of {hitl_speed_cap} kn.",
                required_fix=f"Reduce speed to <= {hitl_speed_cap} kn.",
            )
        )

    if sim.fuel_type not in vessel["capable_fuels"]:
        violations.append(
            ConstraintViolation(
                code="FUEL_INCOMPATIBLE",
                severity="CRITICAL",
                clause_ref="Vessel Specs",
                message=f"Fuel {sim.fuel_type} is not approved for {vessel['name']} engines ({vessel['capable_fuels']}).",
                required_fix=f"Select one of {vessel['capable_fuels']}.",
            )
        )

    max_ext = float(voyage["max_laycan_extension_days"])
    if laycan_extension_days > max_ext:
        violations.append(
            ConstraintViolation(
                code="LAYCAN_EXTENSION_EXCEEDED",
                severity="CRITICAL",
                clause_ref=refs["laycan"],
                message=f"Requested laycan extension ({laycan_extension_days:.1f}d) exceeds contractual cap ({max_ext:.1f}d).",
                required_fix=f"Keep laycan_extension_days <= {max_ext:.1f} and recover ETA via route/speed.",
            )
        )

    if constraints.get("laycan_extension_allowed") is False and laycan_extension_days > 0.0:
        violations.append(
            ConstraintViolation(
                code="HITL_NO_LAYCAN_EXTENSION",
                severity="CRITICAL",
                clause_ref="Trader Directive",
                message=f"Charterer refused laycan extension; proposed {laycan_extension_days:.1f}d extension is forbidden.",
                required_fix="Re-simulate with laycan_extension_days=0.0.",
            )
        )

    if sim.laycan_status == "BREACH":
        violations.append(
            ConstraintViolation(
                code="LAYCAN_BREACH",
                severity="CRITICAL",
                clause_ref=refs["laycan"],
                message=f"ETA {sim.eta_iso} breaches effective laycan {sim.laycan_end_iso} by {sim.laycan_breach_days:.2f} days (${sim.laycan_breach_penalty_usd:,.0f} exposure).",
                required_fix="Increase speed, remove disruption delay via rerouting, or request a permitted laycan extension.",
            )
        )
    elif sim.laycan_status == "AT_RISK":
        warnings.append(
            f"ETA {sim.eta_iso} is within 18 hours of laycan end {sim.laycan_end_iso}; monitor weather closely."
        )

    if voyage_id == "VOY-2026-C" and sim.route_mode in WAIT_MODES:
        violations.append(
            ConstraintViolation(
                code="TYPHOON_SAFETY_PROHIBITION",
                severity="CRITICAL",
                clause_ref="Clause 7",
                message="Direct transit into active Category 4 typhoon warning zone violates Master's safety obligation and Charter Party Clause 7.",
                required_fix="Switch to safe_typhoon_detour or high-speed speed_up clearance (>=14.5 kn).",
            )
        )

    if voyage_id == "VOY-2026-A" and sim.route_mode in REROUTE_MODES and not deviation_notice_planned:
        violations.append(
            ConstraintViolation(
                code="MISSING_DEVIATION_NOTICE",
                severity="CRITICAL",
                clause_ref="Clause 7",
                message="Cape of Good Hope deviation requires formal 24-hour written notice to Charterer prior to course alteration.",
                required_fix="Set deviation_notice_planned=True and draft Clause 7 notice.",
            )
        )

    if voyage_id == "VOY-2026-B" and sim.route_mode == "hamburg_first_rotation" and not deviation_notice_planned:
        violations.append(
            ConstraintViolation(
                code="ROTATION_WAIVER_REQUIRED",
                severity="CRITICAL",
                clause_ref="Clause 6",
                message="Reversing Rotterdam/Hamburg port rotation requires written Charterer waiver under Clause 6.",
                required_fix="Obtain waiver or use pre-authorized slow_steam_virtual_arrival.",
            )
        )

    supports_compliant = any(f in {"B30_BIOFUEL", "LNG"} for f in vessel["capable_fuels"])
    if sim.owner_fueleu_penalty_usd > 10000.0 and supports_compliant:
        violations.append(
            ConstraintViolation(
                code="FUELEU_PENALTY_TRAP",
                severity="HIGH",
                clause_ref=refs["carbon"],
                message=f"Owner absorbs ${sim.owner_fueleu_penalty_usd:,.0f} FuelEU Maritime penalty on {sim.fuel_type} despite Vessel supporting compliant fuels.",
                required_fix="Evaluate B30_BIOFUEL or LNG bunkering (e.g., Gibraltar or Singapore) to eliminate FuelEU penalty.",
            )
        )

    blocked_ports = [p.lower() for p in constraints.get("prohibited_ports", [])]
    if sim.bunkering_port.lower() in blocked_ports:
        violations.append(
            ConstraintViolation(
                code="HITL_BLOCKED_PORT",
                severity="CRITICAL",
                clause_ref="Trader Directive",
                message=f"Bunkering port {sim.bunkering_port} is blocked by trader directive.",
                required_fix="Select an alternate permitted bunkering port.",
            )
        )

    min_tce = constraints.get("min_tce_usd_per_day")
    if min_tce is not None and sim.net_tce_usd_per_day < float(min_tce):
        violations.append(
            ConstraintViolation(
                code="HITL_MIN_TCE",
                severity="HIGH",
                clause_ref="Trader Directive",
                message=f"Net TCE ${sim.net_tce_usd_per_day:,.0f}/day falls below trader floor ${float(min_tce):,.0f}/day.",
                required_fix="Optimize speed, route, or bunker port to lift Net TCE.",
            )
        )

    return VerificationReport(
        voyage_id=voyage_id,
        approved=len(violations) == 0,
        simulation=sim,
        violations=violations,
        warnings=warnings,
    )
