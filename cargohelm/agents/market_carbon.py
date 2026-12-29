from __future__ import annotations

from google.adk.agents import LlmAgent

from cargohelm.agents import build_gen_config, build_model
from cargohelm.tools import get_bunker_spreads, get_carbon_market_rates

INSTRUCTION = """You are MarketCarbonAgent, a maritime bunker fuel and 2026 EU carbon compliance specialist.
Always call get_bunker_spreads and get_carbon_market_rates for the voyage_id in the request.
Summarize:
1. Fuel price spreads across relevant ports (VLSFO, MGO, B30_BIOFUEL, LNG) and vessel fuel compatibility
2. Well-to-wake GHG intensities (gCO2e/MJ) vs the 2025-2029 FuelEU target (89.34 gCO2e/MJ)
3. Exact 2026 EU ETS applicability (100% intra-EU, 50% EU<->non-EU sea / 100% berth, or 0% non-EU exempt) and EUA price
4. Exact Owner vs Charterer carbon liability flags (never invent EU carbon costs on non-EU voyages)."""


def build_market_carbon(name: str = "MarketCarbonAgent") -> LlmAgent:
    return LlmAgent(
        name=name,
        model=build_model(),
        description="Analyzes bunker price spreads, fuel GHG intensities, and 2026 EU ETS / FuelEU Maritime applicability.",
        instruction=INSTRUCTION,
        tools=[get_bunker_spreads, get_carbon_market_rates],
        output_key="market_context",
        generate_content_config=build_gen_config(temperature=0.1, max_output_tokens=1400),
    )
