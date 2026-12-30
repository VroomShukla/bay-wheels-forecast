"""Plotly map builder for the Bay Wheels live station map."""
from __future__ import annotations

import html
import math
from collections.abc import Iterable
from typing import Any, Literal

import plotly.graph_objects as go

from .gbfs_client import (
    CATEGORIES,
    CATEGORY_ACTIVE,
    CATEGORY_INCOMPLETE,
    CATEGORY_STALE,
    CATEGORY_UNAVAILABLE,
    Snapshot,
    StationView,
    format_age,
    format_count,
    format_epoch_utc,
    format_flag,
)

MetricKey = Literal["bikes", "docks"]

METRICS: dict[str, tuple[str, str]] = {
    "bikes": ("num_bikes_available", "Available bikes"),
    "docks": ("num_docks_available", "Available docks"),
}

FIXED_TRACE_ORDER = (CATEGORY_STALE, CATEGORY_UNAVAILABLE, CATEGORY_INCOMPLETE)
FIXED_STYLES: dict[str, dict[str, Any]] = {
    CATEGORY_STALE: {
        "legendgroup": "stale",
        "legend": "Stale report",
        "symbol": "diamond-open",
        "color": "#4b5563",
        "size": 14,
    },
    CATEGORY_UNAVAILABLE: {
        "legendgroup": "unavailable",
        "legend": "Unavailable",
        "symbol": "x",
        "color": "#b91c1c",
        "size": 14,
    },
    CATEGORY_INCOMPLETE: {
        "legendgroup": "incomplete",
        "legend": "Incomplete data",
        "symbol": "square-open",
        "color": "#c2410c",
        "size": 13,
    },
}

DEFAULT_CENTER = (37.76, -122.26)
DEFAULT_ZOOM = 9.0


def visible_stations(
    stations: Iterable[StationView], category: str | None = None
) -> tuple[StationView, ...]:
    """Return plottable stations, optionally limited to one map category."""
    if category is not None and category not in CATEGORIES:
        raise ValueError(f"Unknown station category: {category}")
    return tuple(
        station
        for station in stations
        if station.plottable and (category is None or station.category == category)
    )


def station_hover_text(station: StationView) -> str:
    """Build readable hover text with all reported values and quality flags."""
    name = html.escape(station.name) if station.name else "Name unavailable"
    status_text = station.category
    if station.is_stale and station.category != CATEGORY_STALE:
        status_text = f"{status_text} (stale report)"

    lines = [
        f"<b>{name}</b>",
        f"Station ID: {html.escape(station.station_id)}",
        f"Map status: {html.escape(status_text)}",
        f"Available bikes: {format_count(station.num_bikes_available)}",
        f"Available docks: {format_count(station.num_docks_available)}",
        f"Renting: {format_flag(station.is_renting)}",
        f"Returning: {format_flag(station.is_returning)}",
        f"Installed: {format_flag(station.is_installed)}",
        f"Capacity (nominal, as reported): {format_count(station.capacity)}",
    ]

    if station.has_status:
        reported_line = f"Last reported: {format_epoch_utc(station.last_reported)}"
        if station.report_age_seconds is not None:
            reported_line += (
                f" (age {format_age(station.report_age_seconds)} at fetch)"
            )
        lines.append(reported_line)
        lines.append(f"Stale report: {'Yes' if station.is_stale else 'No'}")
    else:
        lines.append("Status record: missing")

    if not station.has_information:
        lines.append("Station information: missing")

    if station.issues:
        lines.append("Data notes: " + html.escape("; ".join(station.issues)))

    return "<br>".join(lines)


