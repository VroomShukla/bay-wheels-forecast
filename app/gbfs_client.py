"""Live Bay Wheels GBFS client for the Phase 0C live station map.

Only the GBFS discovery URL is fixed. The station_information and
station_status URLs are resolved from the English block of the discovery
feed at runtime.
"""
from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

DISCOVERY_URL = "https://gbfs.lyft.com/gbfs/2.3/bay/gbfs.json"
HTTP_TIMEOUT_SECONDS = 15
STALE_AFTER_SECONDS = 300
DEFAULT_CACHE_TTL_SECONDS = 60
HEADERS = {
    "User-Agent": "bay-wheels-phase0c-map/1.0",
    "Accept": "application/json",
}

CATEGORY_ACTIVE = "Active"
CATEGORY_STALE = "Stale report"
CATEGORY_UNAVAILABLE = "Unavailable"
CATEGORY_INCOMPLETE = "Incomplete data"
CATEGORIES = (
    CATEGORY_ACTIVE,
    CATEGORY_STALE,
    CATEGORY_UNAVAILABLE,
    CATEGORY_INCOMPLETE,
)


class GBFSError(Exception):
    """A clear, user-facing error for a GBFS fetch or validation failure.

    ``retryable`` tells the collector whether another identical request can
    reasonably fix the failure. Network errors, timeouts, HTTP 408/429, and
    HTTP 5xx responses are retryable. Invalid JSON, HTTP 4xx (except 408/429),
    and schema or validation failures are not retryable.
    """

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True)
class FetchedJSON:
    """One validated JSON response, with the original response bytes."""

    url: str
    payload: dict[str, Any]
    raw_bytes: bytes
    content_type: str | None


@dataclass(frozen=True)
class DiscoveryFeeds:
    """Station feed URLs and metadata resolved from the discovery document."""

    info_url: str
    status_url: str
    last_updated: float | None
    ttl: float | None
    version: str | None


@dataclass(frozen=True)
class StationFeed:
    """Validated station feed envelope."""

    name: str
    stations: tuple[Mapping[str, Any], ...]
    last_updated: float | None
    ttl: float | None
    version: str | None


@dataclass(frozen=True)
class StationView:
    """One station joined by station_id, with raw fields and data-quality flags."""

    station_id: str
    name: str | None
    short_name: str | None
    lat: float | None
    lon: float | None
    capacity: int | None
    has_information: bool
    has_status: bool
    is_installed: bool | None
    is_renting: bool | None
    is_returning: bool | None
    num_bikes_available: int | None
    num_docks_available: int | None
    num_bikes_disabled: int | None
    num_docks_disabled: int | None
    num_ebikes_available: int | None
    last_reported: float | None
    report_age_seconds: float | None
    report_lag_seconds: float | None
    is_stale: bool
    is_unavailable: bool
    category: str
    issues: tuple[str, ...]

    @property
    def plottable(self) -> bool:
        """True only when station information gives a valid latitude and longitude."""
        return (
            self.has_information
            and self.lat is not None
            and self.lon is not None
        )

    @property
    def display_name(self) -> str:
        """Name for display without inventing a missing value."""
        return self.name if self.name else "Name unavailable"


@dataclass(frozen=True)
class SnapshotSummary:
    """Summary counts for the joined snapshot."""

    total_stations: int
    info_records: int
    status_records: int
    matched: int
    info_only: int
    status_only: int
    renting_now: int
    returning_now: int
    fresh_available: int
    stale_reports: int
    unavailable: int
    active: int
    stale_category: int
    unavailable_category: int
    incomplete: int
    no_bikes: int
    no_docks: int
    missing_bike_counts: int
    missing_dock_counts: int
    plottable: int
    not_plotted: int


