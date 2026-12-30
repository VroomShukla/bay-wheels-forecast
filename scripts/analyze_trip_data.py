#!/usr/bin/env python3
"""Phase 1A: historical Bay Wheels trip-data analysis.

Reads the November 2026 trip ZIP with pandas and writes reproducible summary
tables to data/processed/. Timestamps are kept as naive local times exactly as
recorded; they are not converted to UTC. Negative-duration trips around the
November 1 daylight-saving fall-back are flagged and excluded from duration
statistics, not repaired.

Live GBFS station_information is fetched through the existing discovery-feed
client (app/gbfs_client.py) for exact historical-station-ID to short_name
matching only. No fuzzy or geographic matching is used.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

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

EXPECTED_COLUMNS = [
    "ride_id",
    "rideable_type",
    "started_at",
    "ended_at",
    "start_station_name",
    "start_station_id",
    "end_station_name",
    "end_station_id",
    "start_lat",
    "start_lng",
    "end_lat",
    "end_lng",
    "member_casual",
]
WEEKDAYS = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
]
NULL_TOKENS = {"null", "none", "na", "nan", "n/a"}
TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S.%f"
EXPLICIT_TZ_RE = re.compile(r"(?:Z|[+-]\d{2}:?\d{2})$")
STATION_ID_PATTERN = re.compile(r"^[A-Z0-9]+(-[A-Z0-9]+)*$")

VALID_DURATION_MAX_SECONDS = 24 * 3600
LONG_DURATION_SECONDS = 2 * 3600
SHORT_DURATION_SECONDS = 60

# Local Pacific daylight-saving fall-back hour in the November 2026 file.
DST_FALLBACK_START = pd.Timestamp("2026-11-01 01:00:00")
DST_FALLBACK_END = pd.Timestamp("2026-11-01 02:00:00")

MORNING_PEAK_HOURS = (7, 8, 9)  # 07:00-09:59 local
MIDDAY_HOURS = tuple(range(10, 16))  # 10:00-15:59 local
EVENING_PEAK_HOURS = (16, 17, 18)  # 16:00-18:59 local

DEFAULT_INPUT = PROJECT_ROOT / "data/raw/202611-baywheels-tripdata.zip"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "data/processed"

TABLE_ORDER = (
    "daily_trip_counts.csv",
    "hourly_trip_counts.csv",
    "weekday_trip_counts.csv",
    "weekday_hour_trip_counts.csv",
    "weekday_weekend_summary.csv",
    "rider_type_summary.csv",
    "duration_summary.csv",
    "station_departures.csv",
    "station_arrivals.csv",
    "station_imbalance.csv",
    "station_peak_flows.csv",
    "station_id_mapping.csv",
)


def pct(part: float, total: float) -> float:
    """Return a percentage rounded to two decimals, or 0.0 for an empty total."""
    if total == 0:
        return 0.0
    return round(100.0 * float(part) / float(total), 2)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_raw_csv(path: Path) -> pd.DataFrame:
    """Read the zipped CSV as strings so IDs and blank fields are preserved."""
    if not path.is_file():
        raise FileNotFoundError(f"Input file not found: {path}")
    return pd.read_csv(
        path,
        dtype=str,
        keep_default_na=False,
        compression="infer",
    )


def fetch_live_station_information() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch live GBFS station information through the discovery document."""
    discovery_payload = fetch_json(DISCOVERY_URL, "GBFS discovery feed")
    discovered = parse_discovery(discovery_payload)
    info_payload = fetch_json(discovered.info_url, "station_information feed")
    feed = parse_station_feed(info_payload, "station_information")
    live_stations = [dict(record) for record in feed.stations]
    meta = {
        "discovery_url": DISCOVERY_URL,
        "info_url": discovered.info_url,
        "discovery_version": discovered.version,
        "info_version": feed.version,
        "info_last_updated": feed.last_updated,
        "live_checked_at": datetime.now(timezone.utc),
    }
    return live_stations, meta


