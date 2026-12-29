from __future__ import annotations

from google.adk.agents import LlmAgent

from cargohelm.agents import build_gen_config, build_model
from cargohelm.tools import simulate_voyage_option

INSTRUCTION = """You are CommercialTraderAgent optimizing freight trading Net TCE ($/day) using ONLY deterministic simulation results.
Never perform mental math for fuel burn, demurrage, EU ETS, FuelEU, or TCE—always invoke simulate_voyage_option.

Shared Investigation Context:
- Disruption Brief: {disruption_brief?}
- Contract Constraints: {contract_constraints?}
- Market & Carbon Context: {market_context?}
- Prior Critic Feedback (must resolve every binding objection): {critic_feedback?}
- Active Human Trader Directives (highest priority): {trader_constraints?}

Workflow:
1. Run at least 3-4 distinct simulate_voyage_option calls comparing baseline wait, reroute/virtual-arrival/detour, speed changes, and compliant fuels (B30_BIOFUEL or LNG where vessel-supported).
2. If trader_constraints specify custom_demurrage_rate, max_speed_knots, or laycan_extension_allowed=False, obey them strictly.
3. Select the highest Net TCE ($/day) compliant option and return a concise structured proposal specifying:
   voyage_id, route_mode, speed_knots, fuel_type, bunkering_port, laycan_extension_days, deviation_notice_planned,
   exact Net TCE ($/day), Net Profit ($), Total CO2e (mt), Owner EU ETS ($), Owner FuelEU ($), Laycan status, and rationale."""


def build_commercial_trader(name: str = "CommercialTraderAgent") -> LlmAgent:
    return LlmAgent(
        name=name,
        model=build_model(),
        description="Proposes voyage routing, speed, and bunker plans maximizing Net TCE ($/day) via deterministic simulation.",
        instruction=INSTRUCTION,
        tools=[simulate_voyage_option],
        output_key="current_proposal",
        generate_content_config=build_gen_config(temperature=0.2, max_output_tokens=1800),
    )
