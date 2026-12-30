"""Tests for Phase 1A trip-data analysis logic.

Synthetic fixtures cover negative/DST durations, missing station IDs, exact
GBFS short_name matching, ambiguous live mappings, and output reconciliation.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts import analyze_trip_data as analysis  # noqa: E402


def trip(
    ride_id: str,
    rideable_type: str,
    started_at: str,
    ended_at: str,
    start_station_name: str,
    start_station_id: str,
    end_station_name: str,
    end_station_id: str,
    start_lat: str,
    start_lng: str,
    end_lat: str,
    end_lng: str,
    member_casual: str,
) -> dict[str, str]:
    return {
        "ride_id": ride_id,
        "rideable_type": rideable_type,
        "started_at": started_at,
        "ended_at": ended_at,
        "start_station_name": start_station_name,
        "start_station_id": start_station_id,
        "end_station_name": end_station_name,
        "end_station_id": end_station_id,
        "start_lat": start_lat,
        "start_lng": start_lng,
        "end_lat": end_lat,
        "end_lng": end_lng,
        "member_casual": member_casual,
    }


# November 1, 2026 is a Sunday (DST fall-back); November 2 is a Monday;
# November 7 is a Saturday. Hours 7-9 and 16-18 on weekdays are peak windows.
RAW_ROWS = [
    trip(  # negative duration, starts and ends inside the fall-back hour
        "ride-a", "electric_bike",
        "2026-11-01 01:30:00.000", "2026-11-01 01:10:00.000",
        "Alpha", "A", "Beta", "B",
        "37.7", "-122.4", "37.8", "-122.39", "member",
    ),
    trip(  # valid trip that starts inside the fall-back hour
        "ride-b", "classic_bike",
        "2026-11-01 01:45:00.000", "2026-11-01 02:15:00.000",
        "Alpha", "A", "Gamma", "C",
        "37.7", "-122.4", "37.8", "-122.39", "casual",
    ),
    trip(  # Monday AM peak
        "ride-c", "electric_bike",
        "2026-11-02 07:05:00.000", "2026-11-02 07:15:00.000",
        "Alpha", "A", "Beta", "B",
        "37.7", "-122.4", "37.8", "-122.39", "member",
    ),
    trip(  # Monday AM peak with missing origin identity
        "ride-d", "electric_bike",
        "2026-11-02 08:30:00.000", "2026-11-02 08:45:00.000",
        "", "", "Beta", "B",
        "37.7", "-122.4", "37.8", "-122.39", "casual",
    ),
    trip(  # Monday PM peak
        "ride-e", "classic_bike",
        "2026-11-02 17:05:00.000", "2026-11-02 17:08:30.000",
        "Beta", "B", "Alpha", "A",
        "37.8", "-122.31", "37.7", "-122.4", "member",
    ),
    trip(  # Saturday midday, name variant, missing destination ID (name present)
        "ride-f", "electric_bike",
        "2026-11-07 12:00:00.000", "2026-11-07 12:30:00.000",
        "Alpha (old)", "A", "Beta", "",
        "37.7", "-122.4", "", "", "casual",
    ),
    trip(  # Monday PM peak, short duration
        "ride-g", "electric_bike",
        "2026-11-02 16:20:00.000", "2026-11-02 16:20:30.000",
        "Gamma", "C", "Alpha", "A",
        "37.8", "-122.31", "37.7", "-122.4", "member",
    ),
    trip(  # Monday AM peak, long duration (>2h but <=24h)
        "ride-h", "classic_bike",
        "2026-11-02 09:30:00.000", "2026-11-02 12:31:00.000",
        "Delta", "D", "Epsilon", "E",
        "37.75", "-122.42", "37.76", "-122.41", "casual",
    ),
    trip(  # Monday midday, zero duration and unmatched ID
        "ride-i", "electric_bike",
        "2026-11-02 10:15:00.000", "2026-11-02 10:15:00.000",
        "Unknown Name", "U", "Unknown Name", "U",
        "37.7", "-122.4", "37.7", "-122.4", "member",
    ),
    trip(  # Monday midday, >24h duration
        "ride-j", "electric_bike",
        "2026-11-02 10:00:00.000", "2026-11-03 10:00:01.000",
        "Epsilon", "E", "Epsilon", "E",
        "37.76", "-122.41", "37.76", "-122.41", "member",
    ),
]

# D is duplicated; u is a case-variant of historical U; X has no historical trips;
# one live station has no short_name. Live station_id values never equal history IDs.
LIVE_STATIONS = [
    {"station_id": "live-a", "short_name": "A", "name": "Alpha"},
    {"station_id": "live-b", "short_name": "B", "name": "Beta"},
    {"station_id": "live-c", "short_name": "C", "name": "Gamma"},
    {"station_id": "live-d-1", "short_name": "D", "name": "Delta One"},
    {"station_id": "live-d-2", "short_name": "D", "name": "Delta Two"},
    {"station_id": "live-e", "short_name": "E", "name": "Epsilon"},
    {"station_id": "live-u", "short_name": "u", "name": "Lowercase u"},
    {"station_id": "live-x", "short_name": "X", "name": "Extra"},
    {"station_id": "live-no-short", "name": "No Short"},
]


def raw_frame() -> pd.DataFrame:
    return pd.DataFrame(RAW_ROWS, columns=analysis.EXPECTED_COLUMNS)


class PrepareTripsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.df, cls.report = analysis.prepare_trips(raw_frame())

    def test_load_validation_and_missing_counts(self) -> None:
        self.assertEqual(self.report["total_rows"], 10)
        self.assertEqual(self.report["columns"], analysis.EXPECTED_COLUMNS)
        self.assertEqual(self.report["blank_ride_ids"], 0)
        self.assertEqual(self.report["duplicate_ride_ids"], 0)
        self.assertEqual(self.report["missing_blank_counts"]["start_station_id"], 1)
        self.assertEqual(self.report["missing_blank_counts"]["end_station_id"], 1)
        self.assertEqual(self.report["missing_blank_counts"]["start_station_name"], 1)
        self.assertEqual(self.report["missing_blank_counts"]["end_station_name"], 0)
        self.assertEqual(self.report["timestamp"]["start_parse_failures"], 0)
        self.assertEqual(self.report["timestamp"]["end_parse_failures"], 0)
        self.assertEqual(self.report["timestamp"]["explicit_timezone_offsets"], 0)
        self.assertEqual(self.report["timestamp"]["start_months"], {"2026-11": 10})
        self.assertEqual(self.report["station_ids"]["distinct_union"], 6)
        self.assertIsNone(self.df["started_at_dt"].dt.tz)
        self.assertEqual(self.report["coordinate_missing"]["end_lat"], 1)

    def test_duration_flags_and_dst_ambiguity(self) -> None:
        df = self.df
        self.assertEqual(int(df["is_valid_duration"].sum()), 7)
        self.assertEqual(int(df["is_negative_duration"].sum()), 1)
        self.assertEqual(int(df["is_zero_duration"].sum()), 1)
        self.assertEqual(int(df["is_short_duration"].sum()), 1)
        self.assertEqual(int(df["is_long_duration_over_2h"].sum()), 2)
        self.assertEqual(int(df["is_long_duration_over_24h"].sum()), 1)
        self.assertEqual(int(df["duration_seconds"].isna().sum()), 0)
        self.assertFalse(bool(df.loc[0, "is_valid_duration"]))
        self.assertAlmostEqual(float(df.loc[0, "duration_seconds"]), -1200.0)
        self.assertFalse(bool(df.loc[8, "is_valid_duration"]))
        self.assertTrue(bool(df.loc[8, "is_zero_duration"]))
        self.assertFalse(bool(df.loc[9, "is_valid_duration"]))
        self.assertTrue(bool(df.loc[9, "is_long_duration_over_24h"]))
        self.assertAlmostEqual(float(df.loc[9, "duration_seconds"]), 86401.0)

        dst = self.report["dst"]
        self.assertEqual(dst["start_hour_trips"], 2)
        self.assertEqual(dst["end_hour_trips"], 1)
        self.assertEqual(dst["either_timestamp_in_hour_trips"], 2)
        self.assertEqual(dst["negative_trips"], 1)
        self.assertEqual(dst["negative_trips_in_start_hour"], 1)
        self.assertEqual(dst["negative_trips_outside_start_hour"], 0)
        self.assertTrue(bool(df.loc[0, "is_dst_ambiguous"]))
        self.assertTrue(bool(df.loc[1, "is_dst_ambiguous"]))
        self.assertFalse(bool(df.loc[2, "is_dst_ambiguous"]))
        # Ambiguous timestamps remain as recorded and are never repaired.
        self.assertEqual(
            str(df.loc[0, "started_at_dt"]), "2026-11-01 01:30:00"
        )
        self.assertEqual(
            str(df.loc[0, "ended_at_dt"]), "2026-11-01 01:10:00"
        )

    def test_duration_summary_uses_valid_records_only(self) -> None:
        row = analysis.duration_summary_row(self.df)
        self.assertEqual(row["total_trips"], 10)
        self.assertEqual(row["valid_duration_trips"], 7)
        self.assertEqual(row["negative_duration_trips"], 1)
        self.assertEqual(row["zero_duration_trips"], 1)
        self.assertEqual(row["short_duration_under_60s_trips"], 1)
        self.assertEqual(row["long_duration_over_2h_trips"], 2)
        self.assertEqual(row["long_duration_over_24h_trips"], 1)
        self.assertEqual(row["missing_or_unparseable_duration_trips"], 0)
        # Valid seconds: 1800, 600, 900, 210, 1800, 30, 10860.
        self.assertEqual(row["mean_duration_seconds_valid"], 2314.29)
        self.assertEqual(row["median_duration_seconds_valid"], 900.0)
        self.assertEqual(row["mean_duration_minutes_valid"], 38.57)
        self.assertEqual(row["median_duration_minutes_valid"], 15.0)
        self.assertEqual(row["mean_duration_minutes_excluding_over_2h"], 14.83)
        self.assertEqual(row["median_duration_minutes_excluding_over_2h"], 12.5)
        self.assertEqual(row["min_duration_seconds_all"], -1200.0)
        self.assertEqual(row["max_duration_seconds_all"], 86401.0)


class SummaryAndStationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.df, cls.report = analysis.prepare_trips(raw_frame())
        cls.tables, cls.summary = analysis.analyze_trips(cls.df, LIVE_STATIONS)

    def test_time_and_rider_tables(self) -> None:
        tables = self.tables
        daily = tables["daily_trip_counts.csv"].set_index("date")
        self.assertEqual(daily.loc["2026-11-01", "trips"], 2)
        self.assertEqual(daily.loc["2026-11-02", "trips"], 7)
        self.assertEqual(daily.loc["2026-11-07", "trips"], 1)
        self.assertEqual(int(daily["trips"].sum()), 10)

        hourly = tables["hourly_trip_counts.csv"].set_index("hour")
        self.assertEqual(int(hourly["departures"].sum()), 10)
        self.assertEqual(int(hourly["arrivals"].sum()), 10)
        self.assertEqual(hourly.loc[1, "departures"], 2)
        self.assertEqual(hourly.loc[1, "arrivals"], 1)
        self.assertEqual(hourly.loc[10, "departures"], 2)
        self.assertEqual(hourly.loc[12, "departures"], 1)
        self.assertEqual(hourly.loc[12, "arrivals"], 2)
        self.assertEqual(hourly.loc[17, "departures"], 1)
        self.assertEqual(hourly.loc[17, "arrivals"], 1)

        weekday = tables["weekday_trip_counts.csv"].set_index("weekday")
        self.assertEqual(len(weekday), 7)
        self.assertEqual(weekday.loc["Monday", "trips"], 7)
        self.assertEqual(weekday.loc["Monday", "days_with_trips"], 1)
        self.assertEqual(weekday.loc["Sunday", "trips"], 2)
        self.assertEqual(weekday.loc["Saturday", "trips"], 1)
        self.assertEqual(weekday.loc["Tuesday", "trips"], 0)
        self.assertEqual(int(weekday["trips"].sum()), 10)

        weekday_hour = tables["weekday_hour_trip_counts.csv"]
        self.assertEqual(len(weekday_hour), 168)
        self.assertEqual(int(weekday_hour["departures"].sum()), 10)
        monday = weekday_hour[weekday_hour["weekday"] == "Monday"].set_index("hour")
        self.assertEqual(monday.loc[10, "departures"], 2)
        self.assertEqual(monday.loc[17, "departures"], 1)
        self.assertFalse(bool(monday.loc[17, "is_weekend"]))

        day_type = tables["weekday_weekend_summary.csv"].set_index("day_type")
        self.assertEqual(day_type.loc["Weekday", "days"], 1)
        self.assertEqual(day_type.loc["Weekday", "trips"], 7)
        self.assertEqual(day_type.loc["Weekday", "morning_peak_departures_0700_0959"], 3)
        self.assertEqual(day_type.loc["Weekday", "midday_departures_1000_1559"], 2)
        self.assertEqual(day_type.loc["Weekday", "evening_peak_departures_1600_1859"], 2)
        self.assertEqual(day_type.loc["Weekday", "morning_peak_share_pct"], 42.86)
        self.assertEqual(day_type.loc["Weekday", "evening_peak_share_pct"], 28.57)
        self.assertEqual(day_type.loc["Weekend", "days"], 2)
        self.assertEqual(day_type.loc["Weekend", "trips"], 3)
        self.assertEqual(day_type.loc["Weekend", "morning_peak_departures_0700_0959"], 0)
        self.assertEqual(day_type.loc["Weekend", "midday_departures_1000_1559"], 1)
        self.assertEqual(day_type.loc["Weekend", "midday_share_pct"], 33.33)

        rider = tables["rider_type_summary.csv"].set_index(["segment_type", "segment"])
        self.assertEqual(rider.loc[("rideable_type", "electric_bike"), "trips"], 7)
        self.assertEqual(rider.loc[("rideable_type", "classic_bike"), "trips"], 3)
        self.assertEqual(rider.loc[("member_casual", "member"), "trips"], 6)
        self.assertEqual(rider.loc[("member_casual", "casual"), "trips"], 4)
        self.assertEqual(rider.loc[("member_casual", "member"), "share_of_trips_pct"], 60.0)

    def test_station_counts_skip_missing_ids_and_preserve_unmatched(self) -> None:
        tables = self.tables
        station = self.summary["station"]
        self.assertEqual(station["origin_identified_trips"], 9)
        self.assertEqual(station["origin_identified_pct"], 90.0)
        self.assertEqual(station["destination_identified_trips"], 9)
        self.assertEqual(station["destination_identified_pct"], 90.0)
        self.assertEqual(station["both_identified_trips"], 8)
        self.assertEqual(station["both_identified_pct"], 80.0)
        self.assertEqual(station["neither_identified_trips"], 0)
        self.assertEqual(station["distinct_departure_stations"], 6)
        self.assertEqual(station["distinct_arrival_stations"], 5)
        self.assertEqual(station["distinct_union_stations"], 6)
        self.assertEqual(station["stations_in_both"], 5)

        departures = tables["station_departures.csv"]
        arrivals = tables["station_arrivals.csv"]
        imbalance = tables["station_imbalance.csv"]
        peak = tables["station_peak_flows.csv"]
        for table in (departures, arrivals, imbalance, peak):
            ids = table["station_id"]
            self.assertFalse(ids.isna().any())
            self.assertEqual(int((ids.str.strip() == "").sum()), 0)
        self.assertEqual(
            departures.set_index("station_id")["departures"].to_dict(),
            {"A": 4, "B": 1, "C": 1, "D": 1, "E": 1, "U": 1},
        )
        self.assertEqual(
            arrivals.set_index("station_id")["arrivals"].to_dict(),
            {"A": 2, "B": 3, "C": 1, "E": 2, "U": 1},
        )
        self.assertEqual(int(departures["departures"].sum()), 9)
        self.assertEqual(int(arrivals["arrivals"].sum()), 9)
        self.assertEqual(len(imbalance), 6)
        imbalance_by_id = imbalance.set_index("station_id")
        self.assertEqual(imbalance_by_id.loc["A", "arrivals_minus_departures"], -2)
        self.assertEqual(imbalance_by_id.loc["D", "arrivals_minus_departures"], -1)
        self.assertEqual(imbalance_by_id.loc["B", "arrivals_minus_departures"], 2)
        self.assertEqual(int(imbalance["total_legs"].sum()), 18)

        peak_by_id = peak.set_index("station_id")
        self.assertEqual(peak_by_id.loc["A", "am_departures"], 1)
        self.assertEqual(peak_by_id.loc["A", "am_arrivals"], 0)
        self.assertEqual(peak_by_id.loc["B", "am_arrivals"], 2)
        self.assertEqual(peak_by_id.loc["D", "am_departures"], 1)
        self.assertEqual(peak_by_id.loc["E", "am_arrivals"], 1)
        self.assertEqual(peak_by_id.loc["A", "pm_arrivals"], 2)
        self.assertEqual(peak_by_id.loc["B", "pm_departures"], 1)
        self.assertEqual(peak_by_id.loc["C", "pm_departures"], 1)
        self.assertEqual(int(peak["am_departures"].sum()), 2)
        self.assertEqual(int(peak["am_arrivals"].sum()), 3)
        self.assertEqual(int(peak["pm_departures"].sum()), 2)
        self.assertEqual(int(peak["pm_arrivals"].sum()), 2)

    def test_exact_short_name_mapping_and_ambiguity(self) -> None:
        tables = self.tables
        mapping = tables["station_id_mapping.csv"].set_index("station_id")
        self.assertEqual(
            mapping["mapping_status"].to_dict(),
            {
                "A": "matched",
                "B": "matched",
                "C": "matched",
                "D": "ambiguous",
                "E": "matched",
                "U": "unmatched",
            },
        )
        self.assertFalse(bool(mapping["matched_live_station_id"].any()))
        self.assertEqual(
            mapping["matched_live_short_name"].to_dict(),
            {"A": True, "B": True, "C": True, "D": False, "E": True, "U": False},
        )
        self.assertEqual(mapping.loc["A", "name_variant_count"], 2)
        self.assertEqual(mapping.loc["A", "historical_names"], "Alpha | Alpha (old)")
        self.assertTrue(bool(mapping.loc["A", "live_name_in_historical_names"]))
        self.assertEqual(mapping.loc["D", "live_short_name"], "")
        self.assertEqual(mapping.loc["D", "live_station_id"], "")
        self.assertEqual(mapping.loc["D", "live_name_in_historical_names"], "")
        self.assertEqual(mapping.loc["U", "live_short_name"], "")
        self.assertEqual(mapping.loc["B", "live_station_id"], "live-b")

        summary = self.summary["mapping"]
        self.assertEqual(summary["live_stations_total"], 9)
        self.assertEqual(summary["live_stations_with_short_name"], 8)
        self.assertEqual(summary["live_stations_without_short_name"], 1)
        self.assertEqual(summary["live_duplicate_short_names"], {"D": 2})
        self.assertEqual(summary["live_short_name_overlap_with_station_id"], 0)
        self.assertEqual(summary["live_short_names_not_in_historical"], ["X", "u"])
        self.assertEqual(summary["historical_ids_total"], 6)
        self.assertEqual(summary["matched_ids"], 4)
        self.assertEqual(summary["ambiguous_ids"], 1)
        self.assertEqual(summary["unmatched_ids"], 1)
        self.assertEqual(summary["matched_to_live_station_id_ids"], 0)
        self.assertEqual(summary["matched_id_pct"], 66.67)
        self.assertEqual(summary["unmatched_id_pct"], 16.67)
        # Only exact short_name matches count; D (ambiguous) and U (unmatched) stay in the tables.
        self.assertEqual(summary["origin_legs_total"], 9)
        self.assertEqual(summary["origin_legs_matched"], 7)
        self.assertEqual(summary["origin_trip_matched_pct"], 77.78)
        self.assertEqual(summary["destination_legs_total"], 9)
        self.assertEqual(summary["destination_legs_matched"], 8)
        self.assertEqual(summary["destination_trip_matched_pct"], 88.89)
        self.assertEqual(summary["all_legs_total"], 18)
        self.assertEqual(summary["all_legs_matched"], 15)
        self.assertEqual(summary["all_legs_matched_pct"], 83.33)
        # Trip-level coverage: 7/8 identified origins and 8/9 identified destinations matched.
        self.assertEqual(summary["trips_with_origin_matched"], 7)
        self.assertEqual(summary["trips_with_origin_matched_pct_all_trips"], 70.0)
        self.assertEqual(summary["trips_with_origin_unmatched_id"], 2)
        self.assertEqual(summary["trips_with_destination_matched"], 8)
        self.assertEqual(
            summary["trips_with_destination_matched_pct_all_trips"], 80.0
        )
        self.assertEqual(summary["trips_with_destination_unmatched_id"], 1)
        self.assertEqual(summary["trips_with_both_origin_and_destination_matched"], 6)
        self.assertEqual(
            summary["trips_with_both_origin_and_destination_matched_pct_all_trips"],
            60.0,
        )
        self.assertEqual(
            summary["trips_with_both_origin_and_destination_matched_pct_of_both_identified"],
            75.0,
        )
        self.assertEqual(summary["trips_with_at_least_one_matched_station"], 9)
        self.assertEqual(
            summary["trips_with_at_least_one_matched_station_pct_all_trips"], 90.0
        )
        self.assertEqual(
            summary["trips_with_at_least_one_unmatched_station_id"], 2
        )
        self.assertEqual(
            summary["trips_with_at_least_one_unmatched_station_id_pct_all_trips"],
            20.0,
        )
        self.assertEqual(summary["unmatched_virtual_ids"], 0)
        self.assertEqual(summary["unmatched_virtual_legs"], 0)
        self.assertEqual(summary["unmatched_other_ids"], 2)
        self.assertEqual(summary["unmatched_other_legs"], 3)
        self.assertEqual(summary["multi_name_ids"], ["A"])
        self.assertEqual(summary["matched_live_name_not_in_historical_names"], [])

        departures = tables["station_departures.csv"].set_index("station_id")
        self.assertEqual(
            departures["matched_live_short_name"].to_dict(),
            {"A": True, "B": True, "C": True, "D": False, "E": True, "U": False},
        )

    def test_reconciliation_and_determinism(self) -> None:
        checks = analysis.validate_outputs(self.df, self.tables)
        self.assertEqual(len(checks), 23)
        failed = [check for check in checks if not check[1]]
        self.assertEqual(failed, [])
        self.assertTrue(
            any("peak-flow AM departures" in check[0] and check[1] for check in checks)
        )

        tables_again, summary_again = analysis.analyze_trips(self.df, LIVE_STATIONS)
        self.assertEqual(set(self.tables), set(tables_again))
        for name in self.tables:
            self.assertEqual(
                self.tables[name].to_csv(index=False),
                tables_again[name].to_csv(index=False),
                msg=f"Non-deterministic output for {name}",
            )
        self.assertEqual(self.summary["mapping"], summary_again["mapping"])

        tampered = {
            name: frame.copy() for name, frame in self.tables.items()
        }
        tampered["daily_trip_counts.csv"].loc[0, "trips"] += 1
        tampered_checks = analysis.validate_outputs(self.df, tampered)
        self.assertFalse(all(check[1] for check in tampered_checks))


if __name__ == "__main__":
    unittest.main()
