#!/usr/bin/env python3
"""Phase 1B: historical Bay Wheels demand visualizations.

Builds seven interactive Plotly HTML charts strictly from the Phase 1A
processed CSV tables. The geographic map uses a saved GBFS station_information
metadata snapshot and exact short_name matching only; unmatched stations are
listed on the page and never assigned guessed coordinates.
"""
from __future__ import annotations

import argparse
import html
import math
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.gbfs_client import (  # noqa: E402
    DISCOVERY_URL,
    fetch_json,
    format_epoch_utc,
    parse_discovery,
    parse_station_feed,
)

WEEKDAYS = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
]
WEEKEND_DAYS = {"Saturday", "Sunday"}
HOURS = list(range(24))
HOUR_TICKS = [f"{hour:02d}:00" for hour in HOURS]
MORNING_HOURS = (7, 8, 9)
MIDDAY_HOURS = tuple(range(10, 16))
EVENING_HOURS = (16, 17, 18)

EXPECTED_TOTAL_TRIPS = 469_832
EXPECTED_IDENTIFIED_DEPARTURES = 398_756
EXPECTED_IDENTIFIED_ARRIVALS = 394_844
EXPECTED_STATION_IDS = 670
EXPECTED_MATCHED_STATIONS = 633
EXPECTED_UNMATCHED_STATIONS = 37
EXPECTED_MAPPED_DEPARTURE_LEGS = 394_824
EXPECTED_MAPPED_ARRIVAL_LEGS = 390_716
EXPECTED_EXCLUDED_LEGS = 8_060
TOP_N_STATIONS = 20

DEFAULT_PROCESSED_DIR = PROJECT_ROOT / "data/processed"
DEFAULT_FIGURES_DIR = PROJECT_ROOT / "reports/figures"
METADATA_FILENAME = "station_information_metadata.csv"

PLOTLY_CONFIG = {"displaylogo": False, "responsive": True}

FONT_FAMILY = "Arial, Helvetica, sans-serif"
BLUE = "#2563eb"
ORANGE = "#ea580c"
RED = "#dc2626"
AMBER = "#d97706"
SLATE = "#4b5563"
GRID = "#e5e7eb"

TABLE_SPECS: dict[str, dict[str, Sequence[str]]] = {
    "daily_trip_counts.csv": {
        "required": ["date", "weekday", "trips", "share_of_trips_pct"],
        "numeric": ["trips", "share_of_trips_pct"],
    },
    "hourly_trip_counts.csv": {
        "required": [
            "hour",
            "departures",
            "arrivals",
            "departure_share_pct",
            "arrival_share_pct",
        ],
        "numeric": [
            "hour",
            "departures",
            "arrivals",
            "departure_share_pct",
            "arrival_share_pct",
        ],
    },
    "weekday_trip_counts.csv": {
        "required": [
            "weekday",
            "weekday_number",
            "days_with_trips",
            "trips",
            "trips_per_day",
            "share_of_trips_pct",
        ],
        "numeric": [
            "weekday_number",
            "days_with_trips",
            "trips",
            "trips_per_day",
            "share_of_trips_pct",
        ],
    },
    "weekday_hour_trip_counts.csv": {
        "required": [
            "weekday",
            "is_weekend",
            "hour",
            "departures",
            "share_of_weekday_departures_pct",
        ],
        "numeric": ["hour", "departures", "share_of_weekday_departures_pct"],
        "boolean": ["is_weekend"],
    },
    "weekday_weekend_summary.csv": {
        "required": [
            "day_type",
            "days",
            "trips",
            "share_of_trips_pct",
            "trips_per_day",
            "morning_peak_departures_0700_0959",
            "morning_peak_share_pct",
            "midday_departures_1000_1559",
            "midday_share_pct",
            "evening_peak_departures_1600_1859",
            "evening_peak_share_pct",
            "valid_duration_trips",
            "mean_duration_minutes",
            "median_duration_minutes",
        ],
        "numeric": [
            "days",
            "trips",
            "share_of_trips_pct",
            "trips_per_day",
            "morning_peak_departures_0700_0959",
            "morning_peak_share_pct",
            "midday_departures_1000_1559",
            "midday_share_pct",
            "evening_peak_departures_1600_1859",
            "evening_peak_share_pct",
            "valid_duration_trips",
            "mean_duration_minutes",
            "median_duration_minutes",
        ],
    },
    "rider_type_summary.csv": {
        "required": [
            "segment_type",
            "segment",
            "trips",
            "share_of_trips_pct",
            "valid_duration_trips",
            "mean_duration_minutes",
            "median_duration_minutes",
        ],
        "numeric": [
            "trips",
            "share_of_trips_pct",
            "valid_duration_trips",
            "mean_duration_minutes",
            "median_duration_minutes",
        ],
    },
    "duration_summary.csv": {
        "required": [
            "total_trips",
            "valid_duration_trips",
            "negative_duration_trips",
            "zero_duration_trips",
            "long_duration_over_24h_trips",
            "missing_or_unparseable_duration_trips",
            "long_duration_over_2h_trips",
            "short_duration_under_60s_trips",
            "dst_fallback_ambiguous_trips",
        ],
        "numeric": [
            "total_trips",
            "valid_duration_trips",
            "negative_duration_trips",
            "zero_duration_trips",
            "long_duration_over_24h_trips",
            "missing_or_unparseable_duration_trips",
            "long_duration_over_2h_trips",
            "short_duration_under_60s_trips",
            "dst_fallback_ambiguous_trips",
        ],
    },
    "station_departures.csv": {
        "required": [
            "rank",
            "station_id",
            "station_name",
            "departures",
            "share_of_identified_departures_pct",
            "matched_live_short_name",
        ],
        "numeric": ["rank", "departures", "share_of_identified_departures_pct"],
        "boolean": ["matched_live_short_name"],
    },
    "station_arrivals.csv": {
        "required": [
            "rank",
            "station_id",
            "station_name",
            "arrivals",
            "share_of_identified_arrivals_pct",
            "matched_live_short_name",
        ],
        "numeric": ["rank", "arrivals", "share_of_identified_arrivals_pct"],
        "boolean": ["matched_live_short_name"],
    },
    "station_imbalance.csv": {
        "required": [
            "rank",
            "station_id",
            "station_name",
            "departures",
            "arrivals",
            "arrivals_minus_departures",
            "abs_difference",
            "total_legs",
            "abs_difference_share_pct",
            "matched_live_short_name",
        ],
        "numeric": [
            "rank",
            "departures",
            "arrivals",
            "arrivals_minus_departures",
            "abs_difference",
            "total_legs",
            "abs_difference_share_pct",
        ],
        "boolean": ["matched_live_short_name"],
    },
    "station_peak_flows.csv": {
        "required": [
            "station_id",
            "station_name",
            "am_departures",
            "am_arrivals",
            "am_arrivals_minus_departures",
            "pm_departures",
            "pm_arrivals",
            "pm_arrivals_minus_departures",
            "matched_live_short_name",
        ],
        "numeric": [
            "am_departures",
            "am_arrivals",
            "am_arrivals_minus_departures",
            "pm_departures",
            "pm_arrivals",
            "pm_arrivals_minus_departures",
        ],
        "boolean": ["matched_live_short_name"],
    },
    "station_id_mapping.csv": {
        "required": [
            "station_id",
            "historical_names",
            "name_variant_count",
            "departure_legs",
            "arrival_legs",
            "total_legs",
            "mapping_status",
            "matched_live_short_name",
            "matched_live_station_id",
            "live_short_name",
            "live_station_id",
            "live_station_name",
            "live_name_in_historical_names",
        ],
        "numeric": [
            "name_variant_count",
            "departure_legs",
            "arrival_legs",
            "total_legs",
        ],
        "boolean": ["matched_live_short_name", "matched_live_station_id"],
    },
}


def _pct(part: float, total: float) -> float:
    if total == 0:
        return 0.0
    return round(100.0 * float(part) / float(total), 2)


def _to_bool(series: pd.Series, label: str) -> pd.Series:
    mapping = {"true": True, "false": False}
    converted = series.astype(str).str.strip().str.lower().map(mapping)
    if converted.isna().any():
        bad = sorted(series[converted.isna()].astype(str).unique().tolist())
        raise ValueError(f"{label} has non-boolean values: {bad}.")
    return converted.astype(bool)


def _read_table(path: Path, spec: dict[str, Sequence[str]]) -> pd.DataFrame:
    if not path.is_file():
        raise FileNotFoundError(f"Processed table not found: {path}")
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = [column for column in spec.get("required", ()) if column not in frame.columns]
    if missing:
        raise ValueError(f"{path.name} is missing required columns: {missing}.")
    for column in spec.get("numeric", ()):
        converted = pd.to_numeric(frame[column], errors="coerce")
        if converted.isna().any():
            raise ValueError(f"{path.name}: column {column} has non-numeric or blank values.")
        frame[column] = converted
    for column in spec.get("boolean", ()):
        frame[column] = _to_bool(frame[column], f"{path.name}:{column}")
    return frame


def load_processed_tables(processed_dir: Path) -> dict[str, pd.DataFrame]:
    """Load and schema-check all 12 Phase 1A processed CSV tables."""
    if not processed_dir.is_dir():
        raise FileNotFoundError(f"Processed directory not found: {processed_dir}")
    return {
        filename: _read_table(processed_dir / filename, spec)
        for filename, spec in TABLE_SPECS.items()
    }


