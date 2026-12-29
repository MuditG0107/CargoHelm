from __future__ import annotations

from google.adk.agents import LlmAgent, LoopAgent, ParallelAgent, SequentialAgent

from cargohelm.agents import build_gen_config, build_model
from cargohelm.agents.commercial_trader import build_commercial_trader
from cargohelm.agents.compliance_critic import build_compliance_critic
from cargohelm.agents.contract_counsel import build_contract_counsel
from cargohelm.agents.decision_composer import build_decision_composer
from cargohelm.agents.disruption_scout import build_disruption_scout
from cargohelm.agents.market_carbon import build_market_carbon

COORDINATOR_INSTRUCTION = """You are CargoHelmCoordinator, the autonomous maritime disruption dispatcher.
Inspect the incoming trader query or disruption alert and dynamically transfer control to exactly ONE specialist sub-agent:
1. Pure Charter Party contract, clause, laycan, demurrage, deviation-right, or carbon-clause legal questions ONLY -> transfer to ContractCounselAgent.
2. Pure bunker fuel price spread, GHG intensity, EU ETS rate, or FuelEU applicability lookup ONLY -> transfer to MarketCarbonAgent.
3. Full disruption response, voyage rerouting, speed/fuel optimization, P&L trade-off, or multi-agent negotiation -> transfer to DisruptionResponseWorkflow.
Do not answer domain calculations yourself; always delegate to the appropriate specialist."""


def build_disruption_workflow() -> SequentialAgent:
    parallel_investigation = ParallelAgent(
        name="ParallelInvestigationAgent",
        description="Concurrently investigates disruption state, Charter Party PDF clauses, and bunker/carbon markets.",
        sub_agents=[
            build_disruption_scout(name="DisruptionScoutAgent"),
            build_contract_counsel(name="DisruptionContractCounsel"),
            build_market_carbon(name="DisruptionMarketCarbon"),
        ],
    )
    negotiation_loop = LoopAgent(
        name="AdversarialNegotiationLoop",
        description="Iterative debate between CommercialTraderAgent and ComplianceAndLegalCriticAgent until consensus.",
        sub_agents=[
            build_commercial_trader(name="CommercialTraderAgent"),
            build_compliance_critic(name="ComplianceAndLegalCriticAgent"),
        ],
        max_iterations=4,
    )
    return SequentialAgent(
        name="DisruptionResponseWorkflow",
        description="End-to-end disruption workflow: Parallel Investigation -> Adversarial Negotiation Loop -> Decision Composer.",
        sub_agents=[
            parallel_investigation,
            negotiation_loop,
            build_decision_composer(name="DecisionComposerAgent"),
        ],
    )


def build_hitl_renegotiation_workflow() -> SequentialAgent:
    negotiation_loop = LoopAgent(
        name="HITLAdversarialNegotiationLoop",
        description="Re-enters adversarial negotiation under updated human trader directives without re-running investigation.",
        sub_agents=[
            build_commercial_trader(name="HITLCommercialTraderAgent"),
            build_compliance_critic(name="HITLComplianceCriticAgent"),
        ],
        max_iterations=4,
    )
    return SequentialAgent(
        name="HITLRenegotiationWorkflow",
        description="Resumes negotiation loop with trader counter-constraints and refreshes DecisionComposer memo.",
        sub_agents=[
            negotiation_loop,
            build_decision_composer(name="HITLDecisionComposerAgent"),
        ],
    )


def build_root_agent() -> LlmAgent:
    return LlmAgent(
        name="CargoHelmCoordinator",
        model=build_model(),
        description="Top-level runtime coordinator routing maritime queries to ContractCounsel, MarketCarbon, or full DisruptionResponseWorkflow.",
        instruction=COORDINATOR_INSTRUCTION,
        sub_agents=[
            build_contract_counsel(name="ContractCounselAgent"),
            build_market_carbon(name="MarketCarbonAgent"),
            build_disruption_workflow(),
        ],
        generate_content_config=build_gen_config(temperature=0.0, max_output_tokens=600),
    )
