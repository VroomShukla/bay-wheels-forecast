"""Tests for Phase 1B demand visualization logic and generated outputs."""
from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts import visualize_trip_data as viz  # noqa: E402

PROCESSED_DIR = PROJECT_ROOT / "data/processed"
FIGURES_DIR = PROJECT_ROOT / "reports/figures"
SNAPSHOT_PATH = PROCESSED_DIR / viz.METADATA_FILENAME

PROVENANCE = {
    "retrieved_at_utc": "2026-12-29T21:19:00Z",
    "discovery_url": "https://example.test/gbfs.json",
    "info_url": "https://example.test/station_information.json",
    "discovery_version": "2.3",
    "info_version": "2.3",
    "info_last_updated_utc": "2026-12-29 21:18:39 UTC",
}


def metadata_frame(stations: list[dict]) -> pd.DataFrame:
    rows = []
    for station in stations:
        rows.append(
            {
                "gbbs_station_id": station.get("station_id", ""),
                "gbbs_short_name": station.get("short_name", ""),
                "gbbs_name": station.get("name", ""),
                "gbbs_lat": station.get("lat", ""),
                "gbbs_lon": station.get("lon", ""),
                "gbbs_capacity": station.get("capacity", 10),
                **PROVENANCE,
            }
        )
    return pd.DataFrame(rows, columns=viz.METADATA_COLUMNS)


def mapping_frame(records: list[tuple[str, str, int, int, str, str]]) -> pd.DataFrame:
    rows = []
    for station_id, names, dep, arr, status, live_id in records:
        rows.append(
            {
                "station_id": station_id,
                "historical_names": names,
                "name_variant_count": len([name for name in names.split(" | ") if name]),
                "departure_legs": dep,
                "arrival_legs": arr,
                "total_legs": dep + arr,
                "mapping_status": status,
                "matched_live_short_name": status == "matched",
                "matched_live_station_id": False,
                "live_short_name": station_id if status == "matched" else "",
                "live_station_id": live_id,
                "live_station_name": "",
                "live_name_in_historical_names": "",
            }
        )
    return pd.DataFrame(rows)


