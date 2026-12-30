#!/usr/bin/env python3
"""Phase 2A: manual Bay Wheels GBFS station-inventory snapshot collector.

The collector fetches the GBFS discovery document, resolves the English
station_information and station_status URLs at runtime, validates and joins the
feeds by string station_id, preserves the raw JSON responses, and writes one
transactional snapshot to SQLite. It does not schedule itself.
"""
from __future__ import annotations

import argparse
import errno
import logging
import math
import os
import re
import sqlite3
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.gbfs_client import (  # noqa: E402
    DISCOVERY_URL,
    HTTP_TIMEOUT_SECONDS,
    STALE_AFTER_SECONDS,
    FetchedJSON,
    GBFSError,
    build_snapshot,
    fetch_json_with_raw,
    parse_discovery,
)

DEFAULT_DATABASE = PROJECT_ROOT / "data/processed/station_inventory.sqlite"
DEFAULT_RAW_DIR = PROJECT_ROOT / "data/raw/gbfs_snapshots"
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_RETRY_BACKOFF_SECONDS = 0.5
DEFAULT_LOCK_WAIT_SECONDS = 0.0
LOCK_POLL_INTERVAL_SECONDS = 0.1
LOCK_METADATA_BYTES = 256
SQLITE_SCHEMA_VERSION = 1
# GBFS data-quality guidance: near-real-time feeds should be no more than
# 5 minutes out of date. This is a reporting threshold, not a data-validity
# rule, and it is separate from a feed's advertised TTL and from individual
# station last_reported times.
GBFS_NEAR_REALTIME_MAX_AGE_SECONDS = 300
FEED_FRESHNESS_WITHIN_TTL = "within_ttl"
FEED_FRESHNESS_PAST_TTL = "past_ttl"
FEED_FRESHNESS_SIGNIFICANTLY_OUTDATED = "significantly_outdated"
FEED_FRESHNESS_TTL_UNKNOWN = "ttl_unknown"
FEED_FRESHNESS_UNKNOWN = "unknown"
UTC_ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
UTC_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

LOG = logging.getLogger("collect_station_snapshot")

RAW_DOCUMENT_KEYS = ("discovery", "station_information", "station_status")
RAW_DOCUMENT_SUFFIXES = {
    "discovery": "discovery.json",
    "station_information": "station_information.json",
    "station_status": "station_status.json",
}

SNAPSHOT_COLUMNS = (
    "collected_at_utc",
    "discovery_url",
    "info_url",
    "status_url",
    "discovery_version",
    "info_version",
    "status_version",
    "discovery_last_updated_utc",
    "info_last_updated_utc",
    "status_last_updated_utc",
    "discovery_ttl_seconds",
    "info_ttl_seconds",
    "status_ttl_seconds",
    "info_records_received",
    "status_records_received",
    "stations_received",
    "matched_count",
    "info_only_count",
    "status_only_count",
    "invalid_coordinate_count",
    "missing_status_count",
    "missing_information_count",
    "stale_report_count",
    "stale_after_seconds",
    "status_feed_age_seconds",
    "status_feed_is_stale",
    "raw_discovery_path",
    "raw_info_path",
    "raw_status_path",
    "observations_stored",
)

OBSERVATION_COLUMNS = (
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
)

SNAPSHOT_COLUMN_TYPES = {
    "snapshot_id": "INTEGER",
    "collected_at_utc": "TEXT",
    "discovery_url": "TEXT",
    "info_url": "TEXT",
    "status_url": "TEXT",
    "discovery_version": "TEXT",
    "info_version": "TEXT",
    "status_version": "TEXT",
    "discovery_last_updated_utc": "TEXT",
    "info_last_updated_utc": "TEXT",
    "status_last_updated_utc": "TEXT",
    "discovery_ttl_seconds": "REAL",
    "info_ttl_seconds": "REAL",
    "status_ttl_seconds": "REAL",
    "info_records_received": "INTEGER",
    "status_records_received": "INTEGER",
    "stations_received": "INTEGER",
    "matched_count": "INTEGER",
    "info_only_count": "INTEGER",
    "status_only_count": "INTEGER",
    "invalid_coordinate_count": "INTEGER",
    "missing_status_count": "INTEGER",
    "missing_information_count": "INTEGER",
    "stale_report_count": "INTEGER",
    "stale_after_seconds": "INTEGER",
    "status_feed_age_seconds": "REAL",
    "status_feed_is_stale": "INTEGER",
    "raw_discovery_path": "TEXT",
    "raw_info_path": "TEXT",
    "raw_status_path": "TEXT",
    "observations_stored": "INTEGER",
}

OBSERVATION_COLUMN_TYPES = {
    "snapshot_id": "INTEGER",
    "station_id": "TEXT",
    "station_name": "TEXT",
    "short_name": "TEXT",
    "latitude": "REAL",
    "longitude": "REAL",
    "nominal_capacity": "INTEGER",
    "available_bikes": "INTEGER",
    "available_docks": "INTEGER",
    "disabled_bikes": "INTEGER",
    "disabled_docks": "INTEGER",
    "available_ebikes": "INTEGER",
    "is_installed": "INTEGER",
    "is_renting": "INTEGER",
    "is_returning": "INTEGER",
    "last_reported_utc": "TEXT",
    "has_information": "INTEGER",
    "has_status": "INTEGER",
    "coordinates_valid": "INTEGER",
    "report_age_seconds": "REAL",
    "is_stale_report": "INTEGER",
    "data_quality_notes": "TEXT",
}

SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS snapshots (
        snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
        collected_at_utc TEXT NOT NULL,
        discovery_url TEXT NOT NULL,
        info_url TEXT NOT NULL,
        status_url TEXT NOT NULL,
        discovery_version TEXT,
        info_version TEXT,
        status_version TEXT,
        discovery_last_updated_utc TEXT NOT NULL,
        info_last_updated_utc TEXT NOT NULL,
        status_last_updated_utc TEXT NOT NULL,
        discovery_ttl_seconds REAL,
        info_ttl_seconds REAL,
        status_ttl_seconds REAL,
        info_records_received INTEGER NOT NULL CHECK (info_records_received >= 0),
        status_records_received INTEGER NOT NULL CHECK (status_records_received >= 0),
        stations_received INTEGER NOT NULL CHECK (stations_received >= 0),
        matched_count INTEGER NOT NULL CHECK (matched_count >= 0),
        info_only_count INTEGER NOT NULL CHECK (info_only_count >= 0),
        status_only_count INTEGER NOT NULL CHECK (status_only_count >= 0),
        invalid_coordinate_count INTEGER NOT NULL CHECK (invalid_coordinate_count >= 0),
        missing_status_count INTEGER NOT NULL CHECK (missing_status_count >= 0),
        missing_information_count INTEGER NOT NULL CHECK (missing_information_count >= 0),
        stale_report_count INTEGER NOT NULL CHECK (stale_report_count >= 0),
        stale_after_seconds INTEGER NOT NULL CHECK (stale_after_seconds > 0),
        status_feed_age_seconds REAL,
        status_feed_is_stale INTEGER CHECK (
            status_feed_is_stale IS NULL OR status_feed_is_stale IN (0, 1)
        ),
        raw_discovery_path TEXT NOT NULL,
        raw_info_path TEXT NOT NULL,
        raw_status_path TEXT NOT NULL,
        observations_stored INTEGER NOT NULL CHECK (observations_stored >= 0)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS station_observations (
        snapshot_id INTEGER NOT NULL,
        station_id TEXT NOT NULL,
        station_name TEXT,
        short_name TEXT,
        latitude REAL CHECK (latitude IS NULL OR (latitude >= -90.0 AND latitude <= 90.0)),
        longitude REAL CHECK (longitude IS NULL OR (longitude >= -180.0 AND longitude <= 180.0)),
        nominal_capacity INTEGER CHECK (
            nominal_capacity IS NULL OR nominal_capacity >= 0
        ),
        available_bikes INTEGER CHECK (
            available_bikes IS NULL OR available_bikes >= 0
        ),
        available_docks INTEGER CHECK (
            available_docks IS NULL OR available_docks >= 0
        ),
        disabled_bikes INTEGER CHECK (
            disabled_bikes IS NULL OR disabled_bikes >= 0
        ),
        disabled_docks INTEGER CHECK (
            disabled_docks IS NULL OR disabled_docks >= 0
        ),
        available_ebikes INTEGER CHECK (
            available_ebikes IS NULL OR available_ebikes >= 0
        ),
        is_installed INTEGER CHECK (
            is_installed IS NULL OR is_installed IN (0, 1)
        ),
        is_renting INTEGER CHECK (
            is_renting IS NULL OR is_renting IN (0, 1)
        ),
        is_returning INTEGER CHECK (
            is_returning IS NULL OR is_returning IN (0, 1)
        ),
        last_reported_utc TEXT,
        has_information INTEGER NOT NULL CHECK (has_information IN (0, 1)),
        has_status INTEGER NOT NULL CHECK (has_status IN (0, 1)),
        coordinates_valid INTEGER NOT NULL CHECK (coordinates_valid IN (0, 1)),
        report_age_seconds REAL,
        is_stale_report INTEGER CHECK (
            is_stale_report IS NULL OR is_stale_report IN (0, 1)
        ),
        data_quality_notes TEXT,
        PRIMARY KEY (snapshot_id, station_id),
        FOREIGN KEY (snapshot_id) REFERENCES snapshots(snapshot_id) ON DELETE CASCADE,
        CHECK (
            coordinates_valid = 0
            OR (
                has_information = 1
                AND latitude IS NOT NULL
                AND longitude IS NOT NULL
            )
        ),
        CHECK (
            has_status = 1
            OR (
                available_bikes IS NULL
                AND available_docks IS NULL
                AND disabled_bikes IS NULL
                AND disabled_docks IS NULL
                AND available_ebikes IS NULL
                AND is_installed IS NULL
                AND is_renting IS NULL
                AND is_returning IS NULL
                AND last_reported_utc IS NULL
                AND report_age_seconds IS NULL
                AND is_stale_report IS NULL
            )
        )
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_snapshots_collected_at ON snapshots(collected_at_utc)",
    "CREATE INDEX IF NOT EXISTS idx_station_observations_station_id "
    "ON station_observations(station_id, snapshot_id)",
)


class CollectorError(Exception):
    """A clear, user-facing error for collection, validation, or database work."""


class CollectorLockError(CollectorError):
    """Another collector instance holds the lock, or the lock cannot be used."""


def collector_lock_path(database_path: Path) -> Path:
    """Return the per-database lock file path."""
    database = Path(database_path)
    return database.with_name(database.name + ".lock").resolve()


class CollectorLock:
    """Cross-process lock backed by an operating-system file lock.

    The lock file stays in place, but the lock itself is advisory and owned by
    the operating system. It is released when the holder exits, including an
    unexpected exit or a killed process. An old file without a live OS lock
    never blocks a new collector.
    """

    def __init__(
        self,
        lock_path: Path,
        *,
        wait_seconds: float = DEFAULT_LOCK_WAIT_SECONDS,
        poll_interval_seconds: float = LOCK_POLL_INTERVAL_SECONDS,
    ) -> None:
        if not _is_finite_number(wait_seconds) or float(wait_seconds) < 0:
            raise CollectorLockError("lock wait seconds must be 0 or greater.")
        if not _is_finite_number(poll_interval_seconds) or float(poll_interval_seconds) <= 0:
            raise CollectorLockError("lock poll interval must be greater than 0.")
        self.lock_path = Path(lock_path)
        self.wait_seconds = float(wait_seconds)
        self.poll_interval_seconds = float(poll_interval_seconds)
        self._fd: int | None = None

    @property
    def acquired(self) -> bool:
        return self._fd is not None

    def _lock_fd(self, fd: int) -> None:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock_fd(self, fd: int) -> None:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)

    @staticmethod
    def _is_contention(exc: OSError) -> bool:
        contention_errors = {
            errno.EACCES,
            errno.EAGAIN,
            errno.EWOULDBLOCK,
            getattr(errno, "EDEADLK", -1),
            getattr(errno, "EDEADLOCK", -1),
        }
        return isinstance(exc, BlockingIOError) or getattr(exc, "errno", None) in contention_errors

    def _read_holder(self) -> str | None:
        # Byte 0 is the locked byte. Metadata starts at byte 1 so Windows can
        # still read it while byte 0 is locked by another process.
        try:
            with self.lock_path.open("rb") as handle:
                handle.seek(1)
                raw = handle.read(LOCK_METADATA_BYTES)
        except OSError:
            return None
        text = " ".join(raw.decode("utf-8", errors="replace").split())
        if not text:
            return None
        return text[:240]

    def _write_metadata(self, fd: int) -> None:
        payload = (
            "collector lock\n"
            f"pid={os.getpid()}\n"
            f"acquired_utc={datetime.now(timezone.utc).strftime(UTC_ISO_FORMAT)}\n"
            f"lock_file={self.lock_path}\n"
        ).encode("utf-8")
        padded = payload[:LOCK_METADATA_BYTES].ljust(LOCK_METADATA_BYTES, b" ")
        try:
            os.lseek(fd, 1, os.SEEK_SET)
            os.write(fd, padded)
        except OSError as exc:
            LOG.warning("Could not write lock holder metadata to %s: %s", self.lock_path, exc)

    def acquire(self) -> "CollectorLock":
        """Acquire the lock now, or wait up to wait_seconds for the holder."""
        if self._fd is not None:
            raise CollectorLockError("This collector lock instance already holds its lock.")
        try:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(self.lock_path), os.O_RDWR | os.O_CREAT, 0o644)
        except OSError as exc:
            raise CollectorLockError(
                f"Could not open collector lock file {self.lock_path}: {exc}"
            ) from exc

        deadline = time.monotonic() + self.wait_seconds
        try:
            try:
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b" ")
            except OSError as exc:
                raise CollectorLockError(
                    f"Could not initialize collector lock file {self.lock_path}: {exc}"
                ) from exc
            while True:
                try:
                    self._lock_fd(fd)
                    break
                except OSError as exc:
                    if not self._is_contention(exc):
                        raise CollectorLockError(
                            f"Could not acquire collector lock {self.lock_path}: {exc}"
                        ) from exc
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        holder = self._read_holder()
                        detail = f" Current holder metadata: {holder}." if holder else ""
                        raise CollectorLockError(
                            "Another collector process is already collecting; "
                            f"could not acquire lock {self.lock_path}.{detail} "
                            "Wait for that process to finish, then run the collector again. "
                            "Use --lock-wait-seconds to wait automatically "
                            f"(waited {self.wait_seconds:g} s)."
                        ) from exc
                    time.sleep(min(self.poll_interval_seconds, remaining))
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        self._fd = fd
        self._write_metadata(fd)
        return self

    def release(self) -> None:
        """Release the OS lock and close the lock file handle."""
        fd = self._fd
        if fd is None:
            return
        self._fd = None
        try:
            self._unlock_fd(fd)
        except OSError as exc:
            LOG.warning(
                "Could not unlock collector lock %s cleanly; closing the handle: %s",
                self.lock_path,
                exc,
            )
        finally:
            try:
                os.close(fd)
            except OSError:
                pass

    def __enter__(self) -> "CollectorLock":
        return self.acquire()

    def __exit__(self, exc_type, exc, traceback) -> bool:
        self.release()
        return False


