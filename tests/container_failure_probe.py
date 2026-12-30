#!/usr/bin/env python3
"""Run a controlled failing GBFS feed inside the Docker container.

The probe first saves one successful baseline snapshot, then repeats the
collector CLI with the station_status feed returning HTTP 503. All data is
written under a fresh /tmp directory and removed before the process exits.
Production code and /app/data are not used.
"""
from __future__ import annotations

import hashlib
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts import collect_station_snapshot as collector  # noqa: E402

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


def _collector_command(db_path: Path, raw_dir: Path) -> list[str]:
    return [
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


def _mock_env(
    base: Path,
    label: str,
    *,
    failure: bool = False,
) -> tuple[dict[str, str], Path, Path]:
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        str(MOCK_DIR)
        if not existing_pythonpath
        else str(MOCK_DIR) + os.pathsep + existing_pythonpath
    )
    log_path = base / f"mock_{label}_requests.log"
    served_dir = base / f"mock_{label}_served"
    env["GBFS_MOCK_FIXTURES"] = str(FIXTURES)
    env["GBFS_MOCK_REQUEST_LOG"] = str(log_path)
    env["GBFS_MOCK_SERVED_DIR"] = str(served_dir)
    env["GBFS_MOCK_REBASE_TIMESTAMPS"] = "1"
    env.pop("GBFS_MOCK_FAIL_FEED", None)
    env.pop("GBFS_MOCK_FAIL_HTTP_STATUS", None)
    if failure:
        env["GBFS_MOCK_FAIL_FEED"] = "station_status"
        env["GBFS_MOCK_FAIL_HTTP_STATUS"] = "503"
    return env, log_path, served_dir


def _read_database_state(db_path: Path) -> dict:
    connection = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        integrity = [row[0] for row in connection.execute("PRAGMA integrity_check")]
        foreign_keys = connection.execute("PRAGMA foreign_key_check").fetchall()
        user_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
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
        orphans = int(
            connection.execute(
                "SELECT COUNT(*) FROM station_observations o "
                "LEFT JOIN snapshots s ON s.snapshot_id = o.snapshot_id "
                "WHERE s.snapshot_id IS NULL"
            ).fetchone()[0]
        )
        duplicates = int(
            connection.execute(
                "SELECT COUNT(*) FROM ("
                "SELECT snapshot_id, station_id FROM station_observations "
                "GROUP BY snapshot_id, station_id HAVING COUNT(*) > 1)"
            ).fetchone()[0]
        )
        return {
            "integrity": integrity,
            "foreign_keys": len(foreign_keys),
            "user_version": user_version,
            "snapshots": snapshots,
            "observations": observations,
            "orphans": orphans,
            "duplicates": duplicates,
        }
    finally:
        connection.close()


def _raw_file_hashes(raw_dir: Path) -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(raw_dir.glob("*.json"))
    }


