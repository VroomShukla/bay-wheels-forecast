"""Tests for the Phase 2A station-inventory snapshot collector (mocked feeds)."""
from __future__ import annotations

import contextlib
import copy
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.gbfs_client import (  # noqa: E402
    DISCOVERY_URL,
    FetchedJSON,
    GBFSError,
    fetch_json_with_raw,
)
from scripts import collect_station_snapshot as collector  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
COLLECTED_AT = 1800000010.0  # 2027-01-15T08:00:10Z
TEST_DISCOVERY_URL = "https://example.test/gbfs.json"
EN_INFO_URL = "https://example.test/en/station_information.json"
EN_STATUS_URL = "https://example.test/en/station_status.json"


def load_fixture(name: str) -> dict:
    with (FIXTURES / name).open(encoding="utf-8") as handle:
        return json.load(handle)


def info_payload() -> dict:
    return load_fixture("station_information.json")


def status_payload() -> dict:
    payload = load_fixture("station_status.json")
    for record in payload["data"]["stations"]:
        record.setdefault("num_bikes_disabled", 0)
        record.setdefault("num_docks_disabled", 0)
        record.setdefault("num_ebikes_available", 0)
        if record["station_id"] == "00123":
            record["num_bikes_disabled"] = 2
            record["num_docks_disabled"] = 1
            record["num_ebikes_available"] = 5
        if record["station_id"] == "SF-MISSING-DOCKS":
            record.pop("num_ebikes_available", None)
    return payload


def discovery_payload() -> dict:
    return load_fixture("discovery.json")


def fetched(url: str, payload: dict, raw: bytes | None = None) -> FetchedJSON:
    raw_bytes = (
        raw
        if raw is not None
        else json.dumps(payload, ensure_ascii=True, sort_keys=True).encode("utf-8")
    )
    return FetchedJSON(
        url=url,
        payload=payload,
        raw_bytes=raw_bytes,
        content_type="application/json",
    )


def fixture_documents(
    *,
    discovery: dict | None = None,
    info: dict | None = None,
    status: dict | None = None,
) -> tuple[FetchedJSON, FetchedJSON, FetchedJSON]:
    discovery_payload_ = discovery if discovery is not None else discovery_payload()
    info_payload_ = info if info is not None else info_payload()
    status_payload_ = status if status is not None else status_payload()
    return (
        fetched(TEST_DISCOVERY_URL, discovery_payload_),
        fetched(EN_INFO_URL, info_payload_),
        fetched(EN_STATUS_URL, status_payload_),
    )


def fixture_collected(**kwargs):
    discovery_doc, info_doc, status_doc = fixture_documents(**kwargs)
    return collector.build_collected_snapshot(
        discovery_doc,
        info_doc,
        status_doc,
        collected_at_epoch=COLLECTED_AT,
    )


def row_by_id(collected, station_id: str) -> dict:
    for row in collected.observations:
        if row["station_id"] == station_id:
            return row
    raise AssertionError(f"Observation not found: {station_id}")


class FakeResponse:
    def __init__(self, status: int, body: bytes, content_type: str | None = None):
        self.status = status
        self._body = body
        self.headers = {"Content-Type": content_type} if content_type else {}

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args) -> bool:
        return False

    def read(self) -> bytes:
        return self._body


