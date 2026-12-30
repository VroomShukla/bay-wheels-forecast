"""Tests for GBFS parsing, joining, classification, and fetch errors."""
from __future__ import annotations

import copy
import io
import json
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from app.gbfs_client import (
    CATEGORY_ACTIVE,
    CATEGORY_INCOMPLETE,
    CATEGORY_STALE,
    CATEGORY_UNAVAILABLE,
    DISCOVERY_URL,
    GBFSError,
    Snapshot,
    build_snapshot,
    fetch_json,
    fetch_snapshot,
    parse_discovery,
    parse_station_feed,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FETCHED_AT = 1800000000.0
EN_INFO_URL = "https://example.test/en/station_information.json"
EN_STATUS_URL = "https://example.test/en/station_status.json"


def load_fixture(name: str) -> dict:
    with (FIXTURES / name).open(encoding="utf-8") as handle:
        return json.load(handle)


class FakeResponse:
    def __init__(self, status: int = 200, body: bytes = b"{}"):
        self.status = status
        self._body = body

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args) -> bool:
        return False

    def read(self) -> bytes:
        return self._body


class FixtureTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.discovery_payload = load_fixture("discovery.json")
        cls.info_payload = load_fixture("station_information.json")
        cls.status_payload = load_fixture("station_status.json")
        cls.snapshot = build_snapshot(
            cls.discovery_payload,
            cls.info_payload,
            cls.status_payload,
            fetched_at=FETCHED_AT,
        )

    def station(self, station_id: str):
        for station in self.snapshot.stations:
            if station.station_id == station_id:
                return station
        self.fail(f"Station not found: {station_id}")


class ParsingTests(FixtureTestCase):
    def test_discovery_selects_english_feeds_when_another_language_is_first(self):
        discovered = parse_discovery(self.discovery_payload)
        self.assertEqual(discovered.info_url, EN_INFO_URL)
        self.assertEqual(discovered.status_url, EN_STATUS_URL)
        self.assertEqual(discovered.version, "2.3")
        self.assertEqual(discovered.ttl, 60.0)

    def test_discovery_requires_english_block_and_both_station_feeds(self):
        missing_english = copy.deepcopy(self.discovery_payload)
        del missing_english["data"]["en"]
        with self.assertRaisesRegex(GBFSError, "English"):
            parse_discovery(missing_english)

        missing_status = copy.deepcopy(self.discovery_payload)
        missing_status["data"]["en"]["feeds"] = [
            feed
            for feed in missing_status["data"]["en"]["feeds"]
            if feed["name"] != "station_status"
        ]
        with self.assertRaisesRegex(GBFSError, "station_status"):
            parse_discovery(missing_status)

    def test_station_feed_reads_data_stations_directly_and_rejects_language_wrapper(self):
        feed = parse_station_feed(self.info_payload, "station_information")
        self.assertEqual(len(feed.stations), 12)
        self.assertEqual(feed.stations[0]["station_id"], "00123")
        self.assertEqual(feed.version, "2.3")

        language_wrapped = {
            "data": {"en": {"stations": self.info_payload["data"]["stations"]}},
            "last_updated": 1799999980,
            "ttl": 60,
            "version": "2.3",
        }
        with self.assertRaisesRegex(GBFSError, "data.stations"):
            parse_station_feed(language_wrapped, "station_information")

    def test_station_feed_rejects_non_string_and_duplicate_station_ids(self):
        bad_id = copy.deepcopy(self.info_payload)
        bad_id["data"]["stations"][0]["station_id"] = 123
        with self.assertRaisesRegex(GBFSError, "string 'station_id'"):
            parse_station_feed(bad_id, "station_information")

        duplicate = copy.deepcopy(self.info_payload)
        duplicate["data"]["stations"][1]["station_id"] = "00123"
        with self.assertRaisesRegex(GBFSError, "duplicate station_id"):
            parse_station_feed(duplicate, "station_information")

    def test_feed_missing_stations_list_is_rejected(self):
        bad_shape = copy.deepcopy(self.status_payload)
        bad_shape["data"] = {"stations": {"not": "a list"}}
        with self.assertRaisesRegex(GBFSError, "data.stations"):
            parse_station_feed(bad_shape, "station_status")


