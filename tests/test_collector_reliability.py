"""Phase 2B reliability tests: locking, recovery, freshness, and DB audit."""
from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.gbfs_client import GBFSError  # noqa: E402
from scripts import audit_station_database as audit  # noqa: E402
from scripts import collect_station_snapshot as collector  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
WORKER = Path(__file__).resolve().parent / "collector_process_worker.py"
COLLECTED_AT = 1800000010.0  # 2027-01-15T08:00:10Z
SECOND_AT = COLLECTED_AT + 60.0  # 2027-01-15T08:01:10Z
TEST_DISCOVERY_URL = "https://example.test/gbfs.json"
EN_INFO_URL = "https://example.test/en/station_information.json"
EN_STATUS_URL = "https://example.test/en/station_status.json"
_NO_FETCH = object()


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


def fetched(url: str, payload: dict, raw: bytes | None = None):
    from app.gbfs_client import FetchedJSON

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
):
    return (
        fetched(TEST_DISCOVERY_URL, discovery if discovery is not None else discovery_payload()),
        fetched(EN_INFO_URL, info if info is not None else info_payload()),
        fetched(EN_STATUS_URL, status if status is not None else status_payload()),
    )


def fixture_collected(
    *,
    collected_at_epoch: float = COLLECTED_AT,
    discovery: dict | None = None,
    info: dict | None = None,
    status: dict | None = None,
):
    docs = fixture_documents(discovery=discovery, info=info, status=status)
    return collector.build_collected_snapshot(
        docs[0],
        docs[1],
        docs[2],
        collected_at_epoch=collected_at_epoch,
    )


def fixture_fetch(docs, calls: list[str] | None = None):
    by_url = {
        TEST_DISCOVERY_URL: docs[0],
        EN_INFO_URL: docs[1],
        EN_STATUS_URL: docs[2],
    }

    def fetch(url: str, label: str, timeout: float = 15.0):
        if calls is not None:
            calls.append(url)
        return by_url[url]

    return fetch


def raw_state(raw_dir: Path) -> dict[str, bytes]:
    return {
        path.name: path.read_bytes()
        for path in sorted(Path(raw_dir).glob("*.json"))
    }


def logical_database_state(db_path: Path) -> dict:
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        snapshots = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM snapshots ORDER BY snapshot_id"
            ).fetchall()
        ]
        observations = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM station_observations "
                "ORDER BY snapshot_id, station_id"
            ).fetchall()
        ]
    finally:
        connection.close()
    return {"snapshots": snapshots, "observations": observations}


class FakeResponse:
    def __init__(
        self,
        status: int = 200,
        body: bytes = b"{}",
        content_type: str = "application/json",
    ):
        self.status = status
        self._body = body
        self.headers = {"Content-Type": content_type}

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args) -> bool:
        return False

    def read(self) -> bytes:
        return self._body

    def getcode(self) -> int:
        return self.status


def invoke_main(
    *,
    db_path: Path,
    raw_dir: Path,
    fetch=_NO_FETCH,
    epoch: float | None = COLLECTED_AT,
    max_attempts: int = 1,
    retry_backoff: float = 0.0,
    extra_args: tuple[str, ...] = (),
) -> tuple[int, str, str]:
    arguments = [
        "--database",
        str(db_path),
        "--raw-dir",
        str(raw_dir),
        "--max-attempts",
        str(max_attempts),
        "--retry-backoff",
        str(retry_backoff),
        "--log-level",
        "ERROR",
        *extra_args,
    ]
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.ExitStack() as stack:
        stack.enter_context(
            patch.object(collector, "DISCOVERY_URL", TEST_DISCOVERY_URL)
        )
        if epoch is not None:
            stack.enter_context(
                patch.object(collector.time, "time", return_value=epoch)
            )
        if fetch is not _NO_FETCH:
            stack.enter_context(
                patch.object(collector, "fetch_json_with_raw", side_effect=fetch)
            )
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            exit_code = collector.main(arguments)
    return exit_code, stdout.getvalue(), stderr.getvalue()


