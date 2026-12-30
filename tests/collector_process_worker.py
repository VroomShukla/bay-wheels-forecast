"""Subprocess worker used by collector reliability tests (mocked feeds only)."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.gbfs_client import FetchedJSON  # noqa: E402
from scripts import collect_station_snapshot as collector  # noqa: E402

FIXTURES = PROJECT_ROOT / "tests" / "fixtures"
TEST_DISCOVERY_URL = "https://example.test/gbfs.json"


def _load_fixture(name: str) -> dict:
    with (FIXTURES / name).open(encoding="utf-8") as handle:
        return json.load(handle)


def _documents() -> dict[str, FetchedJSON]:
    discovery = _load_fixture("discovery.json")
    info = _load_fixture("station_information.json")
    status = _load_fixture("station_status.json")
    for record in status["data"]["stations"]:
        record.setdefault("num_bikes_disabled", 0)
        record.setdefault("num_docks_disabled", 0)
        record.setdefault("num_ebikes_available", 0)

    def make(url: str, payload: dict) -> FetchedJSON:
        raw = json.dumps(payload, ensure_ascii=True, sort_keys=True).encode("utf-8")
        return FetchedJSON(url=url, payload=payload, raw_bytes=raw, content_type="application/json")

    feeds_by_name = {
        feed["name"]: feed["url"]
        for feed in discovery["data"]["en"]["feeds"]
        if feed.get("name") in ("station_information", "station_status")
    }
    info_url = feeds_by_name["station_information"]
    status_url = feeds_by_name["station_status"]
    return {
        TEST_DISCOVERY_URL: make(TEST_DISCOVERY_URL, discovery),
        info_url: make(info_url, info),
        status_url: make(status_url, status),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("collect", "hold"))
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--raw-dir", type=Path, required=True)
    parser.add_argument("--epoch", type=float, default=1800000010.0)
    parser.add_argument("--delay", type=float, default=0.0)
    parser.add_argument("--marker", type=Path)
    parser.add_argument("--lock-wait-seconds", type=float, default=0.0)
    args = parser.parse_args()

    lock_path = collector.collector_lock_path(args.database)
    if args.mode == "hold":
        with collector.collector_lock(lock_path, wait_seconds=0.0):
            if args.marker is not None:
                args.marker.write_text(str(os.getpid()), encoding="utf-8")
            time.sleep(60)
        return 0

    documents = _documents()
    marker_written = {"done": False}

    def fake_fetch(url: str, label: str, timeout: float = 15.0) -> FetchedJSON:
        if args.delay > 0 and url == TEST_DISCOVERY_URL and not marker_written["done"]:
            marker_written["done"] = True
            if args.marker is not None:
                args.marker.write_text(str(os.getpid()), encoding="utf-8")
            time.sleep(args.delay)
        return documents[url]

    with (
        patch.object(collector, "DISCOVERY_URL", TEST_DISCOVERY_URL),
        patch.object(collector, "fetch_json_with_raw", side_effect=fake_fetch),
        patch.object(collector.time, "time", return_value=args.epoch),
    ):
        return collector.main(
            [
                "--database",
                str(args.database),
                "--raw-dir",
                str(args.raw_dir),
                "--max-attempts",
                "1",
                "--retry-backoff",
                "0",
                "--lock-wait-seconds",
                str(args.lock_wait_seconds),
                "--log-level",
                "ERROR",
            ]
        )


if __name__ == "__main__":
    raise SystemExit(main())