class JoinAndQualityTests(FixtureTestCase):
    def test_join_preserves_all_ids_as_strings_and_unmatched_records(self):
        summary = self.snapshot.summary
        self.assertEqual(summary.total_stations, 13)
        self.assertEqual(summary.info_records, 12)
        self.assertEqual(summary.status_records, 12)
        self.assertEqual(summary.matched, 11)
        self.assertEqual(summary.info_only, 1)
        self.assertEqual(summary.status_only, 1)
        ids = [station.station_id for station in self.snapshot.stations]
        self.assertIn("00123", ids)
        self.assertIn("1234567890123456789", ids)
        self.assertIn("SF-INFO-ONLY", ids)
        self.assertIn("SF-STATUS-ONLY", ids)
        self.assertTrue(all(isinstance(station_id, str) for station_id in ids))

    def test_integer_flags_are_parsed_strictly(self):
        fresh = self.station("00123")
        self.assertIs(fresh.is_installed, True)
        self.assertIs(fresh.is_renting, True)
        self.assertIs(fresh.is_returning, True)

        closed = self.station("SF-UNAVAILABLE")
        self.assertIs(closed.is_installed, True)
        self.assertIs(closed.is_renting, False)
        self.assertIs(closed.is_returning, False)
        self.assertTrue(closed.is_unavailable)

        bad_flag = self.station("SF-INVALID-FLAG")
        self.assertIs(bad_flag.is_installed, True)
        self.assertIs(bad_flag.is_renting, True)
        self.assertIsNone(bad_flag.is_returning)
        self.assertFalse(bad_flag.is_unavailable)
        self.assertEqual(bad_flag.category, CATEGORY_INCOMPLETE)

    def test_staleness_comes_from_last_reported_and_fetch_time(self):
        self.assertIs(self.snapshot.status_feed_is_stale, True)
        self.assertIs(self.snapshot.info_feed_is_stale, False)
        self.assertIs(self.snapshot.discovery_feed_is_stale, False)
        self.assertAlmostEqual(self.snapshot.status_feed_age_seconds, 80.0)

        stale_virtual = self.station("SF-STALE-VIRTUAL")
        self.assertTrue(stale_virtual.is_stale)
        self.assertAlmostEqual(stale_virtual.report_age_seconds, 600.0)
        self.assertAlmostEqual(stale_virtual.report_lag_seconds, 520.0)
        self.assertEqual(stale_virtual.category, CATEGORY_STALE)
        self.assertIs(stale_virtual.is_renting, True)

        still_fresh = self.station("00123")
        self.assertFalse(still_fresh.is_stale)
        self.assertAlmostEqual(still_fresh.report_age_seconds, 100.0)
        self.assertEqual(still_fresh.category, CATEGORY_ACTIVE)

        missing_time = self.station("SF-NO-REPORT-TIME")
        self.assertIsNone(missing_time.last_reported)
        self.assertTrue(missing_time.is_stale)
        self.assertEqual(missing_time.category, CATEGORY_STALE)

        stale_closed = self.station("SF-STALE-UNAVAILABLE")
        self.assertTrue(stale_closed.is_stale)
        self.assertTrue(stale_closed.is_unavailable)
        self.assertEqual(stale_closed.category, CATEGORY_UNAVAILABLE)

        fresh_closed = self.station("SF-UNAVAILABLE")
        self.assertFalse(fresh_closed.is_stale)
        self.assertEqual(fresh_closed.category, CATEGORY_UNAVAILABLE)

    def test_category_counts_match_fixture_rules(self):
        summary = self.snapshot.summary
        self.assertEqual(summary.active, 5)
        self.assertEqual(summary.stale_category, 2)
        self.assertEqual(summary.unavailable_category, 2)
        self.assertEqual(summary.incomplete, 4)
        self.assertEqual(summary.stale_reports, 3)
        self.assertEqual(summary.unavailable, 2)

    def test_summary_excludes_stale_and_unavailable_from_current_counts(self):
        summary = self.snapshot.summary
        self.assertEqual(summary.renting_now, 8)
        self.assertEqual(summary.returning_now, 7)
        self.assertEqual(summary.fresh_available, 7)
        self.assertEqual(summary.no_bikes, 1)
        self.assertEqual(summary.no_docks, 0)
        self.assertEqual(summary.missing_bike_counts, 0)
        self.assertEqual(summary.missing_dock_counts, 1)

        # Zero-bike stale and unavailable stations must not count as ordinary empty stations.
        self.assertEqual(self.station("SF-STALE-VIRTUAL").num_bikes_available, 0)
        self.assertEqual(self.station("SF-UNAVAILABLE").num_bikes_available, 0)
        self.assertEqual(self.station("SF-STALE-UNAVAILABLE").num_bikes_available, 0)
        # The active empty station is the one station counted in no_bikes.
        self.assertEqual(self.station("1234567890123456789").num_bikes_available, 0)
        self.assertEqual(
            self.station("1234567890123456789").category, CATEGORY_ACTIVE
        )

    def test_nominal_capacity_is_preserved_and_missing_capacity_stays_none(self):
        mismatch = self.station("SF-CAP-MISMATCH")
        self.assertEqual(mismatch.capacity, 19)
        self.assertEqual(mismatch.num_bikes_available, 17)
        self.assertEqual(mismatch.num_docks_available, 3)
        self.assertEqual(
            mismatch.num_bikes_available + mismatch.num_docks_available, 20
        )

        missing_capacity = self.station("SF-NO-CAPACITY")
        self.assertIsNone(missing_capacity.capacity)
        self.assertIn(
            "Nominal capacity is missing or invalid.", missing_capacity.issues
        )

    def test_missing_dock_count_stays_none_and_is_not_zero(self):
        station = self.station("SF-MISSING-DOCKS")
        self.assertEqual(station.num_bikes_available, 3)
        self.assertIsNone(station.num_docks_available)
        self.assertEqual(station.category, CATEGORY_INCOMPLETE)
        self.assertFalse(station.is_stale)
        self.assertIn("num_docks_available is missing or invalid.", station.issues)
        self.assertEqual(self.snapshot.summary.no_docks, 0)

    def test_missing_bike_count_stays_none_and_is_not_zero(self):
        status_payload = copy.deepcopy(self.status_payload)
        for record in status_payload["data"]["stations"]:
            if record["station_id"] == "SF-NO-CAPACITY":
                del record["num_bikes_available"]
        snapshot = build_snapshot(
            self.discovery_payload,
            self.info_payload,
            status_payload,
            fetched_at=FETCHED_AT,
        )
        station = next(
            item for item in snapshot.stations if item.station_id == "SF-NO-CAPACITY"
        )
        self.assertIsNone(station.num_bikes_available)
        self.assertEqual(station.num_docks_available, 6)
        self.assertEqual(station.category, CATEGORY_INCOMPLETE)
        self.assertEqual(snapshot.summary.no_bikes, 1)
        self.assertEqual(snapshot.summary.missing_bike_counts, 1)

    def test_missing_coordinates_are_kept_but_marked_not_plottable(self):
        station = self.station("SF-NO-COORDS")
        self.assertFalse(station.plottable)
        self.assertEqual(station.lat, 37.72)
        self.assertIsNone(station.lon)
        self.assertEqual(station.category, CATEGORY_ACTIVE)
        self.assertIn("Longitude is missing or invalid.", station.issues)

        status_only = self.station("SF-STATUS-ONLY")
        self.assertFalse(status_only.plottable)
        self.assertFalse(status_only.has_information)
        self.assertTrue(status_only.has_status)
        self.assertIn("No matching station_information record.", status_only.issues)

        unplotted_ids = {
            item.station_id for item in self.snapshot.unplotted_stations
        }
        self.assertEqual(unplotted_ids, {"SF-NO-COORDS", "SF-STATUS-ONLY"})
        self.assertEqual(self.snapshot.summary.plottable, 11)
        self.assertEqual(self.snapshot.summary.not_plotted, 2)

    def test_information_only_and_status_only_records_are_preserved(self):
        info_only = self.station("SF-INFO-ONLY")
        self.assertTrue(info_only.has_information)
        self.assertFalse(info_only.has_status)
        self.assertEqual(info_only.category, CATEGORY_INCOMPLETE)
        self.assertTrue(info_only.plottable)
        self.assertIsNone(info_only.num_bikes_available)
        self.assertIsNone(info_only.is_renting)
        self.assertIn("No matching station_status record.", info_only.issues)

        status_only = self.station("SF-STATUS-ONLY")
        self.assertFalse(status_only.has_information)
        self.assertTrue(status_only.has_status)
        self.assertEqual(status_only.category, CATEGORY_INCOMPLETE)
        self.assertEqual(status_only.num_bikes_available, 5)
        self.assertEqual(status_only.num_docks_available, 7)
        self.assertIs(status_only.is_renting, True)

    def test_discovery_ttl_controls_cache_window(self):
        self.assertEqual(self.snapshot.cache_ttl_seconds, 60)

        discovery_payload = copy.deepcopy(self.discovery_payload)
        discovery_payload["ttl"] = 30
        snapshot = build_snapshot(
            discovery_payload,
            self.info_payload,
            self.status_payload,
            fetched_at=FETCHED_AT,
        )
        self.assertEqual(snapshot.cache_ttl_seconds, 30)


class FetchTests(FixtureTestCase):
    def test_fetch_json_reports_http_errors_timeouts_and_bad_json(self):
        http_error = urllib.error.HTTPError(
            "https://example.test/feed.json",
            503,
            "Service Unavailable",
            hdrs=None,
            fp=io.BytesIO(b""),
        )
        with patch(
            "app.gbfs_client.urllib.request.urlopen", side_effect=http_error
        ):
            with self.assertRaisesRegex(GBFSError, "HTTP 503"):
                fetch_json("https://example.test/feed.json", "station_status feed")

        with patch(
            "app.gbfs_client.urllib.request.urlopen",
            side_effect=TimeoutError("timed out"),
        ):
            with self.assertRaisesRegex(GBFSError, "timed out"):
                fetch_json("https://example.test/feed.json", "GBFS discovery feed")

        with patch(
            "app.gbfs_client.urllib.request.urlopen",
            return_value=FakeResponse(200, b"<html>not json</html>"),
        ):
            with self.assertRaisesRegex(GBFSError, "invalid JSON"):
                fetch_json("https://example.test/feed.json", "station_status feed")

        with patch(
            "app.gbfs_client.urllib.request.urlopen",
            return_value=FakeResponse(500, b"{}"),
        ):
            with self.assertRaisesRegex(GBFSError, "HTTP 500"):
                fetch_json("https://example.test/feed.json", "station_information feed")

    def test_fetch_snapshot_uses_discovered_urls(self):
        with patch(
            "app.gbfs_client.fetch_json",
            side_effect=[
                self.discovery_payload,
                self.info_payload,
                self.status_payload,
            ],
        ) as mocked_fetch:
            snapshot = fetch_snapshot()

        self.assertIsInstance(snapshot, Snapshot)
        self.assertEqual(snapshot.summary.total_stations, 13)
        self.assertEqual(
            [call.args[0] for call in mocked_fetch.call_args_list],
            [DISCOVERY_URL, EN_INFO_URL, EN_STATUS_URL],
        )

    def test_fetch_failure_propagates_and_returns_no_partial_snapshot(self):
        with patch(
            "app.gbfs_client.fetch_json",
            side_effect=[
                self.discovery_payload,
                self.info_payload,
                GBFSError("station_status feed request timed out"),
            ],
        ):
            with self.assertRaisesRegex(GBFSError, "station_status feed request timed out"):
                fetch_snapshot()


if __name__ == "__main__":
    unittest.main()
