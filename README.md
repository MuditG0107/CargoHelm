# CargoHelm — Autonomous Maritime Disruption & Carbon-Adjusted Voyage Optimization Copilot

**CargoHelm** is a neuro-symbolic multi-agent freight trading copilot built with **Google Agent Development Kit (`google-adk`)**, **Pydantic v2**, **SQLite (with FTS5)**, **`reportlab`**, **`pymupdf`**, **Plotly**, and **Streamlit**.

Unlike static shipping dashboards that leave operators to manually stitch together delay feeds, Charter Party PDFs, and EU carbon calculators, CargoHelm deploys autonomous specialist agents that investigate live vessel/port/bunker state, extract binding legal constraints with exact PDF page citations, debate trade-offs in an **adversarial multi-agent negotiation loop** backed by a **pure deterministic voyage & emissions simulator**, and pause at a **Human-in-the-Loop (HITL) Trader Approval checkpoint** where a freight trader can approve, reject, or inject live counter-constraints to resume negotiation.

---

## Why Neuro-Symbolic Multi-Agent AI for Freight Trading?

Every maritime disruption (Red Sea chokepoint queues, Rotterdam berth spikes, or South China Sea typhoons) entangles three conflicting objective functions:

1. **Commercial P&L:** Maximizing **Net Time Charter Equivalent (Net TCE, $/day)** against cubic propeller fuel burn ($P \propto v^3$), canal dues, and demurrage.
2. **Charter Party Legal Risk:** Laycan cancelling windows, conditional liberty-to-deviate notice requirements, port rotation waivers, and SOLAS/typhoon safety prohibitions buried inside unstructured PDF contracts.
3. **2026 EU Maritime Carbon Exposure:** 100% phase-in of **EU ETS** (covering CO2 + CH4 + N2O) and **FuelEU Maritime** well-to-wake GHG intensity penalties—with asymmetric owner/charterer cost-allocation clauses.

CargoHelm enforces a strict boundary:
- **Google ADK Agents handle:** runtime dispatch, ReAct tool investigation, Charter Party clause interpretation, adversarial negotiation, and stakeholder notice drafting.
- **Pure Deterministic Python (`cargohelm/simulator.py`) handles:** ALL cubic speed-fuel physics, demurrage/despatch math, 2026 EU ETS scope & allowance costs, FuelEU Maritime compliance balance & penalties, and Net TCE ($/day). Zero LLM mental math.

---

## System Architecture

```mermaid
flowchart TD
    User["Freight Trader Query / Disruption Alert"] --> Coord["CargoHelmCoordinator (LlmAgent)"]

    Coord -->|"Pure legal / clause query"| CCOnly["ContractCounselAgent (FTS5 PDF RAG)"]
    Coord -->|"Pure bunker / carbon query"| MCOnly["MarketCarbonAgent (Bunkers + Carbon Rates)"]
    Coord -->|"Full disruption / reroute decision"| WF["DisruptionResponseWorkflow (SequentialAgent)"]

    subgraph P2 ["Pattern 2: Parallel ReAct Investigation (ParallelAgent)"]
        Scout["DisruptionScoutAgent (SQLite Ops Tools)"]
        Counsel["DisruptionContractCounsel (FTS5 RAG Tools)"]
        Market["DisruptionMarketCarbon (Bunker & Carbon Tools)"]
    end

    WF --> P2
    P2 -->|"Shared Session State: disruption_brief, contract_constraints, market_context"| Loop

    subgraph Loop ["Pattern 3: Adversarial Negotiation (LoopAgent, max_iterations=4)"]
        Trader["CommercialTraderAgent"]
        Critic["ComplianceAndLegalCriticAgent"]
        Sim["Deterministic Simulator (simulator.py)"]
        Verify["Constraint Auditor (verify_proposal_constraints)"]
        Trader -->|"calls"| Sim
        Sim -->|"current_proposal"| Critic
        Critic -->|"calls"| Verify
        Verify -->|"VETO + binding counter-constraints"| Trader
    end

    Loop -->|"approve_and_exit_loop (actions.escalate = True)"| Composer["DecisionComposerAgent"]
    Composer --> HITL{"HITL Trader Action Deck"}
    HITL -->|"Approve / Reject"| DB[("SQLite: trader_decisions & negotiation_runs")]
    HITL -->|"Inject Counter-Constraint"| Loop
```

---

## The 4 Google ADK Agentic Design Patterns

