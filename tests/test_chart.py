"""Tests for the Plotly station map built from a joined snapshot."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from app.chart import (
    build_station_map,
    station_hover_text,
    visible_stations,
)
from app.gbfs_client import (
    CATEGORY_ACTIVE,
    CATEGORY_INCOMPLETE,
    CATEGORY_STALE,
    CATEGORY_UNAVAILABLE,
    build_snapshot,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FETCHED_AT = 1800000000.0


def load_fixture(name: str) -> dict:
    with (FIXTURES / name).open(encoding="utf-8") as handle:
        return json.load(handle)


class ChartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.snapshot = build_snapshot(
            load_fixture("discovery.json"),
            load_fixture("station_information.json"),
            load_fixture("station_status.json"),
            fetched_at=FETCHED_AT,
        )
        cls.bikes_figure = build_station_map(cls.snapshot, "bikes")
        cls.docks_figure = build_station_map(cls.snapshot, "docks")

    def traces_by_group(self, figure) -> dict[str, object]:
        return {trace.legendgroup: trace for trace in figure.data}

    def station(self, station_id: str):
        return next(
            item for item in self.snapshot.stations if item.station_id == station_id
        )

    def test_map_plots_only_plottable_stations_with_valid_coordinates(self):
        traces = self.traces_by_group(self.bikes_figure)
        self.assertEqual(
            set(traces),
            {"active", "stale", "unavailable", "incomplete"},
        )
        self.assertEqual(len(traces["active"].lat), 4)
        self.assertEqual(len(traces["stale"].lat), 2)
        self.assertEqual(len(traces["unavailable"].lat), 2)
        self.assertEqual(len(traces["incomplete"].lat), 3)

        plotted_texts = []
        for trace in self.bikes_figure.data:
            self.assertEqual(len(trace.lat), len(trace.lon))
            self.assertEqual(len(trace.lat), len(trace.text))
            for lat, lon in zip(trace.lat, trace.lon):
                self.assertIsInstance(lat, (int, float))
                self.assertIsInstance(lon, (int, float))
                self.assertGreaterEqual(lat, 37.3)
                self.assertLessEqual(lat, 37.9)
                self.assertGreaterEqual(lon, -123.0)
                self.assertLessEqual(lon, -121.0)
            plotted_texts.extend(trace.text)

        hover_blob = "\n".join(plotted_texts)
        self.assertNotIn("Missing Longitude Station", hover_blob)
        self.assertNotIn("SF-STATUS-ONLY", hover_blob)

    def test_selector_changes_active_colors_and_colorbar(self):
        bikes = self.traces_by_group(self.bikes_figure)["active"]
        docks = self.traces_by_group(self.docks_figure)["active"]

        self.assertEqual(list(bikes.marker.color), [9, 0, 17, 2])
        self.assertEqual(list(docks.marker.color), [11, 12, 3, 6])
        self.assertEqual(bikes.marker.colorscale[0][1], "rgb(255,255,217)")
        self.assertTrue(bikes.marker.showscale)
        self.assertEqual(bikes.marker.cmin, 0)
        self.assertIn("Available bikes", bikes.marker.colorbar.title.text)
        self.assertIn("Available docks", docks.marker.colorbar.title.text)
        self.assertNotEqual(
            bikes.marker.colorbar.title.text, docks.marker.colorbar.title.text
        )

        with self.assertRaises(ValueError):
            build_station_map(self.snapshot, "unknown")

    def test_hover_shows_name_counts_flags_capacity_and_quality(self):
        active_text = {
            trace.lat[0]: trace.text[0]
            for trace in self.bikes_figure.data
            if trace.legendgroup == "active"
        }
        # First active station is "00123" at lat 37.77.
        fresh_hover = active_text[37.77]
        self.assertIn("Active Fresh Station", fresh_hover)
        self.assertIn("Station ID: 00123", fresh_hover)
        self.assertIn("Available bikes: 9", fresh_hover)
        self.assertIn("Available docks: 11", fresh_hover)
        self.assertIn("Renting: Yes", fresh_hover)
        self.assertIn("Returning: Yes", fresh_hover)
        self.assertIn("Capacity (nominal, as reported): 20", fresh_hover)
        self.assertIn("Stale report: No", fresh_hover)

        traces = self.traces_by_group(self.bikes_figure)
        stale_hover = "\n".join(traces["stale"].text)
        self.assertIn("VIRTUAL STATION: Stale Example", stale_hover)
        self.assertIn("Map status: Stale report", stale_hover)
        self.assertIn("Stale report: Yes", stale_hover)
        self.assertIn("Renting: Yes", stale_hover)
        self.assertIn("Available bikes: 0", stale_hover)
        self.assertIn("age 10.0 min at fetch", stale_hover)
        self.assertIn("Missing Report Time Station", stale_hover)
        self.assertIn("Last reported: Unknown", stale_hover)

        unavailable_hover = "\n".join(traces["unavailable"].text)
        self.assertIn("Map status: Unavailable", unavailable_hover)
        self.assertIn("Renting: No", unavailable_hover)
        self.assertIn("Returning: No", unavailable_hover)
        self.assertIn(
            "Map status: Unavailable (stale report)", unavailable_hover
        )
        self.assertIn("Stale report: Yes", unavailable_hover)

        incomplete_hover = "\n".join(traces["incomplete"].text)
        self.assertIn("Available docks: Unknown", incomplete_hover)
        self.assertIn("Returning: Unknown", incomplete_hover)
        self.assertIn("Status record: missing", incomplete_hover)

        mismatch = self.station("SF-CAP-MISMATCH")
        mismatch_hover = station_hover_text(mismatch)
        self.assertIn("Capacity (nominal, as reported): 19", mismatch_hover)
        self.assertIn("Available bikes: 17", mismatch_hover)
        self.assertIn("Available docks: 3", mismatch_hover)

        no_capacity = self.station("SF-NO-CAPACITY")
        self.assertIn(
            "Capacity (nominal, as reported): Unknown",
            station_hover_text(no_capacity),
        )

    def test_station_filter_limits_traces_and_visible_stations(self):
        self.assertEqual(len(visible_stations(self.snapshot.stations)), 11)
        self.assertEqual(
            len(visible_stations(self.snapshot.stations, CATEGORY_ACTIVE)), 4
        )
        self.assertEqual(
            len(visible_stations(self.snapshot.stations, CATEGORY_STALE)), 2
        )
        self.assertEqual(
            len(visible_stations(self.snapshot.stations, CATEGORY_UNAVAILABLE)), 2
        )
        self.assertEqual(
            len(visible_stations(self.snapshot.stations, CATEGORY_INCOMPLETE)), 3
        )

        stale_figure = build_station_map(
            self.snapshot, "bikes", category=CATEGORY_STALE
        )
        stale_traces = self.traces_by_group(stale_figure)
        self.assertEqual(set(stale_traces), {"stale"})
        self.assertEqual(len(stale_traces["stale"].lat), 2)

        active_figure = build_station_map(
            self.snapshot, "bikes", category=CATEGORY_ACTIVE
        )
        self.assertEqual(
            set(self.traces_by_group(active_figure)), {"active"}
        )

        with self.assertRaises(ValueError):
            visible_stations(self.snapshot.stations, "Not a real category")

    def test_layout_is_interactive_and_has_legend(self):
        layout = self.bikes_figure.layout
        self.assertEqual(layout.map.style, "open-street-map")
        self.assertGreaterEqual(layout.map.zoom, 1)
        self.assertLessEqual(layout.map.zoom, 14)
        self.assertGreaterEqual(layout.map.center.lat, 37.3)
        self.assertLessEqual(layout.map.center.lat, 37.9)
        self.assertGreaterEqual(layout.map.center.lon, -123.0)
        self.assertLessEqual(layout.map.center.lon, -121.0)
        self.assertTrue(layout.showlegend)
        self.assertEqual(layout.legend.orientation, "h")
        self.assertEqual(layout.uirevision, "bay-wheels-map-all")
        self.assertEqual(
            self.traces_by_group(self.bikes_figure)["active"].hovertemplate,
            "%{text}<extra></extra>",
        )


if __name__ == "__main__":
    unittest.main()
