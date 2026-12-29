from __future__ import annotations

from pydantic import BaseModel, Field


class VoyageSimulationResult(BaseModel):
    voyage_id: str
    vessel_name: str
    route_mode: str
    speed_knots: float
    fuel_type: str
    bunkering_port: str
    distance_nm: float
    sailing_days: float
    transit_delay_days: float
    bunker_stop_days: float
    port_wait_days: float
    total_voyage_days: float
    daily_fuel_burn_mt: float
    sea_fuel_burn_mt: float
    port_fuel_burn_mt: float
    total_fuel_mt: float
    fuel_price_usd_per_mt: float
    gross_freight_usd: float
    bunker_cost_usd: float
    port_and_canal_dues_usd: float
    demurrage_days: float
    demurrage_cost_usd: float
    despatch_credit_usd: float
    laycan_breach_days: float
    laycan_breach_penalty_usd: float
    ets_sea_scope_factor: float
    ets_berth_scope_factor: float
    total_co2e_mt: float
    ets_covered_co2e_mt: float
    total_ets_cost_usd: float
    owner_ets_cost_usd: float
    charterer_ets_cost_usd: float
    actual_wtw_intensity_gco2e_mj: float
    target_wtw_intensity_gco2e_mj: float
    fueleu_compliance_balance_tco2e: float
    total_fueleu_penalty_usd: float
    owner_fueleu_penalty_usd: float
    charterer_fueleu_penalty_usd: float
    net_profit_usd: float
    net_tce_usd_per_day: float
    eta_iso: str
    laycan_end_iso: str
    laycan_status: str
    notes: list[str] = Field(default_factory=list)


class ConstraintViolation(BaseModel):
    code: str
    severity: str
    clause_ref: str
    message: str
    required_fix: str


class VerificationReport(BaseModel):
    voyage_id: str
    approved: bool
    simulation: VoyageSimulationResult
    violations: list[ConstraintViolation] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class OptionComparisonRow(BaseModel):
    label: str
    route_mode: str
    speed_knots: float
    fuel_type: str
    bunkering_port: str
    total_voyage_days: float
    total_co2e_mt: float
    bunker_cost_usd: float
    port_and_canal_dues_usd: float
    demurrage_cost_usd: float
    laycan_breach_penalty_usd: float
    owner_ets_cost_usd: float
    owner_fueleu_penalty_usd: float
    net_profit_usd: float
    net_tce_usd_per_day: float
    laycan_status: str


class ClauseCitation(BaseModel):
    voyage_id: str
    document_name: str
    clause_number: str
    clause_title: str
    page_number: int
    excerpt: str


class TraderDecisionMemo(BaseModel):
    voyage_id: str
    scenario_title: str
    executive_recommendation: str
    recommended_route: str
    recommended_speed_knots: float
    recommended_fuel: str
    recommended_bunkering_port: str
    net_tce_usd_per_day: float
    net_profit_usd: float
    total_co2e_mt: float
    owner_ets_cost_usd: float
    owner_fueleu_penalty_usd: float
    laycan_status: str
    options_comparison: list[OptionComparisonRow] = Field(default_factory=list)
    clause_citations: list[ClauseCitation] = Field(default_factory=list)
    emissions_summary: str
    negotiation_round_summary: list[str] = Field(default_factory=list)
    draft_notice: str