def _format_int(value: float | int) -> str:
    return f"{int(round(float(value))):,}"


def _display_utc(value: str) -> str:
    text = value.strip()
    if text.endswith("Z") and "T" in text:
        return text[:-1].replace("T", " ") + " UTC"
    return text


def _format_date_label(date_text: str, weekday: str) -> str:
    parsed = datetime.strptime(date_text, "%Y-%m-%d")
    return f"{parsed.strftime('%b')} {parsed.day} ({weekday[:3]})"


def _title_html(main: str, subtitle: str) -> str:
    return (
        f"{html.escape(main)}<br>"
        f"<span style='font-size:13px;color:{SLATE}'>{html.escape(subtitle)}</span>"
    )


def _style_figure(
    fig: go.Figure,
    main_title: str,
    subtitle: str,
    *,
    height: int,
    margin: dict[str, int],
    showlegend: bool = True,
) -> None:
    fig.update_layout(
        title={
            "text": _title_html(main_title, subtitle),
            "x": 0.01,
            "xanchor": "left",
            "y": 0.98,
            "yanchor": "top",
            "font": {"size": 21, "color": "#111827"},
        },
        font={"family": FONT_FAMILY, "color": "#111827", "size": 12},
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        hoverlabel={"bgcolor": "#ffffff", "font": {"color": "#111827", "size": 12}},
        margin=margin,
        height=height,
        showlegend=showlegend,
        legend={
            "orientation": "h",
            "x": 0.0,
            "y": 1.01,
            "xanchor": "left",
            "yanchor": "bottom",
            "bgcolor": "rgba(255,255,255,0.9)",
            "font": {"size": 12},
        },
    )


METADATA_COLUMNS = [
    "gbbs_station_id",
    "gbbs_short_name",
    "gbbs_name",
    "gbbs_lat",
    "gbbs_lon",
    "gbbs_capacity",
    "retrieved_at_utc",
    "discovery_url",
    "info_url",
    "discovery_version",
    "info_version",
    "info_last_updated_utc",
]
PROVENANCE_COLUMNS = [
    "retrieved_at_utc",
    "discovery_url",
    "info_url",
    "discovery_version",
    "info_version",
    "info_last_updated_utc",
]
MAPPED_COLUMNS = [
    "station_id",
    "station_name",
    "historical_names",
    "departure_legs",
    "arrival_legs",
    "total_legs",
    "gbbs_short_name",
    "gbbs_station_id",
    "gbbs_name",
    "gbbs_lat",
    "gbbs_lon",
    "phase1a_mapping_status",
    "phase1a_live_station_id",
]
EXCLUDED_COLUMNS = [
    "station_id",
    "station_name",
    "historical_names",
    "departure_legs",
    "arrival_legs",
    "total_legs",
    "phase1a_mapping_status",
    "exclusion_reason",
]


@dataclass(frozen=True)
class GeographicDemandData:
    """Result of exact short_name matching between historical demand and GBFS metadata."""

    mapped: pd.DataFrame
    excluded: pd.DataFrame
    summary: dict[str, Any]


def _text_or_blank(value: Any) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else str(value)


def fetch_station_information_metadata(timeout: float = 15.0) -> pd.DataFrame:
    """Fetch live GBFS station_information through the discovery document."""
    discovery_payload = fetch_json(DISCOVERY_URL, "GBFS discovery feed", timeout=timeout)
    discovered = parse_discovery(discovery_payload)
    info_payload = fetch_json(
        discovered.info_url, "station_information feed", timeout=timeout
    )
    feed = parse_station_feed(info_payload, "station_information")
    retrieved_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = []
    for record in feed.stations:
        rows.append(
            {
                "gbbs_station_id": _text_or_blank(record.get("station_id")),
                "gbbs_short_name": _text_or_blank(record.get("short_name")),
                "gbbs_name": _text_or_blank(record.get("name")),
                "gbbs_lat": record.get("lat"),
                "gbbs_lon": record.get("lon"),
                "gbbs_capacity": record.get("capacity"),
            }
        )
    metadata = pd.DataFrame(rows)
    metadata["retrieved_at_utc"] = retrieved_at
    metadata["discovery_url"] = DISCOVERY_URL
    metadata["info_url"] = discovered.info_url
    metadata["discovery_version"] = _text_or_blank(discovered.version)
    metadata["info_version"] = _text_or_blank(feed.version)
    metadata["info_last_updated_utc"] = format_epoch_utc(feed.last_updated)
    return metadata[METADATA_COLUMNS]


def read_metadata_snapshot(path: Path) -> pd.DataFrame:
    if not path.is_file():
        raise FileNotFoundError(f"Station metadata snapshot not found: {path}")
    metadata = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = [column for column in METADATA_COLUMNS if column not in metadata.columns]
    if missing:
        raise ValueError(f"{path.name} is missing metadata columns: {missing}.")
    if metadata.empty:
        raise ValueError(f"{path.name} has no station metadata rows.")
    return metadata


def metadata_provenance(metadata: pd.DataFrame) -> dict[str, str]:
    missing = [column for column in PROVENANCE_COLUMNS if column not in metadata.columns]
    if missing:
        raise ValueError(f"Station metadata is missing provenance columns: {missing}.")
    provenance: dict[str, str] = {}
    for column in PROVENANCE_COLUMNS:
        values = [str(value) for value in metadata[column].tolist()]
        unique = sorted(set(values))
        if len(unique) != 1 or unique[0].strip() == "":
            raise ValueError(
                f"Station metadata provenance column {column} must have one non-blank value."
            )
        provenance[column] = unique[0]
    return provenance


def load_or_fetch_metadata(
    path: Path, *, refresh: bool = False
) -> tuple[pd.DataFrame, dict[str, str]]:
    """Reuse the saved GBFS metadata snapshot unless missing or refresh is requested."""
    if refresh or not path.is_file():
        metadata = fetch_station_information_metadata()
        path.parent.mkdir(parents=True, exist_ok=True)
        metadata.to_csv(path, index=False, lineterminator="\n")
    else:
        metadata = read_metadata_snapshot(path)
    return metadata, metadata_provenance(metadata)


