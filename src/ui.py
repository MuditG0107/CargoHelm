from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from cargohelm.db import (
    fetch_disruption_alerts,
    fetch_vessel,
    init_db,
    list_trader_decisions,
    list_voyages,
    load_latest_run_for_voyage,
)
from cargohelm.runtime import (
    is_live_mode_available,
    run_cargohelm,
    submit_trader_decision,
)
from data.seed_data import seed_all

st.set_page_config(
    page_title="CargoHelm — Maritime Disruption & Carbon Copilot",
    page_icon="⚓",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
    .stApp { background-color: #0B1120; color: #E2E8F0; }
    .block-container { padding-top: 1.4rem; padding-bottom: 2rem; max-width: 1480px; }
    .ch-card {
        background: #111A2E;
        border: 1px solid #1E293B;
        border-radius: 10px;
        padding: 0.9rem 1.05rem;
        margin-bottom: 0.7rem;
    }
    .ch-badge {
        display: inline-block;
        padding: 0.2rem 0.6rem;
        border-radius: 999px;
        font-size: 0.75rem;
        font-weight: 600;
        margin-right: 0.35rem;
        margin-bottom: 0.25rem;
    }
    .ch-live { background: #064E3B; color: #6EE7B7; border: 1px solid #10B981; }
    .ch-cache { background: #1E3A5F; color: #93C5FD; border: 1px solid #3B82F6; }
    .ch-agent { background: #1E293B; color: #38BDF8; border: 1px solid #334155; }
    .ch-veto { background: #450A0A; color: #FCA5A5; border-left: 4px solid #EF4444; }
    .ch-ok { background: #052E16; color: #86EFAC; border-left: 4px solid #22C55E; }
    .ch-prop { background: #0F172A; color: #E2E8F0; border-left: 4px solid #38BDF8; }
    .ch-hitl { background: #3B2F0B; color: #FDE68A; border-left: 4px solid #F59E0B; }
    </style>
    """,
    unsafe_allow_html=True,
)


def _ensure_seeded() -> list[dict]:
    init_db()
    voyages = list_voyages()
    if not voyages:
        seed_all(reset=False)
        voyages = list_voyages()
    return voyages


voyages = _ensure_seeded()
voyage_map = {v["voyage_id"]: v for v in voyages}
live_ready = is_live_mode_available()

header_left, header_right = st.columns([4, 1.4])
with header_left:
    st.markdown("### ⚓ CargoHelm — Autonomous Maritime Disruption & Carbon War-Room")
    st.caption(
        "Google ADK Multi-Agent Copilot · Parallel ReAct Investigation · Adversarial Negotiation Loop · Deterministic 2026 EU ETS & FuelEU Simulator"
    )
with header_right:
    use_live = st.toggle(
        "Live Google ADK",
        value=False,
        disabled=not live_ready,
        help="Enabled automatically when GOOGLE_API_KEY is configured in .env.",
    )
    pill_cls = "ch-live" if (use_live and live_ready) else "ch-cache"
    pill_txt = "LIVE GOOGLE ADK" if (use_live and live_ready) else "CACHED REPLAY MODE ($0)"
    st.markdown(f"<span class='ch-badge {pill_cls}'>{pill_txt}</span>", unsafe_allow_html=True)

scenario_options = list(voyage_map.keys())
cmd_col1, cmd_col2, cmd_col3 = st.columns([1.6, 3.2, 0.9])
with cmd_col1:
    selected_vid = st.selectbox(
        "Scenario / Voyage",
        options=scenario_options,
        format_func=lambda vid: f"{voyage_map[vid]['scenario_code']} · {voyage_map[vid]['scenario_title']} ({vid})",
    )

selected_voyage = voyage_map[selected_vid]
selected_vessel = fetch_vessel(selected_voyage["vessel_id"]) or {}
alerts = fetch_disruption_alerts(selected_vid)

if "prompt_box" not in st.session_state or st.session_state.get("last_vid") != selected_vid:
    default_prompts = {
        "VOY-2026-A": "Red Sea convoy alert causing 8.5-day Suez delay. Optimize route, speed, and fuel while honoring Charter Party clauses and 2026 carbon liabilities.",
        "VOY-2026-B": "Rotterdam berth queue jumped to 6 days and VLSFO spiked to $785/mt. Recommend the best bunker, speed, and rotation strategy for this intra-EU leg.",
        "VOY-2026-C": "Category 4 Typhoon blocking South China Sea route (Singapore -> Shanghai). Recommend safe optimal route and verify EU carbon obligations.",
    }
    st.session_state["prompt_box"] = default_prompts.get(selected_vid, "")
    st.session_state["last_vid"] = selected_vid
    cached = load_latest_run_for_voyage(selected_vid, mode="CACHED_REPLAY")
    st.session_state["active_run"] = cached

p1, p2, p3, _ = st.columns([1.15, 1.15, 1.35, 3])
if p1.button("Full Disruption Analysis", use_container_width=True):
    st.session_state["prompt_box"] = f"Optimize route, speed, and fuel for {selected_vid} under current disruption alerts and Charter Party clauses."
if p2.button("Contract Clauses Only", use_container_width=True):
    st.session_state["prompt_box"] = f"What are the laycan, demurrage, deviation, and EU ETS/FuelEU clauses for {selected_vid}?"
if p3.button("Bunker & Carbon Spreads", use_container_width=True):
    st.session_state["prompt_box"] = f"Show bunker price spreads, GHG intensity, and carbon market rates for {selected_vid}."

with cmd_col2:
    user_prompt = st.text_input("Trader Command Prompt", key="prompt_box")
with cmd_col3:
    st.markdown("<div style='height:1.72rem'></div>", unsafe_allow_html=True)
    run_clicked = st.button("Run CargoHelm", type="primary", use_container_width=True)

if run_clicked and user_prompt.strip():
    with st.spinner("Running CargoHelm coordinator & deterministic simulator..."):
        run_res = run_cargohelm(
            prompt=user_prompt.strip(),
            voyage_id=selected_vid,
            use_live=use_live and live_ready,
        )
        st.session_state["active_run"] = run_res

run = st.session_state.get("active_run")
if not run:
    st.info("Select a scenario and click **Run CargoHelm** to start.")
    st.stop()

if alerts:
    alert_text = " | ".join(f"{a['severity']}: {a['headline']}" for a in alerts)
    st.warning(f"**Active Disruption Alert ({selected_vessel.get('name', '')})** — {alert_text}")

rec = run.get("recommended") or {}
if rec:
    k1, k2, k3, k4, k5, k6 = st.columns(6)
    k1.metric("Recommended Plan", f"{rec.get('route_mode', 'N/A')}")
    k2.metric("Speed / Fuel", f"{rec.get('speed_knots', 0)} kn · {rec.get('fuel_type', '')}")
    k3.metric("Net TCE", f"${rec.get('net_tce_usd_per_day', 0):,.0f}/d")
    k4.metric("Net Profit", f"${rec.get('net_profit_usd', 0):,.0f}")
    k5.metric("Total CO2e", f"{rec.get('total_co2e_mt', 0):,.1f} mt")
    owner_carbon = rec.get("owner_ets_cost_usd", 0) + rec.get("owner_fueleu_penalty_usd", 0)
    k6.metric("Owner Carbon / Laycan", f"${owner_carbon:,.0f} · {rec.get('laycan_status', '')}")

st.markdown("---")
agents_html = " ".join(
    f"<span class='ch-badge ch-agent'>{ag}</span>" for ag in run.get("activated_agents", [])
)
st.markdown(
    f"**Coordinator Route:** `{run.get('route_taken', '')}` &nbsp;·&nbsp; **Status:** `{run.get('status', '')}` &nbsp;·&nbsp; **Run ID:** `{run.get('run_id', '')}`<br>{agents_html}",
    unsafe_allow_html=True,
)

left_col, right_col = st.columns([1.08, 1.12])

with left_col:
    st.subheader("Live Agent Debate & Tool Trace")
    rounds = run.get("negotiation_rounds") or []
    if rounds:
        for entry in rounds:
            role = entry.get("role", "PROPOSAL")
            css = (
                "ch-veto"
                if role == "VETO"
                else "ch-ok"
                if role == "APPROVED"
                else "ch-hitl"
                if "COUNTER" in role or "HITL" in role
                else "ch-prop"
            )
            prop = entry.get("proposal")
            prop_line = ""
            if prop:
                prop_line = (
                    f"<div style='font-size:0.8rem;color:#94A3B8;margin-top:0.35rem;'>"
                    f"Plan: <b>{prop.get('route_mode')}</b> · {prop.get('speed_knots')} kn · "
                    f"{prop.get('fuel_type')} @ {prop.get('bunkering_port')} · "
                    f"TCE <b>${prop.get('net_tce_usd_per_day', 0):,.0f}/d</b> · "
                    f"Owner FuelEU ${prop.get('owner_fueleu_penalty_usd', 0):,.0f} · {prop.get('laycan_status')}"
                    f"</div>"
                )
            st.markdown(
                f"<div class='ch-card {css}'>"
                f"<b>Round {entry.get('round', '?')} · {entry.get('agent', '')} [{role}]</b><br>"
                f"{entry.get('summary', '')}{prop_line}"
                f"</div>",
                unsafe_allow_html=True,
            )
    else:
        st.markdown(run.get("decision_memo_markdown", ""))

    with st.expander("ReAct Tool Calls & Observations", expanded=False):
        for step in run.get("tool_trace") or []:
            st.markdown(f"**`{step.get('agent')}` → `{step.get('tool')}`**")
            st.code(f"args: {step.get('args')}\nobservation: {step.get('observation')}", language="text")

    st.subheader("Charter Party Clause Citations")
    citations = run.get("clause_citations") or []
    if citations:
        for c in citations:
            st.markdown(
                f"<div class='ch-card'>"
                f"<b>{c.get('clause_number')}: {c.get('clause_title')}</b> "
                f"<span style='color:#38BDF8;font-size:0.8rem;'>({c.get('document_name')}, p.{c.get('page_number')})</span><br>"
                f"<span style='font-size:0.84rem;color:#CBD5E1;'>{c.get('excerpt')}</span>"
                f"</div>",
                unsafe_allow_html=True,
            )
    else:
        st.caption("No contract clauses pulled for this routing path.")

with right_col:
    st.subheader("Voyage Trade-Off Analytics")
    sim_opts = run.get("simulated_options") or []
    if sim_opts:
        df = pd.DataFrame(sim_opts)
        if "label" not in df.columns:
            df["label"] = df["route_mode"] + " | " + df["fuel_type"] + " " + df["speed_knots"].astype(str) + "kn"

        fig_scatter = go.Figure()
        fig_scatter.add_trace(
            go.Scatter(
                x=df["total_co2e_mt"],
                y=df["net_tce_usd_per_day"],
                mode="markers+text",
                text=df["label"],
                textposition="top center",
                marker=dict(
                    size=14,
                    color=df["net_tce_usd_per_day"],
                    colorscale="Tealgrn",
                    line=dict(width=1.5, color="#F8FAFC"),
                ),
                hovertemplate="<b>%{text}</b><br>CO2e: %{x:,.1f} mt<br>Net TCE: $%{y:,.0f}/day<extra></extra>",
            )
        )
        fig_scatter.update_layout(
            title="Net TCE ($/day) vs. Total CO2e (mt)",
            xaxis_title="Total CO2e (mt)",
            yaxis_title="Net TCE ($/day)",
            template="plotly_dark",
            paper_bgcolor="#111A2E",
            plot_bgcolor="#0F172A",
            height=300,
            margin=dict(l=40, r=20, t=42, b=36),
        )
        st.plotly_chart(fig_scatter, use_container_width=True)

        fig_stack = go.Figure()
        cost_series = [
            ("Bunker Cost", "bunker_cost_usd", "#38BDF8"),
            ("Port & Canal Dues", "port_and_canal_dues_usd", "#6366F1"),
            ("Demurrage", "demurrage_cost_usd", "#F59E0B"),
            ("Laycan Penalty", "laycan_breach_penalty_usd", "#EF4444"),
            ("Owner EU ETS", "owner_ets_cost_usd", "#10B981"),
            ("Owner FuelEU", "owner_fueleu_penalty_usd", "#EC4899"),
        ]
        for label, col, color in cost_series:
            if col in df.columns:
                fig_stack.add_trace(
                    go.Bar(name=label, x=df["label"], y=df[col], marker_color=color)
                )
        fig_stack.update_layout(
            barmode="stack",
            title="Itemized Owner Cost Stack (USD)",
            yaxis_title="USD",
            template="plotly_dark",
            paper_bgcolor="#111A2E",
            plot_bgcolor="#0F172A",
            height=310,
            legend=dict(orientation="h", y=-0.3),
            margin=dict(l=40, r=20, t=42, b=70),
        )
        st.plotly_chart(fig_stack, use_container_width=True)

        show_cols = [
            "label",
            "total_voyage_days",
            "total_co2e_mt",
            "bunker_cost_usd",
            "demurrage_cost_usd",
            "owner_ets_cost_usd",
            "charterer_ets_cost_usd",
            "owner_fueleu_penalty_usd",
            "net_profit_usd",
            "net_tce_usd_per_day",
            "laycan_status",
        ]
        present = [c for c in show_cols if c in df.columns]
        st.dataframe(df[present], use_container_width=True, hide_index=True)
    else:
        st.info("This query used a lightweight specialist route without fleet simulation.")

st.markdown("---")
st.subheader("Human-in-the-Loop (HITL) Trader Action Deck")
act_left, act_right = st.columns([1.15, 1.0])

with act_left:
    directive_input = st.text_area(
        "Counter-Constraint Directive (Optional — triggers live re-negotiation)",
        placeholder="Charterer refused laycan extension — re-negotiate assuming $45k/day demurrage and cap speed at 14 knots",
        height=88,
    )
    b1, b2, b3 = st.columns([1, 1, 1.7])
    if b1.button("✅ Approve Plan", use_container_width=True):
        updated = submit_trader_decision(
            run["run_id"], "APPROVE", trader_note="Approved by trader in war-room UI."
        )
        st.session_state["active_run"] = updated
        st.success(f"Plan approved and logged for {run['run_id']}.")
        st.rerun()
    if b2.button("❌ Reject Plan", use_container_width=True):
        updated = submit_trader_decision(
            run["run_id"], "REJECT", trader_note="Rejected by trader in war-room UI."
        )
        st.session_state["active_run"] = updated
        st.warning(f"Plan rejected and logged for {run['run_id']}.")
        st.rerun()
    if b3.button("🔄 Inject Counter-Constraint & Re-Negotiate", type="primary", use_container_width=True):
        if directive_input.strip():
            with st.spinner("Re-entering negotiation loop with trader counter-constraints..."):
                updated = submit_trader_decision(
                    run["run_id"],
                    "COUNTER_CONSTRAINT",
                    trader_note=directive_input.strip(),
                    use_live=use_live and live_ready,
                )
                st.session_state["active_run"] = updated
            st.success("Counter-constraint applied and revised consensus persisted.")
            st.rerun()
        else:
            st.error("Enter a counter-constraint directive before re-negotiating.")

with act_right:
    st.markdown("**Draft Notice to Master / Charterer**")
    notice_text = run.get("draft_notice") or run.get("decision_memo_markdown") or "No notice drafted."
    st.text_area("Copy-Ready Notice", value=notice_text, height=160, label_visibility="collapsed")

decisions = list_trader_decisions(voyage_id=selected_vid)
if decisions:
    st.markdown("**Persisted Trader Decisions Audit Log**")
    st.dataframe(
        pd.DataFrame(decisions)[
            [
                "decision_id",
                "run_id",
                "action",
                "trader_note",
                "previous_tce_usd_per_day",
                "revised_tce_usd_per_day",
                "created_iso",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )
