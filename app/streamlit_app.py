"""Bay Wheels Live Station Map - Phase 0C proof of concept."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.chart import build_station_map, visible_stations  # noqa: E402
from app.gbfs_client import (  # noqa: E402
    CATEGORY_ACTIVE,
    CATEGORY_INCOMPLETE,
    CATEGORY_STALE,
    CATEGORY_UNAVAILABLE,
    GBFSError,
    Snapshot,
    StationView,
    fetch_snapshot,
    format_age,
    format_count,
    format_epoch_utc,
    format_flag,
)

CACHE_TTL_SECONDS = 60

METRIC_OPTIONS = {
    "Available bikes": "bikes",
    "Available docks": "docks",
}
FILTER_OPTIONS: dict[str, str | None] = {
    "All plottable stations": None,
    "Active only": CATEGORY_ACTIVE,
    "Stale reports only": CATEGORY_STALE,
    "Unavailable only": CATEGORY_UNAVAILABLE,
    "Incomplete data only": CATEGORY_INCOMPLETE,
}
PLOTLY_CONFIG = {
    "scrollZoom": True,
    "displaylogo": False,
    "modeBarButtonsToRemove": ["select2d", "lasso2d"],
}


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner="Fetching live Bay Wheels data...")
def load_live_snapshot() -> Snapshot:
    """Fetch and join the live feeds. Cache avoids refetching on UI reruns."""
    return fetch_snapshot()


def _format_ttl(ttl: float | None) -> str:
    return "Unknown" if ttl is None else f"{ttl:g} s"


def _stale_window_text(snapshot: Snapshot) -> str:
    seconds = snapshot.stale_after_seconds
    if seconds % 60 == 0:
        minutes = seconds // 60
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    return f"{seconds} seconds"


def _station_table_rows(stations: tuple[StationView, ...]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for station in stations:
        rows.append(
            {
                "Station name": station.display_name,
                "Station ID": station.station_id,
                "Map status": station.category,
                "Stale report": (
                    format_flag(station.is_stale) if station.has_status else "Unknown"
                ),
                "Bikes available": format_count(station.num_bikes_available),
                "Docks available": format_count(station.num_docks_available),
                "Renting": format_flag(station.is_renting),
                "Returning": format_flag(station.is_returning),
                "Installed": format_flag(station.is_installed),
                "Capacity (nominal)": format_count(station.capacity),
                "Last reported (UTC)": (
                    format_epoch_utc(station.last_reported)
                    if station.has_status
                    else "No status record"
                ),
                "Has usable coordinates": "Yes" if station.plottable else "No",
                "Data notes": "; ".join(station.issues),
            }
        )
    return rows


def main() -> None:
    st.set_page_config(
        page_title="Bay Wheels Live Station Map",
        layout="wide",
        initial_sidebar_state="collapsed",
    )

    header_left, header_right = st.columns(
        [5, 1], vertical_alignment="bottom", gap="medium"
    )
    with header_left:
        st.title("Bay Wheels Live Station Map")
        st.caption(
            "Phase 0 proof of concept. Live station information and status come "
            "from the Bay Wheels GBFS discovery feed."
        )
    with header_right:
        refresh_clicked = st.button(
            "Refresh live data",
            width="stretch",
            help=(
                "Clear the cache and fetch the discovery, station_information, "
                "and station_status feeds now."
            ),
        )

    if refresh_clicked:
        load_live_snapshot.clear()

    try:
        snapshot = load_live_snapshot()
        effective_cache_ttl = min(snapshot.cache_ttl_seconds, CACHE_TTL_SECONDS)
        if time.time() - snapshot.fetched_at > effective_cache_ttl:
            load_live_snapshot.clear()
            snapshot = load_live_snapshot()
    except GBFSError as exc:
        st.error(
            "Could not load the current Bay Wheels feeds. The map is not shown "
            "because live data is unavailable. No older data is presented as current."
        )
        st.code(str(exc), language=None)
        st.info("Check your network connection, then click **Refresh live data** to try again.")
        st.stop()
    except Exception as exc:  # noqa: BLE001 - never show old data after an unexpected failure
        st.error(
            "The live data load failed with an unexpected error. The map is not shown. "
            "No older data is presented as current."
        )
        st.code(f"{type(exc).__name__}: {exc}", language=None)
        st.stop()

    summary = snapshot.summary

    st.markdown(
        "**Feed timestamps (UTC)**  \n"
        f"- Station status feed last updated: **{format_epoch_utc(snapshot.status_last_updated)}**  \n"
        f"- Station information feed last updated: **{format_epoch_utc(snapshot.info_last_updated)}**  \n"
        f"- Discovery feed last updated: **{format_epoch_utc(snapshot.discovery_last_updated)}**  \n"
        f"- Data fetched: **{format_epoch_utc(snapshot.fetched_at)}**"
    )

    stale_feed_parts: list[str] = []
    for label, age, ttl in (
        ("Station status", snapshot.status_feed_age_seconds, snapshot.status_ttl),
        (
            "Station information",
            snapshot.info_feed_age_seconds,
            snapshot.info_ttl,
        ),
        ("Discovery", snapshot.discovery_feed_age_seconds, snapshot.discovery_ttl),
    ):
        if age is not None and ttl is not None and age > ttl:
            stale_feed_parts.append(
                f"{label} feed was {format_age(age)} old at fetch (published TTL {_format_ttl(ttl)})"
            )
    if stale_feed_parts:
        st.warning(
            "Feed freshness warning: "
            + "; ".join(stale_feed_parts)
            + ". The feed is still shown with its timestamps. Station reports older than "
            + f"{_stale_window_text(snapshot)} are marked stale and are not counted as current."
        )

    quality_parts: list[str] = []
    if summary.stale_reports:
        quality_parts.append(f"stale station reports = {summary.stale_reports}")
    if summary.unavailable:
        quality_parts.append(f"unavailable stations = {summary.unavailable}")
    if summary.incomplete:
        quality_parts.append(f"incomplete stations = {summary.incomplete}")
    if summary.not_plotted:
        quality_parts.append(f"stations not plotted = {summary.not_plotted}")
    if quality_parts:
        st.warning(
            "Data quality: "
            + ", ".join(quality_parts)
            + ". No records were removed. Stale stations, unavailable stations, and "
            "incomplete records use separate markers and are not counted as fresh, "
            "ordinary empty or full stations."
        )

    metrics = st.columns(5)
    metrics[0].metric(
        "Total stations retrieved",
        summary.total_stations,
        help=(
            "Unique station IDs in the join of station_information and "
            "station_status. Unmatched records are kept."
        ),
    )
    metrics[1].metric(
        "Stations currently renting",
        summary.renting_now,
        help=(
            "Fresh reports (not stale) with is_installed = 1 and is_renting = 1. "
            "Stale and unavailable records are excluded."
        ),
    )
    metrics[2].metric(
        "Stations currently returning",
        summary.returning_now,
        help=(
            "Fresh reports (not stale) with is_installed = 1 and is_returning = 1. "
            "Stale and unavailable records are excluded."
        ),
    )
    metrics[3].metric(
        "Stations with no available bikes",
        summary.no_bikes,
        help=(
            "Fresh, available stations (installed, renting, and returning) reporting "
            "0 available bikes. Unavailable, stale, and missing counts are not counted as zero."
        ),
    )
    metrics[4].metric(
        "Stations with no available docks",
        summary.no_docks,
        help=(
            "Fresh, available stations (installed, renting, and returning) reporting "
            "0 available docks. Unavailable, stale, and missing counts are not counted as zero."
        ),
    )

    st.caption(
        f"Joined by station_id: {summary.matched} matched, {summary.info_only} only in "
        f"station_information, {summary.status_only} only in station_status. "
        f"Cache window: {effective_cache_ttl} s (published TTLs: discovery "
        f"{_format_ttl(snapshot.discovery_ttl)}, station information "
        f"{_format_ttl(snapshot.info_ttl)}, station status {_format_ttl(snapshot.status_ttl)})."
    )

    control_left, control_right = st.columns([1, 1], gap="large")
    with control_left:
        metric_label = st.radio(
            "Color active station markers by",
            options=list(METRIC_OPTIONS),
            horizontal=True,
            key="metric_selector",
        )
    with control_right:
        filter_label = st.selectbox(
            "Stations shown on the map",
            options=list(FILTER_OPTIONS),
            key="station_filter",
        )

    selected_category = FILTER_OPTIONS[filter_label]
    visible = visible_stations(snapshot.stations, selected_category)

    if not visible:
        st.info("No plottable stations match this filter. Choose another filter to show stations.")
    else:
        figure = build_station_map(
            snapshot, METRIC_OPTIONS[metric_label], category=selected_category
        )
        st.plotly_chart(
            figure,
            width="stretch",
            theme=None,
            config=PLOTLY_CONFIG,
            key="station_map",
        )
        st.caption(
            f"Showing {len(visible)} plottable station(s) of {summary.total_stations} retrieved. "
            "Active stations are filled circles, colored from pale (low) to dark blue (high) "
            "by the selected count. Gray open diamonds are stale reports. Red X markers are "
            "unavailable (not installed, renting, or returning). Orange open squares have "
            "incomplete data. Hover over a marker for all reported values. Use the map "
            "controls or mouse wheel to zoom and drag to pan."
        )

    if summary.not_plotted:
        st.info(
            f"{summary.not_plotted} station(s) cannot be plotted because latitude or longitude "
            "is missing or invalid. They remain in the summary counts and in the station table below."
        )

    with st.expander("Station data and data-quality details"):
        st.markdown(
            "**How stations are classified**  \n"
            "- **Active:** fresh report, installed, renting, and returning, with valid bike and dock counts.  \n"
            f"- **Stale report:** last_reported is missing or more than {_stale_window_text(snapshot)} "
            "before the fetch time. Stale reports are not counted as current.  \n"
            "- **Unavailable:** is_installed, is_renting, or is_returning is 0. An unavailable station is "
            "not treated as an ordinary empty or full station.  \n"
            "- **Incomplete data:** a required field is missing or invalid, or station_information / "
            "station_status is unmatched.  \n"
            "- If a station has both a stale report and a 0 flag, the map category is Unavailable; "
            "the stale flag stays in the hover text and table.  \n"
            "- Capability, bike counts, and dock counts are shown as reported. Nominal capacity is never "
            "recalculated from bikes plus docks."
        )
        st.markdown(
            f"**Records:** {summary.info_records} station_information · "
            f"{summary.status_records} station_status · {summary.matched} matched by station_id · "
            f"{summary.info_only} only in station_information · {summary.status_only} only in station_status."
        )
        st.markdown(
            "**Feeds used (URLs resolved from discovery at runtime)**  \n"
            f"- Discovery (GBFS {snapshot.discovery_version or 'Unknown'}): `{snapshot.discovery_url}`  \n"
            f"- station_information (GBFS {snapshot.info_version or 'Unknown'}): `{snapshot.info_url}`  \n"
            f"- station_status (GBFS {snapshot.status_version or 'Unknown'}): `{snapshot.status_url}`"
        )
        if snapshot.unplotted_stations:
            st.markdown(
                f"**Not plotted ({len(snapshot.unplotted_stations)}): missing or invalid coordinates**"
            )
        st.markdown(f"**All stations retrieved ({len(snapshot.stations)})**")
        st.dataframe(
            _station_table_rows(snapshot.stations),
            hide_index=True,
            width="stretch",
        )


if __name__ == "__main__":
    main()