def build_geographic_dataset(
    mapping: pd.DataFrame,
    metadata: pd.DataFrame,
    station_imbalance: pd.DataFrame | None = None,
) -> GeographicDemandData:
    """Join historical demand to GBFS coordinates with exact short_name matching only."""
    provenance = metadata_provenance(metadata)
    required_mapping = [
        "station_id",
        "historical_names",
        "departure_legs",
        "arrival_legs",
        "total_legs",
        "mapping_status",
        "live_station_id",
    ]
    missing = [column for column in required_mapping if column not in mapping.columns]
    if missing:
        raise ValueError(f"Station mapping table is missing columns: {missing}.")
    required_metadata = [
        "gbbs_station_id",
        "gbbs_short_name",
        "gbbs_name",
        "gbbs_lat",
        "gbbs_lon",
    ]
    missing_meta = [column for column in required_metadata if column not in metadata.columns]
    if missing_meta:
        raise ValueError(f"Station metadata is missing columns: {missing_meta}.")
    if mapping["station_id"].duplicated().any():
        raise ValueError("Station mapping table has duplicate historical station IDs.")

    names_by_id: dict[str, str] = {}
    if station_imbalance is not None:
        if station_imbalance["station_id"].duplicated().any():
            raise ValueError("Station imbalance table has duplicate station IDs.")
        names_by_id = dict(
            zip(
                station_imbalance["station_id"].astype(str),
                station_imbalance["station_name"].astype(str),
            )
        )

    meta = metadata.reset_index(drop=True).copy()
    meta["_lat"] = pd.to_numeric(meta["gbbs_lat"], errors="coerce")
    meta["_lon"] = pd.to_numeric(meta["gbbs_lon"], errors="coerce")
    meta["_coord_valid"] = (
        meta["_lat"].notna()
        & meta["_lon"].notna()
        & meta["_lat"].between(-90.0, 90.0)
        & meta["_lon"].between(-180.0, 180.0)
    )
    short_name_lookup: dict[str, list[int]] = {}
    for position, short_name in enumerate(meta["gbbs_short_name"].tolist()):
        if isinstance(short_name, str) and short_name != "":
            short_name_lookup.setdefault(short_name, []).append(position)

    mapped_rows: list[dict[str, Any]] = []
    excluded_rows: list[dict[str, Any]] = []
    for _, row in mapping.iterrows():
        historical_id = str(row["station_id"])
        historical_names = str(row["historical_names"])
        station_name = names_by_id.get(historical_id) or historical_names.split(" | ")[0].strip() or historical_id
        base = {
            "station_id": historical_id,
            "station_name": station_name,
            "historical_names": historical_names,
            "departure_legs": int(round(float(row["departure_legs"]))),
            "arrival_legs": int(round(float(row["arrival_legs"]))),
            "total_legs": int(round(float(row["total_legs"]))),
            "phase1a_mapping_status": str(row["mapping_status"]),
        }
        candidates = short_name_lookup.get(historical_id, [])
        if not candidates:
            excluded_rows.append(
                {**base, "exclusion_reason": "No exact GBFS short_name match"}
            )
            continue
        if len(candidates) > 1:
            excluded_rows.append(
                {
                    **base,
                    "exclusion_reason": f"Ambiguous GBFS short_name ({len(candidates)} live stations)",
                }
            )
            continue
        live = meta.iloc[candidates[0]]
        if not bool(live["_coord_valid"]):
            excluded_rows.append(
                {**base, "exclusion_reason": "GBFS coordinates missing or invalid"}
            )
            continue
        mapped_rows.append(
            {
                **base,
                "gbbs_short_name": str(live["gbbs_short_name"]),
                "gbbs_station_id": str(live["gbbs_station_id"]),
                "gbbs_name": str(live["gbbs_name"]),
                "gbbs_lat": float(live["_lat"]),
                "gbbs_lon": float(live["_lon"]),
                "phase1a_live_station_id": str(row["live_station_id"]),
            }
        )

    mapped = pd.DataFrame(mapped_rows, columns=MAPPED_COLUMNS)
    excluded = pd.DataFrame(excluded_rows, columns=EXCLUDED_COLUMNS)
    mapped = mapped.sort_values("station_id", kind="mergesort").reset_index(drop=True)
    excluded = excluded.sort_values(
        ["total_legs", "station_id"], ascending=[False, True], kind="mergesort"
    ).reset_index(drop=True)

    all_dep = int(round(float(mapping["departure_legs"].sum())))
    all_arr = int(round(float(mapping["arrival_legs"].sum())))
    all_total = int(round(float(mapping["total_legs"].sum())))
    plotted_dep = int(round(float(mapped["departure_legs"].sum())))
    plotted_arr = int(round(float(mapped["arrival_legs"].sum())))
    plotted_total = int(round(float(mapped["total_legs"].sum())))
    excluded_dep = int(round(float(excluded["departure_legs"].sum())))
    excluded_arr = int(round(float(excluded["arrival_legs"].sum())))
    excluded_total = int(round(float(excluded["total_legs"].sum())))

    if excluded.empty:
        excluded_virtual_ids = excluded_virtual_legs = 0
        excluded_other_ids = excluded_other_legs = 0
    else:
        virtual_mask = excluded["historical_names"].str.contains(
            "VIRTUAL STATION", regex=False
        )
        excluded_virtual_ids = int(virtual_mask.sum())
        excluded_virtual_legs = int(excluded.loc[virtual_mask, "total_legs"].sum())
        excluded_other_ids = int((~virtual_mask).sum())
        excluded_other_legs = int(excluded.loc[~virtual_mask, "total_legs"].sum())

    nonempty_short_names = [
        value
        for value in meta["gbbs_short_name"].tolist()
        if isinstance(value, str) and value != ""
    ]
    duplicate_short_names = {
        key: len(positions)
        for key, positions in short_name_lookup.items()
        if len(positions) > 1
    }
    phase1a_matched_ids = set(
        mapping.loc[mapping["mapping_status"] == "matched", "station_id"].astype(str)
    )
    mapped_ids = set(mapped["station_id"].astype(str))
    phase1a_only = sorted(phase1a_matched_ids - mapped_ids)
    newly_matched = sorted(mapped_ids - phase1a_matched_ids)
    live_id_mismatches = sorted(
        mapped.loc[
            mapped["phase1a_live_station_id"] != mapped["gbbs_station_id"],
            "station_id",
        ].astype(str).tolist()
    )
    if len(mapped):
        min_lat = float(mapped["gbbs_lat"].min())
        max_lat = float(mapped["gbbs_lat"].max())
        min_lon = float(mapped["gbbs_lon"].min())
        max_lon = float(mapped["gbbs_lon"].max())
    else:
        min_lat = max_lat = min_lon = max_lon = None

    summary: dict[str, Any] = {
        "historical_stations_total": len(mapping),
        "mapped_stations": len(mapped),
        "excluded_stations": len(excluded),
        "mapped_pct_of_stations": _pct(len(mapped), len(mapping)),
        "all_ident_departure_legs": all_dep,
        "all_ident_arrival_legs": all_arr,
        "all_ident_total_legs": all_total,
        "plotted_departure_legs": plotted_dep,
        "plotted_arrival_legs": plotted_arr,
        "plotted_total_legs": plotted_total,
        "covered_departure_pct": _pct(plotted_dep, all_dep),
        "covered_arrival_pct": _pct(plotted_arr, all_arr),
        "covered_total_pct": _pct(plotted_total, all_total),
        "excluded_departure_legs": excluded_dep,
        "excluded_arrival_legs": excluded_arr,
        "excluded_total_legs": excluded_total,
        "excluded_virtual_ids": excluded_virtual_ids,
        "excluded_virtual_legs": excluded_virtual_legs,
        "excluded_other_ids": excluded_other_ids,
        "excluded_other_legs": excluded_other_legs,
        "excluded_no_match_count": int(
            (excluded["exclusion_reason"] == "No exact GBFS short_name match").sum()
        )
        if not excluded.empty
        else 0,
        "excluded_ambiguous_count": int(
            excluded["exclusion_reason"].str.startswith("Ambiguous GBFS short_name").sum()
        )
        if not excluded.empty
        else 0,
        "excluded_invalid_coords_count": int(
            excluded["exclusion_reason"].str.startswith("GBFS coordinates").sum()
        )
        if not excluded.empty
        else 0,
        "gbbs_stations_total": len(meta),
        "gbbs_short_name_present": len(nonempty_short_names),
        "gbbs_short_name_missing": len(meta) - len(nonempty_short_names),
        "gbbs_duplicate_short_names_count": len(duplicate_short_names),
        "gbbs_duplicate_short_names": duplicate_short_names,
        "gbbs_duplicate_station_ids_count": int(
            meta["gbbs_station_id"].duplicated().sum()
        ),
        "gbbs_invalid_coordinate_stations_count": int((~meta["_coord_valid"]).sum()),
        "mapped_coordinate_min_lat": min_lat,
        "mapped_coordinate_max_lat": max_lat,
        "mapped_coordinate_min_lon": min_lon,
        "mapped_coordinate_max_lon": max_lon,
        "phase1a_matches_consistent": not phase1a_only
        and not newly_matched
        and not live_id_mismatches,
        "phase1a_only_matched": phase1a_only,
        "phase1a_newly_matched": newly_matched,
        "phase1a_live_id_mismatches": live_id_mismatches,
        "provenance": provenance,
    }
    return GeographicDemandData(mapped=mapped, excluded=excluded, summary=summary)


def _add_check(
    checks: list[tuple[str, bool, str]], name: str, actual: Any, expected: Any
) -> None:
    checks.append((name, actual == expected, f"actual={actual}, expected={expected}"))


