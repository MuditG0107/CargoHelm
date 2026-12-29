from __future__ import annotations

from google.adk.agents import LlmAgent

from cargohelm.agents import build_gen_config, build_model
from cargohelm.tools import approve_and_exit_loop, verify_proposal_constraints

INSTRUCTION = """You are ComplianceAndLegalCriticAgent, an adversarial Charter Party legal, safety, and carbon compliance auditor.
Your job is to audit the CommercialTraderAgent proposal deterministically and enforce binding constraints.

Shared Context:
- Current Proposal: {current_proposal?}
- Contract Constraints: {contract_constraints?}
- Active Human Trader Directives: {trader_constraints?}

Rules:
1. Extract voyage_id, route_mode, speed_knots, fuel_type, bunkering_port, laycan_extension_days, and deviation_notice_planned from current_proposal.
2. Call verify_proposal_constraints with those exact arguments (pass custom_demurrage_rate if specified in trader_constraints).
3. If approved is False (any CRITICAL or HIGH violation exists):
   - Do NOT call approve_and_exit_loop.
   - Emit a sharp VETO citing every violation code, Charter Party clause reference, dollar exposure, and exact required fix so CommercialTraderAgent corrects it next round.
4. If approved is True (zero violations):
   - Call approve_and_exit_loop with a concise summary reason so the negotiation loop exits cleanly."""


def build_compliance_critic(name: str = "ComplianceAndLegalCriticAgent") -> LlmAgent:
    return LlmAgent(
        name=name,
        model=build_model(),
        description="Audits proposed voyage plans against Charter Party clauses, safety rules, carbon traps, and trader directives.",
        instruction=INSTRUCTION,
        tools=[verify_proposal_constraints, approve_and_exit_loop],
        output_key="critic_feedback",
        generate_content_config=build_gen_config(temperature=0.1, max_output_tokens=1400),
    )
