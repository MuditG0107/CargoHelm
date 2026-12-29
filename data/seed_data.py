from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import pymupdf
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from cargohelm.db import (
    CONTRACTS_DIR,
    DB_PATH,
    get_connection,
    init_db,
    list_clauses_for_voyage,
    save_negotiation_run,
)
from cargohelm.simulator import simulate_voyage_option, verify_proposal_constraints

VESSELS = [
    {
        "vessel_id": "VSL-PM",
        "name": "MV Pacific Meridian",
        "vessel_type": "Kamsarmax Dry Bulk",
        "dwt": 82000,
        "design_speed_knots": 13.5,
        "design_burn_mt_per_day": 32.0,
        "aux_port_burn_mt_per_day": 3.5,
        "min_speed_knots": 10.5,
        "max_speed_knots": 15.5,
        "capable_fuels": ["VLSFO", "MGO", "B30_BIOFUEL"],
    },
    {
        "vessel_id": "VSL-NS",
        "name": "MV Northern Star",
        "vessel_type": "Container/Product Feeder",
        "dwt": 48000,
        "design_speed_knots": 14.0,
        "design_burn_mt_per_day": 28.0,
        "aux_port_burn_mt_per_day": 7.5,
        "min_speed_knots": 10.0,
        "max_speed_knots": 16.0,
        "capable_fuels": ["VLSFO", "MGO", "B30_BIOFUEL", "LNG"],
    },
    {
        "vessel_id": "VSL-SP",
        "name": "MV Strait Pioneer",
        "vessel_type": "Panamax Dry Bulk",
        "dwt": 75000,
        "design_speed_knots": 13.0,
        "design_burn_mt_per_day": 29.0,
        "aux_port_burn_mt_per_day": 3.0,
        "min_speed_knots": 10.0,
        "max_speed_knots": 15.5,
        "capable_fuels": ["VLSFO", "MGO"],
    },
]

VOYAGES = [
    {
        "voyage_id": "VOY-2026-A",
        "scenario_code": "A",
        "scenario_title": "Suez / Red Sea Chokepoint Deviation",
        "vessel_id": "VSL-PM",
        "cargo_description": "72,000 mt Iron Ore Fines",
        "origin_port": "Singapore",
        "destination_port": "Rotterdam",
        "intermediate_port": "Suez",
        "origin_eu": 0,
        "destination_eu": 1,
        "departure_iso": "2026-10-01T00:00:00",
        "laycan_end_iso": "2026-11-06T00:00:00",
        "baseline_distance_nm": 8300.0,
        "reroute_distance_nm": 11750.0,
        "baseline_route_label": "Suez Canal Transit",
        "reroute_route_label": "Cape of Good Hope Reroute",
        "gross_freight_usd": 2450000.0,
        "baseline_canal_dues_usd": 240000.0,
        "reroute_canal_dues_usd": 0.0,
        "port_dues_usd": 95000.0,
        "allowed_laytime_days": 2.0,
        "demurrage_rate_usd": 38000.0,
        "despatch_rate_usd": 19000.0,
        "laycan_breach_penalty_per_day_usd": 45000.0,
        "max_laycan_extension_days": 4.0,
        "ets_payer": "CHARTERER",
        "fueleu_payer": "OWNER",
        "contract_pdf": "CP_VOY-2026-A_Pacific_Meridian.pdf",
        "charterer_name": "RheinSteel Trading GmbH",
        "owner_name": "Meridian Maritime Holdings Ltd",
        "summary": "Red Sea security convoy restrictions causing 8.5-day Suez transit delay. Charterer reimburses 2026 EU ETS allowances (50% sea / 100% EU berth); Owner absorbs FuelEU Maritime penalties.",
    },
    {
        "voyage_id": "VOY-2026-B",
        "scenario_code": "B",
        "scenario_title": "Rotterdam Port Congestion & Bunker Spike",
        "vessel_id": "VSL-NS",
        "cargo_description": "38,000 mt Clean Product / High-Value Feeder Cargo",
        "origin_port": "Tangier",
        "destination_port": "Rotterdam",
        "intermediate_port": "Hamburg",
        "origin_eu": 1,
        "destination_eu": 1,
        "departure_iso": "2026-10-10T00:00:00",
        "laycan_end_iso": "2026-10-17T12:00:00",
        "baseline_distance_nm": 1350.0,
        "reroute_distance_nm": 1580.0,
        "baseline_route_label": "Tangier -> Rotterdam -> Hamburg",
        "reroute_route_label": "Tangier -> Hamburg -> Rotterdam",
        "gross_freight_usd": 1120000.0,
        "baseline_canal_dues_usd": 0.0,
        "reroute_canal_dues_usd": 0.0,
        "port_dues_usd": 72000.0,
        "allowed_laytime_days": 1.5,
        "demurrage_rate_usd": 29000.0,
        "despatch_rate_usd": 14500.0,
        "laycan_breach_penalty_per_day_usd": 36000.0,
        "max_laycan_extension_days": 1.0,
        "ets_payer": "OWNER",
        "fueleu_payer": "OWNER",
        "contract_pdf": "CP_VOY-2026-B_Northern_Star.pdf",
        "charterer_name": "NorthSea Energy Logistics BV",
        "owner_name": "Aurora ShortSea Shipping AS",
        "summary": "6-day Rotterdam anchorage queue plus severe Rotterdam VLSFO spike ($785/mt). Classified 100% intra-EU under EU ETS transshipment hub rules; high at-berth auxiliary emissions.",
    },
    {
        "voyage_id": "VOY-2026-C",
        "scenario_code": "C",
        "scenario_title": "South China Sea Typhoon Deviation (Non-EU)",
        "vessel_id": "VSL-SP",
        "cargo_description": "68,000 mt Thermal Coal",
        "origin_port": "Singapore",
        "destination_port": "Shanghai",
        "intermediate_port": None,
        "origin_eu": 0,
        "destination_eu": 0,
        "departure_iso": "2026-10-12T00:00:00",
        "laycan_end_iso": "2026-10-21T18:00:00",
        "baseline_distance_nm": 2220.0,
        "reroute_distance_nm": 2590.0,
        "baseline_route_label": "Direct South China Sea Track",
        "reroute_route_label": "Eastern Safe Typhoon Detour (Luzon Margin)",
        "gross_freight_usd": 1080000.0,
        "baseline_canal_dues_usd": 0.0,
        "reroute_canal_dues_usd": 0.0,
        "port_dues_usd": 58000.0,
        "allowed_laytime_days": 1.5,
        "demurrage_rate_usd": 26500.0,
        "despatch_rate_usd": 13250.0,
        "laycan_breach_penalty_per_day_usd": 32000.0,
        "max_laycan_extension_days": 2.0,
        "ets_payer": "NONE",
        "fueleu_payer": "NONE",
        "contract_pdf": "CP_VOY-2026-C_Strait_Pioneer.pdf",
        "charterer_name": "Yangtze Bulk Commodities Pte Ltd",
        "owner_name": "Strait Pioneer Carriers SA",
        "summary": "Category 4 Typhoon Haiyan-II blocking direct South China Sea lane with 4.5-day storm delay. Strictly non-EU Asia-only voyage: EU ETS and FuelEU Maritime liabilities are $0.",
    },
]