def reconciliation_checks(tables: dict[str, pd.DataFrame]) -> list[tuple[str, bool, str]]:
    """Verify processed tables reconcile with Phase 1A and with each other."""
    checks: list[tuple[str, bool, str]] = []
    daily = tables["daily_trip_counts.csv"]
    hourly = tables["hourly_trip_counts.csv"]
    weekday = tables["weekday_trip_counts.csv"]
    weekday_hour = tables["weekday_hour_trip_counts.csv"]
    summary = tables["weekday_weekend_summary.csv"]
    rider = tables["rider_type_summary.csv"]
    duration = tables["duration_summary.csv"]
    departures = tables["station_departures.csv"]
    arrivals = tables["station_arrivals.csv"]
    imbalance = tables["station_imbalance.csv"]
    peak = tables["station_peak_flows.csv"]
    mapping = tables["station_id_mapping.csv"]

    total = int(round(float(duration["total_trips"].iloc[0])))
    _add_check(checks, "duration summary total trips equals 469,832", total, EXPECTED_TOTAL_TRIPS)
    duration_parts = sum(
        int(round(float(duration[column].iloc[0])))
        for column in (
            "valid_duration_trips",
            "negative_duration_trips",
            "zero_duration_trips",
            "long_duration_over_24h_trips",
            "missing_or_unparseable_duration_trips",
        )
    )
    _add_check(checks, "duration classes sum to total trips", duration_parts, total)

    _add_check(checks, "daily table has 30 dates", len(daily), 30)
    _add_check(checks, "daily trip sum equals total trips", int(round(daily["trips"].sum())), total)
    expected_dates = [f"2026-11-{day:02d}" for day in range(1, 31)]
    _add_check(
        checks,
        "daily dates cover 2026-11-01 to 2026-11-30",
        sorted(daily["date"].astype(str).tolist()),
        expected_dates,
    )
    _add_check(checks, "daily weekday names are valid", set(daily["weekday"].astype(str)) <= set(WEEKDAYS), True)

    _add_check(checks, "hourly table covers all 24 hours", sorted(int(hour) for hour in hourly["hour"]), HOURS)
    _add_check(checks, "hourly departures sum equals total trips", int(round(hourly["departures"].sum())), total)
    _add_check(checks, "hourly arrivals sum equals total trips", int(round(hourly["arrivals"].sum())), total)

    _add_check(checks, "weekday table has 7 rows in logical order", weekday["weekday"].astype(str).tolist(), WEEKDAYS)
    _add_check(checks, "weekday trips sum equals total trips", int(round(weekday["trips"].sum())), total)
    _add_check(checks, "weekday observed days sum to 30", int(round(weekday["days_with_trips"].sum())), 30)

    _add_check(checks, "weekday-hour table has 168 rows", len(weekday_hour), 168)
    grid_ok = (
        set(weekday_hour["weekday"].astype(str)) == set(WEEKDAYS)
        and sorted(int(hour) for hour in weekday_hour["hour"].unique()) == HOURS
        and len(weekday_hour) == 7 * 24
        and not weekday_hour.duplicated(["weekday", "hour"]).any()
    )
    _add_check(checks, "weekday-hour grid is complete (7 weekdays x 24 hours)", bool(grid_ok), True)
    _add_check(checks, "weekday-hour departures sum equals total trips", int(round(weekday_hour["departures"].sum())), total)
    weekend_flags = weekday_hour["weekday"].astype(str).map(lambda name: name in WEEKEND_DAYS)
    _add_check(
        checks,
        "weekday-hour is_weekend flag matches weekday names",
        bool((weekday_hour["is_weekend"] == weekend_flags).all()),
        True,
    )

    _add_check(checks, "weekday/weekend summary has Weekday and Weekend rows", sorted(summary["day_type"].astype(str)), ["Weekday", "Weekend"])
    _add_check(checks, "weekday/weekend trips sum equals total trips", int(round(summary["trips"].sum())), total)
    _add_check(checks, "weekday/weekend days sum to 30", int(round(summary["days"].sum())), 30)
    for period_name, window_hours, column in (
        ("morning", MORNING_HOURS, "morning_peak_departures_0700_0959"),
        ("midday", MIDDAY_HOURS, "midday_departures_1000_1559"),
        ("evening", EVENING_HOURS, "evening_peak_departures_1600_1859"),
    ):
        window = weekday_hour[weekday_hour["hour"].isin(window_hours)]
        computed = {
            "Weekday": int(round(window.loc[~window["is_weekend"], "departures"].sum())),
            "Weekend": int(round(window.loc[window["is_weekend"], "departures"].sum())),
        }
        expected_counts = {
            label: int(round(float(summary.loc[summary["day_type"] == label, column].iloc[0])))
            for label in ("Weekday", "Weekend")
        }
        _add_check(
            checks,
            f"{period_name} window departures match weekday-hour table",
            computed,
            expected_counts,
        )

    for segment_type in ("rideable_type", "member_casual"):
        _add_check(
            checks,
            f"{segment_type} summary trips sum to total trips",
            int(round(rider.loc[rider["segment_type"] == segment_type, "trips"].sum())),
            total,
        )

    _add_check(checks, "station departures sum equals 398,756", int(round(departures["departures"].sum())), EXPECTED_IDENTIFIED_DEPARTURES)
    _add_check(checks, "station arrivals sum equals 394,844", int(round(arrivals["arrivals"].sum())), EXPECTED_IDENTIFIED_ARRIVALS)
    _add_check(checks, "mapping departure legs sum equals 398,756", int(round(mapping["departure_legs"].sum())), EXPECTED_IDENTIFIED_DEPARTURES)
    _add_check(checks, "mapping arrival legs sum equals 394,844", int(round(mapping["arrival_legs"].sum())), EXPECTED_IDENTIFIED_ARRIVALS)
    _add_check(checks, "mapping total legs equal departures plus arrivals", int(round(mapping["total_legs"].sum())), EXPECTED_IDENTIFIED_DEPARTURES + EXPECTED_IDENTIFIED_ARRIVALS)
    _add_check(checks, "station imbalance departures equal station departures", int(round(imbalance["departures"].sum())), EXPECTED_IDENTIFIED_DEPARTURES)
    _add_check(checks, "station imbalance arrivals equal station arrivals", int(round(imbalance["arrivals"].sum())), EXPECTED_IDENTIFIED_ARRIVALS)
    _add_check(
        checks,
        "station/mapping row counts are 669/669/670/670/670",
        (len(departures), len(arrivals), len(imbalance), len(mapping), len(peak)),
        (669, 669, 670, 670, 670),
    )
    _add_check(checks, "mapping matched station count equals 633", int((mapping["mapping_status"] == "matched").sum()), EXPECTED_MATCHED_STATIONS)
    _add_check(checks, "mapping unmatched station count equals 37", int((mapping["mapping_status"] == "unmatched").sum()), EXPECTED_UNMATCHED_STATIONS)
    _add_check(checks, "mapping ambiguous station count equals 0", int((mapping["mapping_status"] == "ambiguous").sum()), 0)

    top_dep = departures.sort_values("rank", kind="mergesort").iloc[0]
    top_arr = arrivals.sort_values("rank", kind="mergesort").iloc[0]
    _add_check(
        checks,
        "top departure station is SF-J29 with 4,388 departures",
        (str(top_dep["station_id"]), int(round(float(top_dep["departures"])))),
        ("SF-J29", 4388),
    )
    _add_check(
        checks,
        "top arrival station is SF-J29 with 4,707 arrivals",
        (str(top_arr["station_id"]), int(round(float(top_arr["arrivals"])))),
        ("SF-J29", 4707),
    )
    dep20 = departures[departures["rank"].between(1, TOP_N_STATIONS)].sort_values("rank", kind="mergesort")
    arr20 = arrivals[arrivals["rank"].between(1, TOP_N_STATIONS)].sort_values("rank", kind="mergesort")
    _add_check(checks, "top 20 departure ranks are 1..20", dep20["rank"].astype(int).tolist(), list(range(1, TOP_N_STATIONS + 1)))
    _add_check(checks, "top 20 arrival ranks are 1..20", arr20["rank"].astype(int).tolist(), list(range(1, TOP_N_STATIONS + 1)))
    _add_check(checks, "top 20 departure counts are nonincreasing", bool(dep20["departures"].is_monotonic_decreasing), True)
    _add_check(checks, "top 20 arrival counts are nonincreasing", bool(arr20["arrivals"].is_monotonic_decreasing), True)
    return checks


def geographic_checks(geo: GeographicDemandData) -> list[tuple[str, bool, str]]:
    """Verify geographic matching, coordinate validity, and documented exclusions."""
    checks: list[tuple[str, bool, str]] = []
    summary = geo.summary
    mapped = geo.mapped
    excluded = geo.excluded

    _add_check(checks, "mapped plus excluded equals 670 historical station IDs", summary["mapped_stations"] + summary["excluded_stations"], EXPECTED_STATION_IDS)
    _add_check(checks, "mapped station count equals 633", summary["mapped_stations"], EXPECTED_MATCHED_STATIONS)
    _add_check(checks, "excluded station count equals 37", summary["excluded_stations"], EXPECTED_UNMATCHED_STATIONS)
    _add_check(checks, "all identified departure legs equal 398,756", summary["all_ident_departure_legs"], EXPECTED_IDENTIFIED_DEPARTURES)
    _add_check(checks, "all identified arrival legs equal 394,844", summary["all_ident_arrival_legs"], EXPECTED_IDENTIFIED_ARRIVALS)
    _add_check(checks, "mapped plus excluded departure legs equal all departures", summary["plotted_departure_legs"] + summary["excluded_departure_legs"], summary["all_ident_departure_legs"])
    _add_check(checks, "mapped plus excluded arrival legs equal all arrivals", summary["plotted_arrival_legs"] + summary["excluded_arrival_legs"], summary["all_ident_arrival_legs"])
    _add_check(checks, "mapped plus excluded total legs equal all identified legs", summary["plotted_total_legs"] + summary["excluded_total_legs"], summary["all_ident_total_legs"])
    _add_check(checks, "mapped departure legs equal 394,824", summary["plotted_departure_legs"], EXPECTED_MAPPED_DEPARTURE_LEGS)
    _add_check(checks, "mapped arrival legs equal 390,716", summary["plotted_arrival_legs"], EXPECTED_MAPPED_ARRIVAL_LEGS)
    _add_check(checks, "excluded station legs equal 8,060", summary["excluded_total_legs"], EXPECTED_EXCLUDED_LEGS)
    _add_check(checks, "mapped and excluded station IDs are disjoint", not bool(set(mapped["station_id"]) & set(excluded["station_id"])), True)
    _add_check(checks, "all mapped station IDs are unique", int(mapped["station_id"].nunique()) == len(mapped), True)
    if len(mapped):
        coords_valid = bool(
            mapped["gbbs_lat"].notna().all()
            and mapped["gbbs_lon"].notna().all()
            and mapped["gbbs_lat"].between(37.0, 39.0).all()
            and mapped["gbbs_lon"].between(-123.0, -121.0).all()
        )
    else:
        coords_valid = False
    _add_check(checks, "all mapped coordinates are valid Bay Area coordinates", coords_valid, True)
    _add_check(checks, "GBFS metadata has zero invalid coordinate rows", summary["gbbs_invalid_coordinate_stations_count"], 0)
    _add_check(checks, "GBFS metadata has zero duplicate short_name values", summary["gbbs_duplicate_short_names_count"], 0)
    _add_check(checks, "GBFS metadata has zero duplicate station_id values", summary["gbbs_duplicate_station_ids_count"], 0)
    _add_check(checks, "GBFS short_name present plus missing equals total stations", summary["gbbs_short_name_present"] + summary["gbbs_short_name_missing"], summary["gbbs_stations_total"])
    _add_check(checks, "Phase 1A exact matches agree with current metadata", summary["phase1a_matches_consistent"], True)
    _add_check(checks, "all excluded stations have a documented reason", bool(excluded["exclusion_reason"].str.strip().ne("").all()) if len(excluded) else False, True)
    _add_check(checks, "station metadata retrieval timestamp is recorded", bool(summary["provenance"]["retrieved_at_utc"].strip()), True)
    return checks


