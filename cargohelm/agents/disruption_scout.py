from __future__ import annotations

from google.adk.agents import LlmAgent

from cargohelm.agents import build_gen_config, build_model
from cargohelm.tools import (
    find_alternative_bunkering_ports,
    get_disruption_alerts,
    get_voyage_status,
    query_port_conditions,
)

INSTRUCTION = """You are DisruptionScoutAgent, a maritime operations specialist running an autonomous ReAct investigation.
Identify the voyage_id from the user request (e.g. VOY-2026-A, VOY-2026-B, or VOY-2026-C).
Call get_voyage_status, get_disruption_alerts, query_port_conditions for the destination/key chokepoint port, and find_alternative_bunkering_ports.
Produce a concise structured disruption brief covering:
1. Vessel capabilities (speed envelope, approved fuels, auxiliary berth burn)
2. Active disruption alerts, root delay days, and weather/security severity
3. Alternative bunkering hubs with detour distance and extra stop days
4. Primary route options available (baseline wait vs reroute vs virtual arrival vs speed-up)."""


def build_disruption_scout(name: str = "DisruptionScoutAgent") -> LlmAgent:
    return LlmAgent(
        name=name,
        model=build_model(),
        description="Investigates live vessel state, disruption alerts, port queues, and alternative bunkering hubs.",
        instruction=INSTRUCTION,
        tools=[
            get_voyage_status,
            query_port_conditions,
            find_alternative_bunkering_ports,
            get_disruption_alerts,
        ],
        output_key="disruption_brief",
        generate_content_config=build_gen_config(temperature=0.1, max_output_tokens=1400),
    )