def _map_view(stations: tuple[StationView, ...]) -> tuple[float, float, float]:
    """Choose a center and zoom that frame the visible stations."""
    if not stations:
        return DEFAULT_CENTER[0], DEFAULT_CENTER[1], DEFAULT_ZOOM

    lats = [station.lat for station in stations if station.lat is not None]
    lons = [station.lon for station in stations if station.lon is not None]
    if not lats or not lons:
        return DEFAULT_CENTER[0], DEFAULT_CENTER[1], DEFAULT_ZOOM

    min_lat, max_lat = min(lats), max(lats)
    min_lon, max_lon = min(lons), max(lons)
    center_lat = (min_lat + max_lat) / 2.0
    center_lon = (min_lon + max_lon) / 2.0

    lat_span = max((max_lat - min_lat) * 1.18, 0.02)
    lon_span = max((max_lon - min_lon) * 1.18, 0.02)
    cos_lat = max(math.cos(math.radians(center_lat)), 0.15)
    zoom_lon = math.log2((0.9 * 900 * 360) / (512 * lon_span))
    zoom_lat = math.log2((0.9 * 560 * 360 * cos_lat) / (512 * lat_span))
    zoom = max(1.0, min(13.0, min(zoom_lon, zoom_lat)))
    return center_lat, center_lon, round(zoom, 2)


def build_station_map(
    snapshot: Snapshot, metric: str, category: str | None = None
) -> go.Figure:
    """Build the interactive station map colored by available bikes or docks."""
    if metric not in METRICS:
        raise ValueError(f"Unknown metric: {metric}")
    if category is not None and category not in CATEGORIES:
        raise ValueError(f"Unknown station category: {category}")

    field_name, metric_label = METRICS[metric]
    visible = visible_stations(snapshot.stations, category)
    groups: dict[str, list[StationView]] = {key: [] for key in CATEGORIES}
    for station in visible:
        groups[station.category].append(station)

    fig = go.Figure()

    active = groups[CATEGORY_ACTIVE]
    if active:
        values = [getattr(station, field_name) for station in active]
        fig.add_trace(
            go.Scattermap(
                name=f"Active (n={len(active)})",
                legendgroup="active",
                lat=[station.lat for station in active],
                lon=[station.lon for station in active],
                mode="markers",
                marker={
                    "size": 11,
                    "symbol": "circle",
                    "color": values,
                    "colorscale": "YlGnBu",
                    "cmin": 0,
                    "cmax": max(1, max(values)),
                    "showscale": True,
                    "opacity": 0.92,
                    "colorbar": {
                        "title": {
                            "text": f"{metric_label} (active stations)",
                            "side": "top",
                            "font": {"color": "#111827", "size": 12},
                        },
                        "thickness": 16,
                        "len": 0.62,
                        "x": 0.99,
                        "y": 0.48,
                        "bgcolor": "rgba(255,255,255,0.92)",
                        "outlinewidth": 0,
                        "tickfont": {"color": "#111827", "size": 11},
                    },
                },
                text=[station_hover_text(station) for station in active],
                hovertemplate="%{text}<extra></extra>",
            )
        )

    for key in FIXED_TRACE_ORDER:
        group = groups[key]
        if not group:
            continue
        style = FIXED_STYLES[key]
        fig.add_trace(
            go.Scattermap(
                name=f"{style['legend']} (n={len(group)})",
                legendgroup=style["legendgroup"],
                lat=[station.lat for station in group],
                lon=[station.lon for station in group],
                mode="markers",
                marker={
                    "size": style["size"],
                    "symbol": style["symbol"],
                    "color": style["color"],
                    "opacity": 0.95,
                },
                text=[station_hover_text(station) for station in group],
                hovertemplate="%{text}<extra></extra>",
            )
        )

    center_lat, center_lon, zoom = _map_view(visible)
    fig.update_layout(
        map={
            "style": "open-street-map",
            "center": {"lat": center_lat, "lon": center_lon},
            "zoom": zoom,
        },
        height=680,
        margin={"l": 0, "r": 0, "t": 48, "b": 0},
        showlegend=True,
        legend={
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.01,
            "xanchor": "left",
            "x": 0.0,
            "bgcolor": "rgba(255,255,255,0.92)",
            "bordercolor": "#d1d5db",
            "borderwidth": 1,
            "font": {"color": "#111827", "size": 12},
        },
        font={"family": "Arial, Helvetica, sans-serif", "color": "#111827"},
        hoverlabel={"bgcolor": "white", "font": {"color": "#111827", "size": 12}},
        uirevision=f"bay-wheels-map-{category or 'all'}",
    )
    return fig