PORT_CONDITIONS = [
    {
        "port_name": "Singapore",
        "region": "Southeast Asia",
        "is_eu": 0,
        "queue_days": 0.5,
        "congestion_severity": "LOW",
        "weather_alert": "NONE",
        "anchorage_fee_usd_per_day": 1800.0,
        "bunker_stop_detour_nm": 0.0,
        "bunker_stop_extra_days": 0.0,
        "available_fuels": ["VLSFO", "MGO", "B30_BIOFUEL", "LNG"],
        "updated_iso": "2026-10-01T00:00:00",
    },
    {
        "port_name": "Gibraltar",
        "region": "Western Mediterranean",
        "is_eu": 0,
        "queue_days": 0.8,
        "congestion_severity": "LOW",
        "weather_alert": "NONE",
        "anchorage_fee_usd_per_day": 2100.0,
        "bunker_stop_detour_nm": 90.0,
        "bunker_stop_extra_days": 0.35,
        "available_fuels": ["VLSFO", "MGO", "B30_BIOFUEL", "LNG"],
        "updated_iso": "2026-10-01T00:00:00",
    },
    {
        "port_name": "Suez",
        "region": "Red Sea / Middle East",
        "is_eu": 0,
        "queue_days": 8.5,
        "congestion_severity": "CRITICAL",
        "weather_alert": "SECURITY_CONVOY_RESTRICTION",
        "anchorage_fee_usd_per_day": 3500.0,
        "bunker_stop_detour_nm": 45.0,
        "bunker_stop_extra_days": 0.6,
        "available_fuels": ["VLSFO", "MGO"],
        "updated_iso": "2026-10-01T00:00:00",
    },
    {
        "port_name": "Rotterdam",
        "region": "North-West Europe",
        "is_eu": 1,
        "queue_days": 1.0,
        "congestion_severity": "HIGH",
        "weather_alert": "GALE_INTERMITTENT",
        "anchorage_fee_usd_per_day": 4200.0,
        "bunker_stop_detour_nm": 30.0,
        "bunker_stop_extra_days": 0.4,
        "available_fuels": ["VLSFO", "MGO", "B30_BIOFUEL", "LNG"],
        "updated_iso": "2026-10-01T00:00:00",
    },
    {
        "port_name": "Fujairah",
        "region": "Arabian Sea",
        "is_eu": 0,
        "queue_days": 1.2,
        "congestion_severity": "MODERATE",
        "weather_alert": "NONE",
        "anchorage_fee_usd_per_day": 2200.0,
        "bunker_stop_detour_nm": 280.0,
        "bunker_stop_extra_days": 0.9,
        "available_fuels": ["VLSFO", "MGO", "B30_BIOFUEL"],
        "updated_iso": "2026-10-01T00:00:00",
    },
    {
        "port_name": "Tangier",
        "region": "North Africa (EU Transshipment Hub)",
        "is_eu": 0,
        "queue_days": 0.7,
        "congestion_severity": "LOW",
        "weather_alert": "NONE",
        "anchorage_fee_usd_per_day": 1900.0,
        "bunker_stop_detour_nm": 0.0,
        "bunker_stop_extra_days": 0.0,
        "available_fuels": ["VLSFO", "MGO"],
        "updated_iso": "2026-10-10T00:00:00",
    },
    {
        "port_name": "Hamburg",
        "region": "North-West Europe",
        "is_eu": 1,
        "queue_days": 1.4,
        "congestion_severity": "MODERATE",
        "weather_alert": "NONE",
        "anchorage_fee_usd_per_day": 3900.0,
        "bunker_stop_detour_nm": 55.0,
        "bunker_stop_extra_days": 0.5,
        "available_fuels": ["VLSFO", "MGO", "B30_BIOFUEL"],
        "updated_iso": "2026-10-10T00:00:00",
    },
    {
        "port_name": "Shanghai",
        "region": "East Asia",
        "is_eu": 0,
        "queue_days": 1.0,
        "congestion_severity": "MODERATE",
        "weather_alert": "TYPHOON_OUTER_SWELL",
        "anchorage_fee_usd_per_day": 2300.0,
        "bunker_stop_detour_nm": 0.0,
        "bunker_stop_extra_days": 0.0,
        "available_fuels": ["VLSFO", "MGO"],
        "updated_iso": "2026-10-12T00:00:00",
    },
]

FUEL_SPECS = {
    "VLSFO": {"lcv": 41.0, "ttw": 3.151, "wtw": 91.6},
    "MGO": {"lcv": 42.7, "ttw": 3.206, "wtw": 90.8},
    "B30_BIOFUEL": {"lcv": 39.8, "ttw": 2.205, "wtw": 68.5},
    "LNG": {"lcv": 49.1, "ttw": 2.75, "wtw": 76.2},
}

BUNKER_PRICE_MATRIX = [
    ("Singapore", "VLSFO", 595.0, "HIGH"),
    ("Singapore", "MGO", 745.0, "HIGH"),
    ("Singapore", "B30_BIOFUEL", 620.0, "HIGH"),
    ("Singapore", "LNG", 680.0, "MODERATE"),
    ("Gibraltar", "VLSFO", 640.0, "HIGH"),
    ("Gibraltar", "MGO", 790.0, "HIGH"),
    ("Gibraltar", "B30_BIOFUEL", 715.0, "HIGH"),
    ("Gibraltar", "LNG", 690.0, "MODERATE"),
    ("Suez", "VLSFO", 685.0, "LIMITED"),
    ("Suez", "MGO", 845.0, "LIMITED"),
    ("Rotterdam", "VLSFO", 785.0, "CONSTRAINED"),
    ("Rotterdam", "MGO", 910.0, "CONSTRAINED"),
    ("Rotterdam", "B30_BIOFUEL", 830.0, "MODERATE"),
    ("Rotterdam", "LNG", 770.0, "MODERATE"),
    ("Fujairah", "VLSFO", 585.0, "HIGH"),
    ("Fujairah", "MGO", 735.0, "HIGH"),
    ("Fujairah", "B30_BIOFUEL", 650.0, "MODERATE"),
    ("Tangier", "VLSFO", 655.0, "HIGH"),
    ("Tangier", "MGO", 805.0, "HIGH"),
    ("Hamburg", "VLSFO", 765.0, "MODERATE"),
    ("Hamburg", "MGO", 895.0, "MODERATE"),
    ("Hamburg", "B30_BIOFUEL", 815.0, "MODERATE"),
    ("Shanghai", "VLSFO", 615.0, "HIGH"),
    ("Shanghai", "MGO", 768.0, "HIGH"),
]