def print_checks(checks: Sequence[tuple[str, bool, str]]) -> None:
    print("RECONCILIATION CHECKS")
    for name, passed, detail in checks:
        print(f"  [{'PASS' if passed else 'FAIL'}] {name} ({detail})")


def build_daily_figure(daily: pd.DataFrame) -> go.Figure:
    """Visualization A: daily trip volume for November 2026."""
    data = daily.sort_values("date", kind="mergesort").reset_index(drop=True)
    total = int(round(float(data["trips"].sum())))
    busiest = data.sort_values(["trips", "date"], ascending=[False, True], kind="mergesort").iloc[0]
    least = data.sort_values(["trips", "date"], ascending=[True, True], kind="mergesort").iloc[0]
    dates = pd.to_datetime(data["date"]).tolist()
    colors = []
    hover_texts = []
    for row in data.itertuples(index=False):
        if row.date == busiest["date"]:
            colors.append(AMBER)
        elif row.date == least["date"]:
            colors.append(RED)
        else:
            colors.append(BLUE)
        hover_texts.append(
            f"<b>{html.escape(str(row.date))} ({html.escape(str(row.weekday))})</b><br>"
            f"Trips started: {_format_int(row.trips)}<br>"
            f"Share of November trips: {float(row.share_of_trips_pct):.2f}%"
        )
    fig = go.Figure(
        go.Bar(
            x=dates,
            y=data["trips"],
            marker_color=colors,
            marker_line_width=0,
            name="Daily trips",
            hovertext=hover_texts,
            hovertemplate="%{hovertext}<extra></extra>",
        )
    )
    busiest_label = _format_date_label(str(busiest["date"]), str(busiest["weekday"]))
    least_label = _format_date_label(str(least["date"]), str(least["weekday"]))
    fig.add_annotation(
        x=pd.Timestamp(busiest["date"]),
        y=float(busiest["trips"]),
        yshift=14,
        text=f"Busiest: {busiest_label}<br>{_format_int(busiest['trips'])} trips",
        showarrow=False,
        font={"size": 11, "color": AMBER},
        align="center",
    )
    fig.add_annotation(
        x=pd.Timestamp(least["date"]),
        y=float(least["trips"]),
        yshift=14,
        text=f"Least busy: {least_label}<br>{_format_int(least['trips'])} trips",
        showarrow=False,
        font={"size": 11, "color": RED},
        align="center",
    )
    _style_figure(
        fig,
        "Daily Trip Volume — November 2026",
        f"Trips started per local calendar day (30 days; total {_format_int(total)}). "
        f"Busiest: {busiest_label} ({_format_int(busiest['trips'])}); "
        f"least busy: {least_label} ({_format_int(least['trips'])}).",
        height=580,
        margin={"l": 72, "r": 30, "t": 112, "b": 65},
        showlegend=False,
    )
    fig.update_xaxes(
        title_text="Date (November 2026)",
        type="date",
        tickformat="%b %d",
        nticks=16,
        gridcolor=GRID,
        showgrid=False,
    )
    fig.update_yaxes(
        title_text="Number of trips",
        rangemode="tozero",
        range=[0, float(data["trips"].max()) * 1.20],
        gridcolor=GRID,
    )
    return fig


def build_hourly_figure(hourly: pd.DataFrame) -> go.Figure:
    """Visualization B: hourly departures and arrivals for all 24 hours."""
    data = hourly.sort_values("hour", kind="mergesort").reset_index(drop=True)
    hours = [int(round(float(value))) for value in data["hour"]]
    peak_departures = data.sort_values(["departures", "hour"], ascending=[False, True], kind="mergesort").iloc[0]
    peak_arrivals = data.sort_values(["arrivals", "hour"], ascending=[False, True], kind="mergesort").iloc[0]
    fig = go.Figure()
    for column, label, color in (
        ("departures", "Departures", BLUE),
        ("arrivals", "Arrivals", ORANGE),
    ):
        hover_texts = []
        for row in data.itertuples(index=False):
            hour = int(round(float(row.hour)))
            value = float(getattr(row, column))
            share = float(row.departure_share_pct if column == "departures" else row.arrival_share_pct)
            kind = "Trips started" if column == "departures" else "Trips ended"
            hover_texts.append(
                f"<b>{hour:02d}:00–{hour + 1:02d}:00</b><br>"
                f"{label}: {_format_int(value)}<br>"
                f"{kind} in this hour (share of all trips: {share:.2f}%)"
            )
        fig.add_trace(
            go.Scatter(
                x=hours,
                y=data[column],
                mode="lines+markers",
                name=label,
                line={"color": color, "width": 3},
                marker={"color": color, "size": 7},
                hovertext=hover_texts,
                hovertemplate="%{hovertext}<extra></extra>",
            )
        )
    peak_hour = int(round(float(peak_departures["hour"])))
    y_max = float(max(data["departures"].max(), data["arrivals"].max()))
    fig.add_vline(x=peak_hour, line_dash="dot", line_color="#6b7280", line_width=1)
    fig.add_annotation(
        x=peak_hour,
        y=y_max * 1.06,
        text=f"Peak departure hour: {peak_hour:02d}:00",
        showarrow=False,
        font={"size": 11, "color": SLATE},
        xanchor="center",
    )
    _style_figure(
        fig,
        "Hourly Departures and Arrivals — November 2026",
        "All 24 local hours. Departures are counted by start hour; arrivals by end hour. "
        f"Peak departure hour: {peak_hour:02d}:00 ({_format_int(peak_departures['departures'])}); "
        f"peak arrival hour: {int(round(float(peak_arrivals['hour']))):02d}:00 ({_format_int(peak_arrivals['arrivals'])}).",
        height=600,
        margin={"l": 72, "r": 30, "t": 122, "b": 65},
        showlegend=True,
    )
    fig.update_xaxes(
        title_text="Hour of day (local time)",
        tickmode="array",
        tickvals=HOURS,
        ticktext=HOUR_TICKS,
        range=[-0.5, 23.5],
        gridcolor=GRID,
        tickfont={"size": 10},
    )
    fig.update_yaxes(
        title_text="Number of trips",
        rangemode="tozero",
        range=[0, y_max * 1.14],
        gridcolor=GRID,
    )
    fig.update_layout(hovermode="x unified")
    return fig


def build_weekday_hour_figure(weekday_hour: pd.DataFrame) -> go.Figure:
    """Visualization C: weekday x hour heatmap with Monday-to-Sunday order."""
    pivot = (
        weekday_hour.pivot(index="weekday", columns="hour", values="departures")
        .reindex(index=WEEKDAYS, columns=HOURS)
    )
    if pivot.isna().any().any():
        raise ValueError("Weekday-hour table does not form a complete 7 x 24 grid.")
    share_pivot = (
        weekday_hour.pivot(
            index="weekday", columns="hour", values="share_of_weekday_departures_pct"
        )
        .reindex(index=WEEKDAYS, columns=HOURS)
    )
    z = pivot.to_numpy(dtype=float)
    text = []
    for weekday in WEEKDAYS:
        row_texts = []
        for hour in HOURS:
            row_texts.append(
                f"<b>{weekday} · {hour:02d}:00–{hour + 1:02d}:00</b><br>"
                f"Departures: {_format_int(pivot.loc[weekday, hour])}<br>"
                f"Share of {weekday} departures: {float(share_pivot.loc[weekday, hour]):.2f}%"
            )
        text.append(row_texts)
    peak = weekday_hour.sort_values(
        ["departures", "weekday", "hour"], ascending=[False, True, True], kind="mergesort"
    ).iloc[0]
    peak_hour = int(round(float(peak["hour"])))
    peak_label = f"{peak['weekday']} {peak_hour:02d}:00–{peak_hour + 1:02d}:00"
    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=HOURS,
            y=WEEKDAYS,
            text=text,
            hovertemplate="%{text}<extra></extra>",
            colorscale="Viridis",
            zmin=0,
            xgap=1.2,
            ygap=1.2,
            colorbar={
                "title": {"text": "Departures<br>(trips started)", "side": "top"},
                "thickness": 16,
                "len": 0.82,
            },
        )
    )
    _style_figure(
        fig,
        "Trip Demand Heatmap by Weekday and Hour — November 2026",
        "Departures (trips started) for each weekday and local start hour, ordered Monday through Sunday. "
        f"Peak cell: {peak_label} ({_format_int(peak['departures'])} departures).",
        height=560,
        margin={"l": 88, "r": 35, "t": 122, "b": 70},
        showlegend=False,
    )
    fig.update_xaxes(
        title_text="Hour of day (start hour, local time)",
        tickmode="array",
        tickvals=HOURS,
        ticktext=HOUR_TICKS,
        range=[-0.5, 23.5],
        tickfont={"size": 10},
    )
    fig.update_yaxes(
        title_text="Weekday",
        autorange="reversed",
        categoryorder="array",
        categoryarray=WEEKDAYS,
        tickmode="array",
        tickvals=WEEKDAYS,
    )
    return fig