def main() -> int:
    assert platform.system() == "Linux", platform.system()
    assert os.name == "posix", os.name
    production_db = Path("/app/data/processed/station_inventory.sqlite")
    assert not production_db.exists(), production_db

    base = Path(tempfile.mkdtemp(prefix="collector-failure-", dir="/tmp"))
    db_path = base / "station_inventory.sqlite"
    raw_dir = base / "raw" / "gbfs_snapshots"
    print(f"temp_dir={base}")
    print(f"database_path={db_path}")
    print(f"raw_dir={raw_dir}")
    assert base.resolve().is_relative_to(Path("/tmp"))
    assert db_path.resolve().is_relative_to(Path("/tmp"))
    assert raw_dir.resolve().is_relative_to(Path("/tmp"))

    removed = False
    try:
        collector_command = _collector_command(db_path, raw_dir)

        success_env, success_log, _ = _mock_env(base, "success")
        print("baseline_collector_command=" + " ".join(collector_command))
        baseline_run = run_command(collector_command, env=success_env)
        print("--- baseline collector stdout ---")
        print(baseline_run.stdout, end="")
        print("--- baseline collector stderr ---")
        print(baseline_run.stderr, end="")
        print(f"baseline_exit_code={baseline_run.returncode}")
        assert baseline_run.returncode == 0, "baseline collector CLI failed"
        assert "Database validation: PASS" in baseline_run.stdout
        assert "Snapshot ID: 1" in baseline_run.stdout
        assert "sitecustomize_loaded=1" in success_log.read_text(encoding="utf-8")

        baseline_db = _read_database_state(db_path)
        baseline_raw = _raw_file_hashes(raw_dir)
        assert baseline_db["integrity"] == ["ok"], baseline_db["integrity"]
        assert baseline_db["foreign_keys"] == 0, baseline_db["foreign_keys"]
        assert baseline_db["user_version"] == 1, baseline_db["user_version"]
        assert len(baseline_db["snapshots"]) == 1, baseline_db["snapshots"]
        assert len(baseline_db["observations"]) == 13, len(
            baseline_db["observations"]
        )
        assert baseline_db["orphans"] == 0, baseline_db["orphans"]
        assert baseline_db["duplicates"] == 0, baseline_db["duplicates"]
        assert len(baseline_raw) == 3, baseline_raw
        lock_path = collector.collector_lock_path(db_path)
        assert lock_path.is_file(), lock_path
        print(
            f"baseline_snapshots={len(baseline_db['snapshots'])} "
            f"baseline_observations={len(baseline_db['observations'])} "
            f"baseline_raw_files={len(baseline_raw)}"
        )

        failure_env, failure_log, failure_served = _mock_env(
            base, "failure", failure=True
        )
        print("failing_collector_command=" + " ".join(collector_command))
        failed_run = run_command(collector_command, env=failure_env)
        print("--- failing collector stdout ---")
        print(failed_run.stdout, end="")
        print("--- failing collector stderr ---")
        print(failed_run.stderr, end="")
        print(f"failure_exit_code={failed_run.returncode}")
        assert failed_run.returncode == 1, "failing collector CLI must exit 1"
        assert "ERROR: Collection failed:" in failed_run.stderr
        assert "station_status feed" in failed_run.stderr
        assert "HTTP 503" in failed_run.stderr
        combined_output = failed_run.stdout + failed_run.stderr
        for success_marker in (
            "BAY WHEELS STATION INVENTORY SNAPSHOT",
            "Snapshot ID:",
            "Raw JSON files:",
            "Database validation: PASS",
        ):
            assert success_marker not in combined_output, success_marker

        failure_log_text = failure_log.read_text(encoding="utf-8")
        print("--- failing mock HTTP request log ---")
        print(failure_log_text, end="")
        assert "sitecustomize_loaded=1" in failure_log_text
        assert "UNEXPECTED" not in failure_log_text
        failure_gets = [
            line for line in failure_log_text.splitlines() if line.startswith("GET ")
        ]
        failure_fails = [
            line for line in failure_log_text.splitlines() if line.startswith("FAIL ")
        ]
        assert len(failure_gets) == 2, failure_gets
        assert len(failure_fails) == 1, failure_fails
        assert "status=503" in failure_fails[0], failure_fails[0]
        assert "station_status.json" in failure_fails[0], failure_fails[0]
        assert not (failure_served / "station_status.json").exists()
        print(
            f"mock_requests_success={len(failure_gets)} "
            f"mock_requests_failed={len(failure_fails)}"
        )

        after_db = _read_database_state(db_path)
        after_raw = _raw_file_hashes(raw_dir)
        assert after_db == baseline_db, "database changed after failed collection"
        assert after_raw == baseline_raw, "raw JSON files changed after failure"
        assert after_db["orphans"] == 0, after_db["orphans"]
        assert after_db["duplicates"] == 0, after_db["duplicates"]
        with collector.collector_lock(lock_path, wait_seconds=0) as held_lock:
            assert held_lock.acquired
        print(
            f"snapshots_after_failure={len(after_db['snapshots'])} "
            f"observations_after_failure={len(after_db['observations'])} "
            f"raw_files_after_failure={len(after_raw)} "
            f"orphans={after_db['orphans']} duplicate_station_ids={after_db['duplicates']}"
        )
        print("database_unchanged=True raw_files_unchanged=True lock_released=True")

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
        assert "duplicate station IDs: 0; orphaned observations: 0" in audited.stdout
        assert "Snapshots: 1; observations: 13" in audited.stdout
        print("failure_path_verification=PASS")
    finally:
        if base.exists():
            shutil.rmtree(base)
        removed = not base.exists()
        print(f"cleanup_removed={base} exists={base.exists()}")
    assert removed, "temporary test directory was not removed"
    print("ALL CONTAINER FAILURE PATH CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