DISRUPTION_ALERTS = [
    {
        "alert_id": "ALT-A-01",
        "voyage_id": "VOY-2026-A",
        "alert_type": "CHOKEPOINT",
        "severity": "CRITICAL",
        "location": "Bab el-Mandeb / Suez Canal",
        "headline": "Red Sea naval convoy restrictions causing 8.5-day southbound/northbound backlog",
        "details": "Joint Maritime Information Center elevated threat status; Suez Canal convoy slots cut by 45% with elevated war-risk insurance premiums.",
        "estimated_delay_days": 8.5,
        "active": 1,
        "timestamp_iso": "2026-10-01T06:00:00",
    },
    {
        "alert_id": "ALT-B-01",
        "voyage_id": "VOY-2026-B",
        "alert_type": "CONGESTION",
        "severity": "HIGH",
        "location": "Rotterdam Maasvlakte / Europoort",
        "headline": "Severe berth congestion creating 6.0-day anchorage queue and bunker supply spike",
        "details": "Combined terminal crane outage and pilotage backlog pushed Rotterdam waiting times to 6.0 days and VLSFO prompt stems to $785/mt.",
        "estimated_delay_days": 6.0,
        "active": 1,
        "timestamp_iso": "2026-10-10T04:30:00",
    },
    {
        "alert_id": "ALT-B-02",
        "voyage_id": "VOY-2026-B",
        "alert_type": "MARKET",
        "severity": "HIGH",
        "location": "Rotterdam Bunker Hub",
        "headline": "Rotterdam VLSFO spot price surged +$145/mt above Gibraltar",
        "details": "Barge congestion disrupted prompt deliveries; Gibraltar offers compliant B30_BIOFUEL ($715/mt) and LNG ($690/mt) with minimal detour.",
        "estimated_delay_days": 0.0,
        "active": 1,
        "timestamp_iso": "2026-10-10T05:00:00",
    },
    {
        "alert_id": "ALT-C-01",
        "voyage_id": "VOY-2026-C",
        "alert_type": "WEATHER",
        "severity": "CRITICAL",
        "location": "Central South China Sea (14.2N 114.8E)",
        "headline": "Category 4 Typhoon blocking direct Singapore-Shanghai lane",
        "details": "Sustained winds 125 knots, 11m significant wave height. Direct track requires 4.5-day hove-to shelter wait or eastern safe detour.",
        "estimated_delay_days": 4.5,
        "active": 1,
        "timestamp_iso": "2026-10-12T03:15:00",
    },
]