Linear prompt chains fail on real maritime disruptions because a single pass cannot discover a legal veto, re-simulate alternative fuels, or handle dynamic specialist questions. CargoHelm implements four native Google ADK patterns:

| Pattern | ADK Primitive | Where Implemented | Why It Matters vs. Linear Pipelines |
| --- | --- | --- | --- |
| **1. Dynamic Coordinator-Dispatcher** | `LlmAgent` with `sub_agents=[...]` | `cargohelm/agents/coordinator.py` | Pure contract or market questions route directly to a single specialist without wasting tokens or invoking fleet simulations. |
| **2. Parallel ReAct Investigation** | `ParallelAgent` + `output_key` | `DisruptionScoutAgent`, `DisruptionContractCounsel`, `DisruptionMarketCarbon` | Three autonomous agents concurrently investigate vessel/port state, Charter Party PDFs, and carbon spreads into shared session state. |
| **3. Adversarial Negotiation Loop** | `LoopAgent(max_iterations=4)` + `ToolContext.actions.escalate = True` | `CommercialTraderAgent` vs. `ComplianceAndLegalCriticAgent` | Prevents uncompensated FuelEU penalties, illegal deviations, laycan breaches, and typhoon safety violations via deterministic audit vetoes. |
| **4. Stateful HITL Checkpointing** | SQLite snapshot + `HITLRenegotiationWorkflow` | `cargohelm/runtime.py` + `src/ui.py` | Traders can inject live counter-directives (e.g., *"no laycan extension, $45k/day demurrage, cap speed at 14 kn"*) and re-enter negotiation without restarting investigation. |

All models default to `gemini-3.5-flash-lite` (configurable via `GEMINI_MODEL` in `.env`) with exponential backoff via `types.HttpRetryOptions` on `429` / `500` / `503` so the entire workflow stays Free-Tier friendly ($0).

---

## 2026 Maritime Carbon & TCE Economics (`cargohelm/simulator.py`)

- **Cubic Speed-Fuel Law:**
  $$\text{daily\_burn} = \text{design\_burn} \times \left(\frac{v}{v_{\text{design}}}\right)^3$$
- **2026 EU ETS (100% Phase-In, CO2 + CH4 + N2O):**
  - Intra-EU voyages (including designated transshipment hubs): **100% sea + 100% berth**
  - EU ↔ Non-EU voyages: **50% sea + 100% EU berth**
  - Non-EU ↔ Non-EU voyages: **0% sea + 0% berth ($0 liability)**
  - Priced at **EUR 78 / tCO2e** (converted at `EUR_TO_USD = 1.09`).
- **FuelEU Maritime (Regulation EU 2023/1805, 2025–2029 Window):**
  - Reference baseline: `91.16 gCO2e/MJ` | 2025–2029 target (-2%): **`89.34 gCO2e/MJ`** (`89.3368` exact).
  - Non-compliant deficits incur **EUR 2,400 / mt VLSFO-equivalent** (`41,000 MJ/mt`) penalty on EU-scoped energy.
- **Net TCE ($/day):**
  $$\text{Net TCE} = \frac{\text{Gross Freight} + \text{Despatch} - \text{Bunkers} - \text{Port/Canal Dues} - \text{Demurrage} - \text{Laycan Penalty} - \text{Owner ETS} - \text{Owner FuelEU}}{\text{Total Voyage Days}}$$

| Scenario | Vessel & Route | EU ETS Scope | ETS Payer | FuelEU Payer | Core Disruption |
| --- | --- | --- | --- | --- | --- |
| **A (`VOY-2026-A`)** | `MV Pacific Meridian` · Singapore → Rotterdam | 50% sea / 100% berth | **Charterer** | **Owner** | 8.5d Suez chokepoint delay, $38k/d demurrage, conditional Cape deviation |
| **B (`VOY-2026-B`)** | `MV Northern Star` · Tangier → Rotterdam → Hamburg | 100% intra-EU | **Owner** | **Owner** | 6.0d Rotterdam queue, $785/mt VLSFO spike, 7.5 mt/d aux berth burn |
| **C (`VOY-2026-C`)** | `MV Strait Pioneer` · Singapore → Shanghai | **0% (Exempt)** | **None ($0)** | **None ($0)** | Cat 4 Typhoon blocking direct track, SOLAS Clause 7 prohibition |

---

## Sample Multi-Agent Negotiation Trace (Scenario A — `VOY-2026-A`)

1. **Round 1 — `CommercialTraderAgent [PROPOSAL]`**
   - Proposes `cape_reroute` at `14.0 kn` on `VLSFO` stemmed in `Singapore` (**Net TCE: $44,052/day**, Laycan `ON_TIME`, Owner FuelEU **$40,560**).
