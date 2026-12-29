from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
CONTRACTS_DIR = DATA_DIR / "contracts"
DB_PATH = DATA_DIR / "cargohelm.db"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS vessels (
    vessel_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    vessel_type TEXT NOT NULL,
    dwt INTEGER NOT NULL,
    design_speed_knots REAL NOT NULL,
    design_burn_mt_per_day REAL NOT NULL,
    aux_port_burn_mt_per_day REAL NOT NULL,
    min_speed_knots REAL NOT NULL,
    max_speed_knots REAL NOT NULL,
    capable_fuels_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS voyages (
    voyage_id TEXT PRIMARY KEY,
    scenario_code TEXT NOT NULL,
    scenario_title TEXT NOT NULL,
    vessel_id TEXT NOT NULL,
    cargo_description TEXT NOT NULL,
    origin_port TEXT NOT NULL,
    destination_port TEXT NOT NULL,
    intermediate_port TEXT,
    origin_eu INTEGER NOT NULL,
    destination_eu INTEGER NOT NULL,
    departure_iso TEXT NOT NULL,
    laycan_end_iso TEXT NOT NULL,
    baseline_distance_nm REAL NOT NULL,
    reroute_distance_nm REAL NOT NULL,
    baseline_route_label TEXT NOT NULL,
    reroute_route_label TEXT NOT NULL,
    gross_freight_usd REAL NOT NULL,
    baseline_canal_dues_usd REAL NOT NULL,
    reroute_canal_dues_usd REAL NOT NULL,
    port_dues_usd REAL NOT NULL,
    allowed_laytime_days REAL NOT NULL,
    demurrage_rate_usd REAL NOT NULL,
    despatch_rate_usd REAL NOT NULL,
    laycan_breach_penalty_per_day_usd REAL NOT NULL,
    max_laycan_extension_days REAL NOT NULL,
    ets_payer TEXT NOT NULL,
    fueleu_payer TEXT NOT NULL,
    contract_pdf TEXT NOT NULL,
    charterer_name TEXT NOT NULL,
    owner_name TEXT NOT NULL,
    summary TEXT NOT NULL,
    FOREIGN KEY (vessel_id) REFERENCES vessels(vessel_id)
);

CREATE TABLE IF NOT EXISTS port_conditions (
    port_name TEXT PRIMARY KEY,
    region TEXT NOT NULL,
    is_eu INTEGER NOT NULL,
    queue_days REAL NOT NULL,
    congestion_severity TEXT NOT NULL,
    weather_alert TEXT NOT NULL,
    anchorage_fee_usd_per_day REAL NOT NULL,
    bunker_stop_detour_nm REAL NOT NULL,
    bunker_stop_extra_days REAL NOT NULL,
    available_fuels_json TEXT NOT NULL,
    updated_iso TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bunker_prices (
    port_name TEXT NOT NULL,
    fuel_type TEXT NOT NULL,
    price_usd_per_mt REAL NOT NULL,
    lcv_mj_per_kg REAL NOT NULL,
    ttw_co2e_factor REAL NOT NULL,
    wtw_intensity_gco2e_mj REAL NOT NULL,
    availability TEXT NOT NULL,
    PRIMARY KEY (port_name, fuel_type)
);

CREATE TABLE IF NOT EXISTS disruption_alerts (
    alert_id TEXT PRIMARY KEY,
    voyage_id TEXT NOT NULL,
    alert_type TEXT NOT NULL,
    severity TEXT NOT NULL,
    location TEXT NOT NULL,
    headline TEXT NOT NULL,
    details TEXT NOT NULL,
    estimated_delay_days REAL NOT NULL,
    active INTEGER NOT NULL,
    timestamp_iso TEXT NOT NULL,
    FOREIGN KEY (voyage_id) REFERENCES voyages(voyage_id)
);

CREATE TABLE IF NOT EXISTS contract_clauses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    voyage_id TEXT NOT NULL,
    document_name TEXT NOT NULL,
    clause_number TEXT NOT NULL,
    clause_title TEXT NOT NULL,
    page_number INTEGER NOT NULL,
    content TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS contract_clauses_fts USING fts5(
    voyage_id,
    document_name,
    clause_number,
    clause_title,
    page_number UNINDEXED,
    content
);

CREATE TABLE IF NOT EXISTS negotiation_runs (
    run_id TEXT PRIMARY KEY,
    voyage_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    user_prompt TEXT NOT NULL,
    route_taken TEXT NOT NULL,
    activated_agents_json TEXT NOT NULL,
    tool_trace_json TEXT NOT NULL,
    negotiation_rounds_json TEXT NOT NULL,
    simulated_options_json TEXT NOT NULL,
    clause_citations_json TEXT NOT NULL,
    recommended_json TEXT NOT NULL,
    decision_memo_markdown TEXT NOT NULL,
    draft_notice TEXT NOT NULL,
    state_snapshot_json TEXT NOT NULL,
    status TEXT NOT NULL,
    created_iso TEXT NOT NULL,
    updated_iso TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS trader_decisions (
    decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    voyage_id TEXT NOT NULL,
    action TEXT NOT NULL,
    trader_note TEXT NOT NULL,
    counter_constraints_json TEXT NOT NULL,
    previous_tce_usd_per_day REAL,
    revised_tce_usd_per_day REAL,
    created_iso TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES negotiation_runs(run_id)
);
"""


@contextmanager
def get_connection(db_path: Path = DB_PATH) -> Iterator[sqlite3.Connection]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: Path = DB_PATH) -> None:
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.commit()


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def list_voyages(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM voyages ORDER BY voyage_id").fetchall()
        return [dict(r) for r in rows]


def fetch_voyage(voyage_id: str, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM voyages WHERE voyage_id = ?", (voyage_id,)
        ).fetchone()
        return _row_to_dict(row)


def fetch_vessel(vessel_id: str, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM vessels WHERE vessel_id = ?", (vessel_id,)
        ).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["capable_fuels"] = json.loads(data["capable_fuels_json"])
        return data


def list_port_conditions(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM port_conditions ORDER BY port_name").fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["available_fuels"] = json.loads(item["available_fuels_json"])
            out.append(item)
        return out


def fetch_port_condition(port_name: str, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM port_conditions WHERE lower(port_name) = lower(?)",
            (port_name,),
        ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["available_fuels"] = json.loads(item["available_fuels_json"])
        return item


def list_bunker_prices(
    port_name: str | None = None,
    fuel_type: str | None = None,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if port_name:
        clauses.append("lower(port_name) = lower(?)")
        params.append(port_name)
    if fuel_type:
        clauses.append("upper(fuel_type) = upper(?)")
        params.append(fuel_type)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM bunker_prices {where} ORDER BY port_name, fuel_type",
            params,
        ).fetchall()
        return [dict(r) for r in rows]


def fetch_bunker_price(
    port_name: str, fuel_type: str, db_path: Path = DB_PATH
) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM bunker_prices WHERE lower(port_name) = lower(?) AND upper(fuel_type) = upper(?)",
            (port_name, fuel_type),
        ).fetchone()
        return _row_to_dict(row)


def fetch_disruption_alerts(
    voyage_id: str | None = None, db_path: Path = DB_PATH
) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        if voyage_id:
            rows = conn.execute(
                "SELECT * FROM disruption_alerts WHERE voyage_id = ? AND active = 1 ORDER BY severity, alert_id",
                (voyage_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM disruption_alerts WHERE active = 1 ORDER BY voyage_id, severity"
            ).fetchall()
        return [dict(r) for r in rows]


def _sanitize_fts_query(query: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9]+", query)
    stop = {"the", "and", "for", "with", "that", "this", "from", "what", "are", "does"}
    cleaned = [t for t in tokens if len(t) >= 2 and t.lower() not in stop]
    if not cleaned:
        cleaned = [t for t in tokens if t]
    return " OR ".join(cleaned)


def search_clauses_fts(
    voyage_id: str,
    query: str,
    limit: int = 5,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    fts_query = _sanitize_fts_query(query)
    with get_connection(db_path) as conn:
        if fts_query:
            rows = conn.execute(
                """
                SELECT voyage_id, document_name, clause_number, clause_title, page_number, content,
                       bm25(contract_clauses_fts) AS score
                FROM contract_clauses_fts
                WHERE voyage_id = ? AND contract_clauses_fts MATCH ?
                ORDER BY score
                LIMIT ?
                """,
                (voyage_id, fts_query, limit),
            ).fetchall()
            if rows:
                return [dict(r) for r in rows]
        like_term = f"%{query.strip()}%"
        rows = conn.execute(
            """
            SELECT voyage_id, document_name, clause_number, clause_title, page_number, content
            FROM contract_clauses
            WHERE voyage_id = ? AND (clause_title LIKE ? OR content LIKE ? OR clause_number LIKE ?)
            ORDER BY id
            LIMIT ?
            """,
            (voyage_id, like_term, like_term, like_term, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def fetch_clause_by_number(
    voyage_id: str, clause_number: str, db_path: Path = DB_PATH
) -> dict[str, Any] | None:
    normalized = clause_number.strip()
    digits = re.findall(r"\d+", normalized)
    candidate = digits[0] if digits else normalized
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT voyage_id, document_name, clause_number, clause_title, page_number, content
            FROM contract_clauses
            WHERE voyage_id = ? AND (lower(clause_number) = lower(?) OR clause_number = ?)
            LIMIT 1
            """,
            (voyage_id, normalized, candidate),
        ).fetchone()
        return _row_to_dict(row)


def list_clauses_for_voyage(
    voyage_id: str, db_path: Path = DB_PATH
) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT voyage_id, document_name, clause_number, clause_title, page_number, content
            FROM contract_clauses
            WHERE voyage_id = ?
            ORDER BY page_number, id
            """,
            (voyage_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def save_negotiation_run(run: dict[str, Any], db_path: Path = DB_PATH) -> str:
    now = _utc_now()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO negotiation_runs (
                run_id, voyage_id, mode, user_prompt, route_taken,
                activated_agents_json, tool_trace_json, negotiation_rounds_json,
                simulated_options_json, clause_citations_json, recommended_json,
                decision_memo_markdown, draft_notice, state_snapshot_json,
                status, created_iso, updated_iso
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run["run_id"],
                run["voyage_id"],
                run["mode"],
                run["user_prompt"],
                run["route_taken"],
                json.dumps(run.get("activated_agents", [])),
                json.dumps(run.get("tool_trace", [])),
                json.dumps(run.get("negotiation_rounds", [])),
                json.dumps(run.get("simulated_options", [])),
                json.dumps(run.get("clause_citations", [])),
                json.dumps(run.get("recommended", {})),
                run.get("decision_memo_markdown", ""),
                run.get("draft_notice", ""),
                json.dumps(run.get("state_snapshot", {})),
                run.get("status", "PENDING_TRADER_APPROVAL"),
                run.get("created_iso", now),
                now,
            ),
        )
        conn.commit()
    return run["run_id"]


def _deserialize_run(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    raw = dict(row)
    return {
        "run_id": raw["run_id"],
        "voyage_id": raw["voyage_id"],
        "mode": raw["mode"],
        "user_prompt": raw["user_prompt"],
        "route_taken": raw["route_taken"],
        "activated_agents": json.loads(raw["activated_agents_json"]),
        "tool_trace": json.loads(raw["tool_trace_json"]),
        "negotiation_rounds": json.loads(raw["negotiation_rounds_json"]),
        "simulated_options": json.loads(raw["simulated_options_json"]),
        "clause_citations": json.loads(raw["clause_citations_json"]),
        "recommended": json.loads(raw["recommended_json"]),
        "decision_memo_markdown": raw["decision_memo_markdown"],
        "draft_notice": raw["draft_notice"],
        "state_snapshot": json.loads(raw["state_snapshot_json"]),
        "status": raw["status"],
        "created_iso": raw["created_iso"],
        "updated_iso": raw["updated_iso"],
    }


def load_negotiation_run(run_id: str, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM negotiation_runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        return _deserialize_run(row)


def load_latest_run_for_voyage(
    voyage_id: str, mode: str | None = None, db_path: Path = DB_PATH
) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        if mode:
            row = conn.execute(
                "SELECT * FROM negotiation_runs WHERE voyage_id = ? AND mode = ? ORDER BY updated_iso DESC LIMIT 1",
                (voyage_id, mode),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM negotiation_runs WHERE voyage_id = ? ORDER BY updated_iso DESC LIMIT 1",
                (voyage_id,),
            ).fetchone()
        return _deserialize_run(row)


def save_trader_decision(
    run_id: str,
    voyage_id: str,
    action: str,
    trader_note: str,
    counter_constraints: dict[str, Any] | None = None,
    previous_tce_usd_per_day: float | None = None,
    revised_tce_usd_per_day: float | None = None,
    db_path: Path = DB_PATH,
) -> int:
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO trader_decisions (
                run_id, voyage_id, action, trader_note, counter_constraints_json,
                previous_tce_usd_per_day, revised_tce_usd_per_day, created_iso
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                voyage_id,
                action,
                trader_note,
                json.dumps(counter_constraints or {}),
                previous_tce_usd_per_day,
                revised_tce_usd_per_day,
                _utc_now(),
            ),
        )
        conn.commit()
        return int(cursor.lastrowid)


def list_trader_decisions(
    voyage_id: str | None = None,
    run_id: str | None = None,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if voyage_id:
        clauses.append("voyage_id = ?")
        params.append(voyage_id)
    if run_id:
        clauses.append("run_id = ?")
        params.append(run_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM trader_decisions {where} ORDER BY decision_id DESC",
            params,
        ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["counter_constraints"] = json.loads(item["counter_constraints_json"])
            out.append(item)
        return out