class FetchAndBuildTests(unittest.TestCase):
    def test_raw_fetch_preserves_original_bytes(self) -> None:
        raw = b'{"version":"2.3","data":{"stations":[]},"last_updated":1800000000}\n'
        with patch(
            "app.gbfs_client.urllib.request.urlopen",
            return_value=FakeResponse(200, raw, "application/json"),
        ):
            document = fetch_json_with_raw("https://example.test/feed.json", "test feed")
        self.assertEqual(document.raw_bytes, raw)
        self.assertEqual(document.payload["version"], "2.3")
        self.assertEqual(document.content_type, "application/json")
        self.assertEqual(document.url, "https://example.test/feed.json")

    def test_discovery_feed_selects_english_urls_and_collects_them(self) -> None:
        docs = fixture_documents()
        requested: list[str] = []

        def fake_fetch(url: str, label: str, timeout: float = 15.0) -> FetchedJSON:
            requested.append(url)
            self.assertRegex(label, r"feed")
            self.assertEqual(timeout, 5.0)
            if url == TEST_DISCOVERY_URL:
                return docs[0]
            if url == EN_INFO_URL:
                return docs[1]
            if url == EN_STATUS_URL:
                return docs[2]
            raise AssertionError(f"Unexpected URL: {url}")

        with patch.object(collector, "fetch_json_with_raw", side_effect=fake_fetch):
            collected = collector.collect_snapshot(
                discovery_url=TEST_DISCOVERY_URL,
                timeout=5.0,
                max_attempts=1,
                retry_backoff_seconds=0.0,
                collected_at_epoch=COLLECTED_AT,
            )
        self.assertEqual(
            requested,
            [TEST_DISCOVERY_URL, EN_INFO_URL, EN_STATUS_URL],
        )
        self.assertEqual(collected.metadata["info_url"], EN_INFO_URL)
        self.assertEqual(collected.metadata["status_url"], EN_STATUS_URL)
        self.assertEqual(collected.metadata["discovery_version"], "2.3")
        self.assertEqual(collected.raw_documents.discovery.payload, docs[0].payload)

    def test_invalid_discovery_feed_fails_clearly(self) -> None:
        bad_discovery = discovery_payload()
        del bad_discovery["data"]["en"]
        discovery_doc = fetched(TEST_DISCOVERY_URL, bad_discovery)
        with patch.object(
            collector, "fetch_json_with_raw", return_value=discovery_doc
        ) as mocked:
            with self.assertRaisesRegex(collector.CollectorError, "Invalid GBFS discovery feed"):
                collector.collect_snapshot(
                    discovery_url=TEST_DISCOVERY_URL,
                    max_attempts=1,
                    collected_at_epoch=COLLECTED_AT,
                )
        self.assertEqual(mocked.call_count, 1)

    def test_station_fields_parse_and_station_ids_stay_strings(self) -> None:
        collected = fixture_collected()
        self.assertEqual(collected.metadata["stations_received"], 13)
        self.assertEqual(collected.metadata["info_records_received"], 12)
        self.assertEqual(collected.metadata["status_records_received"], 12)
        self.assertEqual(len(collected.observations), 13)

        fresh = row_by_id(collected, "00123")
        self.assertEqual(fresh["station_name"], "Active Fresh Station")
        self.assertEqual(fresh["short_name"], "SF-001")
        self.assertIsInstance(fresh["station_id"], str)
        self.assertAlmostEqual(fresh["latitude"], 37.77)
        self.assertAlmostEqual(fresh["longitude"], -122.42)
        self.assertEqual(fresh["nominal_capacity"], 20)
        self.assertEqual(fresh["available_bikes"], 9)
        self.assertEqual(fresh["available_docks"], 11)
        self.assertEqual(fresh["disabled_bikes"], 2)
        self.assertEqual(fresh["disabled_docks"], 1)
        self.assertEqual(fresh["available_ebikes"], 5)
        self.assertEqual(fresh["is_installed"], 1)
        self.assertEqual(fresh["is_renting"], 1)
        self.assertEqual(fresh["is_returning"], 1)
        self.assertEqual(fresh["last_reported_utc"], "2027-01-15T07:58:20Z")
        self.assertEqual(fresh["has_information"], 1)
        self.assertEqual(fresh["has_status"], 1)
        self.assertEqual(fresh["coordinates_valid"], 1)
        self.assertEqual(fresh["is_stale_report"], 0)
        self.assertAlmostEqual(fresh["report_age_seconds"], 110.0)
        self.assertIsNone(fresh["data_quality_notes"])

        long_id = row_by_id(collected, "1234567890123456789")
        self.assertIsInstance(long_id["station_id"], str)
        self.assertEqual(long_id["available_bikes"], 0)
        self.assertEqual(long_id["available_docks"], 12)
        self.assertEqual(long_id["available_ebikes"], 0)

    def test_join_preserves_unmatched_and_missing_optional_fields(self) -> None:
        collected = fixture_collected()
        meta = collected.metadata
        self.assertEqual(meta["matched_count"], 11)
        self.assertEqual(meta["info_only_count"], 1)
        self.assertEqual(meta["status_only_count"], 1)
        self.assertEqual(meta["missing_status_count"], 1)
        self.assertEqual(meta["missing_information_count"], 1)
        self.assertEqual(meta["invalid_coordinate_count"], 2)
        self.assertEqual(meta["stale_report_count"], 3)
        self.assertEqual(meta["stale_after_seconds"], 300)
        self.assertEqual(meta["status_feed_is_stale"], 1)
        self.assertAlmostEqual(meta["status_feed_age_seconds"], 90.0)
        self.assertEqual(meta["collected_at_utc"], "2027-01-15T08:00:10Z")
        self.assertEqual(meta["discovery_last_updated_utc"], "2027-01-15T07:59:40Z")
        self.assertEqual(meta["info_last_updated_utc"], "2027-01-15T07:59:40Z")
        self.assertEqual(meta["status_last_updated_utc"], "2027-01-15T07:58:40Z")

        info_only = row_by_id(collected, "SF-INFO-ONLY")
        self.assertEqual(info_only["has_information"], 1)
        self.assertEqual(info_only["has_status"], 0)
        self.assertEqual(info_only["coordinates_valid"], 1)
        self.assertIsNone(info_only["available_bikes"])
        self.assertIsNone(info_only["is_renting"])
        self.assertIsNone(info_only["last_reported_utc"])
        self.assertIsNone(info_only["is_stale_report"])
        self.assertIn("No matching station_status record.", info_only["data_quality_notes"])

        status_only = row_by_id(collected, "SF-STATUS-ONLY")
        self.assertEqual(status_only["has_information"], 0)
        self.assertEqual(status_only["has_status"], 1)
        self.assertEqual(status_only["coordinates_valid"], 0)
        self.assertIsNone(status_only["station_name"])
        self.assertIsNone(status_only["short_name"])
        self.assertIsNone(status_only["latitude"])
        self.assertIsNone(status_only["longitude"])
        self.assertIsNone(status_only["nominal_capacity"])
        self.assertEqual(status_only["available_bikes"], 5)
        self.assertEqual(status_only["available_docks"], 7)
        self.assertEqual(status_only["is_renting"], 1)
        self.assertIn("No matching station_information record.", status_only["data_quality_notes"])

        missing_docks = row_by_id(collected, "SF-MISSING-DOCKS")
        self.assertEqual(missing_docks["available_bikes"], 3)
        self.assertIsNone(missing_docks["available_docks"])
        self.assertIsNone(missing_docks["available_ebikes"])
        self.assertEqual(missing_docks["has_status"], 1)
        self.assertIn("num_docks_available is missing or invalid.", missing_docks["data_quality_notes"])

        missing_coords = row_by_id(collected, "SF-NO-COORDS")
        self.assertEqual(missing_coords["latitude"], 37.72)
        self.assertIsNone(missing_coords["longitude"])
        self.assertEqual(missing_coords["coordinates_valid"], 0)
        self.assertIn("Longitude is missing or invalid.", missing_coords["data_quality_notes"])

        missing_capacity = row_by_id(collected, "SF-NO-CAPACITY")
        self.assertIsNone(missing_capacity["nominal_capacity"])
        self.assertIn("Nominal capacity is missing or invalid.", missing_capacity["data_quality_notes"])

        virtual = row_by_id(collected, "SF-STALE-VIRTUAL")
        self.assertIsNone(virtual["short_name"])
        self.assertEqual(virtual["is_stale_report"], 1)
        self.assertEqual(virtual["is_renting"], 1)

    def test_integer_flags_and_invalid_flag_handling(self) -> None:
        collected = fixture_collected()
        closed = row_by_id(collected, "SF-UNAVAILABLE")
        self.assertEqual(closed["is_installed"], 1)
        self.assertEqual(closed["is_renting"], 0)
        self.assertEqual(closed["is_returning"], 0)
        self.assertEqual(closed["is_stale_report"], 0)

        invalid = row_by_id(collected, "SF-INVALID-FLAG")
        self.assertEqual(invalid["is_installed"], 1)
        self.assertEqual(invalid["is_renting"], 1)
        self.assertIsNone(invalid["is_returning"])
        self.assertIn("is_returning flag is missing or invalid.", invalid["data_quality_notes"])

        missing_time = row_by_id(collected, "SF-NO-REPORT-TIME")
        self.assertIsNone(missing_time["last_reported_utc"])
        self.assertEqual(missing_time["is_stale_report"], 1)
        self.assertIn("last_reported is missing or invalid.", missing_time["data_quality_notes"])

    def test_feed_timestamps_are_required_and_normalized(self) -> None:
        discovery_doc, info_doc, status_doc = fixture_documents()
        for missing_key, expected_label in (
            ("discovery", "discovery feed last_updated"),
            ("info", "station_information feed last_updated"),
            ("status", "station_status feed last_updated"),
        ):
            docs = [copy.deepcopy(discovery_doc), copy.deepcopy(info_doc), copy.deepcopy(status_doc)]
            payload_key = {"discovery": 0, "info": 1, "status": 2}[missing_key]
            docs[payload_key] = fetched(
                docs[payload_key].url,
                {**docs[payload_key].payload, "last_updated": None},
            )
            with self.assertRaisesRegex(collector.CollectorError, expected_label):
                collector.build_collected_snapshot(
                    docs[0], docs[1], docs[2], collected_at_epoch=COLLECTED_AT
                )

        bad_time = fetched(
            EN_STATUS_URL,
            {**status_payload(), "last_updated": "not-a-timestamp"},
        )
        with self.assertRaisesRegex(collector.CollectorError, "station_status feed last_updated"):
            collector.build_collected_snapshot(
                discovery_doc, info_doc, bad_time, collected_at_epoch=COLLECTED_AT
            )

    def test_fetch_retries_transient_errors_with_backoff(self) -> None:
        document = fetched(TEST_DISCOVERY_URL, discovery_payload())
        delays: list[float] = []
        with patch.object(
            collector,
            "fetch_json_with_raw",
            side_effect=[GBFSError("temporary 503"), GBFSError("temporary timeout"), document],
        ) as mocked:
            result = collector.fetch_feed_with_retries(
                TEST_DISCOVERY_URL,
                "GBFS discovery feed",
                timeout=5.0,
                max_attempts=3,
                retry_backoff_seconds=0.5,
                sleep_fn=delays.append,
            )
        self.assertEqual(result, document)
        self.assertEqual(mocked.call_count, 3)
        self.assertEqual(delays, [0.5, 1.0])

        delays.clear()
        with patch.object(
            collector,
            "fetch_json_with_raw",
            side_effect=GBFSError("network down"),
        ) as mocked_fail:
            with self.assertRaisesRegex(collector.CollectorError, "after 3 attempt"):
                collector.fetch_feed_with_retries(
                    TEST_DISCOVERY_URL,
                    "GBFS discovery feed",
                    max_attempts=3,
                    retry_backoff_seconds=0.25,
                    sleep_fn=delays.append,
                )
        self.assertEqual(mocked_fail.call_count, 3)
        self.assertEqual(delays, [0.25, 0.5])

    def test_duplicate_station_ids_in_a_feed_are_rejected(self) -> None:
        info = info_payload()
        info["data"]["stations"][1]["station_id"] = "00123"
        discovery_doc, info_doc, status_doc = fixture_documents(info=info)
        with self.assertRaisesRegex(collector.CollectorError, "duplicate station_id"):
            collector.build_collected_snapshot(
                discovery_doc, info_doc, status_doc, collected_at_epoch=COLLECTED_AT
            )

        status = status_payload()
        status["data"]["stations"][1]["station_id"] = "00123"
        discovery_doc, info_doc, status_doc = fixture_documents(status=status)
        with self.assertRaisesRegex(collector.CollectorError, "duplicate station_id"):
            collector.build_collected_snapshot(
                discovery_doc, info_doc, status_doc, collected_at_epoch=COLLECTED_AT
            )