def collector_lock(
    lock_path: Path,
    *,
    wait_seconds: float = DEFAULT_LOCK_WAIT_SECONDS,
    poll_interval_seconds: float = LOCK_POLL_INTERVAL_SECONDS,
) -> CollectorLock:
    """Create a cross-process collector lock context manager."""
    return CollectorLock(
        lock_path,
        wait_seconds=wait_seconds,
        poll_interval_seconds=poll_interval_seconds,
    )


@dataclass(frozen=True)
class RawDocuments:
    """Raw GBFS responses for one successful collection."""

    discovery: FetchedJSON
    station_information: FetchedJSON
    station_status: FetchedJSON


@dataclass(frozen=True)
class CollectedSnapshot:
    """Validated snapshot ready to save, plus its raw documents."""

    collected_at_epoch: float
    metadata: dict[str, Any]
    observations: tuple[dict[str, Any], ...]
    raw_documents: RawDocuments


@dataclass(frozen=True)
class SaveResult:
    """Result of a committed snapshot save."""

    snapshot_id: int
    database_path: Path
    raw_paths: dict[str, Path]
    observations_stored: int
    validation: dict[str, Any]


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def classify_feed_freshness(feed_age_seconds: Any, ttl_seconds: Any) -> str:
    """Classify feed age without treating TTL expiry as unusable data.

    - ``significantly_outdated``: feed age is over the GBFS near-real-time
      guidance of 5 minutes (300 seconds). This check comes first.
    - ``within_ttl`` / ``past_ttl``: feed age compared with its advertised TTL.
    - ``ttl_unknown`` / ``unknown``: missing TTL or missing valid age.
    """
    if not _is_finite_number(feed_age_seconds):
        return FEED_FRESHNESS_UNKNOWN
    age = float(feed_age_seconds)
    if age > GBFS_NEAR_REALTIME_MAX_AGE_SECONDS:
        return FEED_FRESHNESS_SIGNIFICANTLY_OUTDATED
    if ttl_seconds is None:
        return FEED_FRESHNESS_TTL_UNKNOWN
    if not _is_finite_number(ttl_seconds) or float(ttl_seconds) < 0:
        return FEED_FRESHNESS_TTL_UNKNOWN
    if age > float(ttl_seconds):
        return FEED_FRESHNESS_PAST_TTL
    return FEED_FRESHNESS_WITHIN_TTL


def utc_iso_from_epoch(epoch: Any, label: str) -> str:
    """Convert a Unix epoch timestamp to a normalized UTC ISO-8601 string."""
    if not _is_finite_number(epoch):
        raise CollectorError(
            f"{label} is missing or not a valid Unix epoch timestamp: {epoch!r}."
        )
    try:
        moment = datetime.fromtimestamp(float(epoch), tz=timezone.utc)
    except (OverflowError, OSError, ValueError) as exc:
        raise CollectorError(
            f"{label} is outside the supported UTC timestamp range: {epoch!r}."
        ) from exc
    return moment.strftime(UTC_ISO_FORMAT)


def validate_utc_iso(value: Any, label: str) -> str:
    """Validate a normalized UTC ISO-8601 timestamp stored in the database."""
    if not isinstance(value, str) or not UTC_ISO_RE.match(value):
        raise CollectorError(
            f"{label} is not a valid UTC ISO-8601 timestamp ending in Z: {value!r}."
        )
    try:
        datetime.strptime(value, UTC_ISO_FORMAT)
    except ValueError as exc:
        raise CollectorError(f"{label} is not a valid UTC calendar timestamp: {value!r}.") from exc
    return value


