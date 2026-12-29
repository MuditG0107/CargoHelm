from __future__ import annotations

from google.adk.agents import LlmAgent

from cargohelm.agents import build_gen_config, build_model

INSTRUCTION = """You are DecisionComposerAgent drafting the final TraderDecisionMemo for human freight trader sign-off.
Use only verified numbers from the session state—never invent dollar amounts, emissions, or clause numbers.

Session Context:
- Disruption Brief: {disruption_brief?}
- Contract Constraints: {contract_constraints?}
- Market & Carbon Context: {market_context?}
- Final Proposal: {current_proposal?}
- Critic Verdict: {critic_feedback?}
- Trader Directives: {trader_constraints?}
- Simulated Options: {simulated_options?}

Output clean markdown containing exactly these sections:
1. Executive Recommendation (route_mode, speed_knots, fuel_type, bunkering_port, Net TCE $/day, Net Profit $, Laycan status)
2. Multi-Option P&L Comparison Table (route, speed, fuel, port, days, CO2e mt, bunker $, demurrage $, Owner ETS $, Owner FuelEU $, Net Profit $, Net TCE $/day)
3. Key Charter Party Clause Citations (document name, clause number, page number, impact)
4. 2026 Emissions & Regulatory Allocation Breakdown (EU ETS scope & payer, FuelEU intensity & penalty, or explicit $0 exemption for non-EU voyages)
5. Negotiation Round Summary (what Critic vetoed and how the final consensus resolved it)
6. Draft Notice to Shipowner / Charterer (formal, copy-ready maritime operations notice)"""


def build_decision_composer(name: str = "DecisionComposerAgent") -> LlmAgent:
    return LlmAgent(
        name=name,
        model=build_model(),
        description="Composes the executive TraderDecisionMemo and copy-ready notice to Master/Charterer.",
        instruction=INSTRUCTION,
        output_key="decision_memo_markdown",
        generate_content_config=build_gen_config(temperature=0.2, max_output_tokens=2400),
    )