@dataclass(frozen=True)
class Snapshot:
    """One consistent fetch of discovery, station_information, and station_status."""

    fetched_at: float
    discovery_url: str
    info_url: str
    status_url: str
    discovery_version: str | None
    info_version: str | None
    status_version: str | None
    discovery_last_updated: float | None
    info_last_updated: float | None
    status_last_updated: float | None
    discovery_ttl: float | None
    info_ttl: float | None
    status_ttl: float | None
    cache_ttl_seconds: int
    stale_after_seconds: int
    stations: tuple[StationView, ...]
    summary: SnapshotSummary

    @property
    def discovery_feed_age_seconds(self) -> float | None:
        return _feed_age(self.fetched_at, self.discovery_last_updated)

    @property
    def info_feed_age_seconds(self) -> float | None:
        return _feed_age(self.fetched_at, self.info_last_updated)

    @property
    def status_feed_age_seconds(self) -> float | None:
        return _feed_age(self.fetched_at, self.status_last_updated)

    @property
    def discovery_feed_is_stale(self) -> bool | None:
        return _feed_is_stale(
            self.fetched_at, self.discovery_last_updated, self.discovery_ttl
        )

    @property
    def info_feed_is_stale(self) -> bool | None:
        return _feed_is_stale(self.fetched_at, self.info_last_updated, self.info_ttl)

    @property
    def status_feed_is_stale(self) -> bool | None:
        return _feed_is_stale(
            self.fetched_at, self.status_last_updated, self.status_ttl
        )

    @property
    def unplotted_stations(self) -> tuple[StationView, ...]:
        return tuple(station for station in self.stations if not station.plottable)


def _feed_age(fetched_at: float, last_updated: float | None) -> float | None:
    if last_updated is None:
        return None
    return fetched_at - last_updated


def _feed_is_stale(
    fetched_at: float, last_updated: float | None, ttl: float | None
) -> bool | None:
    if last_updated is None or ttl is None:
        return None
    return (fetched_at - last_updated) > ttl


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _parse_epoch(value: Any) -> float | None:
    if not _is_number(value):
        return None
    return float(value)


def _parse_ttl(value: Any) -> float | None:
    """Parse a non-negative TTL; zero means the feed should always refresh."""
    number = _parse_epoch(value)
    if number is None or number < 0:
        return None
    return number


def _http_status_is_retryable(status: int) -> bool:
    return status in (408, 429) or 500 <= status <= 599


def _parse_nonnegative_int(value: Any) -> int | None:
    if not _is_number(value) or value < 0:
        return None
    if int(value) != value:
        return None
    return int(value)


def _parse_coordinate(value: Any, minimum: float, maximum: float) -> float | None:
    if not _is_number(value):
        return None
    number = float(value)
    if not (minimum <= number <= maximum):
        return None
    return number


