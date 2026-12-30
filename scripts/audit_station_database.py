#!/usr/bin/env python3
"""Read-only SQLite integrity audit for station-inventory snapshots."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts import collect_station_snapshot as collector  # noqa: E402

DEFAULT_DATABASE = collector.DEFAULT_DATABASE


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _resolve_raw_path(stored_path: str, project_root: Path) -> Path:
    path = Path(stored_path)
    if not path.is_absolute():
        path = project_root / path
    return path.resolve()


def _connect_readonly(database_path: Path) -> sqlite3.Connection:
    resolved = Path(database_path).resolve()
    if not resolved.is_file():
        raise collector.CollectorError(
            f"SQLite database does not exist: {resolved}."
        )
    uri = resolved.as_uri() + "?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True)
    except (OSError, sqlite3.Error) as exc:
        raise collector.CollectorError(
            f"Could not open SQLite database read-only {resolved}: {exc}"
        ) from exc
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
    except sqlite3.Error:
        connection.close()
        raise
    return connection


def _audit_raw_document(
    metadata: dict[str, Any],
    *,
    path_column: str,
    prefix: str,
    feed_name: str,
    project_root: Path,
    count_column: str | None = None,
) -> dict[str, Any]:
    raw_path = _resolve_raw_path(metadata[path_column], project_root)
    if not raw_path.is_file():
        raise collector.CollectorError(
            f"Snapshot {metadata['snapshot_id']} raw file is missing: "
            f"{metadata[path_column]!r}."
        )
    raw_bytes = raw_path.read_bytes()
    try:
        payload = json.loads(raw_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise collector.CollectorError(
            f"Snapshot {metadata['snapshot_id']} raw {feed_name} file is not valid JSON: {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise collector.CollectorError(
            f"Snapshot {metadata['snapshot_id']} raw {feed_name} JSON root is not an object."
        )

    expected_last_updated = collector.utc_iso_from_epoch(
        payload.get("last_updated"),
        f"snapshot {metadata['snapshot_id']} raw {feed_name} last_updated",
    )
    stored_last_updated = metadata[f"{prefix}_last_updated_utc"]
    if expected_last_updated != stored_last_updated:
        raise collector.CollectorError(
            f"Snapshot {metadata['snapshot_id']} raw {feed_name} last_updated "
            f"does not match snapshots.{prefix}_last_updated_utc."
        )

    raw_version = payload.get("version")
    expected_version = None if raw_version is None else str(raw_version)
    if metadata[f"{prefix}_version"] != expected_version:
        raise collector.CollectorError(
            f"Snapshot {metadata['snapshot_id']} raw {feed_name} version "
            f"does not match snapshots.{prefix}_version."
        )

    raw_ttl = payload.get("ttl")
    if raw_ttl is None:
        expected_ttl: float | None = None
    elif _is_finite_number(raw_ttl) and float(raw_ttl) >= 0:
        expected_ttl = float(raw_ttl)
    else:
        expected_ttl = None
    stored_ttl = metadata[f"{prefix}_ttl_seconds"]
    stored_ttl_value = None if stored_ttl is None else float(stored_ttl)
    if expected_ttl != stored_ttl_value:
        raise collector.CollectorError(
            f"Snapshot {metadata['snapshot_id']} raw {feed_name} TTL "
            f"does not match snapshots.{prefix}_ttl_seconds."
        )

    checked_count: int | None = None
    if count_column is not None:
        data = payload.get("data")
        stations = data.get("stations") if isinstance(data, dict) else None
        if not isinstance(stations, list):
            raise collector.CollectorError(
                f"Snapshot {metadata['snapshot_id']} raw {feed_name} has no data.stations list."
            )
        checked_count = len(stations)
        stored_count = int(metadata[count_column])
        if checked_count != stored_count:
            raise collector.CollectorError(
                f"Snapshot {metadata['snapshot_id']} raw {feed_name} station count "
                f"{checked_count} does not match snapshots.{count_column}={stored_count}."
            )

    return {
        "feed": feed_name,
        "path": str(raw_path),
        "bytes": len(raw_bytes),
        "last_updated_utc": expected_last_updated,
        "station_count": checked_count,
    }


def audit_database(
    database_path: Path = DEFAULT_DATABASE,
    *,
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    """Run read-only integrity, metadata, raw-file, and history checks."""
    resolved_database = Path(database_path).resolve()
    connection = _connect_readonly(resolved_database)
    try:
        collector.verify_database_schema(connection)
        foreign_key_rows = connection.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_key_rows:
            raise collector.CollectorError(
                f"SQLite foreign_key_check found {len(foreign_key_rows)} violation(s)."
            )

        snapshot_rows = connection.execute(
            "SELECT * FROM snapshots ORDER BY snapshot_id"
        ).fetchall()
        if not snapshot_rows:
            raise collector.CollectorError("Database has no saved snapshots.")

        total_observations = int(
            connection.execute("SELECT COUNT(*) FROM station_observations").fetchone()[0]
        )
        duplicate_rows = connection.execute(
            "SELECT snapshot_id, station_id, COUNT(*) AS n "
            "FROM station_observations "
            "GROUP BY snapshot_id, station_id HAVING COUNT(*) > 1"
        ).fetchall()
        if duplicate_rows:
            raise collector.CollectorError(
                f"Found {len(duplicate_rows)} duplicate (snapshot_id, station_id) row(s)."
            )
        orphan_count = int(
            connection.execute(
                "SELECT COUNT(*) FROM station_observations o "
                "LEFT JOIN snapshots s ON s.snapshot_id = o.snapshot_id "
                "WHERE s.snapshot_id IS NULL"
            ).fetchone()[0]
        )
        if orphan_count:
            raise collector.CollectorError(
                f"Found {orphan_count} orphaned station observation row(s)."
            )

        id_storage = {
            str(row[0]): int(row[1])
            for row in connection.execute(
                "SELECT typeof(station_id), COUNT(*) FROM station_observations "
                "GROUP BY typeof(station_id)"
            ).fetchall()
        }
        if id_storage != {"text": total_observations}:
            raise collector.CollectorError(
                f"station_id storage types are not all TEXT: {id_storage}."
            )

        flag_columns = (
            "is_installed",
            "is_renting",
            "is_returning",
            "has_information",
            "has_status",
            "coordinates_valid",
            "is_stale_report",
        )
        bad_flags = 0
        for column in flag_columns:
            bad_flags += int(
                connection.execute(
                    f"SELECT COUNT(*) FROM station_observations WHERE {column} IS NOT NULL "
                    f"AND (typeof({column}) != 'integer' OR {column} NOT IN (0, 1))"
                ).fetchone()[0]
            )
        if bad_flags:
            raise collector.CollectorError(
                f"Found {bad_flags} non-integer or out-of-range status flag value(s)."
            )

        snapshot_utc_columns = (
            "collected_at_utc",
            "discovery_last_updated_utc",
            "info_last_updated_utc",
            "status_last_updated_utc",
        )
        utc_values: set[str] = set()
        for row in snapshot_rows:
            for column in snapshot_utc_columns:
                value = row[column]
                collector.validate_utc_iso(value, f"snapshots.{column}")
                utc_values.add(value)
        last_reported_values = [
            row[0]
            for row in connection.execute(
                "SELECT DISTINCT last_reported_utc FROM station_observations "
                "WHERE last_reported_utc IS NOT NULL"
            ).fetchall()
        ]
        for value in last_reported_values:
            collector.validate_utc_iso(
                value, "station_observations.last_reported_utc"
            )
            utc_values.add(value)

        snapshots_report: list[dict[str, Any]] = []
        for row in snapshot_rows:
            metadata = dict(row)
            snapshot_id = int(metadata["snapshot_id"])
            validation = collector.validate_snapshot(connection, snapshot_id)
            raw_documents = [
                _audit_raw_document(
                    metadata,
                    path_column="raw_discovery_path",
                    prefix="discovery",
                    feed_name="discovery",
                    project_root=project_root,
                ),
                _audit_raw_document(
                    metadata,
                    path_column="raw_info_path",
                    prefix="info",
                    feed_name="station_information",
                    project_root=project_root,
                    count_column="info_records_received",
                ),
                _audit_raw_document(
                    metadata,
                    path_column="raw_status_path",
                    prefix="status",
                    feed_name="station_status",
                    project_root=project_root,
                    count_column="status_records_received",
                ),
            ]
            totals = connection.execute(
                "SELECT "
                "COALESCE(SUM(available_bikes), 0) AS bikes, "
                "COALESCE(SUM(available_docks), 0) AS docks, "
                "COALESCE(SUM(available_ebikes), 0) AS ebikes, "
                "COALESCE(SUM(CASE WHEN is_stale_report = 1 THEN 1 ELSE 0 END), 0) AS stale, "
                "COALESCE(SUM(CASE WHEN has_status = 0 THEN 1 ELSE 0 END), 0) AS missing_status, "
                "COALESCE(SUM(CASE WHEN has_information = 0 THEN 1 ELSE 0 END), 0) AS missing_information "
                "FROM station_observations WHERE snapshot_id = ?",
                (snapshot_id,),
            ).fetchone()
            snapshots_report.append(
                {
                    "snapshot_id": snapshot_id,
                    "collected_at_utc": metadata["collected_at_utc"],
                    "status_last_updated_utc": metadata["status_last_updated_utc"],
                    "status_ttl_seconds": metadata["status_ttl_seconds"],
                    "status_feed_age_seconds": metadata["status_feed_age_seconds"],
                    "status_feed_is_stale": metadata["status_feed_is_stale"],
                    "status_freshness_classification": collector.classify_feed_freshness(
                        metadata["status_feed_age_seconds"],
                        metadata["status_ttl_seconds"],
                    ),
                    "observations_stored": validation["observations_stored"],
                    "matched_count": validation["matched_count"],
                    "missing_status_count": validation["missing_status_count"],
                    "missing_information_count": validation["missing_information_count"],
                    "invalid_coordinate_count": validation["invalid_coordinate_count"],
                    "stale_report_count": validation["stale_report_count"],
                    "available_bikes_total": int(totals["bikes"]),
                    "available_docks_total": int(totals["docks"]),
                    "available_ebikes_total": int(totals["ebikes"]),
                    "raw_documents": raw_documents,
                }
            )

        sample_station = connection.execute(
            "SELECT station_id FROM station_observations "
            "GROUP BY station_id ORDER BY COUNT(*) DESC, station_id LIMIT 1"
        ).fetchone()
        history: list[dict[str, Any]] = []
        chronological = True
        sample_station_id: str | None = None
        if sample_station is not None and total_observations:
            sample_station_id = str(sample_station[0])
            history_rows = connection.execute(
                "SELECT s.snapshot_id, s.collected_at_utc, "
                "o.available_bikes, o.available_docks "
                "FROM station_observations o "
                "JOIN snapshots s ON s.snapshot_id = o.snapshot_id "
                "WHERE o.station_id = ? "
                "ORDER BY s.collected_at_utc, s.snapshot_id",
                (sample_station_id,),
            ).fetchall()
            history = [dict(row) for row in history_rows]
            chronological = all(
                history[index]["collected_at_utc"]
                <= history[index + 1]["collected_at_utc"]
                for index in range(len(history) - 1)
            )
            if not chronological:
                raise collector.CollectorError(
                    "Station history query is not in chronological order."
                )

        database_bytes = resolved_database.read_bytes()
        return {
            "database_path": str(resolved_database),
            "database_size_bytes": len(database_bytes),
            "database_sha256": hashlib.sha256(database_bytes).hexdigest(),
            "user_version": int(connection.execute("PRAGMA user_version").fetchone()[0]),
            "integrity_check": "ok",
            "foreign_key_violations": 0,
            "snapshot_count": len(snapshot_rows),
            "observation_count": total_observations,
            "duplicate_station_ids": 0,
            "orphan_observations": 0,
            "station_id_storage_type": "TEXT",
            "flag_values_valid": True,
            "utc_timestamps_checked": len(utc_values),
            "utc_timestamps_valid": True,
            "snapshots": snapshots_report,
            "chronological_sample": {
                "station_id": sample_station_id,
                "history": history,
                "is_chronological": chronological,
            },
            "all_checks_passed": True,
        }
    finally:
        connection.close()


def print_audit_report(report: dict[str, Any]) -> None:
    print("=" * 78)
    print("BAY WHEELS STATION INVENTORY DATABASE AUDIT")
    print("=" * 78)
    print(f"Database: {report['database_path']}")
    print(f"Size (bytes): {report['database_size_bytes']:,}")
    print(f"SHA-256: {report['database_sha256']}")
    print(f"Schema user_version: {report['user_version']}")
    print(f"PRAGMA integrity_check: {report['integrity_check']}")
    print(f"PRAGMA foreign_key_check violations: {report['foreign_key_violations']}")
    print(
        f"Snapshots: {report['snapshot_count']}; "
        f"observations: {report['observation_count']:,}; "
        f"duplicate station IDs: {report['duplicate_station_ids']}; "
        f"orphaned observations: {report['orphan_observations']}"
    )
    print(
        f"station_id storage: {report['station_id_storage_type']}; "
        f"status flags valid: {report['flag_values_valid']}; "
        f"UTC timestamps valid: {report['utc_timestamps_valid']} "
        f"({report['utc_timestamps_checked']} distinct values checked)"
    )
    for snapshot in report["snapshots"]:
        print(
            f"  Snapshot {snapshot['snapshot_id']}: "
            f"collected={snapshot['collected_at_utc']}, "
            f"status_last_updated={snapshot['status_last_updated_utc']}, "
            f"ttl={snapshot['status_ttl_seconds']}, "
            f"age={snapshot['status_feed_age_seconds']:.1f} s, "
            f"past_ttl={snapshot['status_feed_is_stale']}, "
            f"freshness={snapshot['status_freshness_classification']}"
        )
        print(
            f"    observations={snapshot['observations_stored']}, "
            f"matched={snapshot['matched_count']}, "
            f"missing_status={snapshot['missing_status_count']}, "
            f"missing_information={snapshot['missing_information_count']}, "
            f"invalid_coordinates={snapshot['invalid_coordinate_count']}, "
            f"stale_reports={snapshot['stale_report_count']}, "
            f"raw_files={len(snapshot['raw_documents'])}"
        )
        print(
            f"    available bikes={snapshot['available_bikes_total']:,}, "
            f"docks={snapshot['available_docks_total']:,}, "
            f"e-bikes={snapshot['available_ebikes_total']:,}"
        )
    sample = report["chronological_sample"]
    print(
        f"Chronological station query: station_id={sample['station_id']!r}, "
        f"rows={len(sample['history'])}, ordered={sample['is_chronological']}"
    )
    for row in sample["history"]:
        print(
            f"  snapshot={row['snapshot_id']} collected={row['collected_at_utc']} "
            f"available_bikes={row['available_bikes']} available_docks={row['available_docks']}"
        )
    print("Database integrity audit: PASS")
    print("=" * 78)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a read-only integrity audit of the station-inventory SQLite database."
    )
    parser.add_argument(
        "--database",
        type=Path,
        default=DEFAULT_DATABASE,
        help=f"SQLite database path (default: {DEFAULT_DATABASE})",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        report = audit_database(args.database)
    except (collector.CollectorError, OSError, sqlite3.Error) as exc:
        print(f"ERROR: Database audit failed: {exc}", file=sys.stderr)
        return 1
    print_audit_report(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