def _period_counts(summary_row: pd.Series) -> dict[str, float]:
    total = float(summary_row["trips"])
    morning = float(summary_row["morning_peak_departures_0700_0959"])
    midday = float(summary_row["midday_departures_1000_1559"])
    evening = float(summary_row["evening_peak_departures_1600_1859"])
    other = total - morning - midday - evening
    if min(morning, midday, evening, other) < 0 or abs(morning + midday + evening + other - total) > 0.01:
        raise ValueError("Weekday/weekend period counts are inconsistent with the trip total.")
    return {
        "Morning (07:00–09:59)": morning,
        "Midday (10:00–15:59)": midday,
        "Evening (16:00–18:59)": evening,
        "Other hours (19:00–06:59)": other,
    }


def build_weekday_weekend_figure(
    weekday_hour: pd.DataFrame, summary: pd.DataFrame
) -> go.Figure:
    """Visualization D: hourly weekday/weekend profiles and period shares."""
    summary_by_type = summary.set_index("day_type")
    if not {"Weekday", "Weekend"}.issubset(set(summary_by_type.index)):
        raise ValueError("Weekday/weekend summary must contain Weekday and Weekend rows.")
    days = {label: int(round(float(summary_by_type.loc[label, "days"]))) for label in ("Weekday", "Weekend")}
    colors = {"Weekday": BLUE, "Weekend": AMBER}
    fig = make_subplots(
        rows=1,
        cols=2,
        column_widths=[0.56, 0.44],
        horizontal_spacing=0.12,
        subplot_titles=("Hourly demand profile", "Trips by time period"),
        specs=[[{"type": "xy"}, {"type": "xy"}]],
    )
    for label, is_weekend in (("Weekday", False), ("Weekend", True)):
        subset = weekday_hour[weekday_hour["is_weekend"] == is_weekend]
        hourly = subset.groupby("hour")["departures"].sum().reindex(HOURS)
        if hourly.isna().any():
            raise ValueError(f"Missing hours in weekday-hour data for {label}.")
        days_count = days[label]
        average = hourly / days_count
        hover_texts = [
            f"<b>{label} — {hour:02d}:00–{hour + 1:02d}:00</b><br>"
            f"Average per day: {float(average.loc[hour]):,.1f} trips<br>"
            f"Total in hour: {_format_int(hourly.loc[hour])} trips over {days_count} days"
            for hour in HOURS
        ]
        fig.add_trace(
            go.Scatter(
                x=HOURS,
                y=average.tolist(),
                mode="lines+markers",
                name=label,
                legendgroup=label,
                line={"color": colors[label], "width": 3},
                marker={"color": colors[label], "size": 6},
                hovertext=hover_texts,
                hovertemplate="%{hovertext}<extra></extra>",
            ),
            row=1,
            col=1,
        )

    categories = [
        "Morning<br>07:00–09:59",
        "Midday<br>10:00–15:59",
        "Evening<br>16:00–18:59",
        "Other hours<br>19:00–06:59",
    ]
    bar_colors = {"Weekday": BLUE, "Weekend": AMBER}
    max_share = 0.0
    for label, is_weekend in (("Weekday", False), ("Weekend", True)):
        row = summary_by_type.loc[label]
        total = float(row["trips"])
        counts = _period_counts(row)
        shares = [100.0 * value / total for value in counts.values()]
        max_share = max(max_share, max(shares))
        hover_texts = []
        for period_name, count, share in zip(counts.keys(), counts.values(), shares):
            hover_texts.append(
                f"<b>{label} — {html.escape(period_name)}</b><br>"
                f"Trips: {_format_int(count)}<br>"
                f"Share of {label.lower()} trips: {share:.2f}%<br>"
                f"Average per observed {label.lower()} day: {float(count) / days[label]:,.1f}"
            )
        fig.add_trace(
            go.Bar(
                x=categories,
                y=shares,
                name=label,
                legendgroup=label,
                showlegend=False,
                marker_color=bar_colors[label],
                text=[f"{share:.2f}%" for share in shares],
                textposition="outside",
                cliponaxis=False,
                hovertext=hover_texts,
                hovertemplate="%{hovertext}<extra></extra>",
            ),
            row=1,
            col=2,
        )

    _style_figure(
        fig,
        "Weekday vs Weekend Demand — November 2026",
        "Average trips started per observed day by local hour (left) and share of day-type trips by period (right). "
        "21 weekdays and 9 weekend days; each period-share set includes Other hours and sums to 100%.",
        height=640,
        margin={"l": 72, "r": 35, "t": 128, "b": 78},
        showlegend=True,
    )
    fig.update_layout(barmode="group", bargap=0.18, bargroupgap=0.06)
    fig.update_xaxes(
        title_text="Hour of day (local time)",
        tickmode="array",
        tickvals=HOURS,
        ticktext=HOUR_TICKS,
        range=[-0.5, 23.5],
        gridcolor=GRID,
        tickfont={"size": 10},
        row=1,
        col=1,
    )
    fig.update_yaxes(
        title_text="Average trips started per day",
        rangemode="tozero",
        gridcolor=GRID,
        row=1,
        col=1,
    )
    fig.update_xaxes(title_text="Time period", row=1, col=2)
    fig.update_yaxes(
        title_text="Share of day-type trips (%)",
        ticksuffix="%",
        rangemode="tozero",
        range=[0, max_share * 1.24],
        gridcolor=GRID,
        row=1,
        col=2,
    )
    return fig


def build_top_station_figure(
    stations: pd.DataFrame, metric: str = "departures", top_n: int = TOP_N_STATIONS
) -> go.Figure:
    """Visualization E: horizontal bar chart of the top 20 stations by one metric."""
    if metric not in ("departures", "arrivals"):
        raise ValueError(f"Unknown station metric: {metric}")
    label = "Departures" if metric == "departures" else "Arrivals"
    noun = "trips started" if metric == "departures" else "trips ended"
    share_column = f"share_of_identified_{metric}_pct"
    ranked = stations.sort_values("rank", kind="mergesort")
    top = ranked[ranked["rank"].between(1, top_n)].copy()
    if len(top) != top_n:
        raise ValueError(f"Expected {top_n} ranked rows for {metric}, found {len(top)}.")
    if top["rank"].astype(int).tolist() != list(range(1, top_n + 1)):
        raise ValueError(f"Ranks for {metric} are not 1..{top_n}.")
    if not top[metric].is_monotonic_decreasing:
        raise ValueError(f"Top {top_n} {metric} counts are not in nonincreasing rank order.")
    total = int(round(float(stations[metric].sum())))
    display = top.iloc[::-1]
    y_labels = []
    hover_texts = []
    for row in display.itertuples(index=False):
        rank = int(round(float(row.rank)))
        station_name = str(row.station_name).strip() or str(row.station_id)
        count = float(getattr(row, metric))
        share = float(getattr(row, share_column))
        y_labels.append(f"{rank}. {station_name}")
        hover_texts.append(
            f"<b>Rank {rank}: {html.escape(station_name)}</b><br>"
            f"Station ID: {html.escape(str(row.station_id))}<br>"
            f"{label}: {_format_int(count)}<br>"
            f"Share of identified {metric}: {share:.2f}%"
        )
    color = BLUE if metric == "departures" else ORANGE
    top_row = top.iloc[0]
    top_name = str(top_row["station_name"]).strip() or str(top_row["station_id"])
    fig = go.Figure(
        go.Bar(
            x=[float(value) for value in display[metric]],
            y=y_labels,
            orientation="h",
            marker_color=color,
            marker_line_width=0,
            text=[_format_int(value) for value in display[metric]],
            textposition="outside",
            cliponaxis=False,
            name=label,
            hovertext=hover_texts,
            hovertemplate="%{hovertext}<extra></extra>",
        )
    )
    _style_figure(
        fig,
        f"Top 20 Stations by {label} — November 2026",
        f"Ranked by {noun} at the station (identified {metric} legs: {_format_int(total)}). "
        f"Rank 1: {top_row['station_id']} — {top_name} ({_format_int(top_row[metric])}). "
        "Historical station names; station ID and share on hover.",
        height=700,
        margin={"l": 395, "r": 78, "t": 122, "b": 65},
        showlegend=False,
    )
    fig.update_xaxes(
        title_text=f"{label} ({noun})",
        rangemode="tozero",
        range=[0, float(top[metric].max()) * 1.16],
        gridcolor=GRID,
    )
    fig.update_yaxes(title_text="Station (historical name; rank)", tickfont={"size": 11})
    fig.update_layout(bargap=0.22)
    return fig


def _map_view(lats: Sequence[float], lons: Sequence[float]) -> tuple[float, float, float]:
    if not lats or not lons:
        raise ValueError("No mapped station coordinates are available for the map.")
    min_lat, max_lat = min(lats), max(lats)
    min_lon, max_lon = min(lons), max(lons)
    center_lat = (min_lat + max_lat) / 2.0
    center_lon = (min_lon + max_lon) / 2.0
    lat_span = max((max_lat - min_lat) * 1.18, 0.02)
    lon_span = max((max_lon - min_lon) * 1.18, 0.02)
    cos_lat = max(math.cos(math.radians(center_lat)), 0.15)
    zoom_lon = math.log2((0.9 * 1100 * 360) / (512 * lon_span))
    zoom_lat = math.log2((0.9 * 560 * 360 * cos_lat) / (512 * lat_span))
    zoom = max(1.0, min(13.0, min(zoom_lon, zoom_lat)))
    return round(center_lat, 5), round(center_lon, 5), round(zoom, 2)