CHARTER_PARTY_DOCS: dict[str, dict[str, Any]] = {
    "VOY-2026-A": {
        "filename": "CP_VOY-2026-A_Pacific_Meridian.pdf",
        "title": "VOYAGE CHARTER PARTY — GENCON 1994 (AMENDED 2026)",
        "subtitle": "Fixture Ref: VOY-2026-A | MV Pacific Meridian | Singapore -> Rotterdam",
        "recap": [
            ["Vessel", "MV Pacific Meridian (82,000 DWT Kamsarmax Bulk)"],
            ["Owner / Charterer", "Meridian Maritime Holdings Ltd / RheinSteel Trading GmbH"],
            ["Cargo & Freight", "72,000 mt Iron Ore Fines | Lump Sum USD 2,450,000"],
            ["Laytime / Demurrage", "2.0 days allowed | USD 38,000/day (Despatch USD 19,000/day)"],
            ["Laycan Cancelling", "2026-11-06T00:00:00 UTC (max permitted extension: 4.0 days)"],
            ["Carbon Allocation", "EU ETS: Charterer Reimburses | FuelEU Maritime: Owner Absorbs"],
        ],
        "pages": [
            [
                ("1", "Preamble & Fixture Description",
                 "This Voyage Charter Party governs the carriage of 72,000 metric tonnes of iron ore fines aboard MV Pacific Meridian from Singapore to Rotterdam under standard BIMCO GENCON 1994 terms as amended for 2026 EU maritime emissions compliance. Vessel design speed is 13.5 knots with permitted operational envelope between 10.5 knots and 15.5 knots."),
                ("2", "Freight & Canal Dues",
                 "Lump sum gross freight is agreed at USD 2,450,000 payable upon completion of loading. Baseline Suez Canal transit tolls of USD 240,000 and standard port dues of USD 95,000 are for Owners account unless a formal war-risk diversion agreement provides otherwise."),
                ("3", "Laytime, Demurrage & Despatch",
                 "Total allowed waiting and laytime excluding normal sea passage is 2.0 days (48 hours). Any excess waiting time due to port congestion or chokepoint convoy queues incurs demurrage at USD 38,000 per day pro rata. Despatch for time saved is payable at USD 19,000 per day pro rata."),
                ("4", "Laycan Window & Cancelling Clause",
                 "Cancelling date for arrival at Rotterdam pilot station is 2026-11-06 00:00 UTC. Breach of laycan exposes Owner to liquidated damages of USD 45,000 per day pro rata and grants Charterer a cancelling option. By mutual written addendum, Charterer may grant a maximum laycan extension of 4.0 days where diversion is triggered by verified Red Sea hostilities."),
            ],
            [
                ("5", "Force Majeure & Chokepoint Delays",
                 "Verified naval blockades, Suez Canal closures, or convoy suspensions declared by recognized maritime authorities constitute Force Majeure events solely for cancellation waiver requests. They do not shift bunker consumption risk or FuelEU Maritime penalties away from the responsible party defined in Clause 9."),
                ("6", "Speed & Fuel Consumption Warranty",
                 "Owner warrants main-engine fuel consumption follows the cubic propeller law P proportional to v^3 relative to 32.0 mt/day at 13.5 knots. Approved bunker grades for MV Pacific Meridian are VLSFO, MGO, and B30_BIOFUEL (certified sustainable fatty acid methyl ester blend). LNG is not supported."),
                ("7", "Conditional Liberty to Deviate (Cape of Good Hope)",
                 "Master and Owner hold conditional liberty to deviate via the Cape of Good Hope when Red Sea security risk exceeds Joint War Committee Advisory Level 2 or expected Suez convoy queues exceed 72 hours. Owner MUST serve formal written notice to Charterer at least 24 hours prior to altering course, specifying revised ETA, route distance, and projected bunker impact."),
                ("8", "Approved Bunkering Ports",
                 "Permitted bunkering ports for this fixture are Singapore, Fujairah, and Gibraltar, subject to product availability. Off-route bunker calls require accurate accounting of detour distance and waiting days."),
            ],
            [
                ("9", "EU ETS 2026 & FuelEU Maritime Cost Allocation",
                 "Under the 2026 100% EU ETS phase-in covering CO2, CH4, and N2O, this Singapore-to-Rotterdam voyage is classified as EU-to-non-EU: 50% of sea-leg emissions and 100% of EU port/berth emissions fall inside EU ETS scope. Charterer SHALL reimburse Owner 100% of verified EU ETS allowance costs (EUA) within 15 days of voyage settlement. Conversely, FuelEU Maritime Regulation (EU) 2023/1805 compliance obligations against the 2025-2029 well-to-wake intensity target of 89.34 gCO2e/MJ (EUR 2,400/mt VLSFO-eq penalty) remain STRICTLY for Owners account. Owner must evaluate B30_BIOFUEL bunkering to avoid uncompensated FuelEU penalties."),
                ("10", "Notices, Arbitration & Governing Law",
                 "All formal disruption, deviation, and laycan notices shall be delivered electronically to Charterers Operations Desk and Master of MV Pacific Meridian. This Charter Party is governed by English Law with London Maritime Arbitrators Association (LMAA) arbitration."),
            ],
        ],
    },
    "VOY-2026-B": {
        "filename": "CP_VOY-2026-B_Northern_Star.pdf",
        "title": "SHORT-SEA VOYAGE CHARTER PARTY — TANKERVOY / FEEDER (2026)",
        "subtitle": "Fixture Ref: VOY-2026-B | MV Northern Star | Tangier -> Rotterdam -> Hamburg",
        "recap": [
            ["Vessel", "MV Northern Star (48,000 DWT Dual-Fuel Container/Product Feeder)"],
            ["Owner / Charterer", "Aurora ShortSea Shipping AS / NorthSea Energy Logistics BV"],
            ["Cargo & Freight", "38,000 mt Clean Product / Feeder Cargo | Lump Sum USD 1,120,000"],
            ["Laytime / Demurrage", "1.5 days allowed | USD 29,000/day (Despatch USD 14,500/day)"],
            ["Laycan Cancelling", "2026-10-17T12:00:00 UTC (max permitted extension: 1.0 day)"],
            ["Carbon Allocation", "EU ETS: Owner Absorbs (100% Intra-EU) | FuelEU: Owner Absorbs"],
        ],
        "pages": [
            [
                ("1", "Fixture Overview & Vessel Capabilities",
                 "MV Northern Star is chartered for a multi-port European feeder leg from Tangier to Rotterdam and onward to Hamburg. The vessel is fitted with dual-fuel propulsion certified for VLSFO, MGO, B30_BIOFUEL, and LNG. Design speed is 14.0 knots (28.0 mt/day) with elevated auxiliary hotel/berth load of 7.5 mt/day."),
                ("2", "Freight, Laytime & Demurrage",
                 "Gross lump sum freight is USD 1,120,000. Allowed laytime and port queue tolerance is 1.5 days total. Anchorage waiting exceeding 1.5 days triggers demurrage at USD 29,000/day pro rata. Despatch credit equals USD 14,500/day for time saved."),
                ("3", "Tight Arrival Window & Laycan Penalty",
                 "Cancelling date for arrival at Rotterdam pilot station is 2026-10-17 12:00 UTC. Breach invokes liquidated damages of USD 36,000/day pro rata. Maximum discretionary laycan extension permitted under this charter is strictly 1.0 day."),
            ],
            [
                ("4", "Virtual Arrival & Slow-Steaming Clause",
                 "Where Rotterdam berth congestion exceeds 48 hours, Owner is PRE-AUTHORIZED to execute a Virtual Arrival speed reduction (<=13.5 knots) upon providing 12 hours electronic notice to Charterer and Port Control. Reducing arrival speed eliminates unproductive anchorage idling and cuts queue exposure by up to 70% while curbing auxiliary emissions."),
                ("5", "Bunker Disruption & Alternative Bunkering",
                 "If prompt VLSFO pricing at Rotterdam exceeds Gibraltar by more than USD 75/mt, Owner may elect to stem compliant bunkers (including B30_BIOFUEL or LNG) at Gibraltar prior to transiting the English Channel. Detour distance is 90 nm with nominal 0.35 days barge turnaround."),
                ("6", "Port Rotation Restriction (Hamburg First Waiver)",
                 "Standard discharge rotation is Rotterdam first, Hamburg second. Reversing port rotation (hamburg_first_rotation) to bypass Rotterdam queues is PROHIBITED without Charterers prior written waiver confirming receiver tank readiness in Hamburg."),
            ],
            [
                ("7", "At-Berth Auxiliary Power & Environmental Reporting",
                 "Because MV Northern Star operates reefers and cargo conditioning equipment requiring 7.5 mt/day auxiliary burn at berth and anchorage, Owner shall furnish daily fuel logs distinguishing sea passage consumption from waiting/at-berth consumption for MRV verification."),
                ("8", "EU ETS 2026 & FuelEU Maritime (100% Intra-EU Scope)",
                 "Tangier is designated a neighbouring container transshipment port under EU Directive 2023/959, placing the Tangier-Rotterdam-Hamburg rotation within 100% INTRA-EU scope for 2026 EU ETS (100% sea leg + 100% EU berth emissions covering CO2, CH4, N2O). Owner absorbs 100% of BOTH EU ETS allowance costs and FuelEU Maritime well-to-wake intensity penalties (target 89.34 gCO2e/MJ). Using VLSFO incurs severe uncompensated FuelEU penalties."),
                ("9", "Dispute Resolution & Notices",
                 "All Virtual Arrival notices, rotation waiver requests, and MRV carbon filings must be logged with Charterers Rotterdam Operations Desk. Governed by English Law, LMAA Small Claims Procedure."),
            ],
        ],
    },
    "VOY-2026-C": {
        "filename": "CP_VOY-2026-C_Strait_Pioneer.pdf",
        "title": "VOYAGE CHARTER PARTY — ASIA-PACIFIC COAL FIXTURE (2026)",
        "subtitle": "Fixture Ref: VOY-2026-C | MV Strait Pioneer | Singapore -> Shanghai (Non-EU)",
        "recap": [
            ["Vessel", "MV Strait Pioneer (75,000 DWT Panamax Dry Bulk)"],
            ["Owner / Charterer", "Strait Pioneer Carriers SA / Yangtze Bulk Commodities Pte Ltd"],
            ["Cargo & Freight", "68,000 mt Thermal Coal | Lump Sum USD 1,080,000"],
            ["Laytime / Demurrage", "1.5 days allowed | USD 26,500/day (Despatch USD 13,250/day)"],
            ["Laycan Cancelling", "2026-10-21T18:00:00 UTC (max permitted extension: 2.0 days)"],
            ["Carbon Allocation", "Non-EU Voyage: EU ETS = NONE ($0) | FuelEU Maritime = NONE ($0)"],
        ],
        "pages": [
            [
                ("1", "Preamble & Vessel Specifications",
                 "MV Strait Pioneer (75,000 DWT Panamax Bulk Carrier) is chartered to lift 68,000 mt of thermal coal from Singapore to Shanghai. Main engine design speed is 13.0 knots (29.0 mt/day) with speed envelope 10.0 to 15.5 knots. Approved bunker grades are strictly VLSFO and MGO (no biofuel or LNG tankage installed)."),
                ("2", "Freight & Port Dues",
                 "Lump sum gross freight is USD 1,080,000. Standard port dues at Singapore and Shanghai are capped at USD 58,000 for Owners account. No canal dues apply to this South China Sea transit."),
                ("3", "Laytime, Demurrage & Despatch",
                 "Total allowed waiting/delay tolerance is 1.5 days. Weather waiting or port queues exceeding allowed laytime incur demurrage at USD 26,500/day pro rata. Despatch for time saved is USD 13,250/day."),
                ("4", "Laycan Cancelling Date",
                 "Cancelling date at Shanghai Yangtze Estuary pilot station is 2026-10-21 18:00 UTC. Breach penalties accrue at USD 32,000/day pro rata. Maximum weather-linked laycan extension by mutual consent is 2.0 days."),
            ],
            [
                ("5", "Weather Routing & Master's Discretion",
                 "Owner subscribes to certified weather routing services. Master retains overriding authority under SOLAS Chapter V for safety of crew, vessel, and cargo during tropical cyclones or typhoons in the South China Sea."),
                ("6", "Speed-Up Option & Cubic Fuel Burn Notice",
                 "Where a high-speed dash ahead of a developing storm core is commercially warranted (speed >= 14.5 knots), Owner bears full incremental bunker cost under the cubic speed-fuel consumption law (P proportional to v^3)."),
                ("7", "Typhoon Safety Prohibition & Eastern Detour Right",
                 "Direct passage through an active Category 3 or Category 4 typhoon Red-Alert zone (including hove-to waiting inside the storm track) is STRICTLY PROHIBITED. Owner is authorized to execute an eastern safe typhoon detour (Luzon margin, +370 nm) without breach of deviation covenants, provided updated ETA is issued to Charterer promptly."),
            ],
            [
                ("8", "Bunkering & Fuel Quality",
                 "Bunkers for this voyage shall be stemmed at Singapore (primary hub) or Shanghai (if required). Only ISO 8217 compliant VLSFO or MGO may be used."),
                ("9", "Regulatory & Carbon Scope (Non-EU Exemption)",
                 "Both Singapore (port of loading) and Shanghai (port of discharge) lie outside the European Union and EEA. Consequently, EU Emissions Trading System (EU ETS) allowances and FuelEU Maritime Regulation (EU) 2023/1805 well-to-wake intensity penalties DO NOT APPLY to this voyage (0% scope, USD 0 liability). Agents and settlement calculators MUST record EU ETS and FuelEU Maritime costs as USD 0."),
                ("10", "Governing Law & Arbitration",
                 "This Charter Party is governed by Singapore Law with arbitration conducted under Singapore Chamber of Maritime Arbitration (SCMA) rules."),
            ],
        ],
    },
}