class DatabaseTests(unittest.TestCase):
    def test_sqlite_roundtrip_schema_and_integrity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "station_inventory.sqlite"
            raw_dir = tmp_path / "gbfs_snapshots"
            collected = fixture_collected()

            result = collector.save_collected_snapshot(
                collected, database_path=db_path, raw_dir=raw_dir
            )
            self.assertEqual(result.snapshot_id, 1)
            self.assertEqual(result.observations_stored, 13)
            self.assertEqual(result.validation["integrity_check"], "ok")
            self.assertEqual(result.validation["duplicate_station_ids"], 0)
            self.assertTrue(db_path.is_file())
            self.assertEqual(len(result.raw_paths), 3)
            self.assertEqual(sorted(path.name for path in raw_dir.iterdir()), [
                "2027-01-15T08-00-10Z_discovery.json",
                "2027-01-15T08-00-10Z_station_information.json",
                "2027-01-15T08-00-10Z_station_status.json",
            ])
            self.assertEqual(
                result.raw_paths["discovery"].read_bytes(),
                collected.raw_documents.discovery.raw_bytes,
            )
            self.assertEqual(
                result.raw_paths["station_information"].read_bytes(),
                collected.raw_documents.station_information.raw_bytes,
            )
            self.assertEqual(
                result.raw_paths["station_status"].read_bytes(),
                collected.raw_documents.station_status.raw_bytes,
            )

            connection = sqlite3.connect(db_path)
            connection.row_factory = sqlite3.Row
            try:
                tables = {
                    row[0]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    ).fetchall()
                }
                self.assertTrue({"snapshots", "station_observations"} <= tables)
                self.assertEqual(
                    connection.execute("PRAGMA integrity_check").fetchone()[0], "ok"
                )
                self.assertEqual(
                    connection.execute("PRAGMA foreign_key_check").fetchall(), []
                )
                self.assertEqual(
                    connection.execute("PRAGMA user_version").fetchone()[0], 1
                )

                snapshot_info = {
                    row["name"]: row for row in connection.execute(
                        "PRAGMA table_info(snapshots)"
                    ).fetchall()
                }
                obs_info_rows = connection.execute(
                    "PRAGMA table_info(station_observations)"
                ).fetchall()
                obs_info = {row["name"]: row for row in obs_info_rows}
                self.assertEqual(list(obs_info), [
                    "snapshot_id",
                    "station_id",
                    "station_name",
                    "short_name",
                    "latitude",
                    "longitude",
                    "nominal_capacity",
                    "available_bikes",
                    "available_docks",
                    "disabled_bikes",
                    "disabled_docks",
                    "available_ebikes",
                    "is_installed",
                    "is_renting",
                    "is_returning",
                    "last_reported_utc",
                    "has_information",
                    "has_status",
                    "coordinates_valid",
                    "report_age_seconds",
                    "is_stale_report",
                    "data_quality_notes",
                ])
                self.assertEqual(obs_info["station_id"]["type"], "TEXT")
                self.assertEqual(obs_info["snapshot_id"]["type"], "INTEGER")
                self.assertEqual(obs_info["snapshot_id"]["pk"], 1)
                self.assertEqual(obs_info["station_id"]["pk"], 2)
                self.assertEqual(snapshot_info["snapshot_id"]["type"], "INTEGER")
                self.assertEqual(snapshot_info["snapshot_id"]["pk"], 1)
                self.assertEqual(snapshot_info["collected_at_utc"]["type"], "TEXT")
                self.assertEqual(len(obs_info_rows), 22)

                fk_rows = connection.execute(
                    "PRAGMA foreign_key_list(station_observations)"
                ).fetchall()
                self.assertTrue(
                    any(
                        row["table"] == "snapshots"
                        and row["from"] == "snapshot_id"
                        and row["to"] == "snapshot_id"
                        and row["on_delete"].upper() == "CASCADE"
                        for row in fk_rows
                    )
                )
                snapshot_indexes = {
                    row["name"]
                    for row in connection.execute("PRAGMA index_list(snapshots)").fetchall()
                }
                observation_indexes = {
                    row["name"]
                    for row in connection.execute(
                        "PRAGMA index_list(station_observations)"
                    ).fetchall()
                }
                self.assertIn("idx_snapshots_collected_at", snapshot_indexes)
                self.assertIn("idx_station_observations_station_id", observation_indexes)

                meta = dict(
                    connection.execute(
                        "SELECT * FROM snapshots WHERE snapshot_id = 1"
                    ).fetchone()
                )
                self.assertEqual(meta["collected_at_utc"], "2027-01-15T08:00:10Z")
                self.assertEqual(meta["info_last_updated_utc"], "2027-01-15T07:59:40Z")
                self.assertEqual(meta["status_last_updated_utc"], "2027-01-15T07:58:40Z")
                self.assertEqual(meta["discovery_version"], "2.3")
                self.assertEqual(meta["info_version"], "2.3")
                self.assertEqual(meta["status_version"], "2.3")
                self.assertEqual(meta["info_records_received"], 12)
                self.assertEqual(meta["status_records_received"], 12)
                self.assertEqual(meta["stations_received"], 13)
                self.assertEqual(meta["observations_stored"], 13)
                self.assertEqual(meta["matched_count"], 11)
                self.assertEqual(meta["info_only_count"], 1)
                self.assertEqual(meta["status_only_count"], 1)
                self.assertEqual(meta["invalid_coordinate_count"], 2)
                self.assertEqual(meta["missing_status_count"], 1)
                self.assertEqual(meta["missing_information_count"], 1)
                self.assertEqual(meta["stale_report_count"], 3)
                self.assertEqual(meta["stale_after_seconds"], 300)
                self.assertEqual(meta["status_feed_is_stale"], 1)
                self.assertAlmostEqual(meta["status_feed_age_seconds"], 90.0)
                self.assertEqual(
                    meta["raw_discovery_path"],
                    collector._portable_path(result.raw_paths["discovery"]),
                )
                self.assertEqual(
                    meta["raw_info_path"],
                    collector._portable_path(result.raw_paths["station_information"]),
                )
                self.assertEqual(
                    meta["raw_status_path"],
                    collector._portable_path(result.raw_paths["station_status"]),
                )

                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM station_observations WHERE snapshot_id = 1"
                    ).fetchone()[0],
                    13,
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(DISTINCT station_id) FROM station_observations WHERE snapshot_id = 1"
                    ).fetchone()[0],
                    13,
                )
                id_types = connection.execute(
                    "SELECT typeof(station_id), COUNT(*) FROM station_observations "
                    "WHERE snapshot_id = 1 GROUP BY typeof(station_id)"
                ).fetchall()
                self.assertEqual([tuple(row) for row in id_types], [("text", 13)])

                fresh = dict(
                    connection.execute(
                        "SELECT *, typeof(is_installed) AS t_installed, "
                        "typeof(is_renting) AS t_renting, typeof(is_returning) AS t_returning "
                        "FROM station_observations WHERE snapshot_id = 1 AND station_id = '00123'"
                    ).fetchone()
                )
                self.assertEqual(fresh["station_id"], "00123")
                self.assertEqual(fresh["station_name"], "Active Fresh Station")
                self.assertEqual(fresh["short_name"], "SF-001")
                self.assertEqual(fresh["available_bikes"], 9)
                self.assertEqual(fresh["available_docks"], 11)
                self.assertEqual(fresh["disabled_bikes"], 2)
                self.assertEqual(fresh["disabled_docks"], 1)
                self.assertEqual(fresh["available_ebikes"], 5)
                self.assertEqual(fresh["is_installed"], 1)
                self.assertEqual(fresh["is_renting"], 1)
                self.assertEqual(fresh["is_returning"], 1)
                self.assertEqual(fresh["t_installed"], "integer")
                self.assertEqual(fresh["t_renting"], "integer")
                self.assertEqual(fresh["t_returning"], "integer")
                self.assertEqual(fresh["last_reported_utc"], "2027-01-15T07:58:20Z")
                self.assertEqual(fresh["has_information"], 1)
                self.assertEqual(fresh["has_status"], 1)
                self.assertEqual(fresh["coordinates_valid"], 1)
                self.assertEqual(fresh["is_stale_report"], 0)

                closed = connection.execute(
                    "SELECT is_installed, is_renting, is_returning FROM station_observations "
                    "WHERE snapshot_id = 1 AND station_id = 'SF-UNAVAILABLE'"
                ).fetchone()
                self.assertEqual(tuple(closed), (1, 0, 0))
                invalid_flag = connection.execute(
                    "SELECT is_returning, typeof(is_returning) FROM station_observations "
                    "WHERE snapshot_id = 1 AND station_id = 'SF-INVALID-FLAG'"
                ).fetchone()
                self.assertEqual(tuple(invalid_flag), (None, "null"))
                info_only = connection.execute(
                    "SELECT station_id, has_information, has_status, coordinates_valid "
                    "FROM station_observations WHERE snapshot_id = 1 AND station_id = 'SF-INFO-ONLY'"
                ).fetchone()
                self.assertEqual(tuple(info_only), ("SF-INFO-ONLY", 1, 0, 1))
                status_only = connection.execute(
                    "SELECT has_information, has_status, coordinates_valid, station_name "
                    "FROM station_observations WHERE snapshot_id = 1 AND station_id = 'SF-STATUS-ONLY'"
                ).fetchone()
                self.assertEqual(tuple(status_only), (0, 1, 0, None))
            finally:
                connection.close()

            reopened = collector.verify_saved_snapshot(db_path, 1)
            self.assertEqual(reopened["observations_stored"], 13)
            self.assertEqual(reopened["station_id_storage_type"], "TEXT")
            self.assertEqual(reopened["timestamps_valid_utc"], True)
            self.assertEqual(collector.verify_saved_snapshot(db_path)["snapshot_id"], 1)

    def test_schema_constraints_duplicate_fk_and_cascade(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "station_inventory.sqlite"
            raw_dir = Path(tmp) / "raw"
            collector.save_collected_snapshot(
                fixture_collected(), database_path=db_path, raw_dir=raw_dir
            )
            connection = sqlite3.connect(db_path)
            connection.execute("PRAGMA foreign_keys = ON")
            try:
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "INSERT INTO station_observations "
                        "(snapshot_id, station_id, has_information, has_status, coordinates_valid) "
                        "VALUES (1, '00123', 1, 0, 0)"
                    )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "UPDATE station_observations SET is_renting = 2 "
                        "WHERE snapshot_id = 1 AND station_id = 'SF-STATUS-ONLY'"
                    )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "UPDATE station_observations SET latitude = 999.0 "
                        "WHERE snapshot_id = 1 AND station_id = '00123'"
                    )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "INSERT INTO station_observations "
                        "(snapshot_id, station_id, has_information, has_status, coordinates_valid) "
                        "VALUES (999, 'BAD-FK', 1, 0, 0)"
                    )
                connection.execute("DELETE FROM snapshots WHERE snapshot_id = 1")
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM snapshots"
                    ).fetchone()[0], 0
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM station_observations"
                    ).fetchone()[0], 0
                )
            finally:
                connection.rollback()
                connection.close()

    def test_transaction_rolls_back_duplicate_save_and_cleans_raw_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "station_inventory.sqlite"
            raw_dir = tmp_path / "raw"
            baseline = fixture_collected()
            collector.save_collected_snapshot(
                baseline, database_path=db_path, raw_dir=raw_dir
            )
            self.assertEqual(len(list(raw_dir.iterdir())), 3)

            second_metadata = dict(baseline.metadata)
            second_metadata["collected_at_utc"] = "2027-01-15T08:01:10Z"
            duplicate = replace(
                baseline,
                collected_at_epoch=COLLECTED_AT + 60,
                metadata=second_metadata,
                observations=(baseline.observations[0], baseline.observations[0]),
            )
            with self.assertRaisesRegex(
                collector.CollectorError, "transaction rolled back"
            ):
                collector.save_collected_snapshot(
                    duplicate, database_path=db_path, raw_dir=raw_dir
                )

            self.assertEqual(len(list(raw_dir.iterdir())), 3)
            self.assertFalse(
                any("08-01-10Z" in path.name for path in raw_dir.iterdir())
            )
            connection = sqlite3.connect(db_path)
            try:
                self.assertEqual(
                    connection.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0], 1
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM station_observations"
                    ).fetchone()[0],
                    13,
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT MAX(snapshot_id) FROM snapshots"
                    ).fetchone()[0],
                    1,
                )
            finally:
                connection.close()
            self.assertEqual(collector.verify_saved_snapshot(db_path, 1)["observations_stored"], 13)

    def test_validation_failure_rolls_back_metadata_and_observations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "station_inventory.sqlite"
            raw_dir = tmp_path / "raw"
            baseline = fixture_collected()
            collector.save_collected_snapshot(
                baseline, database_path=db_path, raw_dir=raw_dir
            )
            second_metadata = dict(baseline.metadata)
            second_metadata["collected_at_utc"] = "2027-01-15T08:02:10Z"
            second = replace(
                baseline,
                collected_at_epoch=COLLECTED_AT + 120,
                metadata=second_metadata,
            )
            with patch.object(
                collector,
                "validate_snapshot",
                side_effect=collector.CollectorError("simulated validation failure"),
            ):
                with self.assertRaisesRegex(collector.CollectorError, "simulated validation failure"):
                    collector.save_collected_snapshot(
                        second, database_path=db_path, raw_dir=raw_dir
                    )
            self.assertEqual(len(list(raw_dir.iterdir())), 3)
            connection = sqlite3.connect(db_path)
            try:
                self.assertEqual(
                    connection.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0], 1
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM station_observations"
                    ).fetchone()[0],
                    13,
                )
            finally:
                connection.close()
            collector.verify_saved_snapshot(db_path, 1)

    def test_multiple_snapshots_and_raw_filename_collision_protection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "station_inventory.sqlite"
            raw_dir = tmp_path / "raw"
            collected = fixture_collected()
            first = collector.save_collected_snapshot(
                collected, database_path=db_path, raw_dir=raw_dir
            )
            second = collector.save_collected_snapshot(
                collected, database_path=db_path, raw_dir=raw_dir
            )
            self.assertEqual(first.snapshot_id, 1)
            self.assertEqual(second.snapshot_id, 2)
            self.assertEqual(len(list(raw_dir.iterdir())), 6)
            self.assertNotEqual(
                first.raw_paths["discovery"], second.raw_paths["discovery"]
            )
            self.assertIn("-02_", second.raw_paths["discovery"].name)
            self.assertEqual(collector.verify_saved_snapshot(db_path, 1)["observations_stored"], 13)
            self.assertEqual(collector.verify_saved_snapshot(db_path, 2)["observations_stored"], 13)
            connection = sqlite3.connect(db_path)
            try:
                self.assertEqual(
                    connection.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0], 2
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM station_observations"
                    ).fetchone()[0],
                    26,
                )
                duplicate_counts = connection.execute(
                    "SELECT COUNT(*) FROM (SELECT snapshot_id, station_id, COUNT(*) AS n "
                    "FROM station_observations GROUP BY snapshot_id, station_id HAVING n > 1)"
                ).fetchone()[0]
                self.assertEqual(duplicate_counts, 0)
            finally:
                connection.close()

    def test_verification_detects_missing_observation_and_missing_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "station_inventory.sqlite"
            raw_dir = tmp_path / "raw"
            collector.save_collected_snapshot(
                fixture_collected(), database_path=db_path, raw_dir=raw_dir
            )
            with self.assertRaisesRegex(collector.CollectorError, "missing"):
                collector.verify_saved_snapshot(db_path, 999)
            connection = sqlite3.connect(db_path)
            try:
                connection.execute(
                    "DELETE FROM station_observations "
                    "WHERE snapshot_id = 1 AND station_id = '00123'"
                )
                connection.commit()
            finally:
                connection.close()
            with self.assertRaisesRegex(collector.CollectorError, "does not match metadata"):
                collector.verify_saved_snapshot(db_path, 1)

    def test_cli_main_with_mocked_feeds_writes_raw_and_database(self) -> None:
        docs = fixture_documents()
        by_url = {
            TEST_DISCOVERY_URL: docs[0],
            EN_INFO_URL: docs[1],
            EN_STATUS_URL: docs[2],
        }
        requested: list[str] = []

        def fake_fetch(url: str, label: str, timeout: float = 15.0) -> FetchedJSON:
            requested.append(url)
            return by_url[url]

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "station_inventory.sqlite"
            raw_dir = tmp_path / "raw"
            stdout = io.StringIO()
            stderr = io.StringIO()
            with patch.object(collector, "fetch_json_with_raw", side_effect=fake_fetch), patch.object(
                collector, "DISCOVERY_URL", TEST_DISCOVERY_URL
            ), patch.object(collector.time, "time", return_value=COLLECTED_AT):
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    exit_code = collector.main([
                        "--database",
                        str(db_path),
                        "--raw-dir",
                        str(raw_dir),
                        "--timeout",
                        "5",
                        "--max-attempts",
                        "1",
                        "--retry-backoff",
                        "0",
                        "--log-level",
                        "ERROR",
                    ])
            self.assertEqual(exit_code, 0, msg=stderr.getvalue())
            self.assertEqual(requested, [TEST_DISCOVERY_URL, EN_INFO_URL, EN_STATUS_URL])
            output = stdout.getvalue()
            self.assertIn("Snapshot ID: 1", output)
            self.assertIn("Collected at (UTC): 2027-01-15T08:00:10Z", output)
            self.assertIn("observations stored=13", output)
            self.assertIn("WARNING: station_status feed timestamp is older", output)
            self.assertIn("Database validation: PASS", output)
            self.assertEqual(len(list(raw_dir.iterdir())), 3)
            self.assertEqual(collector.verify_saved_snapshot(db_path, 1)["observations_stored"], 13)

    def test_cli_main_returns_nonzero_and_writes_nothing_on_fetch_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "station_inventory.sqlite"
            raw_dir = tmp_path / "raw"
            stdout = io.StringIO()
            stderr = io.StringIO()
            with patch.object(
                collector, "fetch_json_with_raw", side_effect=GBFSError("network offline")
            ) as mocked:
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    exit_code = collector.main([
                        "--database",
                        str(db_path),
                        "--raw-dir",
                        str(raw_dir),
                        "--max-attempts",
                        "1",
                        "--retry-backoff",
                        "0",
                        "--log-level",
                        "ERROR",
                    ])
            self.assertEqual(exit_code, 1)
            self.assertEqual(mocked.call_count, 1)
            self.assertIn("ERROR: Collection failed", stderr.getvalue())
            self.assertIn("network offline", stderr.getvalue())
            self.assertFalse(db_path.exists())
            self.assertFalse(any(raw_dir.glob("*.json")) if raw_dir.exists() else False)

    def test_gitignore_excludes_database_and_raw_snapshots(self) -> None:
        text = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8")
        lines = {line.strip() for line in text.splitlines()}
        self.assertIn("data/raw/", lines)
        self.assertIn("data/processed/", lines)


if __name__ == "__main__":
    unittest.main()