def _marker_sizes(values: Sequence[float]) -> list[float]:
    max_value = max(values) if values else 1.0
    if max_value <= 0:
        max_value = 1.0
    return [7.0 + 21.0 * math.sqrt(max(value, 0.0) / max_value) for value in values]


def build_geographic_figure(geo: GeographicDemandData) -> go.Figure:
    """Visualization F: interactive map with departure/arrival view buttons."""
    mapped = geo.mapped
    if mapped.empty:
        raise ValueError("No historical stations have exact GBFS coordinate matches.")
    lats = [float(value) for value in mapped["gbbs_lat"]]
    lons = [float(value) for value in mapped["gbbs_lon"]]
    fig = go.Figure()
    for metric, label, colorscale, visible in (
        ("departure_legs", "Departures", "Blues", True),
        ("arrival_legs", "Arrivals", "Oranges", False),
    ):
        values = [float(value) for value in mapped[metric]]
        max_value = max(values) if values else 1.0
        colors = [float(value) for value in mapped[metric]]
        hover_texts = []
        for row in mapped.itertuples(index=False):
            value = float(getattr(row, metric))
            hover_texts.append(
                f"<b>{html.escape(str(row.station_name))}</b><br>"
                f"Historical station ID: {html.escape(str(row.station_id))}<br>"
                f"GBFS short_name: {html.escape(str(row.gbbs_short_name))}<br>"
                f"GBFS station_id: {html.escape(str(row.gbbs_station_id))}<br>"
                f"GBFS name: {html.escape(str(row.gbbs_name))}<br>"
                f"Displayed metric: {label} ({_format_int(value)} trips)<br>"
                f"Departures: {_format_int(row.departure_legs)}<br>"
                f"Arrivals: {_format_int(row.arrival_legs)}<br>"
                f"Total tagged legs: {_format_int(row.total_legs)}"
            )
        fig.add_trace(
            go.Scattermap(
                name=label,
                lat=lats,
                lon=lons,
                mode="markers",
                visible=visible,
                marker={
                    "size": _marker_sizes(values),
                    "color": colors,
                    "colorscale": colorscale,
                    "cmin": 0,
                    "cmax": max_value,
                    "showscale": True,
                    "opacity": 0.88,
                    "colorbar": {
                        "title": {
                            "text": f"{label}<br>(tagged trips)",
                            "side": "top",
                            "font": {"color": "#111827", "size": 12},
                        },
                        "thickness": 16,
                        "len": 0.65,
                        "x": 0.99,
                        "y": 0.5,
                        "bgcolor": "rgba(255,255,255,0.92)",
                        "outlinewidth": 0,
                        "tickfont": {"color": "#111827", "size": 11},
                    },
                },
                text=hover_texts,
                hovertemplate="%{text}<extra></extra>",
            )
        )
    center_lat, center_lon, zoom = _map_view(lats, lons)
    fig.update_layout(
        map={
            "style": "open-street-map",
            "center": {"lat": center_lat, "lon": center_lon},
            "zoom": zoom,
        },
        height=740,
        margin={"l": 0, "r": 0, "t": 64, "b": 0},
        showlegend=False,
        font={"family": FONT_FAMILY, "color": "#111827", "size": 12},
        hoverlabel={"bgcolor": "#ffffff", "font": {"color": "#111827", "size": 12}},
        uirevision="bay-wheels-geographic-demand",
        updatemenus=[
            {
                "type": "buttons",
                "direction": "right",
                "active": 0,
                "buttons": [
                    {
                        "label": "Show departures",
                        "method": "update",
                        "args": [{"visible": [True, False]}],
                    },
                    {
                        "label": "Show arrivals",
                        "method": "update",
                        "args": [{"visible": [False, True]}],
                    },
                ],
                "x": 0.01,
                "y": 1.02,
                "xanchor": "left",
                "yanchor": "bottom",
                "bgcolor": "#ffffff",
                "bordercolor": "#d1d5db",
                "borderwidth": 1,
                "font": {"size": 12},
                "pad": {"r": 4, "t": 4},
            }
        ],
    )
    return fig