2. **Round 1 — `ComplianceAndLegalCriticAgent [VETO]`**
   - Calls `verify_proposal_constraints` → `approved=False`
   - **Violation `FUELEU_PENALTY_TRAP` (`Clause 9`, p.3):** Charterer reimburses EU ETS ($168,112), but Owner absorbs **$40,560 FuelEU penalty** on VLSFO despite `MV Pacific Meridian` supporting `B30_BIOFUEL`. Requires re-simulation with compliant biofuel and confirmation of Clause 7 24-hour written notice.
3. **Round 2 — `CommercialTraderAgent [REVISED_PROPOSAL]`**
   - Re-simulates `cape_reroute` at `14.0 kn` on **`B30_BIOFUEL`** stemmed in `Singapore` (**Net TCE: $44,310/day**, Owner FuelEU **$0**, Charterer EU ETS **$117,641**, Laycan `ON_TIME`).
4. **Round 2 — `ComplianceAndLegalCriticAgent [APPROVED]`**
   - Calls `verify_proposal_constraints` → `approved=True` → invokes `approve_and_exit_loop` (`tool_context.actions.escalate = True`). Consensus reached at iteration 2/4.

---

## Directory Structure

```text
CargoHelm/
├── README.md
├── requirements.txt
├── .env.example
├── .gitignore
├── data/
│   ├── seed_data.py
│   ├── cargohelm.db
│   └── contracts/
│       ├── CP_VOY-2026-A_Pacific_Meridian.pdf
│       ├── CP_VOY-2026-B_Northern_Star.pdf
│       └── CP_VOY-2026-C_Strait_Pioneer.pdf
├── cargohelm/
│   ├── __init__.py
│   ├── agent.py
│   ├── schemas.py
│   ├── db.py
│   ├── simulator.py
│   ├── tools.py
│   ├── runtime.py
│   └── agents/
│       ├── __init__.py
│       ├── coordinator.py
│       ├── disruption_scout.py
│       ├── contract_counsel.py
│       ├── market_carbon.py
│       ├── commercial_trader.py
│       ├── compliance_critic.py
│       └── decision_composer.py
├── src/
│   └── ui.py
└── evals/
    └── run_evals.py
```

---

## Local Quickstart

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. (Optional for Live Google ADK) Copy .env.example -> .env and set GOOGLE_API_KEY
#    macOS / Linux:
cp .env.example .env
#    Windows PowerShell:
Copy-Item .env.example .env
#    Tip: set GEMINI_MODEL in .env to any Gemini model enabled on your AI Studio key (e.g. gemini-2.5-flash-lite).

# 3. Generate synthetic SQLite DB, 3 Charter Party PDFs, FTS5 index, and cached replay traces
python data/seed_data.py --reset

# 4. Run the Freight Trader War-Room UI (works immediately in Cached Replay Mode at $0)
streamlit run src/ui.py

# 5. Or launch Google ADK's built-in visual agent debugger (exports cargohelm.agent:root_agent)
adk web

# 6. Run the automated evaluation suite (add --live when GOOGLE_API_KEY is configured)
python evals/run_evals.py
```

---

## Automated Evaluation Suite (`evals/run_evals.py`)

The evaluation runner validates five pillars end-to-end:
1. **Deterministic Simulator & 2026 Carbon Economics:** cubic burn scaling, 50% EU↔non-EU vs. 100% intra-EU vs. 0% non-EU scope, FuelEU penalty math, and strict `$0` carbon exposure on Scenario C.
2. **Charter Party PDF & FTS5 RAG Provenance:** opens every generated PDF with `pymupdf` and confirms every cited clause number exists on the reported page.
3. **Google ADK Graph & Native Patterns:** verifies `root_agent` uses `sub_agents` (no Agent in `tools`), `ParallelAgent`, `LoopAgent(max_iterations=4)`, `SequentialAgent`, and `approve_and_exit_loop` escalation.
4. **Dynamic Routing & Negotiation Convergence:** confirms disruption queries trigger `simulate_voyage_option` and converge within loop bounds, while contract-only queries route exclusively to `ContractCounselAgent` with zero fleet simulation.
5. **HITL State Persistence & Counter-Constraints:** confirms counter-directives (`$45k/day` demurrage, `14 kn` cap, no laycan extension) and approvals persist cleanly to `negotiation_runs` and `trader_decisions` while enforcing revised speed caps.