class BaselineMixin:
    def seed_baseline(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.db_path = base / "station_inventory.sqlite"
        self.raw_dir = base / "raw"
        self.lock_path = collector.collector_lock_path(self.db_path)
        baseline = fixture_collected()
        result = collector.save_collected_snapshot(
            baseline, database_path=self.db_path, raw_dir=self.raw_dir
        )
        self.assertEqual(result.snapshot_id, 1)
        self._baseline_database = logical_database_state(self.db_path)
        self._baseline_raw = raw_state(self.raw_dir)
        self.assertEqual(len(self._baseline_raw), 3)
        return baseline

    def assert_baseline_intact(self) -> None:
        self.assertEqual(logical_database_state(self.db_path), self._baseline_database)
        self.assertEqual(raw_state(self.raw_dir), self._baseline_raw)
        connection = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(
                connection.execute("PRAGMA integrity_check").fetchall(), [("ok",)]
            )
            self.assertEqual(
                connection.execute("PRAGMA foreign_key_check").fetchall(), []
            )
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
        with collector.collector_lock(self.lock_path, wait_seconds=0):
            pass


class FreshnessTests(unittest.TestCase):
    def test_classify_feed_freshness_categories_are_distinct(self) -> None:
        self.assertEqual(
            collector.classify_feed_freshness(59.0, 60.0),
            collector.FEED_FRESHNESS_WITHIN_TTL,
        )
        self.assertEqual(
            collector.classify_feed_freshness(60.0, 60.0),
            collector.FEED_FRESHNESS_WITHIN_TTL,
        )
        self.assertEqual(
            collector.classify_feed_freshness(61.0, 60.0),
            collector.FEED_FRESHNESS_PAST_TTL,
        )
        self.assertEqual(
            collector.classify_feed_freshness(300.0, 60.0),
            collector.FEED_FRESHNESS_PAST_TTL,
        )
        self.assertEqual(
            collector.classify_feed_freshness(300.1, 60.0),
            collector.FEED_FRESHNESS_SIGNIFICANTLY_OUTDATED,
        )
        self.assertEqual(
            collector.classify_feed_freshness(400.0, 600.0),
            collector.FEED_FRESHNESS_SIGNIFICANTLY_OUTDATED,
        )
        self.assertEqual(
            collector.classify_feed_freshness(90.0, None),
            collector.FEED_FRESHNESS_TTL_UNKNOWN,
        )
        self.assertEqual(
            collector.classify_feed_freshness(None, 60.0),
            collector.FEED_FRESHNESS_UNKNOWN,
        )

    def test_within_ttl_past_ttl_and_significantly_outdated_are_all_saved(self) -> None:
        status_last = float(status_payload()["last_updated"])
        within_status = status_payload()
        within_status["last_updated"] = int(COLLECTED_AT - 30)
        within = collector.build_collected_snapshot(
            *fixture_documents(status=within_status),
            collected_at_epoch=COLLECTED_AT,
        )
        past = fixture_collected(collected_at_epoch=COLLECTED_AT + 60)
        significantly = fixture_collected(collected_at_epoch=status_last + 301)
        self.assertEqual(within.metadata["status_feed_is_stale"], 0)
        self.assertEqual(past.metadata["status_feed_is_stale"], 1)
        self.assertEqual(significantly.metadata["status_feed_is_stale"], 1)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "station_inventory.sqlite"
            raw_dir = base / "raw"
            for collected in (within, past, significantly):
                collector.save_collected_snapshot(
                    collected, database_path=db_path, raw_dir=raw_dir
                )
            connection = sqlite3.connect(db_path)
            connection.row_factory = sqlite3.Row
            try:
                rows = connection.execute(
                    "SELECT snapshot_id, status_feed_age_seconds, "
                    "status_feed_is_stale, status_ttl_seconds "
                    "FROM snapshots ORDER BY snapshot_id"
                ).fetchall()
                self.assertEqual(len(rows), 3)
                labels = [
                    collector.classify_feed_freshness(
                        row["status_feed_age_seconds"], row["status_ttl_seconds"]
                    )
                    for row in rows
                ]
                self.assertEqual(
                    labels,
                    [
                        collector.FEED_FRESHNESS_WITHIN_TTL,
                        collector.FEED_FRESHNESS_PAST_TTL,
                        collector.FEED_FRESHNESS_SIGNIFICANTLY_OUTDATED,
                    ],
                )
                self.assertEqual(
                    [row["status_feed_is_stale"] for row in rows], [0, 1, 1]
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM station_observations"
                    ).fetchone()[0],
                    39,
                )
                self.assertEqual(
                    connection.execute("PRAGMA integrity_check").fetchone()[0], "ok"
                )
                self.assertEqual(
                    connection.execute("PRAGMA foreign_key_check").fetchall(), []
                )
            finally:
                connection.close()
            self.assertEqual(len(list(raw_dir.glob("*.json"))), 9)
            for snapshot_id in (1, 2, 3):
                self.assertEqual(
                    collector.verify_saved_snapshot(db_path, snapshot_id)[
                        "observations_stored"
                    ],
                    13,
                )

    def test_ttl_zero_is_valid_and_marks_feed_past_refresh(self) -> None:
        status = status_payload()
        status["ttl"] = 0
        collected = fixture_collected(status=status)
        self.assertEqual(collected.metadata["status_ttl_seconds"], 0.0)
        self.assertEqual(collected.metadata["status_feed_is_stale"], 1)
        self.assertEqual(
            collector.classify_feed_freshness(
                collected.metadata["status_feed_age_seconds"],
                collected.metadata["status_ttl_seconds"],
            ),
            collector.FEED_FRESHNESS_PAST_TTL,
        )
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "station_inventory.sqlite"
            collector.save_collected_snapshot(
                collected, database_path=db_path, raw_dir=base / "raw"
            )
            self.assertEqual(
                collector.verify_saved_snapshot(db_path, 1)["observations_stored"], 13
            )

    def test_summary_separates_feed_ttl_from_station_staleness_and_missing_status(self) -> None:
        status_last = float(status_payload()["last_updated"])
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "station_inventory.sqlite"
            raw_dir = base / "raw"
            past = fixture_collected(collected_at_epoch=COLLECTED_AT)
            past_result = collector.save_collected_snapshot(
                past, database_path=db_path, raw_dir=raw_dir
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                collector.print_collection_summary(past, past_result)
            text = output.getvalue()
            self.assertIn("classification=past_ttl", text)
            self.assertIn("individual station reports stale (> 300 s)=3", text)
            self.assertIn("missing status=1", text)
            self.assertIn("overdue-refresh warning, not a data-validity rejection", text)
            self.assertNotIn(
                "WARNING: station_status feed is significantly outdated", text
            )

            significantly = fixture_collected(collected_at_epoch=status_last + 301)
            significant_result = collector.save_collected_snapshot(
                significantly, database_path=db_path, raw_dir=raw_dir
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                collector.print_collection_summary(significantly, significant_result)
            text = output.getvalue()
            self.assertIn("classification=significantly_outdated", text)
            self.assertIn(
                "WARNING: station_status feed is significantly outdated", text
            )
            self.assertIn("still saved and flagged", text)

    def test_validation_rejects_inconsistent_feed_stale_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "station_inventory.sqlite"
            raw_dir = base / "raw"
            collector.save_collected_snapshot(
                fixture_collected(), database_path=db_path, raw_dir=raw_dir
            )
            baseline_db = logical_database_state(db_path)
            baseline_raw = raw_state(raw_dir)

            second = fixture_collected(collected_at_epoch=SECOND_AT)
            metadata = dict(second.metadata)
            metadata["collected_at_utc"] = collector.utc_iso_from_epoch(
                SECOND_AT, "test collection timestamp"
            )
            self.assertGreater(float(metadata["status_feed_age_seconds"]), 60.0)
            metadata["status_feed_is_stale"] = 0
            bad = replace(second, metadata=metadata)
            with self.assertRaisesRegex(
                collector.CollectorError,
                "status_feed_is_stale does not match status_feed_age_seconds",
            ):
                collector.save_collected_snapshot(
                    bad, database_path=db_path, raw_dir=raw_dir
                )
            self.assertEqual(logical_database_state(db_path), baseline_db)
            self.assertEqual(raw_state(raw_dir), baseline_raw)


class RetryPolicyTests(unittest.TestCase):
    def test_transient_errors_retry_until_all_three_feeds_succeed(self) -> None:
        docs = fixture_documents()
        by_url = {
            TEST_DISCOVERY_URL: docs[0],
            EN_INFO_URL: docs[1],
            EN_STATUS_URL: docs[2],
        }
        fail_times = {TEST_DISCOVERY_URL: 1, EN_INFO_URL: 2, EN_STATUS_URL: 1}
        attempts: dict[str, int] = {}

        def flaky(url: str, label: str, timeout: float = 15.0):
            count = attempts.get(url, 0)
            attempts[url] = count + 1
            if count < fail_times[url]:
                raise GBFSError(f"temporary 503 from {url}")
            return by_url[url]

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "station_inventory.sqlite"
            raw_dir = base / "raw"
            exit_code, stdout, stderr = invoke_main(
                db_path=db_path,
                raw_dir=raw_dir,
                fetch=flaky,
                epoch=COLLECTED_AT,
                max_attempts=3,
                retry_backoff=0.0,
            )
            self.assertEqual(exit_code, 0, msg=stderr)
            self.assertIn("Snapshot ID: 1", stdout)
            self.assertEqual(
                attempts,
                {TEST_DISCOVERY_URL: 2, EN_INFO_URL: 3, EN_STATUS_URL: 2},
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
            finally:
                connection.close()
            self.assertEqual(len(list(raw_dir.glob("*.json"))), 3)

    def test_http_404_is_not_retried_and_http_429_is_retried(self) -> None:
        url = "https://example.test/discovery.json"
        not_found = urllib.error.HTTPError(
            url, 404, "Not Found", hdrs=None, fp=io.BytesIO(b"")
        )
        with patch(
            "app.gbfs_client.urllib.request.urlopen", side_effect=not_found
        ) as mocked:
            with self.assertRaisesRegex(
                collector.CollectorError, "non-retryable error.*HTTP 404"
            ):
                collector.fetch_feed_with_retries(
                    url,
                    "test feed",
                    max_attempts=3,
                    retry_backoff_seconds=0.5,
                    sleep_fn=lambda delay: None,
                )
        self.assertEqual(mocked.call_count, 1)

        too_many = urllib.error.HTTPError(
            url, 429, "Too Many Requests", hdrs=None, fp=io.BytesIO(b"")
        )
        good = FakeResponse(
            200,
            b'{"version":"2.3","data":{},"last_updated":1800000000,"ttl":60}',
        )
        delays: list[float] = []
        with patch(
            "app.gbfs_client.urllib.request.urlopen", side_effect=[too_many, good]
        ) as mocked:
            document = collector.fetch_feed_with_retries(
                url,
                "test feed",
                max_attempts=3,
                retry_backoff_seconds=0.5,
                sleep_fn=delays.append,
            )
        self.assertEqual(mocked.call_count, 2)
        self.assertEqual(delays, [0.5])
        self.assertEqual(document.payload["version"], "2.3")


class FailureRecoveryTests(BaselineMixin, unittest.TestCase):
    def test_discovery_network_failure_preserves_database(self) -> None:
        self.seed_baseline()

        def fail(url: str, label: str, timeout: float = 15.0):
            raise GBFSError("simulated discovery network down")

        exit_code, stdout, stderr = invoke_main(
            db_path=self.db_path,
            raw_dir=self.raw_dir,
            fetch=fail,
            epoch=SECOND_AT,
            max_attempts=1,
        )
        self.assertEqual(exit_code, 1)
        self.assertIn("GBFS discovery feed fetch failed after 1 attempt", stderr)
        self.assertIn("simulated discovery network down", stderr)
        self.assert_baseline_intact()

    def test_station_information_request_failure_preserves_database(self) -> None:
        self.seed_baseline()
        docs = fixture_documents()
        calls: list[str] = []

        def fetch(url: str, label: str, timeout: float = 15.0):
            calls.append(url)
            if url == TEST_DISCOVERY_URL:
                return docs[0]
            if url == EN_INFO_URL:
                raise GBFSError("simulated station_information network error")
            raise AssertionError(f"Unexpected request after info failure: {url}")

        exit_code, stdout, stderr = invoke_main(
            db_path=self.db_path,
            raw_dir=self.raw_dir,
            fetch=fetch,
            epoch=SECOND_AT,
            max_attempts=1,
        )
        self.assertEqual(exit_code, 1)
        self.assertEqual(calls, [TEST_DISCOVERY_URL, EN_INFO_URL])
        self.assertIn("station_information feed fetch failed", stderr)
        self.assertIn("simulated station_information network error", stderr)
        self.assert_baseline_intact()

    def test_station_status_request_failure_preserves_database(self) -> None:
        self.seed_baseline()
        docs = fixture_documents()
        calls: list[str] = []

        def fetch(url: str, label: str, timeout: float = 15.0):
            calls.append(url)
            if url == TEST_DISCOVERY_URL:
                return docs[0]
            if url == EN_INFO_URL:
                return docs[1]
            if url == EN_STATUS_URL:
                raise GBFSError("simulated station_status HTTP 503")
            raise AssertionError(f"Unexpected URL: {url}")

        exit_code, stdout, stderr = invoke_main(
            db_path=self.db_path,
            raw_dir=self.raw_dir,
            fetch=fetch,
            epoch=SECOND_AT,
            max_attempts=1,
        )
        self.assertEqual(exit_code, 1)
        self.assertEqual(calls, [TEST_DISCOVERY_URL, EN_INFO_URL, EN_STATUS_URL])
        self.assertIn("station_status feed fetch failed", stderr)
        self.assertIn("simulated station_status HTTP 503", stderr)
        self.assert_baseline_intact()

    def test_invalid_json_response_is_not_retried_and_preserves_database(self) -> None:
        self.seed_baseline()
        invalid = FakeResponse(200, b"<html>not json</html>", "text/html")
        with patch(
            "app.gbfs_client.urllib.request.urlopen", return_value=invalid
        ) as mocked:
            exit_code, stdout, stderr = invoke_main(
                db_path=self.db_path,
                raw_dir=self.raw_dir,
                epoch=SECOND_AT,
                max_attempts=3,
                retry_backoff=0.0,
            )
        self.assertEqual(exit_code, 1)
        self.assertEqual(mocked.call_count, 1)
        self.assertIn("invalid JSON", stderr)
        self.assertIn("non-retryable error", stderr)
        self.assert_baseline_intact()

    def test_missing_required_feed_fields_are_not_retried(self) -> None:
        self.seed_baseline()
        bad_status = status_payload()
        del bad_status["data"]["stations"]
        docs = fixture_documents(status=bad_status)
        calls: list[str] = []
        fetch = fixture_fetch(docs, calls)
        exit_code, stdout, stderr = invoke_main(
            db_path=self.db_path,
            raw_dir=self.raw_dir,
            fetch=fetch,
            epoch=SECOND_AT,
            max_attempts=3,
            retry_backoff=0.0,
        )
        self.assertEqual(exit_code, 1)
        self.assertEqual(calls, [TEST_DISCOVERY_URL, EN_INFO_URL, EN_STATUS_URL])
        self.assertIn("GBFS feed validation failed", stderr)
        self.assertIn("station_status", stderr)
        self.assertIn("data.stations", stderr)
        self.assert_baseline_intact()

    def test_duplicate_station_ids_are_not_retried(self) -> None:
        self.seed_baseline()
        info = info_payload()
        info["data"]["stations"][1]["station_id"] = "00123"
        docs = fixture_documents(info=info)
        calls: list[str] = []
        fetch = fixture_fetch(docs, calls)
        exit_code, stdout, stderr = invoke_main(
            db_path=self.db_path,
            raw_dir=self.raw_dir,
            fetch=fetch,
            epoch=SECOND_AT,
            max_attempts=3,
            retry_backoff=0.0,
        )
        self.assertEqual(exit_code, 1)
        self.assertEqual(calls, [TEST_DISCOVERY_URL, EN_INFO_URL, EN_STATUS_URL])
        self.assertIn("duplicate station_id", stderr)
        self.assert_baseline_intact()

    def test_database_insertion_failure_halfway_rolls_back_snapshot(self) -> None:
        self.seed_baseline()
        docs = fixture_documents()
        original_insert = collector.insert_observations

        def insert_half_then_fail(connection, snapshot_id, observations):
            original_insert(connection, snapshot_id, observations[:5])
            raise sqlite3.OperationalError(
                "simulated disk full during observation insert"
            )

        with patch.object(
            collector, "insert_observations", side_effect=insert_half_then_fail
        ):
            exit_code, stdout, stderr = invoke_main(
                db_path=self.db_path,
                raw_dir=self.raw_dir,
                fetch=fixture_fetch(docs),
                epoch=SECOND_AT,
                max_attempts=1,
            )
        self.assertEqual(exit_code, 1)
        self.assertIn("Database write failed; transaction rolled back and raw files removed", stderr)
        self.assertIn("simulated disk full during observation insert", stderr)
        self.assert_baseline_intact()

    def test_transaction_commit_failure_rolls_back_snapshot(self) -> None:
        self.seed_baseline()
        docs = fixture_documents()
        real_connect = collector.connect_database

        class FailingCommitConnection:
            def __init__(self, wrapped):
                self._wrapped = wrapped

            def execute(self, sql, *args, **kwargs):
                if str(sql).strip().upper().startswith("COMMIT"):
                    raise sqlite3.OperationalError("simulated commit failure")
                return self._wrapped.execute(sql, *args, **kwargs)

            def executemany(self, *args, **kwargs):
                return self._wrapped.executemany(*args, **kwargs)

            @property
            def in_transaction(self):
                return self._wrapped.in_transaction

            def close(self):
                return self._wrapped.close()

        def failing_connect(path):
            return FailingCommitConnection(real_connect(path))

        with patch.object(collector, "connect_database", side_effect=failing_connect):
            exit_code, stdout, stderr = invoke_main(
                db_path=self.db_path,
                raw_dir=self.raw_dir,
                fetch=fixture_fetch(docs),
                epoch=SECOND_AT,
                max_attempts=1,
            )
        self.assertEqual(exit_code, 1)
        self.assertIn("Database write failed; transaction rolled back and raw files removed", stderr)
        self.assertIn("simulated commit failure", stderr)
        self.assert_baseline_intact()

    def test_raw_json_partial_write_failure_cleans_all_new_raw_files(self) -> None:
        self.seed_baseline()
        docs = fixture_documents()
        real_open = Path.open
        raw_root = self.raw_dir.resolve()
        attempts = {"count": 0}

        class PartialWriteHandle:
            def __init__(self, path: Path):
                self._path = path
                self._inner = None

            def __enter__(self):
                self._inner = real_open(self._path, "xb")
                self._inner.write(b'{"partial":')
                return self

            def write(self, data):
                raise OSError("simulated raw write failure")

            def __exit__(self, *exc_info):
                if self._inner is not None:
                    self._inner.close()
                return False

        def failing_open(self, mode="r", *args, **kwargs):
            if (
                mode == "xb"
                and Path(self.parent).resolve() == raw_root
                and "08-01-10Z" in self.name
            ):
                attempts["count"] += 1
                if attempts["count"] == 2:
                    return PartialWriteHandle(self)
            return real_open(self, mode, *args, **kwargs)

        with patch.object(Path, "open", new=failing_open):
            exit_code, stdout, stderr = invoke_main(
                db_path=self.db_path,
                raw_dir=self.raw_dir,
                fetch=fixture_fetch(docs),
                epoch=SECOND_AT,
                max_attempts=1,
            )
        self.assertEqual(exit_code, 1)
        self.assertEqual(attempts["count"], 2)
        self.assertIn("Could not write raw JSON files", stderr)
        self.assertIn("simulated raw write failure", stderr)
        self.assert_baseline_intact()

    def test_retry_exhaustion_preserves_database_and_releases_lock(self) -> None:
        self.seed_baseline()
        calls: list[str] = []

        def always_fail(url: str, label: str, timeout: float = 15.0):
            calls.append(url)
            raise GBFSError("temporary network unavailable")

        exit_code, stdout, stderr = invoke_main(
            db_path=self.db_path,
            raw_dir=self.raw_dir,
            fetch=always_fail,
            epoch=SECOND_AT,
            max_attempts=3,
            retry_backoff=0.0,
        )
        self.assertEqual(exit_code, 1)
        self.assertEqual(calls, [TEST_DISCOVERY_URL] * 3)
        self.assertIn("GBFS discovery feed fetch failed after 3 attempt(s)", stderr)
        self.assertIn("temporary network unavailable", stderr)
        self.assert_baseline_intact()


class LockTests(unittest.TestCase):
    def test_lock_is_exclusive_reports_holder_and_can_be_reacquired(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = collector.collector_lock_path(Path(tmp) / "db.sqlite")
            with collector.collector_lock(lock_path, wait_seconds=0) as held:
                self.assertTrue(held.acquired)
                self.assertTrue(lock_path.is_file())
                with lock_path.open("rb") as handle:
                    handle.seek(1)
                    metadata = handle.read(256).decode("utf-8")
                self.assertIn(f"pid={os.getpid()}", metadata)
                started = time.monotonic()
                with self.assertRaises(collector.CollectorLockError) as context:
                    collector.collector_lock(lock_path, wait_seconds=0).acquire()
                self.assertLess(time.monotonic() - started, 1.0)
                message = str(context.exception)
                self.assertIn("Another collector process is already collecting", message)
                self.assertIn(str(lock_path), message)
                self.assertIn("Current holder metadata", message)
            # The file stays on disk, but the OS lock is gone after release.
            self.assertTrue(lock_path.is_file())
            with collector.collector_lock(lock_path, wait_seconds=0) as reacquired:
                self.assertTrue(reacquired.acquired)

    def test_stale_lock_file_does_not_block_after_a_crash_left_it_behind(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = collector.collector_lock_path(Path(tmp) / "db.sqlite")
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            lock_path.write_text(
                "collector lock\npid=999999\nacquired_utc=2026-01-01T00:00:00Z\n",
                encoding="utf-8",
            )
            with collector.collector_lock(lock_path, wait_seconds=0) as lock:
                self.assertTrue(lock.acquired)

    def test_lock_file_path_is_derived_per_database(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first = collector.collector_lock_path(Path(tmp) / "one.sqlite")
            second = collector.collector_lock_path(Path(tmp) / "two.sqlite")
            self.assertNotEqual(first, second)
            self.assertEqual(first.name, "one.sqlite.lock")
            self.assertEqual(second.name, "two.sqlite.lock")

    def _start_worker(self, *arguments: str) -> subprocess.Popen:
        environment = os.environ.copy()
        environment["PYTHONIOENCODING"] = "utf-8"
        process = subprocess.Popen(
            [sys.executable, str(WORKER), *arguments],
            cwd=PROJECT_ROOT,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.addCleanup(self._stop_worker, process)
        return process

    @staticmethod
    def _stop_worker(process: subprocess.Popen) -> None:
        if process.poll() is None:
            process.kill()
            try:
                process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                pass

    def _wait_for_marker(self, marker: Path, process: subprocess.Popen) -> None:
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            if marker.exists():
                return
            if process.poll() is not None:
                stdout, stderr = process.communicate(timeout=5)
                self.fail(
                    f"Worker exited before taking the lock: rc={process.returncode} "
                    f"stdout={stdout!r} stderr={stderr!r}"
                )
            time.sleep(0.05)
        self.fail(f"Timed out waiting for worker marker {marker}")

    def test_two_separate_processes_cannot_overlap_and_lock_is_reusable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "station_inventory.sqlite"
            raw_dir = base / "raw"
            marker = base / "first_started.txt"

            first = self._start_worker(
                "collect",
                "--database",
                str(db_path),
                "--raw-dir",
                str(raw_dir),
                "--epoch",
                str(COLLECTED_AT),
                "--delay",
                "2.5",
                "--marker",
                str(marker),
            )
            self._wait_for_marker(marker, first)

            second = self._start_worker(
                "collect",
                "--database",
                str(db_path),
                "--raw-dir",
                str(raw_dir),
                "--epoch",
                str(SECOND_AT),
            )
            second_out, second_err = second.communicate(timeout=20)
            self.assertEqual(second.returncode, 1, msg=second_out + second_err)
            self.assertIn("Another collector process is already collecting", second_err)
            self.assertIn("could not acquire lock", second_err)

            first_out, first_err = first.communicate(timeout=20)
            self.assertEqual(first.returncode, 0, msg=first_out + first_err)
            self.assertIn("Snapshot ID: 1", first_out)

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
                    connection.execute("PRAGMA integrity_check").fetchone()[0], "ok"
                )
                self.assertEqual(
                    connection.execute("PRAGMA foreign_key_check").fetchall(), []
                )
            finally:
                connection.close()
            self.assertEqual(len(list(raw_dir.glob("*.json"))), 3)
            lock_path = collector.collector_lock_path(db_path)
            self.assertTrue(lock_path.is_file())

            # The lock file still exists with old holder metadata. A third
            # process must still acquire the OS lock after the first finishes.
            third = self._start_worker(
                "collect",
                "--database",
                str(db_path),
                "--raw-dir",
                str(raw_dir),
                "--epoch",
                str(COLLECTED_AT + 120),
            )
            third_out, third_err = third.communicate(timeout=20)
            self.assertEqual(third.returncode, 0, msg=third_out + third_err)
            self.assertIn("Snapshot ID: 2", third_out)

            self.assertEqual(
                collector.verify_saved_snapshot(db_path, 1)["observations_stored"], 13
            )
            self.assertEqual(
                collector.verify_saved_snapshot(db_path, 2)["observations_stored"], 13
            )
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
                self.assertEqual(
                    connection.execute("PRAGMA integrity_check").fetchone()[0], "ok"
                )
                self.assertEqual(
                    connection.execute("PRAGMA foreign_key_check").fetchall(), []
                )
            finally:
                connection.close()
            self.assertEqual(len(list(raw_dir.glob("*.json"))), 6)
            report = audit.audit_database(db_path)
            self.assertTrue(report["all_checks_passed"])
            self.assertEqual(report["snapshot_count"], 2)

    def test_second_process_can_wait_then_acquire_after_first_finishes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "station_inventory.sqlite"
            raw_dir = base / "raw"
            marker = base / "first_started.txt"

            first = self._start_worker(
                "collect",
                "--database",
                str(db_path),
                "--raw-dir",
                str(raw_dir),
                "--epoch",
                str(COLLECTED_AT),
                "--delay",
                "1.5",
                "--marker",
                str(marker),
            )
            self._wait_for_marker(marker, first)
            second = self._start_worker(
                "collect",
                "--database",
                str(db_path),
                "--raw-dir",
                str(raw_dir),
                "--epoch",
                str(SECOND_AT),
                "--lock-wait-seconds",
                "10",
            )
            second_out, second_err = second.communicate(timeout=20)
            self.assertEqual(second.returncode, 0, msg=second_out + second_err)
            first_out, first_err = first.communicate(timeout=20)
            self.assertEqual(first.returncode, 0, msg=first_out + first_err)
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
            finally:
                connection.close()

    def test_lock_is_released_when_a_process_exits_unexpectedly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "station_inventory.sqlite"
            raw_dir = base / "raw"
            marker = base / "holding.txt"
            process = self._start_worker(
                "hold",
                "--database",
                str(db_path),
                "--raw-dir",
                str(raw_dir),
                "--marker",
                str(marker),
            )
            self._wait_for_marker(marker, process)
            self.assertIsNone(process.poll())
            process.kill()
            process.communicate(timeout=10)
            self.assertIsNotNone(process.returncode)
            lock_path = collector.collector_lock_path(db_path)
            self.assertTrue(lock_path.is_file())
            with collector.collector_lock(lock_path, wait_seconds=0) as lock:
                self.assertTrue(lock.acquired)


class DatabaseAuditTests(unittest.TestCase):
    def test_audit_reports_schema_counts_raw_and_chronological_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "station_inventory.sqlite"
            raw_dir = base / "raw"
            collector.save_collected_snapshot(
                fixture_collected(collected_at_epoch=COLLECTED_AT),
                database_path=db_path,
                raw_dir=raw_dir,
            )
            collector.save_collected_snapshot(
                fixture_collected(collected_at_epoch=SECOND_AT),
                database_path=db_path,
                raw_dir=raw_dir,
            )
            before_hash = hashlib.sha256(db_path.read_bytes()).hexdigest()
            report = audit.audit_database(db_path)
            after_hash = hashlib.sha256(db_path.read_bytes()).hexdigest()
            self.assertEqual(before_hash, after_hash)
            self.assertTrue(report["all_checks_passed"])
            self.assertEqual(report["integrity_check"], "ok")
            self.assertEqual(report["foreign_key_violations"], 0)
            self.assertEqual(report["snapshot_count"], 2)
            self.assertEqual(report["observation_count"], 26)
            self.assertEqual(report["duplicate_station_ids"], 0)
            self.assertEqual(report["orphan_observations"], 0)
            self.assertEqual(report["station_id_storage_type"], "TEXT")
            self.assertTrue(report["flag_values_valid"])
            self.assertTrue(report["utc_timestamps_valid"])
            self.assertEqual(report["snapshots"][0]["status_freshness_classification"], "past_ttl")
            self.assertEqual(report["snapshots"][1]["status_freshness_classification"], "past_ttl")
            for snapshot in report["snapshots"]:
                self.assertEqual(snapshot["observations_stored"], 13)
                self.assertEqual(len(snapshot["raw_documents"]), 3)
                self.assertTrue(all(doc["bytes"] > 0 for doc in snapshot["raw_documents"]))
            sample = report["chronological_sample"]
            self.assertTrue(sample["is_chronological"])
            self.assertEqual(len(sample["history"]), 2)
            self.assertEqual(
                [row["collected_at_utc"] for row in sample["history"]],
                ["2027-01-15T08:00:10Z", "2027-01-15T08:01:10Z"],
            )

            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                exit_code = audit.main(["--database", str(db_path)])
            self.assertEqual(exit_code, 0)
            output = stdout.getvalue()
            self.assertIn("Database integrity audit: PASS", output)
            self.assertIn("Snapshots: 2; observations: 26", output)
            self.assertIn("ordered=True", output)

    def test_audit_detects_missing_raw_file_reference(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "station_inventory.sqlite"
            raw_dir = base / "raw"
            result = collector.save_collected_snapshot(
                fixture_collected(), database_path=db_path, raw_dir=raw_dir
            )
            result.raw_paths["station_status"].unlink()
            with self.assertRaisesRegex(
                collector.CollectorError, "does not resolve to an existing raw file"
            ):
                audit.audit_database(db_path)

    def test_audit_detects_metadata_freshness_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "station_inventory.sqlite"
            collector.save_collected_snapshot(
                fixture_collected(),
                database_path=db_path,
                raw_dir=base / "raw",
            )
            connection = sqlite3.connect(db_path)
            try:
                connection.execute(
                    "UPDATE snapshots SET status_feed_is_stale = 0 WHERE snapshot_id = 1"
                )
                connection.commit()
            finally:
                connection.close()
            with self.assertRaisesRegex(
                collector.CollectorError,
                "status_feed_is_stale does not match status_feed_age_seconds",
            ):
                audit.audit_database(db_path)


if __name__ == "__main__":
    unittest.main()
