#!/usr/bin/env python3
"""Run one complete mocked collector workflow inside the Docker container.

All collection data is written under a fresh /tmp directory and removed before
the process exits. Production code and /app/data are not used.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = PROJECT_ROOT / "tests" / "fixtures"
MOCK_DIR = PROJECT_ROOT / "tests" / "docker_gbfs_mock"


def run_command(
    arguments: list[str], *, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        arguments,
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def main() -> int:
    assert platform.system() == "Linux", platform.system()
    assert os.name == "posix", os.name
    production_db = Path("/app/data/processed/station_inventory.sqlite")
    assert not production_db.exists(), production_db

    base = Path(tempfile.mkdtemp(prefix="collector-e2e-", dir="/tmp"))
    db_path = base / "station_inventory.sqlite"
    raw_dir = base / "raw" / "gbfs_snapshots"
    mock_log = base / "mock_requests.log"
    served_dir = base / "mock_served"
    print(f"temp_dir={base}")
    assert base.resolve().is_relative_to(Path("/tmp"))
    assert db_path.resolve().is_relative_to(Path("/tmp"))
    assert raw_dir.resolve().is_relative_to(Path("/tmp"))
    print(f"database_path={db_path}")
    print(f"raw_dir={raw_dir}")
    print(f"database_exists_before_collection={db_path.exists()}")

    removed = False
    try:
        mock_env = os.environ.copy()
        existing_pythonpath = mock_env.get("PYTHONPATH")
        mock_env["PYTHONPATH"] = (
            str(MOCK_DIR)
            if not existing_pythonpath
            else str(MOCK_DIR) + os.pathsep + existing_pythonpath
        )
        mock_env["GBFS_MOCK_FIXTURES"] = str(FIXTURES)
        mock_env["GBFS_MOCK_REQUEST_LOG"] = str(mock_log)
        mock_env["GBFS_MOCK_SERVED_DIR"] = str(served_dir)
        mock_env["GBFS_MOCK_REBASE_TIMESTAMPS"] = "1"

        collector_command = [
            sys.executable,
            "scripts/collect_station_snapshot.py",
            "--database",
            str(db_path),
            "--raw-dir",
            str(raw_dir),
            "--max-attempts",
            "1",
            "--retry-backoff",
            "0",
            "--timeout",
            "2",
            "--log-level",
            "INFO",
        ]
        print("collector_command=" + " ".join(collector_command))
        collected = run_command(collector_command, env=mock_env)
        print("--- collector stdout ---")
        print(collected.stdout, end="")
        print("--- collector stderr ---")
        print(collected.stderr, end="")
        print(f"collector_exit_code={collected.returncode}")
        assert collected.returncode == 0, "collector CLI failed"

        log_text = mock_log.read_text(encoding="utf-8")
        print("--- mock HTTP request log ---")
        print(log_text, end="")
        assert "sitecustomize_loaded=1" in log_text
        assert "UNEXPECTED" not in log_text
        request_lines = [
            line for line in log_text.splitlines() if line.startswith("GET ")
        ]
        assert len(request_lines) == 3, request_lines

        raw_files = sorted(raw_dir.glob("*.json"))
        print(f"raw_file_count={len(raw_files)}")
        assert len(raw_files) == 3, raw_files
        for feed in ("discovery", "station_information", "station_status"):
            matches = [
                path for path in raw_files if path.name.endswith(f"_{feed}.json")
            ]
            assert len(matches) == 1, (feed, raw_files)
            raw_file = matches[0]
            raw_bytes = raw_file.read_bytes()
            served_bytes = (served_dir / f"{feed}.json").read_bytes()
            assert raw_bytes == served_bytes, feed
            payload = json.loads(raw_bytes.decode("utf-8"))
            assert isinstance(payload, dict), feed
            station_count = len(payload["data"]["stations"]) if feed != "discovery" else None
            if feed == "station_information":
                assert station_count == 12, station_count
            if feed == "station_status":
                assert station_count == 12, station_count
            print(
                f"raw_file={raw_file.name} bytes={len(raw_bytes)} "
                f"sha256={hashlib.sha256(raw_bytes).hexdigest()} "
                f"exact_mock_match=True stations={station_count}"
            )

        connection = sqlite3.connect(
            db_path.resolve().as_uri() + "?mode=ro", uri=True
        )
        connection.row_factory = sqlite3.Row
        try:
            integrity = [row[0] for row in connection.execute("PRAGMA integrity_check")]
            foreign_keys = connection.execute("PRAGMA foreign_key_check").fetchall()
            user_version = int(
                connection.execute("PRAGMA user_version").fetchone()[0]
            )
            snapshots = connection.execute(
                "SELECT * FROM snapshots ORDER BY snapshot_id"
            ).fetchall()
            observation_count = int(
                connection.execute(
                    "SELECT COUNT(*) FROM station_observations"
                ).fetchone()[0]
            )
            id_types = {
                row[0]: int(row[1])
                for row in connection.execute(
                    "SELECT typeof(station_id), COUNT(*) "
                    "FROM station_observations GROUP BY typeof(station_id)"
                ).fetchall()
            }
            sample = connection.execute(
                "SELECT station_id, station_name, available_bikes, available_docks "
                "FROM station_observations WHERE station_id = '00123'"
            ).fetchone()
        finally:
            connection.close()

        print(f"sqlite_integrity_check={integrity}")
        print(f"sqlite_foreign_key_check_violations={len(foreign_keys)}")
        print(f"sqlite_user_version={user_version}")
        assert integrity == ["ok"], integrity
        assert foreign_keys == [], foreign_keys
        assert user_version == 1, user_version
        assert len(snapshots) == 1, len(snapshots)
        snapshot = snapshots[0]
        expected_counts = {
            "info_records_received": 12,
            "status_records_received": 12,
            "stations_received": 13,
            "matched_count": 11,
            "info_only_count": 1,
            "status_only_count": 1,
            "missing_status_count": 1,
            "missing_information_count": 1,
            "observations_stored": 13,
        }
        for column, expected in expected_counts.items():
            assert int(snapshot[column]) == expected, (column, snapshot[column])
        assert observation_count == 13, observation_count
        assert id_types == {"text": 13}, id_types
        assert sample is not None
        assert sample["station_name"] == "Active Fresh Station", dict(sample)
        assert sample["available_bikes"] == 9, dict(sample)
        assert sample["available_docks"] == 11, dict(sample)
        print(
            f"snapshot_id={snapshot['snapshot_id']} "
            f"collected_at_utc={snapshot['collected_at_utc']} "
            f"status_feed_age_seconds={float(snapshot['status_feed_age_seconds']):.1f} "
            f"status_feed_is_stale={snapshot['status_feed_is_stale']}"
        )
        print(
            f"observations_stored={observation_count} "
            f"matched={snapshot['matched_count']} "
            f"info_only={snapshot['info_only_count']} "
            f"status_only={snapshot['status_only_count']} "
            f"invalid_coordinates={snapshot['invalid_coordinate_count']} "
            f"stale_reports={snapshot['stale_report_count']}"
        )
        print(
            f"station_00123 name={sample['station_name']!r} "
            f"available_bikes={sample['available_bikes']} "
            f"available_docks={sample['available_docks']}"
        )
        assert Path(str(db_path) + ".lock").is_file()
        assert not production_db.exists(), production_db

        audit_command = [
            sys.executable,
            "scripts/audit_station_database.py",
            "--database",
            str(db_path),
        ]
        print("audit_command=" + " ".join(audit_command))
        audited = run_command(audit_command)
        print("--- audit stdout ---")
        print(audited.stdout, end="")
        print("--- audit stderr ---")
        print(audited.stderr, end="")
        print(f"audit_exit_code={audited.returncode}")
        assert audited.returncode == 0, "database audit failed"
        assert "Database integrity audit: PASS" in audited.stdout
        assert "PRAGMA integrity_check: ok" in audited.stdout
        assert "PRAGMA foreign_key_check violations: 0" in audited.stdout
        assert "Snapshots: 1; observations: 13" in audited.stdout
        assert "Schema user_version: 1" in audited.stdout
        print("workflow_verification=PASS")
    finally:
        if base.exists():
            shutil.rmtree(base)
        removed = not base.exists()
        print(f"cleanup_removed={base} exists={base.exists()}")
    assert removed, "temporary test directory was not removed"
    print("ALL CONTAINER COLLECTOR WORKFLOW CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