def fetch_feed_with_retries(
    url: str,
    label: str,
    *,
    timeout: float = HTTP_TIMEOUT_SECONDS,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    retry_backoff_seconds: float = DEFAULT_RETRY_BACKOFF_SECONDS,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> FetchedJSON:
    """Fetch one feed with bounded retries and exponential backoff."""
    if max_attempts < 1:
        raise CollectorError("max_attempts must be at least 1.")
    if timeout <= 0:
        raise CollectorError("HTTP timeout must be greater than 0 seconds.")
    if retry_backoff_seconds < 0:
        raise CollectorError("retry_backoff_seconds must be 0 or greater.")
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            LOG.info("Fetching %s (attempt %d/%d): %s", label, attempt, max_attempts, url)
            document = fetch_json_with_raw(url, label, timeout=timeout)
            LOG.info("Fetched %s: %d raw bytes", label, len(document.raw_bytes))
            return document
        except GBFSError as exc:
            last_error = exc
            retryable = getattr(exc, "retryable", True)
            LOG.warning(
                "%s fetch attempt %d/%d failed (retryable=%s): %s",
                label,
                attempt,
                max_attempts,
                retryable,
                exc,
            )
            if not retryable:
                raise CollectorError(
                    f"{label} fetch failed with a non-retryable error: {exc}"
                ) from exc
            if attempt < max_attempts:
                delay = retry_backoff_seconds * (2 ** (attempt - 1))
                if delay > 0:
                    sleep_fn(delay)
    raise CollectorError(
        f"{label} fetch failed after {max_attempts} attempt(s): {last_error}"
    )


def build_collected_snapshot(
    discovery_doc: FetchedJSON,
    info_doc: FetchedJSON,
    status_doc: FetchedJSON,
    *,
    collected_at_epoch: float | None = None,
    stale_after_seconds: int = STALE_AFTER_SECONDS,
) -> CollectedSnapshot:
    """Validate feeds, join by station_id, and build snapshot metadata and rows."""
    if not isinstance(stale_after_seconds, int) or stale_after_seconds <= 0:
        raise CollectorError("stale_after_seconds must be a positive integer.")
    collection_epoch = (
        time.time() if collected_at_epoch is None else float(collected_at_epoch)
    )
    collected_at_utc = utc_iso_from_epoch(collection_epoch, "Collection timestamp")

    try:
        snapshot = build_snapshot(
            discovery_doc.payload,
            info_doc.payload,
            status_doc.payload,
            fetched_at=collection_epoch,
            discovery_url=discovery_doc.url,
            stale_after_seconds=stale_after_seconds,
        )
    except GBFSError as exc:
        raise CollectorError(f"GBFS feed validation failed: {exc}") from exc

    if info_doc.url != snapshot.info_url:
        raise CollectorError(
            "station_information URL mismatch: fetched "
            f"{info_doc.url!r} but discovery lists {snapshot.info_url!r}."
        )
    if status_doc.url != snapshot.status_url:
        raise CollectorError(
            "station_status URL mismatch: fetched "
            f"{status_doc.url!r} but discovery lists {snapshot.status_url!r}."
        )

    discovery_utc = utc_iso_from_epoch(
        snapshot.discovery_last_updated, "GBFS discovery feed last_updated"
    )
    info_utc = utc_iso_from_epoch(
        snapshot.info_last_updated, "station_information feed last_updated"
    )
    status_utc = utc_iso_from_epoch(
        snapshot.status_last_updated, "station_status feed last_updated"
    )

    observations: list[dict[str, Any]] = []
    for station in snapshot.stations:
        notes = list(station.issues)
        last_reported_utc: str | None = None
        if station.last_reported is not None:
            try:
                last_reported_utc = utc_iso_from_epoch(
                    station.last_reported, "last_reported"
                )
            except CollectorError:
                notes.append("Last reported timestamp is out of range or invalid.")
        observations.append(
            {
                "station_id": station.station_id,
                "station_name": station.name,
                "short_name": station.short_name,
                "latitude": station.lat,
                "longitude": station.lon,
                "nominal_capacity": station.capacity,
                "available_bikes": station.num_bikes_available,
                "available_docks": station.num_docks_available,
                "disabled_bikes": station.num_bikes_disabled,
                "disabled_docks": station.num_docks_disabled,
                "available_ebikes": station.num_ebikes_available,
                "is_installed": (
                    None if station.is_installed is None else int(station.is_installed)
                ),
                "is_renting": (
                    None if station.is_renting is None else int(station.is_renting)
                ),
                "is_returning": (
                    None if station.is_returning is None else int(station.is_returning)
                ),
                "last_reported_utc": last_reported_utc,
                "has_information": int(station.has_information),
                "has_status": int(station.has_status),
                "coordinates_valid": int(
                    station.has_information
                    and station.lat is not None
                    and station.lon is not None
                ),
                "report_age_seconds": station.report_age_seconds,
                "is_stale_report": (
                    None if not station.has_status else int(station.is_stale)
                ),
                "data_quality_notes": "; ".join(notes) if notes else None,
            }
        )

    if not observations:
        raise CollectorError("GBFS feeds returned no station records; nothing to save.")

    station_ids = [row["station_id"] for row in observations]
    if len(station_ids) != len(set(station_ids)):
        raise CollectorError("Joined snapshot contains duplicate station_id values.")

    matched_count = sum(
        1
        for row in observations
        if row["has_information"] == 1 and row["has_status"] == 1
    )
    info_only_count = sum(
        1
        for row in observations
        if row["has_information"] == 1 and row["has_status"] == 0
    )
    status_only_count = sum(
        1
        for row in observations
        if row["has_information"] == 0 and row["has_status"] == 1
    )
    if matched_count != snapshot.summary.matched:
        raise CollectorError("Matched station count does not reconcile with feed join.")
    if info_only_count != snapshot.summary.info_only:
        raise CollectorError("Information-only count does not reconcile with feed join.")
    if status_only_count != snapshot.summary.status_only:
        raise CollectorError("Status-only count does not reconcile with feed join.")

    invalid_coordinate_count = sum(
        1 for row in observations if row["coordinates_valid"] == 0
    )
    stale_report_count = sum(
        1 for row in observations if row["is_stale_report"] == 1
    )
    status_feed_age_seconds = collection_epoch - snapshot.status_last_updated
    # Refresh-overdue flag only: 1 when status feed age is greater than its
    # advertised TTL, 0 when within TTL, NULL when the feed gives no TTL.
    # It does not mean the observations are unusable or invalid.
    status_feed_is_stale = (
        None
        if snapshot.status_ttl is None
        else int(status_feed_age_seconds > snapshot.status_ttl)
    )
    freshness_label = classify_feed_freshness(
        status_feed_age_seconds, snapshot.status_ttl
    )
    if status_feed_is_stale == 1:
        LOG.warning(
            "station_status feed age %.1f s is past its advertised TTL of %s s; "
            "the snapshot will still be saved with freshness flags.",
            status_feed_age_seconds,
            snapshot.status_ttl,
        )
    if freshness_label == FEED_FRESHNESS_SIGNIFICANTLY_OUTDATED:
        LOG.warning(
            "station_status feed age %.1f s exceeds the GBFS near-real-time "
            "guidance of %d s; the snapshot will still be saved with flags.",
            status_feed_age_seconds,
            GBFS_NEAR_REALTIME_MAX_AGE_SECONDS,
        )

    for label, version in (
        ("Discovery", snapshot.discovery_version),
        ("station_information", snapshot.info_version),
        ("station_status", snapshot.status_version),
    ):
        if not version:
            LOG.warning("%s feed version is missing; storing NULL.", label)

    metadata: dict[str, Any] = {
        "collected_at_utc": collected_at_utc,
        "discovery_url": snapshot.discovery_url,
        "info_url": snapshot.info_url,
        "status_url": snapshot.status_url,
        "discovery_version": snapshot.discovery_version,
        "info_version": snapshot.info_version,
        "status_version": snapshot.status_version,
        "discovery_last_updated_utc": discovery_utc,
        "info_last_updated_utc": info_utc,
        "status_last_updated_utc": status_utc,
        "discovery_ttl_seconds": snapshot.discovery_ttl,
        "info_ttl_seconds": snapshot.info_ttl,
        "status_ttl_seconds": snapshot.status_ttl,
        "info_records_received": snapshot.summary.info_records,
        "status_records_received": snapshot.summary.status_records,
        "stations_received": len(observations),
        "matched_count": matched_count,
        "info_only_count": info_only_count,
        "status_only_count": status_only_count,
        "invalid_coordinate_count": invalid_coordinate_count,
        "missing_status_count": info_only_count,
        "missing_information_count": status_only_count,
        "stale_report_count": stale_report_count,
        "stale_after_seconds": stale_after_seconds,
        "status_feed_age_seconds": status_feed_age_seconds,
        "status_feed_is_stale": status_feed_is_stale,
    }
    return CollectedSnapshot(
        collected_at_epoch=collection_epoch,
        metadata=metadata,
        observations=tuple(observations),
        raw_documents=RawDocuments(
            discovery=discovery_doc,
            station_information=info_doc,
            station_status=status_doc,
        ),
    )


def collect_snapshot(
    *,
    discovery_url: str | None = None,
    timeout: float = HTTP_TIMEOUT_SECONDS,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    retry_backoff_seconds: float = DEFAULT_RETRY_BACKOFF_SECONDS,
    stale_after_seconds: int = STALE_AFTER_SECONDS,
    collected_at_epoch: float | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> CollectedSnapshot:
    """Fetch discovery, station_information, and station_status and build a snapshot."""
    target_discovery_url = DISCOVERY_URL if discovery_url is None else discovery_url
    discovery_doc = fetch_feed_with_retries(
        target_discovery_url,
        "GBFS discovery feed",
        timeout=timeout,
        max_attempts=max_attempts,
        retry_backoff_seconds=retry_backoff_seconds,
        sleep_fn=sleep_fn,
    )
    try:
        discovered = parse_discovery(discovery_doc.payload)
    except GBFSError as exc:
        raise CollectorError(f"Invalid GBFS discovery feed: {exc}") from exc
    info_doc = fetch_feed_with_retries(
        discovered.info_url,
        "station_information feed",
        timeout=timeout,
        max_attempts=max_attempts,
        retry_backoff_seconds=retry_backoff_seconds,
        sleep_fn=sleep_fn,
    )
    status_doc = fetch_feed_with_retries(
        discovered.status_url,
        "station_status feed",
        timeout=timeout,
        max_attempts=max_attempts,
        retry_backoff_seconds=retry_backoff_seconds,
        sleep_fn=sleep_fn,
    )
    return build_collected_snapshot(
        discovery_doc,
        info_doc,
        status_doc,
        collected_at_epoch=collected_at_epoch,
        stale_after_seconds=stale_after_seconds,
    )


def _portable_path(path: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return resolved.as_posix()


def _cleanup_raw_files(paths: Mapping[str, Path]) -> None:
    for path in paths.values():
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            LOG.warning("Could not remove raw file after failed save: %s", path)


def write_raw_feeds(
    raw_documents: RawDocuments, raw_dir: Path, collection_epoch: float
) -> dict[str, Path]:
    """Write the exact raw JSON bytes for one successful collection."""
    raw_dir = Path(raw_dir)
    documents = {
        "discovery": raw_documents.discovery,
        "station_information": raw_documents.station_information,
        "station_status": raw_documents.station_status,
    }
    stamp = utc_iso_from_epoch(collection_epoch, "Collection timestamp").replace(
        ":", "-"
    )
    try:
        raw_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise CollectorError(
            f"Could not create raw snapshot directory {raw_dir}: {exc}"
        ) from exc

    paths: dict[str, Path] | None = None
    for index in range(1, 1000):
        suffix = "" if index == 1 else f"-{index:02d}"
        candidate = {
            key: raw_dir
            / f"{stamp}{suffix}_{RAW_DOCUMENT_SUFFIXES[key]}"
            for key in RAW_DOCUMENT_KEYS
        }
        if not any(path.exists() for path in candidate.values()):
            paths = candidate
            break
    if paths is None:
        raise CollectorError(
            f"Could not find unused raw snapshot filenames for collection {stamp}."
        )

    written: list[Path] = []
    try:
        for key in RAW_DOCUMENT_KEYS:
            path = paths[key]
            raw_bytes = documents[key].raw_bytes
            with path.open("xb") as handle:
                # Record the path before writing so a partial write is removed too.
                written.append(path)
                handle.write(raw_bytes)
            LOG.info("Saved raw %s JSON: %s (%d bytes)", key, path, len(raw_bytes))
    except OSError as exc:
        for path in written:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                LOG.warning("Could not remove raw file after failed write: %s", path)
        raise CollectorError(f"Could not write raw JSON files under {raw_dir}: {exc}") from exc
    return paths


def connect_database(database_path: Path) -> sqlite3.Connection:
    """Open SQLite with foreign keys enabled and explicit transaction control."""
    path = Path(database_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(path), timeout=30.0, isolation_level=None)
    except (OSError, sqlite3.Error) as exc:
        raise CollectorError(f"Could not open SQLite database {path}: {exc}") from exc
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 30000")
    return connection


def verify_database_schema(conn: sqlite3.Connection) -> None:
    """Check tables, column order/types, primary keys, foreign key, and indexes."""
    integrity = [row[0] for row in conn.execute("PRAGMA integrity_check").fetchall()]
    if integrity != ["ok"]:
        raise CollectorError(f"SQLite integrity_check failed: {integrity}")

    expected_tables = {
        "snapshots": (
            ("snapshot_id", *SNAPSHOT_COLUMNS),
            SNAPSHOT_COLUMN_TYPES,
        ),
        "station_observations": (
            ("snapshot_id", *OBSERVATION_COLUMNS),
            OBSERVATION_COLUMN_TYPES,
        ),
    }
    for table, (expected_columns, expected_types) in expected_tables.items():
        info = conn.execute(f"PRAGMA table_info({table})").fetchall()
        actual_names = [row[1] for row in info]
        if actual_names != list(expected_columns):
            raise CollectorError(
                f"Schema column mismatch in table {table}: actual={actual_names}"
            )
        for row in info:
            name = row[1]
            declared_type = (row[2] or "").upper()
            if declared_type != expected_types[name]:
                raise CollectorError(
                    f"Column {table}.{name} has declared type {declared_type}; "
                    f"expected {expected_types[name]}."
                )

    observation_pk = [
        row[1]
        for row in sorted(
            conn.execute("PRAGMA table_info(station_observations)").fetchall(),
            key=lambda row: row[5],
        )
        if row[5] > 0
    ]
    if observation_pk != ["snapshot_id", "station_id"]:
        raise CollectorError(
            f"station_observations primary key is {observation_pk}; "
            "expected ['snapshot_id', 'station_id']."
        )

    foreign_keys = conn.execute(
        "PRAGMA foreign_key_list(station_observations)"
    ).fetchall()
    has_snapshot_fk = any(
        row[2] == "snapshots"
        and row[3] == "snapshot_id"
        and row[4] == "snapshot_id"
        and (row[6] or "").upper() == "CASCADE"
        for row in foreign_keys
    )
    if not has_snapshot_fk:
        raise CollectorError(
            "station_observations is missing the ON DELETE CASCADE foreign key "
            "to snapshots(snapshot_id)."
        )

    snapshot_indexes = {
        row[1] for row in conn.execute("PRAGMA index_list(snapshots)").fetchall()
    }
    observation_indexes = {
        row[1]
        for row in conn.execute("PRAGMA index_list(station_observations)").fetchall()
    }
    if "idx_snapshots_collected_at" not in snapshot_indexes:
        raise CollectorError("Missing index idx_snapshots_collected_at.")
    if "idx_station_observations_station_id" not in observation_indexes:
        raise CollectorError("Missing index idx_station_observations_station_id.")


def initialize_database(conn: sqlite3.Connection) -> None:
    """Create or verify the SQLite schema inside the caller's transaction."""
    existing = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name IN ('snapshots', 'station_observations')"
        ).fetchall()
    }
    for statement in SCHEMA_STATEMENTS:
        conn.execute(statement)
    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if not existing:
        conn.execute(f"PRAGMA user_version = {SQLITE_SCHEMA_VERSION}")
    elif version != SQLITE_SCHEMA_VERSION:
        raise CollectorError(
            f"Unsupported database schema version {version}; "
            f"expected {SQLITE_SCHEMA_VERSION}."
        )
    verify_database_schema(conn)


def _check_metadata_shape(metadata: Mapping[str, Any]) -> None:
    required = set(SNAPSHOT_COLUMNS) - {
        "raw_discovery_path",
        "raw_info_path",
        "raw_status_path",
        "observations_stored",
    }
    missing = sorted(required - set(metadata))
    extra = sorted(set(metadata) - required)
    if missing or extra:
        raise CollectorError(
            f"Snapshot metadata columns mismatch: missing={missing}, extra={extra}"
        )


def _check_observation_shapes(
    observations: Sequence[Mapping[str, Any]],
) -> None:
    for index, row in enumerate(observations):
        missing = [column for column in OBSERVATION_COLUMNS if column not in row]
        extra = [column for column in row if column not in OBSERVATION_COLUMNS]
        if missing or extra:
            raise CollectorError(
                f"Observation {index} columns mismatch: missing={missing}, extra={extra}"
            )


def insert_snapshot(conn: sqlite3.Connection, record: Mapping[str, Any]) -> int:
    sql = (
        f"INSERT INTO snapshots ({', '.join(SNAPSHOT_COLUMNS)}) "
        f"VALUES ({', '.join('?' for _ in SNAPSHOT_COLUMNS)})"
    )
    cursor = conn.execute(sql, [record[column] for column in SNAPSHOT_COLUMNS])
    snapshot_id = cursor.lastrowid
    if snapshot_id is None:
        raise CollectorError("SQLite did not return a snapshot_id after insert.")
    return int(snapshot_id)


def insert_observations(
    conn: sqlite3.Connection,
    snapshot_id: int,
    observations: Sequence[Mapping[str, Any]],
) -> None:
    columns = ("snapshot_id", *OBSERVATION_COLUMNS)
    sql = (
        f"INSERT INTO station_observations ({', '.join(columns)}) "
        f"VALUES ({', '.join('?' for _ in columns)})"
    )
    rows = [
        [snapshot_id, *[row[column] for column in OBSERVATION_COLUMNS]]
        for row in observations
    ]
    conn.executemany(sql, rows)


def validate_snapshot(
    conn: sqlite3.Connection,
    snapshot_id: int,
    *,
    expected_metadata: Mapping[str, Any] | None = None,
    expected_observations: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run database integrity and reconciliation checks for one snapshot."""
    integrity = [row[0] for row in conn.execute("PRAGMA integrity_check").fetchall()]
    if integrity != ["ok"]:
        raise CollectorError(f"SQLite integrity_check failed: {integrity}")
    foreign_key_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
    if foreign_key_rows:
        raise CollectorError(
            f"SQLite foreign_key_check found {len(foreign_key_rows)} violation(s)."
        )

    metadata_row = conn.execute(
        "SELECT * FROM snapshots WHERE snapshot_id = ?", (snapshot_id,)
    ).fetchone()
    if metadata_row is None:
        raise CollectorError(f"Snapshot metadata row {snapshot_id} is missing.")
    metadata = dict(metadata_row)
    for column in (
        "collected_at_utc",
        "discovery_last_updated_utc",
        "info_last_updated_utc",
        "status_last_updated_utc",
    ):
        validate_utc_iso(metadata[column], f"snapshots.{column}")
    for column in ("raw_discovery_path", "raw_info_path", "raw_status_path"):
        if not isinstance(metadata[column], str) or not metadata[column].strip():
            raise CollectorError(f"snapshots.{column} must be a non-empty raw file path.")
        raw_path = Path(metadata[column])
        if not raw_path.is_absolute():
            raw_path = PROJECT_ROOT / raw_path
        if not raw_path.is_file():
            raise CollectorError(
                f"snapshots.{column} does not resolve to an existing raw file: "
                f"{metadata[column]!r}."
            )

    for column in (
        "discovery_ttl_seconds",
        "info_ttl_seconds",
        "status_ttl_seconds",
    ):
        value = metadata[column]
        if value is not None and (
            not _is_finite_number(value) or float(value) < 0
        ):
            raise CollectorError(f"snapshots.{column} must be NULL or non-negative.")
    age = metadata["status_feed_age_seconds"]
    if not _is_finite_number(age):
        raise CollectorError("snapshots.status_feed_age_seconds must be a finite number.")
    ttl = metadata["status_ttl_seconds"]
    expected_feed_stale = None if ttl is None else int(float(age) > float(ttl))
    if metadata["status_feed_is_stale"] != expected_feed_stale:
        raise CollectorError(
            "status_feed_is_stale does not match status_feed_age_seconds and "
            "status_ttl_seconds."
        )

    def scalar(sql: str) -> int:
        value = conn.execute(sql, (snapshot_id,)).fetchone()[0]
        return int(value)

    observation_count = scalar(
        "SELECT COUNT(*) FROM station_observations WHERE snapshot_id = ?"
    )
    distinct_station_ids = scalar(
        "SELECT COUNT(DISTINCT station_id) FROM station_observations WHERE snapshot_id = ?"
    )
    if observation_count <= 0:
        raise CollectorError("Snapshot has no station observation rows.")
    if observation_count != int(metadata["observations_stored"]):
        raise CollectorError(
            "Stored observation count does not match metadata observations_stored."
        )
    if observation_count != int(metadata["stations_received"]):
        raise CollectorError(
            "Stored observation count does not match metadata stations_received."
        )
    if distinct_station_ids != observation_count:
        raise CollectorError("Duplicate station_id values exist within the snapshot.")
    duplicate_rows = conn.execute(
        "SELECT station_id, COUNT(*) AS n FROM station_observations "
        "WHERE snapshot_id = ? GROUP BY station_id HAVING COUNT(*) > 1",
        (snapshot_id,),
    ).fetchall()
    if duplicate_rows:
        raise CollectorError(
            "Duplicate station_id rows found: "
            + ", ".join(str(row[0]) for row in duplicate_rows[:5])
        )

    id_storage = {
        row[0]: int(row[1])
        for row in conn.execute(
            "SELECT typeof(station_id), COUNT(*) FROM station_observations "
            "WHERE snapshot_id = ? GROUP BY typeof(station_id)",
            (snapshot_id,),
        ).fetchall()
    }
    if id_storage != {"text": observation_count}:
        raise CollectorError(
            f"station_id storage types are not all TEXT: {id_storage}"
        )

    matched = scalar(
        "SELECT COUNT(*) FROM station_observations WHERE snapshot_id = ? "
        "AND has_information = 1 AND has_status = 1"
    )
    info_only = scalar(
        "SELECT COUNT(*) FROM station_observations WHERE snapshot_id = ? "
        "AND has_information = 1 AND has_status = 0"
    )
    status_only = scalar(
        "SELECT COUNT(*) FROM station_observations WHERE snapshot_id = ? "
        "AND has_information = 0 AND has_status = 1"
    )
    neither = scalar(
        "SELECT COUNT(*) FROM station_observations WHERE snapshot_id = ? "
        "AND has_information = 0 AND has_status = 0"
    )
    if neither:
        raise CollectorError("Rows with neither station information nor status exist.")
    if matched != int(metadata["matched_count"]):
        raise CollectorError("Matched station count does not match metadata.")
    if info_only != int(metadata["info_only_count"]):
        raise CollectorError("Information-only station count does not match metadata.")
    if info_only != int(metadata["missing_status_count"]):
        raise CollectorError("Missing-status count does not match metadata.")
    if status_only != int(metadata["status_only_count"]):
        raise CollectorError("Status-only station count does not match metadata.")
    if status_only != int(metadata["missing_information_count"]):
        raise CollectorError("Missing-information count does not match metadata.")
    if matched + info_only + status_only != observation_count:
        raise CollectorError("Joined station count does not equal stored observations.")

    bad_flags = scalar(
        "SELECT COUNT(*) FROM station_observations WHERE snapshot_id = ? AND ("
        "(is_installed IS NOT NULL AND is_installed NOT IN (0, 1)) OR "
        "(is_renting IS NOT NULL AND is_renting NOT IN (0, 1)) OR "
        "(is_returning IS NOT NULL AND is_returning NOT IN (0, 1)))"
    )
    if bad_flags:
        raise CollectorError(f"Invalid status flag values found in {bad_flags} row(s).")
    bad_flag_types = scalar(
        "SELECT COUNT(*) FROM station_observations WHERE snapshot_id = ? AND ("
        "(is_installed IS NOT NULL AND typeof(is_installed) != 'integer') OR "
        "(is_renting IS NOT NULL AND typeof(is_renting) != 'integer') OR "
        "(is_returning IS NOT NULL AND typeof(is_returning) != 'integer'))"
    )
    if bad_flag_types:
        raise CollectorError("Status flags are not stored as SQLite integers.")
    bad_counts = scalar(
        "SELECT COUNT(*) FROM station_observations WHERE snapshot_id = ? AND ("
        "(nominal_capacity IS NOT NULL AND nominal_capacity < 0) OR "
        "(available_bikes IS NOT NULL AND available_bikes < 0) OR "
        "(available_docks IS NOT NULL AND available_docks < 0) OR "
        "(disabled_bikes IS NOT NULL AND disabled_bikes < 0) OR "
        "(disabled_docks IS NOT NULL AND disabled_docks < 0) OR "
        "(available_ebikes IS NOT NULL AND available_ebikes < 0))"
    )
    if bad_counts:
        raise CollectorError(f"Negative capacity or count values found in {bad_counts} row(s).")
    bad_missing_status = scalar(
        "SELECT COUNT(*) FROM station_observations WHERE snapshot_id = ? AND "
        "has_status = 0 AND (available_bikes IS NOT NULL OR available_docks IS NOT NULL "
        "OR disabled_bikes IS NOT NULL OR disabled_docks IS NOT NULL "
        "OR available_ebikes IS NOT NULL OR is_installed IS NOT NULL "
        "OR is_renting IS NOT NULL OR is_returning IS NOT NULL "
        "OR last_reported_utc IS NOT NULL OR report_age_seconds IS NOT NULL "
        "OR is_stale_report IS NOT NULL)"
    )
    if bad_missing_status:
        raise CollectorError("Rows without status contain status values.")
    missing_info_with_coordinates = scalar(
        "SELECT COUNT(*) FROM station_observations WHERE snapshot_id = ? AND "
        "has_information = 0 AND coordinates_valid != 0"
    )
    if missing_info_with_coordinates:
        raise CollectorError("Rows without station information have valid-coordinate flags.")

    invalid_coordinate_count = scalar(
        "SELECT COUNT(*) FROM station_observations WHERE snapshot_id = ? "
        "AND coordinates_valid = 0"
    )
    if invalid_coordinate_count != int(metadata["invalid_coordinate_count"]):
        raise CollectorError("Invalid-coordinate count does not match metadata.")
    bad_coordinate_flags = scalar(
        "SELECT COUNT(*) FROM station_observations WHERE snapshot_id = ? AND "
        "((coordinates_valid = 1 AND (latitude IS NULL OR longitude IS NULL "
        "OR has_information = 0)) OR "
        "(latitude IS NOT NULL AND (latitude < -90.0 OR latitude > 90.0)) OR "
        "(longitude IS NOT NULL AND (longitude < -180.0 OR longitude > 180.0)))"
    )
    if bad_coordinate_flags:
        raise CollectorError(f"Invalid coordinates or coordinate flags found in {bad_coordinate_flags} row(s).")

    stale_report_count = scalar(
        "SELECT COUNT(*) FROM station_observations WHERE snapshot_id = ? "
        "AND is_stale_report = 1"
    )
    if stale_report_count != int(metadata["stale_report_count"]):
        raise CollectorError("Stale-report count does not match metadata.")
    bad_stale_flags = scalar(
        "SELECT COUNT(*) FROM station_observations WHERE snapshot_id = ? AND ("
        "(has_status = 0 AND is_stale_report IS NOT NULL) OR "
        "(has_status = 1 AND is_stale_report IS NULL))"
    )
    if bad_stale_flags:
        raise CollectorError("Staleness flags are inconsistent with status presence.")

    for row in conn.execute(
        "SELECT DISTINCT last_reported_utc FROM station_observations "
        "WHERE snapshot_id = ? AND last_reported_utc IS NOT NULL",
        (snapshot_id,),
    ).fetchall():
        validate_utc_iso(
            row[0], "station_observations.last_reported_utc"
        )

    if expected_metadata is not None:
        for key, expected in expected_metadata.items():
            if key not in metadata:
                raise CollectorError(f"Expected metadata key {key!r} is missing from the database.")
            if metadata[key] != expected:
                raise CollectorError(
                    f"Stored metadata {key!r} does not match expected value: "
                    f"stored={metadata[key]!r}, expected={expected!r}."
                )

    if expected_observations is not None:
        expected_by_id = {row["station_id"]: row for row in expected_observations}
        if len(expected_by_id) != len(expected_observations):
            raise CollectorError("Expected observations contain duplicate station_id values.")
        stored_rows = conn.execute(
            "SELECT * FROM station_observations WHERE snapshot_id = ?",
            (snapshot_id,),
        ).fetchall()
        if len(stored_rows) != len(expected_by_id):
            raise CollectorError("Stored observation count does not match expected rows.")
        for stored_row in stored_rows:
            station_id = stored_row["station_id"]
            expected_row = expected_by_id.get(station_id)
            if expected_row is None:
                raise CollectorError(f"Unexpected stored station_id: {station_id!r}.")
            for column in OBSERVATION_COLUMNS:
                if stored_row[column] != expected_row[column]:
                    raise CollectorError(
                        f"Stored value for station {station_id!r} column {column!r} "
                        f"does not match expected value."
                    )

    return {
        "snapshot_id": snapshot_id,
        "metadata_present": True,
        "observations_stored": observation_count,
        "distinct_station_ids": distinct_station_ids,
        "duplicate_station_ids": 0,
        "station_id_storage_type": "TEXT",
        "matched_count": matched,
        "info_only_count": info_only,
        "status_only_count": status_only,
        "invalid_coordinate_count": invalid_coordinate_count,
        "missing_status_count": info_only,
        "missing_information_count": status_only,
        "stale_report_count": stale_report_count,
        "integrity_check": "ok",
        "foreign_key_violations": 0,
        "timestamps_valid_utc": True,
    }


def verify_saved_snapshot(database_path: Path, snapshot_id: int | None = None) -> dict[str, Any]:
    """Reopen the SQLite database and validate a saved snapshot."""
    connection = connect_database(Path(database_path))
    try:
        verify_database_schema(connection)
        if snapshot_id is None:
            row = connection.execute("SELECT MAX(snapshot_id) FROM snapshots").fetchone()
            if row is None or row[0] is None:
                raise CollectorError("Database has no saved snapshots.")
            snapshot_id = int(row[0])
        return validate_snapshot(connection, int(snapshot_id))
    finally:
        connection.close()


def save_collected_snapshot(
    collected: CollectedSnapshot,
    *,
    database_path: Path = DEFAULT_DATABASE,
    raw_dir: Path = DEFAULT_RAW_DIR,
) -> SaveResult:
    """Preserve raw JSON and save metadata plus observations in one transaction."""
    metadata = dict(collected.metadata)
    _check_metadata_shape(metadata)
    _check_observation_shapes(collected.observations)
    raw_paths = write_raw_feeds(
        collected.raw_documents, raw_dir, collected.collected_at_epoch
    )
    connection: sqlite3.Connection | None = None
    try:
        record = dict(metadata)
        record["observations_stored"] = len(collected.observations)
        record["raw_discovery_path"] = _portable_path(raw_paths["discovery"])
        record["raw_info_path"] = _portable_path(raw_paths["station_information"])
        record["raw_status_path"] = _portable_path(raw_paths["station_status"])

        connection = connect_database(Path(database_path))
        connection.execute("BEGIN IMMEDIATE")
        initialize_database(connection)
        snapshot_id = insert_snapshot(connection, record)
        insert_observations(connection, snapshot_id, collected.observations)
        validation = validate_snapshot(
            connection,
            snapshot_id,
            expected_metadata=record,
            expected_observations=collected.observations,
        )
        connection.execute("COMMIT")
        LOG.info(
            "Committed snapshot_id=%d with %d observations to %s",
            snapshot_id,
            len(collected.observations),
            database_path,
        )
        return SaveResult(
            snapshot_id=snapshot_id,
            database_path=Path(database_path),
            raw_paths=raw_paths,
            observations_stored=len(collected.observations),
            validation=validation,
        )
    except Exception as exc:
        rollback_error: Exception | None = None
        if connection is not None and connection.in_transaction:
            try:
                connection.execute("ROLLBACK")
            except sqlite3.Error as rollback_exc:
                rollback_error = rollback_exc
                LOG.exception("Rollback failed")
        _cleanup_raw_files(raw_paths)
        rollback_status = (
            "transaction rolled back and raw files removed"
            if rollback_error is None
            else "transaction rollback failed; check database integrity and raw files were removed"
        )
        if isinstance(exc, CollectorError):
            raise
        if isinstance(exc, sqlite3.Error):
            raise CollectorError(
                f"Database write failed; {rollback_status}: {exc}"
            ) from exc
        raise CollectorError(
            f"Snapshot save failed; {rollback_status}: {type(exc).__name__}: {exc}"
        ) from exc
    finally:
        if connection is not None:
            connection.close()


def print_collection_summary(collected: CollectedSnapshot, result: SaveResult) -> None:
    """Print a clear, human-readable collection summary."""
    metadata = collected.metadata
    observations = collected.observations
    validation = result.validation
    bikes = [
        row["available_bikes"]
        for row in observations
        if row["available_bikes"] is not None
    ]
    docks = [
        row["available_docks"]
        for row in observations
        if row["available_docks"] is not None
    ]
    status_rows = [row for row in observations if row["has_status"] == 1]
    installed = sum(1 for row in status_rows if row["is_installed"] == 1)
    renting = sum(1 for row in status_rows if row["is_renting"] == 1)
    returning = sum(1 for row in status_rows if row["is_returning"] == 1)

    print("=" * 78)
    print("BAY WHEELS STATION INVENTORY SNAPSHOT")
    print("=" * 78)
    print(f"Snapshot ID: {result.snapshot_id}")
    print(f"Database: {Path(result.database_path).resolve()}")
    print(f"Collected at (UTC): {metadata['collected_at_utc']}")
    print(
        f"Discovery feed: last_updated={metadata['discovery_last_updated_utc']} "
        f"version={metadata['discovery_version'] or 'unknown'} "
        f"ttl={metadata['discovery_ttl_seconds']}"
    )
    print(
        f"station_information: last_updated={metadata['info_last_updated_utc']} "
        f"version={metadata['info_version'] or 'unknown'} "
        f"ttl={metadata['info_ttl_seconds']}"
    )
    print(
        f"station_status: last_updated={metadata['status_last_updated_utc']} "
        f"version={metadata['status_version'] or 'unknown'} "
        f"ttl={metadata['status_ttl_seconds']} age={metadata['status_feed_age_seconds']:.1f} s"
    )
    freshness_label = classify_feed_freshness(
        metadata["status_feed_age_seconds"], metadata["status_ttl_seconds"]
    )
    print(
        f"Freshness: status feed classification={freshness_label} "
        f"(GBFS 5-minute reference={GBFS_NEAR_REALTIME_MAX_AGE_SECONDS} s); "
        f"individual station reports stale (> {metadata['stale_after_seconds']} s)="
        f"{metadata['stale_report_count']}; "
        f"missing status={metadata['missing_status_count']}"
    )
    if metadata["status_feed_is_stale"] == 1:
        print(
            "WARNING: station_status feed timestamp is older than its published TTL. "
            "This is an overdue-refresh warning, not a data-validity rejection. "
            "The snapshot is saved with its real timestamps and freshness flags."
        )
    if freshness_label == FEED_FRESHNESS_SIGNIFICANTLY_OUTDATED:
        print(
            "WARNING: station_status feed is significantly outdated: "
            f"age {metadata['status_feed_age_seconds']:.1f} s exceeds the GBFS "
            f"near-real-time reference of {GBFS_NEAR_REALTIME_MAX_AGE_SECONDS} s. "
            "The snapshot is still saved and flagged."
        )
    print(
        "Records: "
        f"station_information received={metadata['info_records_received']}, "
        f"station_status received={metadata['status_records_received']}, "
        f"unique stations={metadata['stations_received']}, "
        f"observations stored={result.observations_stored}"
    )
    print(
        "Join: "
        f"matched={metadata['matched_count']}, "
        f"missing status={metadata['missing_status_count']}, "
        f"missing information={metadata['missing_information_count']}, "
        "unmatched records kept in station_observations"
    )
    print(
        "Quality flags: "
        f"invalid coordinates={metadata['invalid_coordinate_count']}, "
        f"stale station reports (> {metadata['stale_after_seconds']} s)={metadata['stale_report_count']}"
    )
    print(
        "Totals (rows with available status values): "
        f"available bikes={sum(bikes):,}, available docks={sum(docks):,}, "
        f"installed={installed}, renting={renting}, returning={returning}"
    )
    print("Raw JSON files:")
    for key in RAW_DOCUMENT_KEYS:
        print(f"  {key}: {result.raw_paths[key]}")
    print(
        "Database validation: PASS "
        f"(integrity_check={validation['integrity_check']}, "
        f"metadata_present={validation['metadata_present']}, "
        f"observations={validation['observations_stored']}, "
        f"duplicate_station_ids={validation['duplicate_station_ids']}, "
        f"station_id_type={validation['station_id_storage_type']}, "
        f"timestamps_valid_utc={validation['timestamps_valid_utc']})"
    )
    print("=" * 78)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Collect one live Bay Wheels GBFS station-inventory snapshot into SQLite."
    )
    parser.add_argument(
        "--database",
        type=Path,
        default=DEFAULT_DATABASE,
        help=f"SQLite database path (default: {DEFAULT_DATABASE})",
    )
    parser.add_argument(
        "--raw-dir",
        type=Path,
        default=DEFAULT_RAW_DIR,
        help=f"Directory for raw GBFS JSON responses (default: {DEFAULT_RAW_DIR})",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=float(HTTP_TIMEOUT_SECONDS),
        help=f"HTTP timeout in seconds per request (default: {HTTP_TIMEOUT_SECONDS})",
    )
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=DEFAULT_MAX_ATTEMPTS,
        help=f"Maximum fetch attempts per feed (default: {DEFAULT_MAX_ATTEMPTS})",
    )
    parser.add_argument(
        "--retry-backoff",
        type=float,
        default=DEFAULT_RETRY_BACKOFF_SECONDS,
        help=(
            "Initial retry delay in seconds; doubles after each failure "
            f"(default: {DEFAULT_RETRY_BACKOFF_SECONDS})"
        ),
    )
    parser.add_argument(
        "--stale-after-seconds",
        type=int,
        default=STALE_AFTER_SECONDS,
        help=(
            "Age threshold for flagging a station report stale "
            f"(default: {STALE_AFTER_SECONDS})"
        ),
    )
    parser.add_argument(
        "--lock-wait-seconds",
        type=float,
        default=DEFAULT_LOCK_WAIT_SECONDS,
        help=(
            "Seconds to wait for another collector to finish "
            f"(default: {DEFAULT_LOCK_WAIT_SECONDS:g} = fail immediately)"
        ),
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        help="Logging level (default: INFO)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if args.timeout <= 0:
        print("ERROR: --timeout must be greater than 0.", file=sys.stderr)
        return 1
    if args.max_attempts < 1:
        print("ERROR: --max-attempts must be at least 1.", file=sys.stderr)
        return 1
    if args.retry_backoff < 0:
        print("ERROR: --retry-backoff must be 0 or greater.", file=sys.stderr)
        return 1
    if args.stale_after_seconds <= 0:
        print("ERROR: --stale-after-seconds must be greater than 0.", file=sys.stderr)
        return 1
    if args.lock_wait_seconds < 0:
        print("ERROR: --lock-wait-seconds must be 0 or greater.", file=sys.stderr)
        return 1
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    try:
        with collector_lock(
            collector_lock_path(args.database),
            wait_seconds=args.lock_wait_seconds,
        ):
            collected = collect_snapshot(
                timeout=args.timeout,
                max_attempts=args.max_attempts,
                retry_backoff_seconds=args.retry_backoff,
                stale_after_seconds=args.stale_after_seconds,
            )
            result = save_collected_snapshot(
                collected,
                database_path=args.database,
                raw_dir=args.raw_dir,
            )
            verify_saved_snapshot(args.database, result.snapshot_id)
            print_collection_summary(collected, result)
        return 0
    except (CollectorError, GBFSError, OSError, sqlite3.Error) as exc:
        LOG.error("Collection failed: %s", exc)
        print(f"ERROR: Collection failed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - clear nonzero exit for unexpected failures
        LOG.exception("Unexpected collection failure")
        print(f"ERROR: Unexpected collection failure: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