def _parse_flag(value: Any) -> bool | None:
    """Parse integer 1/0 flags without treating other truthy values as True."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(value):
            return None
        if value == 1:
            return True
        if value == 0:
            return False
    return None


def _optional_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def _optional_version(payload: Mapping[str, Any]) -> str | None:
    value = payload.get("version")
    if value is None:
        return None
    return str(value)


def format_epoch_utc(epoch: float | None) -> str:
    """Format a Unix timestamp as an explicit UTC date and time."""
    if epoch is None:
        return "Unknown"
    try:
        return datetime.fromtimestamp(float(epoch), tz=timezone.utc).strftime(
            "%Y-%m-%d %H:%M:%S UTC"
        )
    except (TypeError, ValueError, OverflowError, OSError):
        return "Invalid timestamp"


def format_age(seconds: float | None) -> str:
    """Format an age in seconds for display."""
    if seconds is None:
        return "Unknown"
    if seconds < 0:
        return f"{abs(seconds):.0f} s in the future"
    if seconds < 120:
        return f"{seconds:.0f} s"
    if seconds < 7200:
        return f"{seconds / 60:.1f} min"
    if seconds < 172800:
        return f"{seconds / 3600:.1f} h"
    return f"{seconds / 86400:.1f} days"


def format_flag(value: bool | None) -> str:
    """Format a tri-state flag without turning unknown into No."""
    if value is True:
        return "Yes"
    if value is False:
        return "No"
    return "Unknown"


def format_count(value: int | None) -> str:
    """Format a count without turning a missing value into zero."""
    return "Unknown" if value is None else str(value)


def fetch_json_with_raw(
    url: str, label: str, timeout: float = HTTP_TIMEOUT_SECONDS
) -> FetchedJSON:
    """Fetch one JSON object and return its payload and original bytes."""
    request = urllib.request.Request(url, headers=HEADERS)
    content_type: str | None = None
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = getattr(response, "status", None)
            if status is None and hasattr(response, "getcode"):
                status = response.getcode()
            if status is None or not (200 <= int(status) < 300):
                status_code = -1 if status is None else int(status)
                raise GBFSError(
                    f"{label} returned HTTP {status} from {url}.",
                    retryable=_http_status_is_retryable(status_code),
                )
            headers = getattr(response, "headers", None)
            if headers is not None and hasattr(headers, "get"):
                content_type = headers.get("Content-Type")
            raw = response.read()
    except GBFSError:
        raise
    except urllib.error.HTTPError as exc:
        raise GBFSError(
            f"{label} request failed with HTTP {exc.code} {exc.reason} ({url}).",
            retryable=_http_status_is_retryable(int(exc.code or 0)),
        ) from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise GBFSError(
                f"{label} request timed out after {timeout:g} s ({url})."
            ) from exc
        raise GBFSError(f"{label} network error: {exc.reason} ({url}).") from exc
    except TimeoutError as exc:
        raise GBFSError(
            f"{label} request timed out after {timeout:g} s ({url})."
        ) from exc
    except OSError as exc:
        raise GBFSError(f"{label} network error: {exc} ({url}).") from exc

    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GBFSError(
            f"{label} returned invalid JSON: {exc} ({url}).", retryable=False
        ) from exc
    if not isinstance(payload, dict):
        raise GBFSError(
            f"{label} JSON root is not an object ({url}).", retryable=False
        )
    return FetchedJSON(
        url=url,
        payload=payload,
        raw_bytes=raw,
        content_type=content_type,
    )


def fetch_json(
    url: str, label: str, timeout: float = HTTP_TIMEOUT_SECONDS
) -> dict[str, Any]:
    """Fetch one JSON object and raise a readable GBFSError on failure."""
    return fetch_json_with_raw(url, label, timeout=timeout).payload


def parse_discovery(payload: Mapping[str, Any]) -> DiscoveryFeeds:
    """Resolve station_information and station_status from the English block."""
    if not isinstance(payload, Mapping):
        raise GBFSError("GBFS discovery feed is not a JSON object.")
    data = payload.get("data")
    if not isinstance(data, Mapping):
        raise GBFSError("GBFS discovery feed has no 'data' object.")
    english = data.get("en")
    if not isinstance(english, Mapping):
        raise GBFSError(
            "GBFS discovery feed has no English ('en') language block."
        )
    feeds = english.get("feeds")
    if not isinstance(feeds, list):
        raise GBFSError(
            "GBFS discovery feed's English block has no 'feeds' list."
        )

    found: dict[str, str] = {}
    for feed in feeds:
        if not isinstance(feed, Mapping):
            continue
        name = feed.get("name")
        if name not in ("station_information", "station_status"):
            continue
        url = feed.get("url")
        if (
            not isinstance(url, str)
            or not url.strip()
            or not url.lower().startswith(("http://", "https://"))
        ):
            raise GBFSError(
                f"GBFS discovery feed lists an invalid URL for English feed '{name}'."
            )
        if name not in found:
            found[name] = url

    for required in ("station_information", "station_status"):
        if required not in found:
            raise GBFSError(
                f"GBFS discovery feed does not list the English '{required}' feed."
            )

    return DiscoveryFeeds(
        info_url=found["station_information"],
        status_url=found["station_status"],
        last_updated=_parse_epoch(payload.get("last_updated")),
        ttl=_parse_ttl(payload.get("ttl")),
        version=_optional_version(payload),
    )


def parse_station_feed(
    payload: Mapping[str, Any], feed_name: str
) -> StationFeed:
    """Validate a station feed whose records live at data.stations directly."""
    if not isinstance(payload, Mapping):
        raise GBFSError(f"{feed_name} feed is not a JSON object.")
    data = payload.get("data")
    if not isinstance(data, Mapping):
        raise GBFSError(f"{feed_name} has no 'data' object.")
    stations = data.get("stations")
    if not isinstance(stations, list):
        raise GBFSError(
            f"{feed_name} has an unexpected shape: expected 'data.stations' to be a list."
        )

    seen: set[str] = set()
    duplicates: list[str] = []
    for index, record in enumerate(stations):
        if not isinstance(record, Mapping):
            raise GBFSError(f"{feed_name} record {index} is not a JSON object.")
        station_id = record.get("station_id")
        if not isinstance(station_id, str) or not station_id.strip():
            raise GBFSError(
                f"{feed_name} record {index} is missing a string 'station_id'."
            )
        if station_id in seen:
            duplicates.append(station_id)
        seen.add(station_id)

    if duplicates:
        shown = ", ".join(duplicates[:5])
        raise GBFSError(f"{feed_name} has duplicate station_id values: {shown}.")

    return StationFeed(
        name=feed_name,
        stations=tuple(stations),
        last_updated=_parse_epoch(payload.get("last_updated")),
        ttl=_parse_ttl(payload.get("ttl")),
        version=_optional_version(payload),
    )


def _merge_station(
    station_id: str,
    info_record: Mapping[str, Any] | None,
    status_record: Mapping[str, Any] | None,
    *,
    fetched_at: float,
    status_last_updated: float | None,
    stale_after_seconds: int,
) -> StationView:
    issues: list[str] = []
    has_information = info_record is not None
    has_status = status_record is not None

    if info_record is not None:
        name = _optional_text(info_record.get("name"))
        if name is None:
            issues.append("Station name is missing or invalid.")
        short_name = _optional_text(info_record.get("short_name"))
        lat = _parse_coordinate(info_record.get("lat"), -90.0, 90.0)
        if lat is None:
            issues.append("Latitude is missing or invalid.")
        lon = _parse_coordinate(info_record.get("lon"), -180.0, 180.0)
        if lon is None:
            issues.append("Longitude is missing or invalid.")
        capacity = _parse_nonnegative_int(info_record.get("capacity"))
        if capacity is None:
            issues.append("Nominal capacity is missing or invalid.")
    else:
        name = short_name = None
        lat = lon = None
        capacity = None
        issues.append("No matching station_information record.")

    if status_record is not None:
        is_installed = _parse_flag(status_record.get("is_installed"))
        if is_installed is None:
            issues.append("is_installed flag is missing or invalid.")
        is_renting = _parse_flag(status_record.get("is_renting"))
        if is_renting is None:
            issues.append("is_renting flag is missing or invalid.")
        is_returning = _parse_flag(status_record.get("is_returning"))
        if is_returning is None:
            issues.append("is_returning flag is missing or invalid.")

        num_bikes_available = _parse_nonnegative_int(
            status_record.get("num_bikes_available")
        )
        if num_bikes_available is None:
            issues.append("num_bikes_available is missing or invalid.")
        num_docks_available = _parse_nonnegative_int(
            status_record.get("num_docks_available")
        )
        if num_docks_available is None:
            issues.append("num_docks_available is missing or invalid.")
        num_bikes_disabled = _parse_nonnegative_int(
            status_record.get("num_bikes_disabled")
        )
        num_docks_disabled = _parse_nonnegative_int(
            status_record.get("num_docks_disabled")
        )
        num_ebikes_available = _parse_nonnegative_int(
            status_record.get("num_ebikes_available")
        )

        last_reported = _parse_epoch(status_record.get("last_reported"))
        if last_reported is None:
            issues.append("last_reported is missing or invalid.")
    else:
        is_installed = is_renting = is_returning = None
        num_bikes_available = num_docks_available = None
        num_bikes_disabled = num_docks_disabled = num_ebikes_available = None
        last_reported = None
        issues.append("No matching station_status record.")

    flags = (is_installed, is_renting, is_returning)
    flags_complete = has_status and all(flag is not None for flag in flags)
    is_unavailable = has_status and any(flag is False for flag in flags)

    if has_status and last_reported is not None:
        report_age_seconds = fetched_at - last_reported
        report_lag_seconds = (
            status_last_updated - last_reported
            if status_last_updated is not None
            else None
        )
        # Stale means old relative to the fetch time, or old relative to the
        # status feed's own last_updated timestamp when the feed is stale.
        is_stale = report_age_seconds > stale_after_seconds or (
            report_lag_seconds is not None
            and report_lag_seconds > stale_after_seconds
        )
    elif has_status:
        report_age_seconds = None
        report_lag_seconds = None
        is_stale = True
    else:
        report_age_seconds = None
        report_lag_seconds = None
        is_stale = False

    if not has_status:
        category = CATEGORY_INCOMPLETE
    elif is_unavailable:
        category = CATEGORY_UNAVAILABLE
    elif not flags_complete:
        category = CATEGORY_INCOMPLETE
    elif is_stale:
        category = CATEGORY_STALE
    elif num_bikes_available is None or num_docks_available is None:
        category = CATEGORY_INCOMPLETE
    elif not has_information:
        category = CATEGORY_INCOMPLETE
    else:
        category = CATEGORY_ACTIVE

    return StationView(
        station_id=station_id,
        name=name,
        short_name=short_name,
        lat=lat,
        lon=lon,
        capacity=capacity,
        has_information=has_information,
        has_status=has_status,
        is_installed=is_installed,
        is_renting=is_renting,
        is_returning=is_returning,
        num_bikes_available=num_bikes_available,
        num_docks_available=num_docks_available,
        num_bikes_disabled=num_bikes_disabled,
        num_docks_disabled=num_docks_disabled,
        num_ebikes_available=num_ebikes_available,
        last_reported=last_reported,
        report_age_seconds=report_age_seconds,
        report_lag_seconds=report_lag_seconds,
        is_stale=is_stale,
        is_unavailable=is_unavailable,
        category=category,
        issues=tuple(issues),
    )


def _summarize(
    stations: tuple[StationView, ...],
    *,
    info_records: int,
    status_records: int,
    info_ids: set[str],
    status_ids: set[str],
) -> SnapshotSummary:
    status_stations = [station for station in stations if station.has_status]
    fresh_status = [station for station in status_stations if not station.is_stale]

    renting_now = sum(
        1
        for station in fresh_status
        if station.is_installed is True and station.is_renting is True
    )
    returning_now = sum(
        1
        for station in fresh_status
        if station.is_installed is True and station.is_returning is True
    )
    fresh_available = [
        station
        for station in fresh_status
        if station.is_installed is True
        and station.is_renting is True
        and station.is_returning is True
    ]
    category_counts = Counter(station.category for station in stations)
    matched = info_ids & status_ids
    plottable = sum(1 for station in stations if station.plottable)

    return SnapshotSummary(
        total_stations=len(stations),
        info_records=info_records,
        status_records=status_records,
        matched=len(matched),
        info_only=len(info_ids - status_ids),
        status_only=len(status_ids - info_ids),
        renting_now=renting_now,
        returning_now=returning_now,
        fresh_available=len(fresh_available),
        stale_reports=sum(1 for station in status_stations if station.is_stale),
        unavailable=sum(1 for station in stations if station.is_unavailable),
        active=category_counts[CATEGORY_ACTIVE],
        stale_category=category_counts[CATEGORY_STALE],
        unavailable_category=category_counts[CATEGORY_UNAVAILABLE],
        incomplete=category_counts[CATEGORY_INCOMPLETE],
        no_bikes=sum(
            1
            for station in fresh_available
            if station.num_bikes_available == 0
        ),
        no_docks=sum(
            1
            for station in fresh_available
            if station.num_docks_available == 0
        ),
        missing_bike_counts=sum(
            1
            for station in status_stations
            if station.num_bikes_available is None
        ),
        missing_dock_counts=sum(
            1
            for station in status_stations
            if station.num_docks_available is None
        ),
        plottable=plottable,
        not_plotted=len(stations) - plottable,
    )


def build_snapshot(
    discovery_payload: Mapping[str, Any],
    info_payload: Mapping[str, Any],
    status_payload: Mapping[str, Any],
    *,
    fetched_at: float | None = None,
    discovery_url: str = DISCOVERY_URL,
    stale_after_seconds: int = STALE_AFTER_SECONDS,
) -> Snapshot:
    """Parse, join, and classify the three GBFS documents without dropping records."""
    discovery = parse_discovery(discovery_payload)
    info = parse_station_feed(info_payload, "station_information")
    status = parse_station_feed(status_payload, "station_status")
    snapshot_fetched_at = time.time() if fetched_at is None else float(fetched_at)

    info_by_id = {record["station_id"]: record for record in info.stations}
    status_by_id = {record["station_id"]: record for record in status.stations}
    ordered_ids = list(info_by_id) + [
        station_id for station_id in status_by_id if station_id not in info_by_id
    ]

    stations = tuple(
        _merge_station(
            station_id,
            info_by_id.get(station_id),
            status_by_id.get(station_id),
            fetched_at=snapshot_fetched_at,
            status_last_updated=status.last_updated,
            stale_after_seconds=stale_after_seconds,
        )
        for station_id in ordered_ids
    )

    summary = _summarize(
        stations,
        info_records=len(info.stations),
        status_records=len(status.stations),
        info_ids=set(info_by_id),
        status_ids=set(status_by_id),
    )

    ttl_values = [
        ttl
        for ttl in (discovery.ttl, info.ttl, status.ttl)
        if ttl is not None
    ]
    if ttl_values:
        cache_ttl_seconds = max(1, int(min(ttl_values)))
    else:
        cache_ttl_seconds = DEFAULT_CACHE_TTL_SECONDS

    return Snapshot(
        fetched_at=snapshot_fetched_at,
        discovery_url=discovery_url,
        info_url=discovery.info_url,
        status_url=discovery.status_url,
        discovery_version=discovery.version,
        info_version=info.version,
        status_version=status.version,
        discovery_last_updated=discovery.last_updated,
        info_last_updated=info.last_updated,
        status_last_updated=status.last_updated,
        discovery_ttl=discovery.ttl,
        info_ttl=info.ttl,
        status_ttl=status.ttl,
        cache_ttl_seconds=cache_ttl_seconds,
        stale_after_seconds=stale_after_seconds,
        stations=stations,
        summary=summary,
    )


def fetch_snapshot(
    discovery_url: str = DISCOVERY_URL,
    timeout: float = HTTP_TIMEOUT_SECONDS,
    *,
    stale_after_seconds: int = STALE_AFTER_SECONDS,
) -> Snapshot:
    """Fetch all three documents and return one consistent joined snapshot."""
    discovery_payload = fetch_json(
        discovery_url, "GBFS discovery feed", timeout=timeout
    )
    discovered = parse_discovery(discovery_payload)
    info_payload = fetch_json(
        discovered.info_url, "station_information feed", timeout=timeout
    )
    status_payload = fetch_json(
        discovered.status_url, "station_status feed", timeout=timeout
    )
    return build_snapshot(
        discovery_payload,
        info_payload,
        status_payload,
        fetched_at=time.time(),
        discovery_url=discovery_url,
        stale_after_seconds=stale_after_seconds,
    )