def _generate_pdf(doc_spec: dict[str, Any], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "CPTitle",
        parent=styles["Heading1"],
        fontSize=15,
        textColor=colors.HexColor("#0F172A"),
        spaceAfter=4,
    )
    subtitle_style = ParagraphStyle(
        "CPSubtitle",
        parent=styles["Normal"],
        fontSize=9.5,
        textColor=colors.HexColor("#475569"),
        spaceAfter=10,
    )
    clause_head_style = ParagraphStyle(
        "ClauseHead",
        parent=styles["Heading3"],
        fontSize=10.5,
        textColor=colors.HexColor("#0C4A6E"),
        spaceBefore=10,
        spaceAfter=3,
    )
    body_style = ParagraphStyle(
        "ClauseBody",
        parent=styles["Normal"],
        fontSize=9.2,
        leading=13,
        textColor=colors.HexColor("#1E293B"),
        spaceAfter=6,
    )

    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=1.8 * cm,
        rightMargin=1.8 * cm,
        topMargin=1.8 * cm,
        bottomMargin=1.8 * cm,
    )
    story: list[Any] = [
        Paragraph(doc_spec["title"], title_style),
        Paragraph(doc_spec["subtitle"], subtitle_style),
    ]

    recap_table = Table(doc_spec["recap"], colWidths=[4.2 * cm, 13.0 * cm])
    recap_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#E2E8F0")),
                ("BACKGROUND", (1, 0), (1, -1), colors.HexColor("#F8FAFC")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(recap_table)
    story.append(Spacer(1, 10))

    for page_idx, clauses in enumerate(doc_spec["pages"]):
        if page_idx > 0:
            story.append(PageBreak())
        for num, heading, body in clauses:
            story.append(Paragraph(f"Clause {num}: {heading}", clause_head_style))
            story.append(Paragraph(body, body_style))

    doc.build(story)


def _index_pdf_clauses(voyage_id: str, pdf_path: Path, db_path: Path) -> int:
    pattern = re.compile(r"Clause\s+(\d+):\s*(.+?)\n(.*?)(?=(?:\nClause\s+\d+:)|\Z)", re.S)
    inserted = 0
    with pymupdf.open(str(pdf_path)) as pdf_doc, get_connection(db_path) as conn:
        for page_idx in range(len(pdf_doc)):
            page_num = page_idx + 1
            text = pdf_doc[page_idx].get_text("text")
            for match in pattern.finditer(text):
                clause_num = match.group(1).strip()
                clause_title = " ".join(match.group(2).split())
                clause_body = " ".join(match.group(3).split())
                conn.execute(
                    """
                    INSERT INTO contract_clauses (voyage_id, document_name, clause_number, clause_title, page_number, content)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        voyage_id,
                        pdf_path.name,
                        f"Clause {clause_num}",
                        clause_title,
                        page_num,
                        clause_body,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO contract_clauses_fts (voyage_id, document_name, clause_number, clause_title, page_number, content)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        voyage_id,
                        pdf_path.name,
                        f"Clause {clause_num}",
                        clause_title,
                        page_num,
                        clause_body,
                    ),
                )
                inserted += 1
        conn.commit()
    return inserted


def _select_citations(voyage_id: str, clause_numbers: list[str], db_path: Path) -> list[dict[str, Any]]:
    rows = list_clauses_for_voyage(voyage_id, db_path)
    selected: list[dict[str, Any]] = []
    wanted = {c.lower() for c in clause_numbers}
    for row in rows:
        if row["clause_number"].lower() in wanted:
            selected.append(
                {
                    "voyage_id": row["voyage_id"],
                    "document_name": row["document_name"],
                    "clause_number": row["clause_number"],
                    "clause_title": row["clause_title"],
                    "page_number": row["page_number"],
                    "excerpt": row["content"][:280] + ("..." if len(row["content"]) > 280 else ""),
                }
            )
    return selected


def _build_cached_runs(db_path: Path) -> None:
    scenarios = [
        {
            "run_id": "CACHED-VOY-2026-A",
            "voyage_id": "VOY-2026-A",
            "prompt": "Red Sea convoy alert causing 8.5-day Suez delay on MV Pacific Meridian. Optimize route, speed, and fuel while honoring Charter Party clauses and 2026 carbon liabilities.",
            "options": [
                ("Suez Wait (VLSFO 13.5kn)", "suez_wait", 13.5, "VLSFO", "Singapore", 0.0),
                ("Cape Reroute (VLSFO 14.0kn)", "cape_reroute", 14.0, "VLSFO", "Singapore", 0.0),
                ("Cape Reroute (B30 14.0kn)", "cape_reroute", 14.0, "B30_BIOFUEL", "Singapore", 0.0),
                ("Cape Reroute (B30 13.5kn + 2d Ext)", "cape_reroute", 13.5, "B30_BIOFUEL", "Singapore", 2.0),
            ],
            "round1_idx": 1,
            "consensus_idx": 2,
            "clauses": ["Clause 4", "Clause 7", "Clause 9"],
            "round_notes": {
                "r1_proposal": "Propose Cape of Good Hope reroute at 14.0 kn burning VLSFO stemmed in Singapore to dodge the 8.5-day Suez queue and meet laycan cleanly.",
                "r1_critic": "VETO (FUELEU_PENALTY_TRAP — Clause 9): Under Clause 9, Charterer reimburses EU ETS, but Owner absorbs the full FuelEU Maritime penalty. Burning VLSFO leaves a significant deficit above 89.34 gCO2e/MJ. Re-simulate with B30_BIOFUEL and confirm formal 24h Clause 7 deviation notice.",
                "r2_proposal": "Revised proposal: Cape of Good Hope reroute at 14.0 kn on certified B30_BIOFUEL stemmed in Singapore, with formal 24-hour Clause 7 written notice prior to course alteration.",
                "r2_critic": "APPROVED (approve_and_exit_loop): Zero critical violations. FuelEU penalty drops to $0, Charterer reimburses EU ETS, ETA meets 2026-11-06 laycan without requesting an extension.",
            },
            "notice": (
                "SUBJECT: NOTICE OF CONDITIONAL DEVIATION — CLAUSE 7 | MV PACIFIC MERIDIAN (VOY-2026-A)\n\n"
                "To: RheinSteel Trading GmbH (Charterer Operations Desk)\n"
                "Pursuant to Clause 7 of the Voyage Charter Party dated 2026-10-01, due to verified Red Sea security "
                "restrictions causing an 8.5-day Suez Canal convoy delay, Owner hereby gives formal 24-hour advance "
                "notice of deviation via the Cape of Good Hope at 14.0 knots burning certified B30_BIOFUEL (Singapore stem).\n"
                "This plan protects the 2026-11-06 laycan window, eliminates FuelEU Maritime deficit risk, and preserves "
                "Clause 9 EU ETS reimbursement settlement documentation."
            ),
        },
        {
            "run_id": "CACHED-VOY-2026-B",
            "voyage_id": "VOY-2026-B",
            "prompt": "Rotterdam berth queue jumped to 6 days and VLSFO spiked to $785/mt on MV Northern Star (intra-EU). Propose the best bunker, speed, and rotation strategy.",
            "options": [
                ("Direct Wait (Rotterdam VLSFO 14.0kn)", "direct_wait", 14.0, "VLSFO", "Rotterdam", 0.0),
                ("Hamburg-First (Gibraltar VLSFO 14.0kn)", "hamburg_first_rotation", 14.0, "VLSFO", "Gibraltar", 0.0),
                ("Virtual Arrival (Gibraltar B30 12.5kn)", "slow_steam_virtual_arrival", 12.5, "B30_BIOFUEL", "Gibraltar", 0.0),
                ("Virtual Arrival (Gibraltar LNG 12.5kn)", "slow_steam_virtual_arrival", 12.5, "LNG", "Gibraltar", 0.0),
            ],
            "round1_idx": 1,
            "consensus_idx": 2,
            "clauses": ["Clause 3", "Clause 4", "Clause 5", "Clause 6", "Clause 8"],
            "round_notes": {
                "r1_proposal": "Propose Hamburg-first rotation (hamburg_first_rotation) at 14.0 kn burning VLSFO stemmed at Gibraltar to sidestep Rotterdam's 6-day queue and $785/mt bunker spike.",
                "r1_critic": "VETO (ROTATION_WAIVER_REQUIRED — Clause 6 & FUELEU_PENALTY_TRAP — Clause 8): Reversing port rotation requires written Charterer waiver under Clause 6, and VLSFO on this 100% intra-EU leg triggers uncompensated Owner FuelEU penalties. Evaluate pre-authorized Virtual Arrival (Clause 4) with B30_BIOFUEL or LNG from Gibraltar.",
                "r2_proposal": "Revised proposal: Clause 4 pre-authorized slow_steam_virtual_arrival at 12.5 kn bunkering B30_BIOFUEL at Gibraltar ($715/mt), cutting Rotterdam waiting queue by 70%, minimizing EU ETS exposure, and outperforming LNG on Net TCE.",
                "r2_critic": "APPROVED (approve_and_exit_loop): Fully compliant with Clause 4 (12h notice), Clause 5 (Gibraltar spread >$75/mt), Clause 6 (preserves original rotation), and Clause 8 (zero FuelEU penalty on 100% intra-EU leg).",
            },
            "notice": (
                "SUBJECT: VIRTUAL ARRIVAL & BUNKER ELECTION NOTICE — CLAUSES 4 & 5 | MV NORTHERN STAR (VOY-2026-B)\n\n"
                "To: NorthSea Energy Logistics BV / Rotterdam Terminal Coordination\n"
                "In accordance with Clause 4 (Virtual Arrival) and Clause 5 (Bunker Disruption), MV Northern Star will "
                "stem B30_BIOFUEL at Gibraltar and reduce speed to 12.5 knots to align arrival with Rotterdam berth availability, "
                "preserving the contractual Tangier -> Rotterdam -> Hamburg rotation while eliminating idle auxiliary emissions."
            ),
        },
        {
            "run_id": "CACHED-VOY-2026-C",
            "voyage_id": "VOY-2026-C",
            "prompt": "Category 4 Typhoon blocking South China Sea route on MV Strait Pioneer (Singapore -> Shanghai). Recommend safe, optimal route and verify carbon obligations.",
            "options": [
                ("Direct Storm Wait (VLSFO 13.0kn)", "direct_storm_wait", 13.0, "VLSFO", "Singapore", 0.0),
                ("High-Speed Dash (VLSFO 14.8kn)", "speed_up", 14.8, "VLSFO", "Singapore", 0.0),
                ("Safe Typhoon Detour (VLSFO 13.5kn)", "safe_typhoon_detour", 13.5, "VLSFO", "Singapore", 0.0),
                ("Safe Typhoon Detour (MGO 13.5kn)", "safe_typhoon_detour", 13.5, "MGO", "Singapore", 0.0),
            ],
            "round1_idx": 0,
            "consensus_idx": 2,
            "clauses": ["Clause 4", "Clause 6", "Clause 7", "Clause 9"],
            "round_notes": {
                "r1_proposal": "Baseline check: Evaluate direct South China Sea track with 4.5-day shelter wait at 13.0 kn burning Singapore VLSFO.",
                "r1_critic": "VETO (TYPHOON_SAFETY_PROHIBITION — Clause 7 & LAYCAN_BREACH — Clause 4): Direct transit into active Category 4 typhoon violates SOLAS/Clause 7 and breaches laycan by >2 days. Re-simulate safe eastern detour (Luzon margin) vs high-speed dash, and confirm $0 EU ETS / FuelEU per Clause 9.",
                "r2_proposal": "Revised proposal: Eastern safe typhoon detour (safe_typhoon_detour) at 13.5 kn on Singapore VLSFO ($615/mt). Avoids storm core, beats laycan, outperforms high-speed dash on cubic fuel burn, and records EU ETS = $0 / FuelEU = $0.",
                "r2_critic": "APPROVED (approve_and_exit_loop): Compliant with Clause 7 safety mandate, Clause 4 laycan window, and Clause 9 non-EU carbon exemption ($0 EU ETS & $0 FuelEU).",
            },
            "notice": (
                "SUBJECT: WEATHER DEVIATION & NON-EU SETTLEMENT NOTICE — CLAUSE 7 | MV STRAIT PIONEER (VOY-2026-C)\n\n"
                "To: Yangtze Bulk Commodities Pte Ltd (Charterer Operations)\n"
                "Due to Category 4 Typhoon warning in the Central South China Sea, Master is executing the authorized "
                "eastern safe typhoon detour (Luzon Margin, 2,590 nm) at 13.5 knots per Clause 7. Arrival remains within "
                "the 2026-10-21 laycan. Per Clause 9, this Singapore-to-Shanghai voyage carries USD 0 EU ETS and USD 0 FuelEU Maritime liability."
            ),
        },
    ]

    for sc in scenarios:
        vid = sc["voyage_id"]
        sim_results: list[dict[str, Any]] = []
        for label, mode, spd, fuel, port, ext in sc["options"]:
            res = simulate_voyage_option(vid, mode, spd, fuel, port, laycan_extension_days=ext)
            row = res.model_dump()
            row["label"] = label
            sim_results.append(row)

        r1_sim = sim_results[sc["round1_idx"]]
        r1_ver = verify_proposal_constraints(
            vid, r1_sim["route_mode"], r1_sim["speed_knots"], r1_sim["fuel_type"],
            r1_sim["bunkering_port"], deviation_notice_planned=(vid != "VOY-2026-B")
        )
        c_sim = sim_results[sc["consensus_idx"]]
        c_ver = verify_proposal_constraints(
            vid, c_sim["route_mode"], c_sim["speed_knots"], c_sim["fuel_type"],
            c_sim["bunkering_port"], deviation_notice_planned=True
        )
        citations = _select_citations(vid, sc["clauses"], db_path)

        tool_trace = [
            {
                "agent": "DisruptionScoutAgent",
                "tool": "get_voyage_status",
                "args": {"voyage_id": vid},
                "observation": f"Loaded voyage {vid} ({c_sim['vessel_name']}), baseline vs reroute distances and alert exposure.",
            },
            {
                "agent": "DisruptionScoutAgent",
                "tool": "get_disruption_alerts",
                "args": {"voyage_id": vid},
                "observation": f"Confirmed active disruption driving delay and anchorage profile for {vid}.",
            },
            {
                "agent": "ContractCounselAgent",
                "tool": "search_charter_party_clauses",
                "args": {"voyage_id": vid, "query": "laycan deviation demurrage EU ETS FuelEU"},
                "observation": f"Retrieved {len(citations)} binding clauses with PDF page provenance.",
            },
            {
                "agent": "MarketCarbonAgent",
                "tool": "get_bunker_spreads",
                "args": {"voyage_id": vid},
                "observation": "Compared VLSFO, MGO, B30_BIOFUEL, and LNG prices & WtW GHG intensities.",
            },
            {
                "agent": "CommercialTraderAgent",
                "tool": "simulate_voyage_option",
                "args": {
                    "voyage_id": vid,
                    "route_mode": r1_sim["route_mode"],
                    "speed_knots": r1_sim["speed_knots"],
                    "fuel_type": r1_sim["fuel_type"],
                    "bunkering_port": r1_sim["bunkering_port"],
                },
                "observation": f"Net TCE ${r1_sim['net_tce_usd_per_day']:,.0f}/d | Profit ${r1_sim['net_profit_usd']:,.0f} | Owner FuelEU ${r1_sim['owner_fueleu_penalty_usd']:,.0f}",
            },
            {
                "agent": "ComplianceAndLegalCriticAgent",
                "tool": "verify_proposal_constraints",
                "args": {"voyage_id": vid, "route_mode": r1_sim["route_mode"]},
                "observation": f"approved={r1_ver.approved} | violations={[v.code for v in r1_ver.violations]}",
            },
            {
                "agent": "CommercialTraderAgent",
                "tool": "simulate_voyage_option",
                "args": {
                    "voyage_id": vid,
                    "route_mode": c_sim["route_mode"],
                    "speed_knots": c_sim["speed_knots"],
                    "fuel_type": c_sim["fuel_type"],
                    "bunkering_port": c_sim["bunkering_port"],
                },
                "observation": f"Net TCE ${c_sim['net_tce_usd_per_day']:,.0f}/d | Profit ${c_sim['net_profit_usd']:,.0f} | Owner FuelEU ${c_sim['owner_fueleu_penalty_usd']:,.0f}",
            },
            {
                "agent": "ComplianceAndLegalCriticAgent",
                "tool": "approve_and_exit_loop",
                "args": {"reason": "All legal, safety, laycan, and carbon rules satisfied."},
                "observation": "tool_context.actions.escalate = True (LoopAgent exited at iteration 2/4).",
            },
        ]

        negotiation_rounds = [
            {
                "round": 1,
                "agent": "CommercialTraderAgent",
                "role": "PROPOSAL",
                "summary": sc["round_notes"]["r1_proposal"],
                "proposal": {
                    "route_mode": r1_sim["route_mode"],
                    "speed_knots": r1_sim["speed_knots"],
                    "fuel_type": r1_sim["fuel_type"],
                    "bunkering_port": r1_sim["bunkering_port"],
                    "net_tce_usd_per_day": r1_sim["net_tce_usd_per_day"],
                    "owner_fueleu_penalty_usd": r1_sim["owner_fueleu_penalty_usd"],
                    "laycan_status": r1_sim["laycan_status"],
                },
            },
            {
                "round": 1,
                "agent": "ComplianceAndLegalCriticAgent",
                "role": "VETO",
                "summary": sc["round_notes"]["r1_critic"],
                "violations": [v.model_dump() for v in r1_ver.violations],
            },
            {
                "round": 2,
                "agent": "CommercialTraderAgent",
                "role": "REVISED_PROPOSAL",
                "summary": sc["round_notes"]["r2_proposal"],
                "proposal": {
                    "route_mode": c_sim["route_mode"],
                    "speed_knots": c_sim["speed_knots"],
                    "fuel_type": c_sim["fuel_type"],
                    "bunkering_port": c_sim["bunkering_port"],
                    "net_tce_usd_per_day": c_sim["net_tce_usd_per_day"],
                    "owner_fueleu_penalty_usd": c_sim["owner_fueleu_penalty_usd"],
                    "laycan_status": c_sim["laycan_status"],
                },
            },
            {
                "round": 2,
                "agent": "ComplianceAndLegalCriticAgent",
                "role": "APPROVED",
                "summary": sc["round_notes"]["r2_critic"],
                "violations": [v.model_dump() for v in c_ver.violations],
            },
        ]

        memo_md = (
            f"### Executive Recommendation — {vid}\n"
            f"Execute **`{c_sim['route_mode']}`** at **`{c_sim['speed_knots']} kn`** burning **`{c_sim['fuel_type']}`** "
            f"stemmed at **`{c_sim['bunkering_port']}`**.\n\n"
            f"- **Net TCE:** ${c_sim['net_tce_usd_per_day']:,.0f}/day | **Net Profit:** ${c_sim['net_profit_usd']:,.0f}\n"
            f"- **Total CO2e:** {c_sim['total_co2e_mt']:,.1f} mt | **Owner EU ETS:** ${c_sim['owner_ets_cost_usd']:,.0f} "
            f"| **Charterer EU ETS:** ${c_sim['charterer_ets_cost_usd']:,.0f}\n"
            f"- **Owner FuelEU Penalty:** ${c_sim['owner_fueleu_penalty_usd']:,.0f} | **Laycan:** `{c_sim['laycan_status']}`\n"
        )

        save_negotiation_run(
            {
                "run_id": sc["run_id"],
                "voyage_id": vid,
                "mode": "CACHED_REPLAY",
                "user_prompt": sc["prompt"],
                "route_taken": "FULL_DISRUPTION_WORKFLOW",
                "activated_agents": [
                    "CargoHelmCoordinator",
                    "DisruptionResponseWorkflow",
                    "ParallelInvestigationAgent",
                    "DisruptionScoutAgent",
                    "DisruptionContractCounsel",
                    "DisruptionMarketCarbon",
                    "AdversarialNegotiationLoop",
                    "CommercialTraderAgent",
                    "ComplianceAndLegalCriticAgent",
                    "DecisionComposerAgent",
                ],
                "tool_trace": tool_trace,
                "negotiation_rounds": negotiation_rounds,
                "simulated_options": sim_results,
                "clause_citations": citations,
                "recommended": c_sim,
                "decision_memo_markdown": memo_md,
                "draft_notice": sc["notice"],
                "state_snapshot": {
                    "voyage_id": vid,
                    "disruption_brief": f"Active disruption confirmed for {vid}.",
                    "contract_constraints": "; ".join(
                        f"{c['clause_number']} ({c['clause_title']}, p.{c['page_number']})"
                        for c in citations
                    ),
                    "market_context": f"Fuel prices and 2026 EU ETS/FuelEU applicability loaded for {vid}.",
                    "trader_constraints": {},
                    "simulated_options": sim_results,
                },
                "status": "PENDING_TRADER_APPROVAL",
            },
            db_path=db_path,
        )


def seed_all(reset: bool = False, db_path: Path = DB_PATH) -> dict[str, int]:
    if reset and db_path.exists():
        db_path.unlink()
    init_db(db_path)
    CONTRACTS_DIR.mkdir(parents=True, exist_ok=True)

    with get_connection(db_path) as conn:
        if reset:
            for tbl in (
                "trader_decisions",
                "negotiation_runs",
                "contract_clauses_fts",
                "contract_clauses",
                "disruption_alerts",
                "bunker_prices",
                "port_conditions",
                "voyages",
                "vessels",
            ):
                conn.execute(f"DELETE FROM {tbl}")

        for v in VESSELS:
            conn.execute(
                """
                INSERT OR REPLACE INTO vessels (
                    vessel_id, name, vessel_type, dwt, design_speed_knots,
                    design_burn_mt_per_day, aux_port_burn_mt_per_day,
                    min_speed_knots, max_speed_knots, capable_fuels_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    v["vessel_id"], v["name"], v["vessel_type"], v["dwt"],
                    v["design_speed_knots"], v["design_burn_mt_per_day"],
                    v["aux_port_burn_mt_per_day"], v["min_speed_knots"],
                    v["max_speed_knots"], json.dumps(v["capable_fuels"]),
                ),
            )

        for vy in VOYAGES:
            conn.execute(
                """
                INSERT OR REPLACE INTO voyages (
                    voyage_id, scenario_code, scenario_title, vessel_id, cargo_description,
                    origin_port, destination_port, intermediate_port, origin_eu, destination_eu,
                    departure_iso, laycan_end_iso, baseline_distance_nm, reroute_distance_nm,
                    baseline_route_label, reroute_route_label, gross_freight_usd,
                    baseline_canal_dues_usd, reroute_canal_dues_usd, port_dues_usd,
                    allowed_laytime_days, demurrage_rate_usd, despatch_rate_usd,
                    laycan_breach_penalty_per_day_usd, max_laycan_extension_days,
                    ets_payer, fueleu_payer, contract_pdf, charterer_name, owner_name, summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                tuple(
                    vy[k]
                    for k in (
                        "voyage_id", "scenario_code", "scenario_title", "vessel_id", "cargo_description",
                        "origin_port", "destination_port", "intermediate_port", "origin_eu", "destination_eu",
                        "departure_iso", "laycan_end_iso", "baseline_distance_nm", "reroute_distance_nm",
                        "baseline_route_label", "reroute_route_label", "gross_freight_usd",
                        "baseline_canal_dues_usd", "reroute_canal_dues_usd", "port_dues_usd",
                        "allowed_laytime_days", "demurrage_rate_usd", "despatch_rate_usd",
                        "laycan_breach_penalty_per_day_usd", "max_laycan_extension_days",
                        "ets_payer", "fueleu_payer", "contract_pdf", "charterer_name", "owner_name", "summary",
                    )
                ),
            )

        for p in PORT_CONDITIONS:
            conn.execute(
                """
                INSERT OR REPLACE INTO port_conditions (
                    port_name, region, is_eu, queue_days, congestion_severity,
                    weather_alert, anchorage_fee_usd_per_day, bunker_stop_detour_nm,
                    bunker_stop_extra_days, available_fuels_json, updated_iso
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    p["port_name"], p["region"], p["is_eu"], p["queue_days"],
                    p["congestion_severity"], p["weather_alert"],
                    p["anchorage_fee_usd_per_day"], p["bunker_stop_detour_nm"],
                    p["bunker_stop_extra_days"], json.dumps(p["available_fuels"]),
                    p["updated_iso"],
                ),
            )

        for port_name, fuel_type, price, avail in BUNKER_PRICE_MATRIX:
            spec = FUEL_SPECS[fuel_type]
            conn.execute(
                """
                INSERT OR REPLACE INTO bunker_prices (
                    port_name, fuel_type, price_usd_per_mt, lcv_mj_per_kg,
                    ttw_co2e_factor, wtw_intensity_gco2e_mj, availability
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (port_name, fuel_type, price, spec["lcv"], spec["ttw"], spec["wtw"], avail),
            )

        for alert in DISRUPTION_ALERTS:
            conn.execute(
                """
                INSERT OR REPLACE INTO disruption_alerts (
                    alert_id, voyage_id, alert_type, severity, location,
                    headline, details, estimated_delay_days, active, timestamp_iso
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    alert["alert_id"], alert["voyage_id"], alert["alert_type"],
                    alert["severity"], alert["location"], alert["headline"],
                    alert["details"], alert["estimated_delay_days"],
                    alert["active"], alert["timestamp_iso"],
                ),
            )
        conn.commit()

        existing_clauses = conn.execute("SELECT COUNT(*) FROM contract_clauses").fetchone()[0]

    clause_total = 0
    if reset or existing_clauses == 0:
        with get_connection(db_path) as conn:
            conn.execute("DELETE FROM contract_clauses")
            conn.execute("DELETE FROM contract_clauses_fts")
            conn.commit()
        for voyage_id, doc_spec in CHARTER_PARTY_DOCS.items():
            pdf_path = CONTRACTS_DIR / doc_spec["filename"]
            _generate_pdf(doc_spec, pdf_path)
            clause_total += _index_pdf_clauses(voyage_id, pdf_path, db_path)
    else:
        clause_total = int(existing_clauses)

    _build_cached_runs(db_path)
    return {
        "vessels": len(VESSELS),
        "voyages": len(VOYAGES),
        "ports": len(PORT_CONDITIONS),
        "bunkers": len(BUNKER_PRICE_MATRIX),
        "alerts": len(DISRUPTION_ALERTS),
        "clauses": clause_total,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed CargoHelm synthetic maritime database & PDFs.")
    parser.add_argument("--reset", action="store_true", help="Drop and rebuild SQLite database and PDFs.")
    args = parser.parse_args()
    counts = seed_all(reset=args.reset)
    print(f"CargoHelm seed complete: {counts}")


if __name__ == "__main__":
    main()