def prepare_trips(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Validate raw string fields, parse timestamps, and add quality flags."""
    if raw.columns.duplicated().any():
        duplicates = raw.columns[raw.columns.duplicated()].tolist()
        raise ValueError(f"Duplicate columns in input: {duplicates}")

    missing_columns = [c for c in EXPECTED_COLUMNS if c not in raw.columns]
    extra_columns = [c for c in raw.columns if c not in EXPECTED_COLUMNS]
    if missing_columns or extra_columns:
        raise ValueError(
            f"Unexpected columns. Missing={missing_columns}; extra={extra_columns}."
        )

    df = raw.loc[:, EXPECTED_COLUMNS].copy()
    total_rows = len(df)

    missing_counts = {
        column: int((df[column].str.strip() == "").sum())
        for column in EXPECTED_COLUMNS
    }
    null_token_counts = {
        column: int(
            df[column].str.strip().str.lower().isin(NULL_TOKENS).sum()
        )
        for column in EXPECTED_COLUMNS
    }

    blank_ride_ids = int((df["ride_id"].str.strip() == "").sum())
    nonblank_ride_ids = df.loc[df["ride_id"].str.strip() != "", "ride_id"]
    duplicate_ride_ids = int(nonblank_ride_ids.duplicated().sum())

    start_nonblank = df["start_station_id"].str.strip() != ""
    end_nonblank = df["end_station_id"].str.strip() != ""
    start_ids = set(df.loc[start_nonblank, "start_station_id"])
    end_ids = set(df.loc[end_nonblank, "end_station_id"])
    all_station_ids = start_ids | end_ids
    unusual_station_ids = sorted(
        station_id
        for station_id in all_station_ids
        if not STATION_ID_PATTERN.fullmatch(station_id)
    )
    station_id_whitespace_rows = int(
        (
            (df["start_station_id"] != df["start_station_id"].str.strip())
            | (df["end_station_id"] != df["end_station_id"].str.strip())
        ).sum()
    )

    coordinate_missing: dict[str, int] = {}
    coordinate_nonnumeric: dict[str, int] = {}
    for column in ("start_lat", "start_lng", "end_lat", "end_lng"):
        blank = df[column].str.strip() == ""
        converted = pd.to_numeric(df[column], errors="coerce")
        coordinate_missing[column] = int(blank.sum())
        coordinate_nonnumeric[column] = int((converted.isna() & ~blank).sum())
        df[column] = converted

    start_raw = df["started_at"]
    end_raw = df["ended_at"]
    explicit_tz_timestamps = int(
        start_raw.str.contains(EXPLICIT_TZ_RE).sum()
        + end_raw.str.contains(EXPLICIT_TZ_RE).sum()
    )
    started_at = pd.to_datetime(start_raw, format=TIMESTAMP_FORMAT, errors="coerce")
    ended_at = pd.to_datetime(end_raw, format=TIMESTAMP_FORMAT, errors="coerce")
    start_parse_failures = int(started_at.isna().sum())
    end_parse_failures = int(ended_at.isna().sum())
    if start_parse_failures or end_parse_failures:
        raise ValueError(
            f"Timestamp parsing failed: started_at={start_parse_failures}, "
            f"ended_at={end_parse_failures}."
        )

    df["started_at_dt"] = started_at
    df["ended_at_dt"] = ended_at
    df["duration_seconds"] = (ended_at - started_at).dt.total_seconds()

    duration = df["duration_seconds"]
    df["is_negative_duration"] = duration < 0
    df["is_zero_duration"] = duration == 0
    df["is_short_duration"] = (duration > 0) & (duration < SHORT_DURATION_SECONDS)
    df["is_long_duration_over_2h"] = duration > LONG_DURATION_SECONDS
    df["is_long_duration_over_24h"] = duration > VALID_DURATION_MAX_SECONDS
    df["is_valid_duration"] = (duration > 0) & (
        duration <= VALID_DURATION_MAX_SECONDS
    )

    dst_start_hour = (started_at >= DST_FALLBACK_START) & (
        started_at < DST_FALLBACK_END
    )
    dst_end_hour = (ended_at >= DST_FALLBACK_START) & (ended_at < DST_FALLBACK_END)
    df["is_dst_fallback_start_hour"] = dst_start_hour
    df["is_dst_fallback_end_hour"] = dst_end_hour
    df["is_dst_ambiguous"] = dst_start_hour | dst_end_hour
    df["is_dst_fallback_negative"] = df["is_negative_duration"] & dst_start_hour

    df["start_date"] = started_at.dt.strftime("%Y-%m-%d")
    df["start_weekday_num"] = started_at.dt.day_of_week.astype(int)
    df["start_weekday"] = df["start_weekday_num"].map(
        {index: name for index, name in enumerate(WEEKDAYS)}
    )
    df["is_weekend"] = df["start_weekday_num"] >= 5
    df["start_hour"] = started_at.dt.hour.astype(int)
    df["end_hour"] = ended_at.dt.hour.astype(int)
    df["start_month"] = started_at.dt.strftime("%Y-%m")
    df["end_month"] = ended_at.dt.strftime("%Y-%m")
    df["ends_after_start_month"] = df["end_month"] > df["start_month"]

    ends_after_start_month = int(df["ends_after_start_month"].sum())
    report: dict[str, Any] = {
        "total_rows": int(total_rows),
        "columns": list(df.columns[: len(EXPECTED_COLUMNS)]),
        "raw_dtypes": {c: str(raw[c].dtype) for c in EXPECTED_COLUMNS},
        "missing_blank_counts": missing_counts,
        "null_token_counts": null_token_counts,
        "blank_ride_ids": blank_ride_ids,
        "duplicate_ride_ids": duplicate_ride_ids,
        "start_station_id_whitespace_rows": station_id_whitespace_rows,
        "station_ids": {
            "distinct_start": len(start_ids),
            "distinct_end": len(end_ids),
            "distinct_union": len(all_station_ids),
            "in_both": len(start_ids & end_ids),
            "unusual_format_count": len(unusual_station_ids),
            "unusual_format_examples": unusual_station_ids[:20],
        },
        "coordinate_missing": coordinate_missing,
        "coordinate_nonnumeric": coordinate_nonnumeric,
        "timestamp": {
            "start_parse_failures": start_parse_failures,
            "end_parse_failures": end_parse_failures,
            "explicit_timezone_offsets": explicit_tz_timestamps,
            "started_at_min": str(df["started_at_dt"].min()),
            "started_at_max": str(df["started_at_dt"].max()),
            "ended_at_min": str(df["ended_at_dt"].min()),
            "ended_at_max": str(df["ended_at_dt"].max()),
            "start_months": {
                str(k): int(v)
                for k, v in df["start_month"].value_counts().sort_index().items()
            },
            "ends_after_start_month": ends_after_start_month,
        },
        "dst": {
            "fallback_start": str(DST_FALLBACK_START),
            "fallback_end_exclusive": str(DST_FALLBACK_END),
            "start_hour_trips": int(df["is_dst_fallback_start_hour"].sum()),
            "end_hour_trips": int(df["is_dst_fallback_end_hour"].sum()),
            "either_timestamp_in_hour_trips": int(df["is_dst_ambiguous"].sum()),
            "negative_trips": int(df["is_negative_duration"].sum()),
            "negative_trips_in_start_hour": int(
                df["is_dst_fallback_negative"].sum()
            ),
            "negative_trips_outside_start_hour": int(
                (df["is_negative_duration"] & ~dst_start_hour).sum()
            ),
        },
    }
    return df, report


def duration_summary_row(df: pd.DataFrame) -> dict[str, Any]:
    """Calculate duration statistics from flagged valid durations only."""
    duration = df["duration_seconds"]
    valid = duration[df["is_valid_duration"]]
    valid_without_long = duration[df["is_valid_duration"] & ~df["is_long_duration_over_2h"]]

    def mean(series: pd.Series) -> float:
        return round(float(series.mean()), 2) if len(series) else 0.0

    def median(series: pd.Series) -> float:
        return round(float(series.median()), 2) if len(series) else 0.0

    def quantile_minutes(series: pd.Series, q: float) -> float:
        return round(float(series.quantile(q)) / 60.0, 2) if len(series) else 0.0

    return {
        "total_trips": int(len(df)),
        "valid_duration_trips": int(valid.shape[0]),
        "negative_duration_trips": int(df["is_negative_duration"].sum()),
        "zero_duration_trips": int(df["is_zero_duration"].sum()),
        "short_duration_under_60s_trips": int(df["is_short_duration"].sum()),
        "long_duration_over_2h_trips": int(df["is_long_duration_over_2h"].sum()),
        "long_duration_over_24h_trips": int(df["is_long_duration_over_24h"].sum()),
        "missing_or_unparseable_duration_trips": int(duration.isna().sum()),
        "mean_duration_minutes_valid": round(float(valid.mean()) / 60.0, 2)
        if len(valid)
        else 0.0,
        "median_duration_minutes_valid": round(float(valid.median()) / 60.0, 2)
        if len(valid)
        else 0.0,
        "mean_duration_seconds_valid": mean(valid),
        "median_duration_seconds_valid": median(valid),
        "p25_duration_minutes_valid": quantile_minutes(valid, 0.25),
        "p75_duration_minutes_valid": quantile_minutes(valid, 0.75),
        "p95_duration_minutes_valid": quantile_minutes(valid, 0.95),
        "p99_duration_minutes_valid": quantile_minutes(valid, 0.99),
        "mean_duration_minutes_excluding_over_2h": round(
            float(valid_without_long.mean()) / 60.0, 2
        )
        if len(valid_without_long)
        else 0.0,
        "median_duration_minutes_excluding_over_2h": round(
            float(valid_without_long.median()) / 60.0, 2
        )
        if len(valid_without_long)
        else 0.0,
        "min_duration_seconds_all": round(float(duration.min()), 3)
        if duration.notna().any()
        else 0.0,
        "max_duration_seconds_all": round(float(duration.max()), 3)
        if duration.notna().any()
        else 0.0,
        "dst_fallback_ambiguous_trips": int(df["is_dst_ambiguous"].sum()),
        "dst_fallback_start_hour_trips": int(
            df["is_dst_fallback_start_hour"].sum()
        ),
        "dst_fallback_end_hour_trips": int(df["is_dst_fallback_end_hour"].sum()),
        "negative_duration_trips_in_dst_fallback_hour": int(
            df["is_dst_fallback_negative"].sum()
        ),
    }


def build_daily_counts(df: pd.DataFrame) -> pd.DataFrame:
    total = len(df)
    counts = df.groupby("start_date", sort=True).size().rename("trips").reset_index()
    weekday_by_date = (
        df[["start_date", "start_weekday"]]
        .drop_duplicates("start_date")
        .set_index("start_date")["start_weekday"]
    )
    counts["weekday"] = counts["start_date"].map(weekday_by_date)
    counts["share_of_trips_pct"] = counts["trips"].map(lambda value: pct(value, total))
    counts = counts.rename(columns={"start_date": "date"})
    return counts[["date", "weekday", "trips", "share_of_trips_pct"]]


def build_hourly_counts(df: pd.DataFrame) -> pd.DataFrame:
    total = len(df)
    departures = (
        df.groupby("start_hour").size().reindex(range(24), fill_value=0).astype(int)
    )
    arrivals = (
        df.groupby("end_hour").size().reindex(range(24), fill_value=0).astype(int)
    )
    out = pd.DataFrame(
        {
            "hour": list(range(24)),
            "departures": departures.values,
            "arrivals": arrivals.values,
        }
    )
    out["departure_share_pct"] = out["departures"].map(lambda value: pct(value, total))
    out["arrival_share_pct"] = out["arrivals"].map(lambda value: pct(value, total))
    return out


def build_weekday_counts(df: pd.DataFrame) -> pd.DataFrame:
    total = len(df)
    rows = []
    for number, weekday in enumerate(WEEKDAYS):
        subset = df[df["start_weekday_num"] == number]
        trips = int(len(subset))
        days_with_trips = int(subset["start_date"].nunique())
        rows.append(
            {
                "weekday": weekday,
                "weekday_number": number + 1,
                "days_with_trips": days_with_trips,
                "trips": trips,
                "trips_per_day": round(trips / days_with_trips, 1)
                if days_with_trips
                else 0.0,
                "share_of_trips_pct": pct(trips, total),
            }
        )
    return pd.DataFrame(rows)


def build_weekday_hour_counts(df: pd.DataFrame) -> pd.DataFrame:
    weekday_totals = df.groupby("start_weekday_num").size().to_dict()
    counts = (
        df.groupby(["start_weekday_num", "start_hour"]).size().unstack(fill_value=0)
    )
    rows = []
    for number, weekday in enumerate(WEEKDAYS):
        weekday_total = int(weekday_totals.get(number, 0))
        for hour in range(24):
            departures = (
                int(counts.loc[number, hour])
                if number in counts.index and hour in counts.columns
                else 0
            )
            rows.append(
                {
                    "weekday": weekday,
                    "is_weekend": number >= 5,
                    "hour": hour,
                    "departures": departures,
                    "share_of_weekday_departures_pct": pct(
                        departures, weekday_total
                    ),
                }
            )
    return pd.DataFrame(rows)


def build_weekday_weekend_summary(df: pd.DataFrame) -> pd.DataFrame:
    total = len(df)
    rows = []
    for label, mask in (
        ("Weekday", ~df["is_weekend"]),
        ("Weekend", df["is_weekend"]),
    ):
        subset = df[mask]
        trips = int(len(subset))
        days = int(subset["start_date"].nunique())
        morning = int(subset["start_hour"].isin(MORNING_PEAK_HOURS).sum())
        midday = int(subset["start_hour"].isin(MIDDAY_HOURS).sum())
        evening = int(subset["start_hour"].isin(EVENING_PEAK_HOURS).sum())
        valid_durations = subset.loc[subset["is_valid_duration"], "duration_seconds"]
        rows.append(
            {
                "day_type": label,
                "days": days,
                "trips": trips,
                "share_of_trips_pct": pct(trips, total),
                "trips_per_day": round(trips / days, 1) if days else 0.0,
                "morning_peak_departures_0700_0959": morning,
                "morning_peak_share_pct": pct(morning, trips),
                "midday_departures_1000_1559": midday,
                "midday_share_pct": pct(midday, trips),
                "evening_peak_departures_1600_1859": evening,
                "evening_peak_share_pct": pct(evening, trips),
                "valid_duration_trips": int(len(valid_durations)),
                "mean_duration_minutes": round(float(valid_durations.mean()) / 60.0, 2)
                if len(valid_durations)
                else 0.0,
                "median_duration_minutes": round(
                    float(valid_durations.median()) / 60.0, 2
                )
                if len(valid_durations)
                else 0.0,
            }
        )
    return pd.DataFrame(rows)


def build_rider_type_summary(df: pd.DataFrame) -> pd.DataFrame:
    total = len(df)
    rows = []
    for segment_type, column in (
        ("rideable_type", "rideable_type"),
        ("member_casual", "member_casual"),
    ):
        counts = df[column].value_counts()
        segments = sorted(counts.index, key=lambda segment: (-int(counts[segment]), str(segment)))
        for segment in segments:
            subset = df[df[column] == segment]
            valid = subset.loc[subset["is_valid_duration"], "duration_seconds"]
            rows.append(
                {
                    "segment_type": segment_type,
                    "segment": segment,
                    "trips": int(len(subset)),
                    "share_of_trips_pct": pct(len(subset), total),
                    "valid_duration_trips": int(len(valid)),
                    "mean_duration_minutes": round(float(valid.mean()) / 60.0, 2)
                    if len(valid)
                    else 0.0,
                    "median_duration_minutes": round(float(valid.median()) / 60.0, 2)
                    if len(valid)
                    else 0.0,
                }
            )
    return pd.DataFrame(rows)


def build_station_directory(
    df: pd.DataFrame,
) -> tuple[dict[str, str], dict[str, list[str]], pd.Series, pd.Series]:
    """Build station-name and name-variant lookups from station-tagged legs."""
    start_mask = df["start_station_id"].str.strip() != ""
    end_mask = df["end_station_id"].str.strip() != ""
    starts = pd.DataFrame(
        {
            "station_id": df.loc[start_mask, "start_station_id"],
            "name": df.loc[start_mask, "start_station_name"].str.strip(),
        }
    )
    ends = pd.DataFrame(
        {
            "station_id": df.loc[end_mask, "end_station_id"],
            "name": df.loc[end_mask, "end_station_name"].str.strip(),
        }
    )
    legs = pd.concat([starts, ends], ignore_index=True)
    named = legs[legs["name"] != ""]
    name_counts = (
        named.groupby(["station_id", "name"]).size().reset_index(name="legs")
    )
    name_counts = name_counts.sort_values(
        ["station_id", "legs", "name"],
        ascending=[True, False, True],
        kind="mergesort",
    )
    names_by_id: dict[str, list[str]] = {
        station_id: list(group["name"])
        for station_id, group in name_counts.groupby("station_id", sort=False)
    }
    primary_name = {
        station_id: names[0] if names else "" for station_id, names in names_by_id.items()
    }
    departures = df.loc[start_mask, "start_station_id"].value_counts()
    arrivals = df.loc[end_mask, "end_station_id"].value_counts()
    return primary_name, names_by_id, departures, arrivals


def build_live_station_lookup(
    live_stations: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Index live stations by exact string short_name and station_id."""
    by_short_name: dict[str, list[Mapping[str, Any]]] = {}
    by_station_id: dict[str, Mapping[str, Any]] = {}
    short_name_station_counts: dict[str, int] = {}
    with_short_name = 0
    for station in live_stations:
        if not isinstance(station, Mapping):
            continue
        short_name = station.get("short_name")
        if isinstance(short_name, str) and short_name != "":
            with_short_name += 1
            by_short_name.setdefault(short_name, []).append(station)
            short_name_station_counts[short_name] = (
                short_name_station_counts.get(short_name, 0) + 1
            )
        station_id = station.get("station_id")
        if isinstance(station_id, str) and station_id != "":
            by_station_id[station_id] = station
    duplicate_short_names = {
        short_name: count
        for short_name, count in short_name_station_counts.items()
        if count > 1
    }
    return {
        "by_short_name": by_short_name,
        "by_station_id": by_station_id,
        "with_short_name": with_short_name,
        "duplicate_short_names": duplicate_short_names,
        "all_station_ids": set(by_station_id),
        "all_short_names": set(by_short_name),
    }


def build_station_mapping(
    historical_ids: Sequence[str],
    live_stations: Sequence[Mapping[str, Any]],
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Match historical IDs to live stations by exact short_name only."""
    lookup = build_live_station_lookup(live_stations)
    live_station_id_set = {
        str(station["station_id"])
        for station in live_stations
        if isinstance(station, Mapping) and isinstance(station.get("station_id"), str)
    }
    live_short_name_set = set(lookup["all_short_names"])

    rows = []
    for station_id in sorted(set(historical_ids)):
        candidates = lookup["by_short_name"].get(station_id, [])
        matched_station_id = station_id in live_station_id_set
        if len(candidates) == 1:
            live = candidates[0]
            mapping_status = "matched"
            live_short_name = live.get("short_name")
            live_station_id = live.get("station_id")
            live_name = live.get("name")
        elif len(candidates) > 1:
            mapping_status = "ambiguous"
            live_short_name = ""
            live_station_id = ""
            live_name = ""
        else:
            mapping_status = "unmatched"
            live_short_name = ""
            live_station_id = ""
            live_name = ""
        rows.append(
            {
                "station_id": station_id,
                "mapping_status": mapping_status,
                "matched_live_short_name": mapping_status == "matched",
                "matched_live_station_id": bool(matched_station_id),
                "live_short_name": live_short_name if live_short_name is not None else "",
                "live_station_id": live_station_id if live_station_id is not None else "",
                "live_station_name": live_name if live_name is not None else "",
            }
        )
    mapping = pd.DataFrame(rows)
    if mapping.empty:
        mapping = pd.DataFrame(
            columns=[
                "station_id",
                "mapping_status",
                "matched_live_short_name",
                "matched_live_station_id",
                "live_short_name",
                "live_station_id",
                "live_station_name",
            ]
        )
    summary = {
        "live_stations_total": len(live_stations),
        "live_stations_with_short_name": lookup["with_short_name"],
        "live_stations_without_short_name": len(live_stations)
        - lookup["with_short_name"],
        "live_duplicate_short_names": lookup["duplicate_short_names"],
        "live_short_name_overlap_with_station_id": len(
            live_station_id_set & live_short_name_set
        ),
        "live_short_names_not_in_historical": sorted(
            live_short_name_set - set(historical_ids)
        ),
        "historical_ids_total": len(mapping),
        "matched_ids": int((mapping["mapping_status"] == "matched").sum()),
        "ambiguous_ids": int((mapping["mapping_status"] == "ambiguous").sum()),
        "unmatched_ids": int((mapping["mapping_status"] == "unmatched").sum()),
        "matched_to_live_station_id_ids": int(
            mapping["matched_live_station_id"].sum()
        ),
    }
    return mapping, summary


def build_station_tables(
    df: pd.DataFrame,
    live_stations: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    """Build station departures, arrivals, imbalance, peak flows, and mapping."""
    total_rows = len(df)
    start_mask = df["start_station_id"].str.strip() != ""
    end_mask = df["end_station_id"].str.strip() != ""
    origin_identified = int(start_mask.sum())
    destination_identified = int(end_mask.sum())
    both_identified = int((start_mask & end_mask).sum())
    neither_identified = int((~start_mask & ~end_mask).sum())

    primary_name, names_by_id, departure_counts, arrival_counts = (
        build_station_directory(df)
    )
    all_ids = sorted(set(departure_counts.index) | set(arrival_counts.index))
    mapping, mapping_summary = build_station_mapping(all_ids, live_stations)
    matched_ids = set(
        mapping.loc[mapping["matched_live_short_name"], "station_id"]
    )
    start_matched_mask = start_mask & df["start_station_id"].isin(matched_ids)
    end_matched_mask = end_mask & df["end_station_id"].isin(matched_ids)
    any_matched_mask = start_matched_mask | end_matched_mask
    any_unmatched_id_mask = (
        (start_mask & ~start_matched_mask) | (end_mask & ~end_matched_mask)
    )
    both_identified_mask = start_mask & end_mask
    both_matched_mask = start_matched_mask & end_matched_mask

    mapping = mapping.copy()
    mapping["historical_names"] = [
        " | ".join(names_by_id.get(station_id, [])) for station_id in mapping["station_id"]
    ]
    mapping["name_variant_count"] = [
        len(names_by_id.get(station_id, [])) for station_id in mapping["station_id"]
    ]
    mapping["departure_legs"] = [
        int(departure_counts.get(station_id, 0)) for station_id in mapping["station_id"]
    ]
    mapping["arrival_legs"] = [
        int(arrival_counts.get(station_id, 0)) for station_id in mapping["station_id"]
    ]
    mapping["total_legs"] = (
        mapping["departure_legs"] + mapping["arrival_legs"]
    )
    mapping["live_name_in_historical_names"] = [
        (
            live_name in names_by_id.get(station_id, [])
            if mapping_status == "matched"
            else ""
        )
        for station_id, live_name, mapping_status in zip(
            mapping["station_id"],
            mapping["live_station_name"],
            mapping["mapping_status"],
        )
    ]
    mapping = mapping[
        [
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
        ]
    ].sort_values(
        ["total_legs", "station_id"], ascending=[False, True], kind="mergesort"
    ).reset_index(drop=True)

    departure_rows = []
    for rank, (station_id, count) in enumerate(
        sorted(
            ((sid, int(value)) for sid, value in departure_counts.items()),
            key=lambda pair: (-pair[1], pair[0]),
        ),
        start=1,
    ):
        departure_rows.append(
            {
                "rank": rank,
                "station_id": station_id,
                "station_name": primary_name.get(station_id, ""),
                "departures": count,
                "share_of_identified_departures_pct": pct(
                    count, origin_identified
                ),
                "matched_live_short_name": station_id in matched_ids,
            }
        )
    departures = pd.DataFrame(departure_rows)

    arrival_rows = []
    for rank, (station_id, count) in enumerate(
        sorted(
            ((sid, int(value)) for sid, value in arrival_counts.items()),
            key=lambda pair: (-pair[1], pair[0]),
        ),
        start=1,
    ):
        arrival_rows.append(
            {
                "rank": rank,
                "station_id": station_id,
                "station_name": primary_name.get(station_id, ""),
                "arrivals": count,
                "share_of_identified_arrivals_pct": pct(
                    count, destination_identified
                ),
                "matched_live_short_name": station_id in matched_ids,
            }
        )
    arrivals = pd.DataFrame(arrival_rows)

    imbalance_rows = []
    for station_id in all_ids:
        dep_count = int(departure_counts.get(station_id, 0))
        arr_count = int(arrival_counts.get(station_id, 0))
        net = arr_count - dep_count
        total_legs = arr_count + dep_count
        imbalance_rows.append(
            {
                "station_id": station_id,
                "station_name": primary_name.get(station_id, ""),
                "departures": dep_count,
                "arrivals": arr_count,
                "arrivals_minus_departures": net,
                "abs_difference": abs(net),
                "total_legs": total_legs,
                "abs_difference_share_pct": pct(abs(net), total_legs),
                "matched_live_short_name": station_id in matched_ids,
            }
        )
    imbalance = pd.DataFrame(imbalance_rows).sort_values(
        ["abs_difference", "total_legs", "station_id"],
        ascending=[False, False, True],
        kind="mergesort",
    ).reset_index(drop=True)
    imbalance.insert(0, "rank", range(1, len(imbalance) + 1))

    weekday_mask = df["start_weekday_num"] < 5
    am_mask = weekday_mask & df["start_hour"].isin(MORNING_PEAK_HOURS)
    pm_mask = weekday_mask & df["start_hour"].isin(EVENING_PEAK_HOURS)

    def station_counts(mask: pd.Series, id_column: str, valid_mask: pd.Series) -> pd.Series:
        selected = df.loc[mask & valid_mask, id_column]
        return selected.value_counts()

    am_departures = station_counts(am_mask, "start_station_id", start_mask)
    am_arrivals = station_counts(am_mask, "end_station_id", end_mask)
    pm_departures = station_counts(pm_mask, "start_station_id", start_mask)
    pm_arrivals = station_counts(pm_mask, "end_station_id", end_mask)

    peak_rows = []
    for station_id in all_ids:
        am_dep = int(am_departures.get(station_id, 0))
        am_arr = int(am_arrivals.get(station_id, 0))
        pm_dep = int(pm_departures.get(station_id, 0))
        pm_arr = int(pm_arrivals.get(station_id, 0))
        peak_rows.append(
            {
                "station_id": station_id,
                "station_name": primary_name.get(station_id, ""),
                "am_departures": am_dep,
                "am_arrivals": am_arr,
                "am_arrivals_minus_departures": am_arr - am_dep,
                "pm_departures": pm_dep,
                "pm_arrivals": pm_arr,
                "pm_arrivals_minus_departures": pm_arr - pm_dep,
                "matched_live_short_name": station_id in matched_ids,
            }
        )
    peak_flows = pd.DataFrame(peak_rows).sort_values("station_id").reset_index(drop=True)

    origin_matched = int(departure_counts.reindex(sorted(matched_ids)).fillna(0).sum())
    destination_matched = int(
        arrival_counts.reindex(sorted(matched_ids)).fillna(0).sum()
    )
    origin_total = int(departure_counts.sum())
    destination_total = int(arrival_counts.sum())
    unmatched_table = mapping[mapping["mapping_status"] != "matched"].copy()
    unmatched_virtual_mask = unmatched_table["historical_names"].str.contains(
        "VIRTUAL STATION", regex=False
    )
    unmatched_virtual = unmatched_table[unmatched_virtual_mask]
    unmatched_other = unmatched_table[~unmatched_virtual_mask]
    multi_name = mapping[mapping["name_variant_count"] > 1]
    live_name_mismatch = mapping[
        (mapping["mapping_status"] == "matched")
        & (mapping["live_name_in_historical_names"] == False)  # noqa: E712
    ]

    mapping_summary.update(
        {
            "origin_identified_trips": origin_identified,
            "origin_identified_pct": pct(origin_identified, total_rows),
            "destination_identified_trips": destination_identified,
            "destination_identified_pct": pct(destination_identified, total_rows),
            "both_identified_trips": both_identified,
            "both_identified_pct": pct(both_identified, total_rows),
            "neither_identified_trips": neither_identified,
            "neither_identified_pct": pct(neither_identified, total_rows),
            "origin_legs_total": origin_total,
            "origin_legs_matched": origin_matched,
            "origin_trip_matched_pct": pct(origin_matched, origin_total),
            "destination_legs_total": destination_total,
            "destination_legs_matched": destination_matched,
            "destination_trip_matched_pct": pct(
                destination_matched, destination_total
            ),
            "all_legs_total": origin_total + destination_total,
            "all_legs_matched": origin_matched + destination_matched,
            "all_legs_matched_pct": pct(
                origin_matched + destination_matched,
                origin_total + destination_total,
            ),
            "trips_with_origin_matched": int(start_matched_mask.sum()),
            "trips_with_origin_matched_pct_all_trips": pct(
                start_matched_mask.sum(), total_rows
            ),
            "trips_with_origin_unmatched_id": int(
                (start_mask & ~start_matched_mask).sum()
            ),
            "trips_with_destination_matched": int(end_matched_mask.sum()),
            "trips_with_destination_matched_pct_all_trips": pct(
                end_matched_mask.sum(), total_rows
            ),
            "trips_with_destination_unmatched_id": int(
                (end_mask & ~end_matched_mask).sum()
            ),
            "trips_with_both_origin_and_destination_matched": int(
                both_matched_mask.sum()
            ),
            "trips_with_both_origin_and_destination_matched_pct_all_trips": pct(
                both_matched_mask.sum(), total_rows
            ),
            "trips_with_both_origin_and_destination_matched_pct_of_both_identified": pct(
                both_matched_mask.sum(), int(both_identified_mask.sum())
            ),
            "trips_with_at_least_one_matched_station": int(
                any_matched_mask.sum()
            ),
            "trips_with_at_least_one_matched_station_pct_all_trips": pct(
                any_matched_mask.sum(), total_rows
            ),
            "trips_with_at_least_one_unmatched_station_id": int(
                any_unmatched_id_mask.sum()
            ),
            "trips_with_at_least_one_unmatched_station_id_pct_all_trips": pct(
                any_unmatched_id_mask.sum(), total_rows
            ),
            "matched_id_pct": pct(
                mapping_summary["matched_ids"], mapping_summary["historical_ids_total"]
            ),
            "unmatched_id_pct": pct(
                mapping_summary["unmatched_ids"], mapping_summary["historical_ids_total"]
            ),
            "unmatched_virtual_ids": int(len(unmatched_virtual)),
            "unmatched_virtual_legs": int(unmatched_virtual["total_legs"].sum()),
            "unmatched_other_ids": int(len(unmatched_other)),
            "unmatched_other_legs": int(unmatched_other["total_legs"].sum()),
            "multi_name_ids": multi_name["station_id"].tolist(),
            "matched_live_name_not_in_historical_names": live_name_mismatch[
                "station_id"
            ].tolist(),
        }
    )

    station_summary = {
        "origin_identified_trips": origin_identified,
        "origin_identified_pct": pct(origin_identified, total_rows),
        "destination_identified_trips": destination_identified,
        "destination_identified_pct": pct(destination_identified, total_rows),
        "both_identified_trips": both_identified,
        "both_identified_pct": pct(both_identified, total_rows),
        "neither_identified_trips": neither_identified,
        "neither_identified_pct": pct(neither_identified, total_rows),
        "distinct_departure_stations": int(len(departure_counts)),
        "distinct_arrival_stations": int(len(arrival_counts)),
        "distinct_union_stations": int(len(all_ids)),
        "stations_in_both": int(
            len(set(departure_counts.index) & set(arrival_counts.index))
        ),
        "mapping": mapping_summary,
    }
    tables = {
        "station_departures.csv": departures,
        "station_arrivals.csv": arrivals,
        "station_imbalance.csv": imbalance,
        "station_peak_flows.csv": peak_flows,
        "station_id_mapping.csv": mapping,
    }
    return tables, station_summary


def analyze_trips(
    df: pd.DataFrame,
    live_stations: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    """Build all Phase 1A summary tables from a prepared trip DataFrame."""
    daily = build_daily_counts(df)
    hourly = build_hourly_counts(df)
    weekday = build_weekday_counts(df)
    weekday_hour = build_weekday_hour_counts(df)
    weekday_weekend = build_weekday_weekend_summary(df)
    rider_type = build_rider_type_summary(df)
    duration_row = duration_summary_row(df)
    duration_table = pd.DataFrame([duration_row])
    station_tables, station_summary = build_station_tables(df, live_stations)

    tables: dict[str, pd.DataFrame] = {
        "daily_trip_counts.csv": daily,
        "hourly_trip_counts.csv": hourly,
        "weekday_trip_counts.csv": weekday,
        "weekday_hour_trip_counts.csv": weekday_hour,
        "weekday_weekend_summary.csv": weekday_weekend,
        "rider_type_summary.csv": rider_type,
        "duration_summary.csv": duration_table,
        **station_tables,
    }
    summary = {
        "total_trips": int(len(df)),
        "duration": duration_row,
        "station": station_summary,
        "mapping": station_summary["mapping"],
    }
    return tables, summary


def validate_outputs(
    df: pd.DataFrame,
    tables: Mapping[str, pd.DataFrame],
) -> list[tuple[str, bool, str]]:
    """Reconcile every summary table with the prepared source records."""
    total = len(df)
    origin_identified = int((df["start_station_id"].str.strip() != "").sum())
    destination_identified = int((df["end_station_id"].str.strip() != "").sum())
    checks: list[tuple[str, bool, str]] = []

    def add(name: str, actual: object, expected: object) -> None:
        checks.append((name, actual == expected, f"actual={actual}, expected={expected}"))

    add("total rows in prepared data", total, int(tables["duration_summary.csv"]["total_trips"].iloc[0]))
    add(
        "daily_trip_counts sum equals total trips",
        int(tables["daily_trip_counts.csv"]["trips"].sum()),
        total,
    )
    add(
        "hourly departures sum equals total trips",
        int(tables["hourly_trip_counts.csv"]["departures"].sum()),
        total,
    )
    add(
        "hourly arrivals sum equals total trips",
        int(tables["hourly_trip_counts.csv"]["arrivals"].sum()),
        total,
    )
    add(
        "weekday trips sum equals total trips",
        int(tables["weekday_trip_counts.csv"]["trips"].sum()),
        total,
    )
    add(
        "weekday-hour departures sum equals total trips",
        int(tables["weekday_hour_trip_counts.csv"]["departures"].sum()),
        total,
    )
    add(
        "weekday/weekend trips sum equals total trips",
        int(tables["weekday_weekend_summary.csv"]["trips"].sum()),
        total,
    )
    rider = tables["rider_type_summary.csv"]
    for segment_type in ("rideable_type", "member_casual"):
        add(
            f"{segment_type} summary trips sum equals total trips",
            int(rider.loc[rider["segment_type"] == segment_type, "trips"].sum()),
            total,
        )
    add(
        "station departures sum equals identified origin trips",
        int(tables["station_departures.csv"]["departures"].sum()),
        origin_identified,
    )
    add(
        "station arrivals sum equals identified destination trips",
        int(tables["station_arrivals.csv"]["arrivals"].sum()),
        destination_identified,
    )
    imbalance = tables["station_imbalance.csv"]
    add(
        "station imbalance departures sum equals identified origin trips",
        int(imbalance["departures"].sum()),
        origin_identified,
    )
    add(
        "station imbalance arrivals sum equals identified destination trips",
        int(imbalance["arrivals"].sum()),
        destination_identified,
    )
    mapping = tables["station_id_mapping.csv"]
    add(
        "mapping departure legs sum equals identified origin trips",
        int(mapping["departure_legs"].sum()),
        origin_identified,
    )
    add(
        "mapping arrival legs sum equals identified destination trips",
        int(mapping["arrival_legs"].sum()),
        destination_identified,
    )
    add(
        "mapping total legs equals all identified station legs",
        int(mapping["total_legs"].sum()),
        origin_identified + destination_identified,
    )
    add(
        "mapping row count equals distinct station IDs in imbalance",
        int(len(mapping)),
        int(len(imbalance)),
    )
    peak = tables["station_peak_flows.csv"]
    add(
        "peak-flow row count equals distinct station IDs in imbalance",
        int(len(peak)),
        int(len(imbalance)),
    )
    weekday = df["start_weekday_num"] < 5
    start_identified = df["start_station_id"].str.strip() != ""
    end_identified = df["end_station_id"].str.strip() != ""
    for label, hours in (
        ("AM", MORNING_PEAK_HOURS),
        ("PM", EVENING_PEAK_HOURS),
    ):
        window = weekday & df["start_hour"].isin(hours)
        prefix = label.lower()
        add(
            f"peak-flow {label} departures sum equals identified weekday-window origins",
            int(peak[f"{prefix}_departures"].sum()),
            int((window & start_identified).sum()),
        )
        add(
            f"peak-flow {label} arrivals sum equals identified weekday-window destinations",
            int(peak[f"{prefix}_arrivals"].sum()),
            int((window & end_identified).sum()),
        )
    duration = tables["duration_summary.csv"].iloc[0]
    add(
        "valid + negative + zero + over-24h + missing durations equals total trips",
        int(duration["valid_duration_trips"])
        + int(duration["negative_duration_trips"])
        + int(duration["zero_duration_trips"])
        + int(duration["long_duration_over_24h_trips"])
        + int(duration["missing_or_unparseable_duration_trips"]),
        total,
    )
    return checks


def write_tables(
    tables: Mapping[str, pd.DataFrame], output_dir: Path
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    missing = [name for name in TABLE_ORDER if name not in tables]
    if missing:
        raise KeyError(f"Missing output tables: {missing}")
    for filename in TABLE_ORDER:
        tables[filename].to_csv(
            output_dir / filename,
            index=False,
            encoding="utf-8",
            lineterminator="\n",
        )


def _print_top(
    frame: pd.DataFrame,
    label: str,
    value_columns: Sequence[str],
    count: int = 20,
) -> None:
    print(f"\n{label}")
    columns = ["station_id", "station_name", *value_columns]
    print(frame[columns].head(count).to_string(index=False))


def print_summary(
    file_path: Path,
    file_size: int,
    raw_report: dict[str, Any],
    tables: Mapping[str, pd.DataFrame],
    analysis: dict[str, Any],
    live_meta: dict[str, Any],
    run_time: datetime,
) -> None:
    total = analysis["total_trips"]
    duration = analysis["duration"]
    station = analysis["station"]
    mapping = analysis["mapping"]
    print("=" * 78)
    print("PHASE 1A HISTORICAL TRIP DATA ANALYSIS")
    print("=" * 78)
    print("Run time (UTC):", run_time.isoformat())
    print("Input:", file_path)
    print(f"Input bytes: {file_size}; SHA-256: {file_sha256(file_path)}")
    print("Records loaded:", total)
    print("Columns:", raw_report["columns"])
    print("Raw dtypes:", raw_report["raw_dtypes"])
    print("Missing blanks:", raw_report["missing_blank_counts"])
    print("Null tokens:", raw_report["null_token_counts"])
    print(
        "Ride IDs: blank=",
        raw_report["blank_ride_ids"],
        "duplicates=",
        raw_report["duplicate_ride_ids"],
    )
    print("Station ID format check:", raw_report["station_ids"])
    print("Coordinates missing:", raw_report["coordinate_missing"])
    print("Coordinates nonnumeric:", raw_report["coordinate_nonnumeric"])
    print("Timestamp check:", raw_report["timestamp"])
    print("DST fall-back check:", raw_report["dst"])

    print("\nOVERALL DURATION (valid = 0 < seconds <= 86400)")
    for key, value in duration.items():
        print(f"  {key}: {value}")

    daily = tables["daily_trip_counts.csv"]
    print("\nDAILY TRIPS")
    print(
        f"  days={len(daily)} min={int(daily['trips'].min())} ({daily.loc[daily['trips'].idxmin(), 'date']}) "
        f"max={int(daily['trips'].max())} ({daily.loc[daily['trips'].idxmax(), 'date']}) "
        f"mean={daily['trips'].mean():.2f} median={daily['trips'].median():.1f}"
    )
    print("  top 5 days:", [(row.date, int(row.trips)) for row in daily.sort_values('trips', ascending=False).head(5).itertuples()])
    print("  bottom 5 days:", [(row.date, int(row.trips)) for row in daily.sort_values('trips').head(5).itertuples()])

    print("\nWEEKDAY TRIPS")
    print(tables["weekday_trip_counts.csv"].to_string(index=False))

    hourly = tables["hourly_trip_counts.csv"]
    print("\nHOURLY COUNTS (top 5 departures / arrivals)")
    print(
        hourly.sort_values("departures", ascending=False)
        .head(5)[["hour", "departures", "arrivals", "departure_share_pct", "arrival_share_pct"]]
        .to_string(index=False)
    )
    print(
        hourly.sort_values("arrivals", ascending=False)
        .head(5)[["hour", "departures", "arrivals", "departure_share_pct", "arrival_share_pct"]]
        .to_string(index=False)
    )

    print("\nWEEKDAY / WEEKEND SUMMARY")
    print(tables["weekday_weekend_summary.csv"].to_string(index=False))

    print("\nRIDER TYPE / MEMBER-CASUAL SUMMARY")
    print(tables["rider_type_summary.csv"].to_string(index=False))

    print("\nSTATION COVERAGE")
    for key in (
        "origin_identified_trips",
        "origin_identified_pct",
        "destination_identified_trips",
        "destination_identified_pct",
        "both_identified_trips",
        "both_identified_pct",
        "neither_identified_trips",
        "neither_identified_pct",
        "distinct_departure_stations",
        "distinct_arrival_stations",
        "distinct_union_stations",
        "stations_in_both",
    ):
        print(f"  {key}: {station[key]}")
    _print_top(tables["station_departures.csv"], "TOP 20 DEPARTURE STATIONS", ["departures"])
    _print_top(tables["station_arrivals.csv"], "TOP 20 ARRIVAL STATIONS", ["arrivals"])

    imbalance = tables["station_imbalance.csv"]
    print("\nSTATION FLOW DIFFERENCES (NOT INVENTORY)")
    print("  largest absolute gaps:")
    print(
        imbalance.head(15)[
            [
                "station_id",
                "station_name",
                "departures",
                "arrivals",
                "arrivals_minus_departures",
                "total_legs",
                "abs_difference_share_pct",
            ]
        ].to_string(index=False)
    )
    print("  most positive arrivals-minus-departures:")
    print(
        imbalance.sort_values(
            ["arrivals_minus_departures", "total_legs", "station_id"],
            ascending=[False, False, True],
            kind="mergesort",
        )
        .head(10)[
            [
                "station_id",
                "station_name",
                "departures",
                "arrivals",
                "arrivals_minus_departures",
                "abs_difference_share_pct",
            ]
        ]
        .to_string(index=False)
    )
    print("  most negative arrivals-minus-departures:")
    print(
        imbalance.sort_values(
            ["arrivals_minus_departures", "total_legs", "station_id"],
            ascending=[True, False, True],
            kind="mergesort",
        )
        .head(10)[
            [
                "station_id",
                "station_name",
                "departures",
                "arrivals",
                "arrivals_minus_departures",
                "abs_difference_share_pct",
            ]
        ]
        .to_string(index=False)
    )
    busy = imbalance[imbalance["total_legs"] >= 1000].copy()
    print(
        "  activity >= 1000 legs: count=",
        len(busy),
        " max abs share pct=",
        round(float(busy["abs_difference_share_pct"].max()), 2),
        " count abs share >= 10%=",
        int((busy["abs_difference_share_pct"] >= 10).sum()),
        " count abs share >= 20%=",
        int((busy["abs_difference_share_pct"] >= 20).sum()),
    )
    print("  highest relative gaps among stations with >= 1000 legs:")
    print(
        busy.sort_values(
            ["abs_difference_share_pct", "abs_difference", "station_id"],
            ascending=[False, False, True],
            kind="mergesort",
        )
        .head(10)[
            [
                "station_id",
                "station_name",
                "departures",
                "arrivals",
                "arrivals_minus_departures",
                "total_legs",
                "abs_difference_share_pct",
            ]
        ]
        .to_string(index=False)
    )

    peak = tables["station_peak_flows.csv"]
    print("\nWEEKDAY COMMUTE-WINDOW FLOWS (start hours 07-09 and 16-18; NOT INVENTORY)")
    print("  AM top arrivals-minus-departures:")
    print(
        peak.sort_values(
            ["am_arrivals_minus_departures", "station_id"],
            ascending=[False, True],
            kind="mergesort",
        )
        .head(8)[
            [
                "station_id",
                "station_name",
                "am_departures",
                "am_arrivals",
                "am_arrivals_minus_departures",
            ]
        ]
        .to_string(index=False)
    )
    print("  AM top departures-minus-arrivals:")
    print(
        peak.assign(dep_minus_arr=peak["am_departures"] - peak["am_arrivals"])
        .sort_values(["dep_minus_arr", "station_id"], ascending=[False, True], kind="mergesort")
        .head(8)[
            [
                "station_id",
                "station_name",
                "am_departures",
                "am_arrivals",
                "am_arrivals_minus_departures",
            ]
        ]
        .to_string(index=False)
    )
    print("  PM top arrivals-minus-departures:")
    print(
        peak.sort_values(
            ["pm_arrivals_minus_departures", "station_id"],
            ascending=[False, True],
            kind="mergesort",
        )
        .head(8)[
            [
                "station_id",
                "station_name",
                "pm_departures",
                "pm_arrivals",
                "pm_arrivals_minus_departures",
            ]
        ]
        .to_string(index=False)
    )
    print("  PM top departures-minus-arrivals:")
    print(
        peak.assign(dep_arr=peak["pm_departures"] - peak["pm_arrivals"])
        .sort_values(["dep_arr", "station_id"], ascending=[False, True], kind="mergesort")
        .head(8)[
            [
                "station_id",
                "station_name",
                "pm_departures",
                "pm_arrivals",
                "pm_arrivals_minus_departures",
            ]
        ]
        .to_string(index=False)
    )

    print("\nLIVE GBFS EXACT-MATCH MAPPING")
    print(
        f"  live check time (UTC): {live_meta['live_checked_at'].isoformat()}; "
        f"discovery={live_meta['discovery_url']}; info={live_meta['info_url']}"
    )
    print(
        f"  live info version={live_meta['info_version']}; "
        f"info last_updated={format_epoch_utc(live_meta['info_last_updated'])}"
    )
    for key in (
        "live_stations_total",
        "live_stations_with_short_name",
        "live_stations_without_short_name",
        "live_duplicate_short_names",
        "live_short_name_overlap_with_station_id",
        "historical_ids_total",
        "matched_ids",
        "ambiguous_ids",
        "unmatched_ids",
        "matched_id_pct",
        "unmatched_id_pct",
        "matched_to_live_station_id_ids",
        "origin_legs_total",
        "origin_legs_matched",
        "origin_trip_matched_pct",
        "destination_legs_total",
        "destination_legs_matched",
        "destination_trip_matched_pct",
        "all_legs_total",
        "all_legs_matched",
        "all_legs_matched_pct",
        "trips_with_origin_matched",
        "trips_with_origin_matched_pct_all_trips",
        "trips_with_origin_unmatched_id",
        "trips_with_destination_matched",
        "trips_with_destination_matched_pct_all_trips",
        "trips_with_destination_unmatched_id",
        "trips_with_both_origin_and_destination_matched",
        "trips_with_both_origin_and_destination_matched_pct_all_trips",
        "trips_with_both_origin_and_destination_matched_pct_of_both_identified",
        "trips_with_at_least_one_matched_station",
        "trips_with_at_least_one_matched_station_pct_all_trips",
        "trips_with_at_least_one_unmatched_station_id",
        "trips_with_at_least_one_unmatched_station_id_pct_all_trips",
        "unmatched_virtual_ids",
        "unmatched_virtual_legs",
        "unmatched_other_ids",
        "unmatched_other_legs",
        "multi_name_ids",
        "matched_live_name_not_in_historical_names",
        "live_short_names_not_in_historical",
    ):
        print(f"  {key}: {mapping.get(key)}")
    mapping_table = tables["station_id_mapping.csv"]
    print("  largest unmatched IDs by total legs:")
    print(
        mapping_table[mapping_table["mapping_status"] != "matched"]
        .sort_values(["total_legs", "station_id"], ascending=[False, True], kind="mergesort")
        .head(15)[
            [
                "station_id",
                "historical_names",
                "departure_legs",
                "arrival_legs",
                "total_legs",
                "mapping_status",
            ]
        ]
        .to_string(index=False)
    )

def print_validation(checks: Sequence[tuple[str, bool, str]]) -> None:
    print("\nRECONCILIATION CHECKS")
    for name, passed, detail in checks:
        print(f"  [{'PASS' if passed else 'FAIL'}] {name} ({detail})")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Phase 1A historical Bay Wheels trip analysis."
    )
    parser.add_argument(
        "--input",
        default=str(DEFAULT_INPUT),
        help="Path to the historical trip ZIP (default: data/raw/202611-baywheels-tripdata.zip)",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory for processed CSV tables (default: data/processed)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    input_path = Path(args.input).resolve()
    output_dir = Path(args.output_dir).resolve()
    run_time = datetime.now(timezone.utc)
    try:
        file_size = input_path.stat().st_size
        raw = read_raw_csv(input_path)
        df, raw_report = prepare_trips(raw)
        live_stations, live_meta = fetch_live_station_information()
        tables, analysis = analyze_trips(df, live_stations)
        checks = validate_outputs(df, tables)
        print_summary(
            input_path,
            file_size,
            raw_report,
            tables,
            analysis,
            live_meta,
            run_time,
        )
        print_validation(checks)
        failed = [name for name, passed, _ in checks if not passed]
        if failed:
            print("ERROR: reconciliation checks failed:", failed, file=sys.stderr)
            return 1
        write_tables(tables, output_dir)
        print(f"\nWROTE {len(TABLE_ORDER)} tables to {output_dir}")
        for filename in TABLE_ORDER:
            frame = tables[filename]
            print(f"  {filename}: {len(frame)} rows x {len(frame.columns)} columns")
        print("\nAll source records accounted for; reconciliation checks passed.")
        return 0
    except Exception as exc:  # noqa: BLE001 - show a clear CLI error and nonzero exit
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
