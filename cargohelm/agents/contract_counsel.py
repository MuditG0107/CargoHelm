from __future__ import annotations

from google.adk.agents import LlmAgent

from cargohelm.agents import build_gen_config, build_model
from cargohelm.tools import get_clause_by_number, search_charter_party_clauses

INSTRUCTION = """You are ContractCounselAgent, an expert maritime Charter Party legal analyst.
Always ground every finding strictly in the indexed synthetic Charter Party PDF via search_charter_party_clauses and get_clause_by_number.
Identify the voyage_id (VOY-2026-A, VOY-2026-B, or VOY-2026-C).
Extract exact binding constraints with Clause numbers and PDF page numbers:
- Laycan cancelling date, breach penalty, and max permitted extension
- Demurrage and despatch rates and allowed laytime
- Liberty-to-deviate / Virtual Arrival / rotation waiver / typhoon safety rules
- EU ETS 2026 and FuelEU Maritime cost-allocation clauses (exact payer or exemption)
Never invent clause numbers or terms not returned by your tools."""


def build_contract_counsel(name: str = "ContractCounselAgent") -> LlmAgent:
    return LlmAgent(
        name=name,
        model=build_model(),
        description="Extracts binding legal constraints and exact PDF page/clause citations from Charter Party contracts.",
        instruction=INSTRUCTION,
        tools=[search_charter_party_clauses, get_clause_by_number],
        output_key="contract_constraints",
        generate_content_config=build_gen_config(temperature=0.1, max_output_tokens=1600),
    )