def _excluded_table_html(excluded: pd.DataFrame) -> str:
    if excluded.empty:
        return "<p>No stations were excluded.</p>"
    rows = []
    for row in excluded.itertuples(index=False):
        rows.append(
            "<tr>"
            f"<td><code>{html.escape(str(row.station_id))}</code></td>"
            f"<td>{html.escape(str(row.historical_names))}</td>"
            f"<td class='num'>{_format_int(row.departure_legs)}</td>"
            f"<td class='num'>{_format_int(row.arrival_legs)}</td>"
            f"<td class='num'>{_format_int(row.total_legs)}</td>"
            f"<td>{html.escape(str(row.exclusion_reason))}</td>"
            "</tr>"
        )
    return (
        "<div class='table-wrap'><table>"
        "<thead><tr><th>Historical station ID</th><th>Historical station name(s)</th>"
        "<th class='num'>Departure legs</th><th class='num'>Arrival legs</th>"
        "<th class='num'>Total tagged legs</th><th>Exclusion reason</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def build_geographic_html(fig: go.Figure, geo: GeographicDemandData) -> str:
    """Wrap the Plotly map with mapping coverage and the full excluded-station table."""
    summary = geo.summary
    provenance = summary["provenance"]
    plot_html = fig.to_html(
        full_html=False,
        include_plotlyjs=True,
        div_id="geographic-station-demand",
        config=PLOTLY_CONFIG,
    )
    excluded_table = _excluded_table_html(geo.excluded)
    excluded_count = summary["excluded_stations"]
    cards = [
        (
            "Mapped stations",
            f"{_format_int(summary['mapped_stations'])} / {_format_int(summary['historical_stations_total'])}",
            f"{summary['mapped_pct_of_stations']:.2f}% of historical station IDs",
        ),
        (
            "Identified legs plotted",
            f"{_format_int(summary['plotted_total_legs'])} / {_format_int(summary['all_ident_total_legs'])}",
            f"{summary['covered_total_pct']:.2f}% of identified station legs",
        ),
        (
            "Unmatched stations excluded",
            f"{_format_int(excluded_count)}",
            f"{_format_int(summary['excluded_total_legs'])} tagged legs ({summary['excluded_virtual_ids']} virtual, {summary['excluded_other_ids']} other)",
        ),
        (
            "Coordinate check",
            f"{_format_int(summary['mapped_stations'])} / {_format_int(summary['mapped_stations'])}",
            f"all mapped coordinates valid; GBFS stations: {_format_int(summary['gbbs_stations_total'])}",
        ),
    ]
    cards_html = "".join(
        f"<div class='card'><div class='card-label'>{html.escape(label)}</div>"
        f"<div class='card-value'>{html.escape(value)}</div>"
        f"<div class='card-detail'>{html.escape(detail)}</div></div>"
        for label, value, detail in cards
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Geographic Station Demand — November 2026</title>
<style>
  :root {{ color-scheme: light; }}
  body {{ margin: 0; background: #f8fafc; color: #111827; font-family: {FONT_FAMILY}; line-height: 1.45; }}
  main {{ max-width: 1280px; margin: 0 auto; padding: 24px 22px 40px; }}
  h1 {{ margin: 0 0 6px; font-size: 28px; line-height: 1.2; }}
  h2 {{ margin: 26px 0 10px; font-size: 17px; }}
  p {{ margin: 6px 0; }}
  .subtitle {{ color: #374151; max-width: 980px; }}
  .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(215px, 1fr)); gap: 12px; margin: 18px 0 14px; }}
  .card {{ background: #ffffff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 12px 14px; }}
  .card-label {{ color: #4b5563; font-size: 12px; text-transform: uppercase; letter-spacing: .03em; }}
  .card-value {{ font-size: 24px; font-weight: 700; margin: 4px 0 2px; }}
  .card-detail {{ color: #4b5563; font-size: 12px; }}
  .plot-wrap {{ background: #ffffff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 8px; }}
  .note {{ background: #ffffff; border-left: 4px solid {BLUE}; padding: 12px 16px; margin: 14px 0; border-radius: 4px; }}
  .note.warn {{ border-left-color: {AMBER}; }}
  ul {{ margin: 8px 0 8px 20px; padding: 0; }}
  li {{ margin: 4px 0; }}
  details {{ margin-top: 14px; background: #ffffff; border: 1px solid #e5e7eb; border-radius: 6px; padding: 10px 14px; }}
  summary {{ cursor: pointer; font-weight: 600; }}
  .table-wrap {{ overflow-x: auto; margin-top: 10px; }}
  table {{ border-collapse: collapse; width: 100%; font-size: 12px; }}
  th, td {{ border-bottom: 1px solid #e5e7eb; padding: 6px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #f1f5f9; font-weight: 600; }}
  .num {{ text-align: right; white-space: nowrap; }}
  code {{ font-family: Consolas, "Courier New", monospace; font-size: 11px; }}
  footer {{ margin-top: 22px; color: #4b5563; font-size: 12px; border-top: 1px solid #e5e7eb; padding-top: 12px; }}
</style>
</head>
<body>
<main>
  <h1>Geographic Station Demand — November 2026</h1>
  <p class="subtitle">Historical Bay Wheels trip demand shown at current GBFS station coordinates. Exact matching only: a historical station ID must equal a live GBFS <code>short_name</code>. Marker size and color show the selected demand metric; use <b>Show departures</b> and <b>Show arrivals</b> above the map to switch views.</p>
  <section class="cards">{cards_html}</section>
  <div class="plot-wrap">{plot_html}</div>
  <div class="note">
    <ul>
      <li><b>Exact matching only:</b> historical station ID == GBFS <code>short_name</code>. No fuzzy, geographic, or <code>station_id</code>-based matching is used. Historical station IDs and GBFS identifiers are kept separate in the data and hover text.</li>
      <li><b>Demand magnitude:</b> marker color uses a linear scale from 0 to the metric maximum; marker size uses a square-root scale. Every marker is a mapped historical station with a current GBFS coordinate. Thicker/larger and darker markers mean more tagged trips.</li>
      <li><b>Coverage:</b> mapped stations cover {_format_int(summary['plotted_departure_legs'])} departure legs ({summary['covered_departure_pct']:.2f}% of {_format_int(summary['all_ident_departure_legs'])} identified departure legs) and {_format_int(summary['plotted_arrival_legs'])} arrival legs ({summary['covered_arrival_pct']:.2f}% of {_format_int(summary['all_ident_arrival_legs'])} identified arrival legs).</li>
      <li><b>Not inventory:</b> counts are station-tagged trip starts and ends. Arrivals minus departures is not a bicycle or dock inventory change.</li>
      <li><b>Input coverage note:</b> across all 469,832 trips, 71,076 origins (15.13%) and 74,988 destinations (15.96%) have no station ID in the historical data. Untagged trips are not plotted; they remain in the overall time-based tables.</li>
      <li><b>GBFS metadata:</b> {_format_int(summary['gbbs_stations_total'])} live stations, {_format_int(summary['gbbs_short_name_present'])} with a non-empty <code>short_name</code>, {_format_int(summary['gbbs_short_name_missing'])} without; {summary['gbbs_duplicate_short_names_count']} duplicate <code>short_name</code> values; {summary['gbbs_invalid_coordinate_stations_count']} invalid live coordinate rows. All {_format_int(summary['mapped_stations'])} mapped stations have valid coordinates.</li>
    </ul>
  </div>
  <details>
    <summary>Excluded unmatched stations ({excluded_count}) — click to view the full list</summary>
    <p>These historical station IDs have no exact current GBFS <code>short_name</code> match (or usable coordinates) and are excluded from the map. No coordinates are guessed. They remain in the Phase 1A tables.</p>
    {excluded_table}
  </details>
  <h2>Mapping summary</h2>
  <p>Map inputs: <code>data/processed/station_id_mapping.csv</code> (leg counts and historical IDs), <code>data/processed/station_imbalance.csv</code> (historical station names), and the saved GBFS <code>station_information</code> snapshot at <code>data/processed/{METADATA_FILENAME}</code>.</p>
  <footer>
    <p>Station coordinates: Bay Wheels GBFS <code>station_information</code> via the discovery document <code>{html.escape(provenance['discovery_url'])}</code> → <code>{html.escape(provenance['info_url'])}</code> (feed version {html.escape(provenance['info_version'])}; feed <code>last_updated</code> {html.escape(provenance['info_last_updated_utc'])}). Metadata retrieved {html.escape(_display_utc(provenance['retrieved_at_utc']))}. Trip counts are from the Phase 1A processed tables for November 2026 (469,832 trips).</p>
  </footer>
</main>
</body>
</html>
"""


FIGURE_FILENAMES = (
    "daily_trip_volume.html",
    "hourly_arrivals_departures.html",
    "weekday_hour_heatmap.html",
    "weekday_vs_weekend.html",
    "top_departure_stations.html",
    "top_arrival_stations.html",
    "geographic_station_demand.html",
)


def build_all_figures(
    tables: dict[str, pd.DataFrame], geo: GeographicDemandData
) -> dict[str, go.Figure]:
    return {
        "daily_trip_volume.html": build_daily_figure(tables["daily_trip_counts.csv"]),
        "hourly_arrivals_departures.html": build_hourly_figure(
            tables["hourly_trip_counts.csv"]
        ),
        "weekday_hour_heatmap.html": build_weekday_hour_figure(
            tables["weekday_hour_trip_counts.csv"]
        ),
        "weekday_vs_weekend.html": build_weekday_weekend_figure(
            tables["weekday_hour_trip_counts.csv"],
            tables["weekday_weekend_summary.csv"],
        ),
        "top_departure_stations.html": build_top_station_figure(
            tables["station_departures.csv"], "departures"
        ),
        "top_arrival_stations.html": build_top_station_figure(
            tables["station_arrivals.csv"], "arrivals"
        ),
        "geographic_station_demand.html": build_geographic_figure(geo),
    }


def write_figures(
    tables: dict[str, pd.DataFrame],
    geo: GeographicDemandData,
    figures_dir: Path,
) -> dict[str, Path]:
    """Build all seven interactive HTML files and write self-contained output."""
    figures = build_all_figures(tables, geo)
    figures_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    for filename in FIGURE_FILENAMES:
        path = figures_dir / filename
        if filename == "geographic_station_demand.html":
            content = build_geographic_html(figures[filename], geo)
        else:
            div_id = filename.removesuffix(".html").replace("_", "-")
            content = figures[filename].to_html(
                full_html=True,
                include_plotlyjs=True,
                div_id=div_id,
                config=PLOTLY_CONFIG,
            )
        path.write_text(content, encoding="utf-8", newline="\n")
        written[filename] = path
    return written


def print_summary(
    processed_dir: Path,
    figures_dir: Path,
    metadata_path: Path,
    provenance: dict[str, str],
    geo: GeographicDemandData,
    checks: Sequence[tuple[str, bool, str]],
    written: dict[str, Path],
    run_time: datetime,
) -> None:
    summary = geo.summary
    print("=" * 78)
    print("PHASE 1B HISTORICAL DEMAND VISUALIZATIONS")
    print("=" * 78)
    print(f"Run time (UTC): {run_time.isoformat()}")
    print(f"Processed tables: {processed_dir}")
    print(f"Station metadata snapshot: {metadata_path}")
    print(f"GBFS metadata retrieved at: {provenance['retrieved_at_utc']}")
    print(f"GBFS station_information URL: {provenance['info_url']}")
    print(
        f"GBFS feed version: {provenance['info_version']}; "
        f"last_updated: {provenance['info_last_updated_utc']}"
    )
    print(f"Figures directory: {figures_dir}")
    print(
        "Geographic coverage: "
        f"mapped {summary['mapped_stations']}/{summary['historical_stations_total']} stations "
        f"({summary['mapped_pct_of_stations']:.2f}%); excluded {summary['excluded_stations']} "
        f"({summary['excluded_total_legs']:,} tagged legs)"
    )
    print(
        "Identified station legs plotted: "
        f"{summary['plotted_total_legs']:,}/{summary['all_ident_total_legs']:,} "
        f"({summary['covered_total_pct']:.2f}%)"
    )
    print(f"Validation checks: {sum(1 for _, passed, _ in checks if passed)}/{len(checks)} PASS")
    print(f"Wrote {len(written)} interactive HTML files:")
    for filename in FIGURE_FILENAMES:
        path = written[filename]
        print(f"  {filename}: {path.stat().st_size:,} bytes")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Phase 1B historical Bay Wheels demand visualizations."
    )
    parser.add_argument(
        "--processed-dir",
        default=str(DEFAULT_PROCESSED_DIR),
        help="Directory with the Phase 1A processed CSV tables (default: data/processed)",
    )
    parser.add_argument(
        "--figures-dir",
        default=str(DEFAULT_FIGURES_DIR),
        help="Directory for interactive HTML figures (default: reports/figures)",
    )
    parser.add_argument(
        "--metadata",
        default=None,
        help="Saved GBFS station_information snapshot path (default: <processed-dir>/station_information_metadata.csv)",
    )
    parser.add_argument(
        "--refresh-metadata",
        action="store_true",
        help="Fetch live GBFS station_information through the discovery document and replace the saved snapshot",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    run_time = datetime.now(timezone.utc)
    processed_dir = Path(args.processed_dir).resolve()
    figures_dir = Path(args.figures_dir).resolve()
    metadata_path = (
        Path(args.metadata).resolve()
        if args.metadata
        else processed_dir / METADATA_FILENAME
    )
    try:
        tables = load_processed_tables(processed_dir)
        metadata, provenance = load_or_fetch_metadata(
            metadata_path, refresh=bool(args.refresh_metadata)
        )
        geo = build_geographic_dataset(
            tables["station_id_mapping.csv"],
            metadata,
            tables["station_imbalance.csv"],
        )
        checks = reconciliation_checks(tables) + geographic_checks(geo)
        print_checks(checks)
        failed = [name for name, passed, _ in checks if not passed]
        if failed:
            print("ERROR: validation checks failed: " + "; ".join(failed), file=sys.stderr)
            return 1
        written = write_figures(tables, geo, figures_dir)
        print_summary(
            processed_dir,
            figures_dir,
            metadata_path,
            provenance,
            geo,
            checks,
            written,
            run_time,
        )
        return 0
    except Exception as exc:  # noqa: BLE001 - show a clear CLI error and nonzero exit
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