class MetadataFetcherTests(unittest.TestCase):
    def test_fetch_uses_discovery_url_and_records_provenance(self) -> None:
        discovery = {
            "version": "2.9",
            "last_updated": 1800000000,
            "data": {
                "en": {
                    "feeds": [
                        {
                            "name": "station_information",
                            "url": "https://example.test/en/info.json",
                        },
                        {
                            "name": "station_status",
                            "url": "https://example.test/en/status.json",
                        },
                    ]
                }
            },
        }
        info = {
            "version": "2.3",
            "last_updated": 1800000060,
            "data": {
                "stations": [
                    {
                        "station_id": "live-1",
                        "short_name": "HIST-1",
                        "name": "Live One",
                        "lat": 37.77,
                        "lon": -122.41,
                        "capacity": 12,
                    },
                    {
                        "station_id": "live-2",
                        "name": "No Short Name",
                        "lat": 37.78,
                        "lon": -122.42,
                        "capacity": 8,
                    },
                ]
            },
        }
        calls: list[tuple[str, str]] = []

        def fake_fetch_json(url: str, label: str, timeout: float = 15.0) -> dict:
            calls.append((url, label))
            if url == viz.DISCOVERY_URL:
                return discovery
            if url == "https://example.test/en/info.json":
                return info
            raise AssertionError(f"Unexpected URL: {url}")

        with patch.object(viz, "fetch_json", side_effect=fake_fetch_json):
            frame = viz.fetch_station_information_metadata()

        self.assertEqual(
            [url for url, _ in calls],
            [viz.DISCOVERY_URL, "https://example.test/en/info.json"],
        )
        self.assertEqual(list(frame.columns), viz.METADATA_COLUMNS)
        self.assertEqual(len(frame), 2)
        self.assertEqual(frame.loc[0, "gbbs_short_name"], "HIST-1")
        self.assertEqual(frame.loc[1, "gbbs_short_name"], "")
        self.assertEqual(frame.loc[0, "gbbs_lat"], 37.77)
        self.assertEqual(frame.loc[0, "gbbs_name"], "Live One")
        self.assertEqual(frame.loc[0, "info_version"], "2.3")
        self.assertEqual(frame.loc[0, "discovery_version"], "2.9")
        self.assertEqual(
            frame.loc[0, "info_url"], "https://example.test/en/info.json"
        )
        self.assertTrue(str(frame.loc[0, "retrieved_at_utc"]).endswith("Z"))
        self.assertIn("UTC", str(frame.loc[0, "info_last_updated_utc"]))

    def test_snapshot_is_reused_until_refresh(self) -> None:
        frame = metadata_frame(
            [
                {
                    "station_id": "live-1",
                    "short_name": "A",
                    "name": "Live A",
                    "lat": 37.77,
                    "lon": -122.41,
                }
            ]
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "station_information_metadata.csv"
            with patch.object(
                viz, "fetch_station_information_metadata", return_value=frame
            ) as fetch:
                first, provenance = viz.load_or_fetch_metadata(path, refresh=False)
            self.assertEqual(fetch.call_count, 1)
            self.assertTrue(path.is_file())
            self.assertEqual(provenance, PROVENANCE)

            with patch.object(
                viz,
                "fetch_station_information_metadata",
                side_effect=AssertionError("snapshot should be reused"),
            ):
                second, provenance_again = viz.load_or_fetch_metadata(
                    path, refresh=False
                )
            self.assertEqual(len(second), len(first))
            self.assertEqual(provenance_again, PROVENANCE)

            with patch.object(
                viz, "fetch_station_information_metadata", return_value=frame
            ) as fetch_refresh:
                viz.load_or_fetch_metadata(path, refresh=True)
            self.assertEqual(fetch_refresh.call_count, 1)


class GeographicMatchingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        mapping = mapping_frame(
            [
                ("A", "Alpha Historical", 10, 20, "matched", "live-a"),
                ("B", "Beta Historical", 5, 5, "matched", "live-b"),
                ("C", "VIRTUAL STATION: Gamma", 3, 4, "unmatched", ""),
                ("D", "Delta Historical", 2, 1, "matched", "live-d1"),
                ("E", "Epsilon Historical", 1, 1, "matched", "live-e"),
                ("F", "Zeta Historical", 1, 1, "unmatched", ""),
                ("G", "Eta Historical", 1, 1, "matched", "live-g"),
            ]
        )
        metadata = metadata_frame(
            [
                {"station_id": "live-a", "short_name": "A", "name": "GBFS Alpha", "lat": 37.77, "lon": -122.41, "capacity": 12},
                {"station_id": "live-b", "short_name": "B", "name": "GBFS Beta", "lat": 37.78, "lon": -122.42, "capacity": 10},
                {"station_id": "live-d1", "short_name": "D", "name": "GBFS Delta 1", "lat": 37.76, "lon": -122.40},
                {"station_id": "live-d2", "short_name": "D", "name": "GBFS Delta 2", "lat": 37.75, "lon": -122.39},
                {"station_id": "live-e", "short_name": "E", "name": "GBFS Epsilon", "lat": 999.0, "lon": -122.38},
                {"station_id": "live-g-lower", "short_name": "g", "name": "GBFS lowercase g", "lat": 37.74, "lon": -122.43},
                {"station_id": "live-x", "short_name": "X", "name": "GBFS Extra", "lat": 37.73, "lon": -122.44},
                {"station_id": "live-ns", "short_name": "", "name": "GBFS No Short", "lat": 37.72, "lon": -122.45},
            ]
        )
        imbalance = pd.DataFrame(
            {
                "station_id": ["A", "B", "C", "D", "E", "F", "G"],
                "station_name": [
                    "Alpha Display",
                    "Beta Display",
                    "Gamma Display",
                    "Delta Display",
                    "Epsilon Display",
                    "Zeta Display",
                    "Eta Display",
                ],
            }
        )
        cls.mapping = mapping
        cls.geo = viz.build_geographic_dataset(mapping, metadata, imbalance)

    def test_exact_match_only_and_exclusions_are_documented(self) -> None:
        mapped = self.geo.mapped
        excluded = self.geo.excluded
        self.assertEqual(mapped["station_id"].tolist(), ["A", "B"])
        self.assertEqual(
            excluded["station_id"].tolist(), ["C", "D", "E", "F", "G"]
        )
        self.assertEqual(
            mapped.set_index("station_id").loc["A", "station_name"],
            "Alpha Display",
        )
        row_a = mapped.set_index("station_id").loc["A"]
        self.assertEqual(row_a["gbbs_short_name"], "A")
        self.assertEqual(row_a["gbbs_station_id"], "live-a")
        self.assertEqual(row_a["gbbs_name"], "GBFS Alpha")
        self.assertAlmostEqual(float(row_a["gbbs_lat"]), 37.77)
        self.assertNotEqual("A", row_a["gbbs_station_id"])

        reasons = excluded.set_index("station_id")["exclusion_reason"].to_dict()
        self.assertEqual(reasons["C"], "No exact GBFS short_name match")
        self.assertIn("Ambiguous GBFS short_name (2 live stations)", reasons["D"])
        self.assertEqual(reasons["E"], "GBFS coordinates missing or invalid")
        self.assertEqual(reasons["F"], "No exact GBFS short_name match")
        # "g" is a case variant, not an exact string match.
        self.assertEqual(reasons["G"], "No exact GBFS short_name match")

        combined = set(mapped["station_id"]) | set(excluded["station_id"])
        self.assertEqual(combined, set(self.mapping["station_id"]))
        self.assertTrue(excluded["exclusion_reason"].str.strip().ne("").all())

    def test_summary_counts_reconcile_and_phase1a_differences_are_flagged(self) -> None:
        s = self.geo.summary
        self.assertEqual(s["mapped_stations"], 2)
        self.assertEqual(s["excluded_stations"], 5)
        self.assertEqual(s["historical_stations_total"], 7)
        self.assertEqual(s["all_ident_departure_legs"], 23)
        self.assertEqual(s["all_ident_arrival_legs"], 33)
        self.assertEqual(s["all_ident_total_legs"], 56)
        self.assertEqual(s["plotted_departure_legs"], 15)
        self.assertEqual(s["plotted_arrival_legs"], 25)
        self.assertEqual(s["plotted_total_legs"], 40)
        self.assertEqual(s["excluded_departure_legs"], 8)
        self.assertEqual(s["excluded_arrival_legs"], 8)
        self.assertEqual(s["excluded_total_legs"], 16)
        self.assertEqual(s["excluded_virtual_ids"], 1)
        self.assertEqual(s["excluded_virtual_legs"], 7)
        self.assertEqual(s["excluded_other_ids"], 4)
        self.assertEqual(s["excluded_other_legs"], 9)
        self.assertEqual(s["excluded_no_match_count"], 3)
        self.assertEqual(s["excluded_ambiguous_count"], 1)
        self.assertEqual(s["excluded_invalid_coords_count"], 1)
        self.assertEqual(s["gbbs_stations_total"], 8)
        self.assertEqual(s["gbbs_short_name_present"], 7)
        self.assertEqual(s["gbbs_short_name_missing"], 1)
        self.assertEqual(s["gbbs_duplicate_short_names_count"], 1)
        self.assertEqual(s["gbbs_duplicate_short_names"], {"D": 2})
        self.assertEqual(s["gbbs_invalid_coordinate_stations_count"], 1)
        self.assertFalse(s["phase1a_matches_consistent"])
        self.assertEqual(s["phase1a_only_matched"], ["D", "E", "G"])
        self.assertEqual(s["phase1a_newly_matched"], [])
        self.assertEqual(s["provenance"], PROVENANCE)

    def test_provenance_must_be_consistent(self) -> None:
        metadata = metadata_frame(
            [
                {"station_id": "live-a", "short_name": "A", "name": "A", "lat": 37.77, "lon": -122.41}
            ]
        )
        metadata.loc[0, "retrieved_at_utc"] = " "
        with self.assertRaises(ValueError):
            viz.metadata_provenance(metadata)
        bad_mapping = mapping_frame([])
        with self.assertRaises(ValueError):
            viz.build_geographic_dataset(bad_mapping, metadata)


@unittest.skipUnless(
    PROCESSED_DIR.is_dir() and SNAPSHOT_PATH.is_file(),
    "Phase 1A processed tables and saved GBFS metadata snapshot are required",
)
class ActualOutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tables = viz.load_processed_tables(PROCESSED_DIR)
        cls.metadata, cls.provenance = viz.load_or_fetch_metadata(SNAPSHOT_PATH)
        cls.geo = viz.build_geographic_dataset(
            cls.tables["station_id_mapping.csv"],
            cls.metadata,
            cls.tables["station_imbalance.csv"],
        )
        cls.figures = viz.build_all_figures(cls.tables, cls.geo)

    def test_processed_tables_and_geography_reconcile(self) -> None:
        self.assertEqual(len(self.tables), 12)
        checks = viz.reconciliation_checks(self.tables) + viz.geographic_checks(self.geo)
        failed = [(name, detail) for name, passed, detail in checks if not passed]
        self.assertEqual(failed, [])
        self.assertGreaterEqual(len(checks), 60)

        tampered = {name: frame.copy() for name, frame in self.tables.items()}
        tampered["daily_trip_counts.csv"].loc[0, "trips"] += 1
        tampered_checks = viz.reconciliation_checks(tampered)
        self.assertFalse(all(passed for _, passed, _ in tampered_checks))

    def test_geographic_coverage_and_coordinates(self) -> None:
        summary = self.geo.summary
        mapped = self.geo.mapped
        excluded = self.geo.excluded
        self.assertEqual(summary["mapped_stations"], 633)
        self.assertEqual(summary["excluded_stations"], 37)
        self.assertEqual(summary["historical_stations_total"], 670)
        self.assertEqual(summary["mapped_pct_of_stations"], 94.48)
        self.assertEqual(summary["plotted_departure_legs"], 394_824)
        self.assertEqual(summary["plotted_arrival_legs"], 390_716)
        self.assertEqual(summary["plotted_total_legs"], 785_540)
        self.assertEqual(summary["covered_departure_pct"], 99.01)
        self.assertEqual(summary["covered_arrival_pct"], 98.95)
        self.assertEqual(summary["covered_total_pct"], 98.98)
        self.assertEqual(summary["excluded_total_legs"], 8_060)
        self.assertEqual(summary["excluded_departure_legs"], 3_932)
        self.assertEqual(summary["excluded_arrival_legs"], 4_128)
        self.assertEqual(summary["excluded_virtual_ids"], 29)
        self.assertEqual(summary["excluded_virtual_legs"], 3_883)
        self.assertEqual(summary["excluded_other_ids"], 8)
        self.assertEqual(summary["excluded_other_legs"], 4_177)
        self.assertTrue(summary["phase1a_matches_consistent"])
        self.assertEqual(summary["gbbs_stations_total"], 661)
        self.assertEqual(summary["gbbs_short_name_present"], 634)
        self.assertEqual(summary["gbbs_short_name_missing"], 27)
        self.assertEqual(summary["gbbs_invalid_coordinate_stations_count"], 0)
        self.assertEqual(len(mapped), 633)
        self.assertEqual(len(excluded), 37)
        self.assertTrue(mapped["gbbs_lat"].between(37.0, 39.0).all())
        self.assertTrue(mapped["gbbs_lon"].between(-123.0, -121.0).all())
        self.assertTrue(mapped["gbbs_lat"].notna().all())
        self.assertTrue(mapped["gbbs_lon"].notna().all())
        self.assertEqual(
            set(mapped["station_id"]) | set(excluded["station_id"]),
            set(self.tables["station_id_mapping.csv"]["station_id"]),
        )
        self.assertFalse(set(mapped["station_id"]) & set(excluded["station_id"]))
        self.assertIn("SF-D29", set(excluded["station_id"]))
        self.assertIn("SF-O22", set(excluded["station_id"]))
        self.assertTrue(excluded["exclusion_reason"].str.strip().ne("").all())
        self.assertTrue(self.provenance["retrieved_at_utc"].endswith("Z"))
        self.assertIn("station_information", self.provenance["info_url"])

    def test_figures_match_actual_processed_tables(self) -> None:
        tables = self.tables
        figures = self.figures
        self.assertEqual(set(figures), set(viz.FIGURE_FILENAMES))

        daily = figures["daily_trip_volume.html"]
        bar = daily.data[0]
        self.assertEqual(bar.type, "bar")
        self.assertEqual(len(bar.x), 30)
        self.assertEqual(int(round(sum(bar.y))), 469_832)
        self.assertEqual(max(bar.y), 23_424)
        self.assertEqual(min(bar.y), 5_450)
        daily_text = " ".join(a.text for a in daily.layout.annotations if a.text)
        self.assertIn("23,424", daily_text)
        self.assertIn("5,450", daily_text)
        self.assertIn("Daily Trip Volume", daily.layout.title.text)

        hourly = figures["hourly_arrivals_departures.html"]
        self.assertEqual([trace.name for trace in hourly.data], ["Departures", "Arrivals"])
        for trace in hourly.data:
            self.assertEqual(len(trace.x), 24)
            self.assertEqual(list(trace.x), list(range(24)))
        self.assertEqual(int(round(sum(hourly.data[0].y))), 469_832)
        self.assertEqual(int(round(sum(hourly.data[1].y))), 469_832)
        self.assertEqual(max(hourly.data[0].y), 46_799)
        self.assertEqual(max(hourly.data[1].y), 47_892)
        self.assertIn("Hourly Departures and Arrivals", hourly.layout.title.text)

        heat = figures["weekday_hour_heatmap.html"].data[0]
        self.assertEqual(heat.type, "heatmap")
        self.assertEqual(len(heat.z), 7)
        self.assertEqual(len(heat.z[0]), 24)
        self.assertEqual(int(round(sum(sum(row) for row in heat.z))), 469_832)
        self.assertEqual(tuple(heat.y), tuple(viz.WEEKDAYS))
        self.assertEqual(max(max(row) for row in heat.z), 10_208)
        self.assertEqual(
            figures["weekday_hour_heatmap.html"].layout.yaxis.autorange,
            "reversed",
        )

        comparison = figures["weekday_vs_weekend.html"]
        self.assertEqual([trace.type for trace in comparison.data], ["scatter", "scatter", "bar", "bar"])
        line_sums = [sum(trace.y) for trace in comparison.data if trace.type == "scatter"]
        bar_sums = [sum(trace.y) for trace in comparison.data if trace.type == "bar"]
        self.assertAlmostEqual(line_sums[0], 347_416 / 21, places=1)
        self.assertAlmostEqual(line_sums[1], 122_416 / 9, places=1)
        self.assertAlmostEqual(bar_sums[0], 100.0, places=1)
        self.assertAlmostEqual(bar_sums[1], 100.0, places=1)
        self.assertIn("Morning", str(comparison.data[2].x[0]))
        self.assertIn("Midday", str(comparison.data[2].x[1]))
        self.assertIn("Evening", str(comparison.data[2].x[2]))
        self.assertIn("Other", str(comparison.data[2].x[3]))

        for metric, filename in (
            ("departures", "top_departure_stations.html"),
            ("arrivals", "top_arrival_stations.html"),
        ):
            station_key = "station_departures.csv" if metric == "departures" else "station_arrivals.csv"
            source = tables[station_key].sort_values("rank", kind="mergesort").head(20)
            trace = figures[filename].data[0]
            self.assertEqual(trace.type, "bar")
            self.assertEqual(trace.orientation, "h")
            self.assertEqual(len(trace.y), 20)
            self.assertEqual(list(trace.x), source[metric].tolist()[::-1])
            self.assertTrue(trace.y[-1].startswith("1. "))
            self.assertTrue(trace.y[0].startswith("20. "))
            self.assertIn("San Francisco Caltrain Station - Townsend St", trace.y[-1])
            self.assertIn("Station ID: SF-J29", trace.hovertext[-1])
            self.assertEqual(max(trace.x), 4_388 if metric == "departures" else 4_707)

        geo_fig = figures["geographic_station_demand.html"]
        self.assertEqual(len(geo_fig.data), 2)
        dep_trace, arr_trace = geo_fig.data
        self.assertEqual([dep_trace.name, arr_trace.name], ["Departures", "Arrivals"])
        self.assertEqual([dep_trace.type, arr_trace.type], ["scattermap", "scattermap"])
        self.assertEqual([bool(dep_trace.visible), bool(arr_trace.visible)], [True, False])
        for trace in (dep_trace, arr_trace):
            self.assertEqual(len(trace.lat), 633)
            self.assertEqual(len(trace.lon), 633)
            self.assertEqual(len(trace.text), 633)
            self.assertTrue(all(37.0 <= value <= 39.0 for value in trace.lat))
            self.assertTrue(all(-123.0 <= value <= -121.0 for value in trace.lon))
            self.assertTrue(all("Historical station ID:" in text for text in trace.text))
            self.assertTrue(all("GBFS station_id:" in text for text in trace.text))
        self.assertEqual(list(dep_trace.lat), list(arr_trace.lat))
        self.assertEqual(list(dep_trace.lon), list(arr_trace.lon))
        self.assertEqual(int(round(sum(dep_trace.marker.color))), 394_824)
        self.assertEqual(int(round(sum(arr_trace.marker.color))), 390_716)
        self.assertEqual(dep_trace.marker.cmax, 4_388)
        self.assertEqual(arr_trace.marker.cmax, 4_707)
        self.assertGreater(max(dep_trace.marker.size), 20)
        self.assertGreater(max(arr_trace.marker.size), 20)
        self.assertTrue(any("Historical station ID: SF-J29" in text for text in dep_trace.text))
        self.assertEqual(geo_fig.layout.map.style, "open-street-map")
        self.assertTrue(1.0 <= geo_fig.layout.map.zoom <= 14.0)
        buttons = geo_fig.layout.updatemenus[0].buttons
        self.assertEqual([button.label for button in buttons], ["Show departures", "Show arrivals"])

    def test_cli_writes_seven_self_contained_reproducible_html_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first_dir = Path(tmp) / "figures-1"
            second_dir = Path(tmp) / "figures-2"
            args_a = [
                "--processed-dir",
                str(PROCESSED_DIR),
                "--figures-dir",
                str(first_dir),
                "--metadata",
                str(SNAPSHOT_PATH),
            ]
            args_b = [
                "--processed-dir",
                str(PROCESSED_DIR),
                "--figures-dir",
                str(second_dir),
                "--metadata",
                str(SNAPSHOT_PATH),
            ]
            capture = io.StringIO()
            with contextlib.redirect_stdout(capture):
                rc_a = viz.main(args_a)
                rc_b = viz.main(args_b)
            self.assertEqual((rc_a, rc_b), (0, 0))
            self.assertIn("Wrote 7 interactive HTML files", capture.getvalue())
            names_a = sorted(path.name for path in first_dir.iterdir())
            names_b = sorted(path.name for path in second_dir.iterdir())
            self.assertEqual(names_a, sorted(viz.FIGURE_FILENAMES))
            self.assertEqual(names_b, names_a)
            for name in viz.FIGURE_FILENAMES:
                text_a = (first_dir / name).read_text(encoding="utf-8")
                text_b = (second_dir / name).read_text(encoding="utf-8")
                self.assertEqual(text_a, text_b)
                self.assertIn("Plotly.newPlot", text_a)
                self.assertGreater(len(text_a), 1_000_000)
            daily_html = (first_dir / "daily_trip_volume.html").read_text(encoding="utf-8")
            self.assertIn("2026-11-04", daily_html)
            self.assertIn("23,424", daily_html)
            top_html = (first_dir / "top_departure_stations.html").read_text(encoding="utf-8")
            self.assertIn("SF-J29", top_html)
            self.assertIn("4,388", top_html)
            geo_html = (first_dir / "geographic_station_demand.html").read_text(encoding="utf-8")
            self.assertIn("Show arrivals", geo_html)
            self.assertIn("SF-D29", geo_html)
            self.assertIn(viz._display_utc(self.provenance["retrieved_at_utc"]), geo_html)
            self.assertIn(self.provenance["info_url"], geo_html)
            self.assertEqual(geo_html.count("No exact GBFS short_name match"), 37)

    @unittest.skipUnless(FIGURES_DIR.is_dir(), "Generated reports/figures directory is required")
    def test_default_figure_directory_has_all_seven_html_files(self) -> None:
        names = sorted(path.name for path in FIGURES_DIR.iterdir() if path.is_file())
        self.assertEqual(names, sorted(viz.FIGURE_FILENAMES))
        for name in viz.FIGURE_FILENAMES:
            path = FIGURES_DIR / name
            self.assertGreater(path.stat().st_size, 1_000_000)
            text = path.read_text(encoding="utf-8")
            self.assertIn("Plotly.newPlot", text)


if __name__ == "__main__":
    unittest.main()
