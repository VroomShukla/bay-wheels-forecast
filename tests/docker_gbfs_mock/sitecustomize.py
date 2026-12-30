"""Test-only GBFS HTTP mock loaded through PYTHONPATH inside Docker.

This module does nothing unless GBFS_MOCK_FIXTURES is set. When active, it
replaces urllib.request.urlopen with local fixture responses and blocks every
other URL, so the real collector CLI makes no live network requests.

Optional failure injection:
- GBFS_MOCK_FAIL_FEED: discovery, station_information, or station_status
  (the .json suffix is also accepted).
- GBFS_MOCK_FAIL_HTTP_STATUS: HTTP status to raise for that feed (default 503).
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

_FIXTURES_ENV = os.environ.get("GBFS_MOCK_FIXTURES")
if _FIXTURES_ENV:
    _FIXTURE_DIR = Path(_FIXTURES_ENV)
    _LOG_PATH = Path(os.environ["GBFS_MOCK_REQUEST_LOG"])
    _SERVED_DIR = Path(os.environ["GBFS_MOCK_SERVED_DIR"])
    _REBASE_TIMESTAMPS = os.environ.get("GBFS_MOCK_REBASE_TIMESTAMPS", "1") != "0"
    _FILES = {
        "https://gbfs.lyft.com/gbfs/2.3/bay/gbfs.json": "discovery.json",
        "https://example.test/en/station_information.json": "station_information.json",
        "https://example.test/en/station_status.json": "station_status.json",
    }
    _FAIL_FEED = os.environ.get("GBFS_MOCK_FAIL_FEED", "").strip()
    _FAIL_HTTP_STATUS = int(os.environ.get("GBFS_MOCK_FAIL_HTTP_STATUS", "503"))
    _FAIL_FILENAME = None
    if _FAIL_FEED:
        _ALLOWED_FAIL_FEEDS = set(_FILES.values()) | {
            filename.removesuffix(".json") for filename in _FILES.values()
        }
        if _FAIL_FEED not in _ALLOWED_FAIL_FEEDS:
            raise RuntimeError(f"Unsupported GBFS_MOCK_FAIL_FEED: {_FAIL_FEED}")
        if not 400 <= _FAIL_HTTP_STATUS <= 599:
            raise RuntimeError(
                "GBFS_MOCK_FAIL_HTTP_STATUS must be between 400 and 599: "
                f"{_FAIL_HTTP_STATUS}"
            )
        _FAIL_FILENAME = (
            _FAIL_FEED
            if _FAIL_FEED in _FILES.values()
            else f"{_FAIL_FEED}.json"
        )
    _NOW = int(time.time())

    _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    _SERVED_DIR.mkdir(parents=True, exist_ok=True)

    def _log(message: str) -> None:
        with _LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    def _response_bytes(url: str) -> bytes:
        filename = _FILES[url]
        if not _REBASE_TIMESTAMPS:
            return (_FIXTURE_DIR / filename).read_bytes()
        payload = json.loads((_FIXTURE_DIR / filename).read_text(encoding="utf-8"))
        if filename == "station_status.json":
            old_last_updated = int(payload["last_updated"])
            new_last_updated = _NOW - 20
            shift = new_last_updated - old_last_updated
            payload["last_updated"] = new_last_updated
            for station in payload["data"]["stations"]:
                reported = station.get("last_reported")
                if isinstance(reported, int) and not isinstance(reported, bool):
                    station["last_reported"] = reported + shift
        else:
            payload["last_updated"] = _NOW - 10
        return (
            json.dumps(payload, ensure_ascii=True, indent=2) + "\n"
        ).encode("utf-8")

    class _MockHTTPResponse:
        def __init__(self, body: bytes) -> None:
            self._body = body
            self.status = 200
            self.headers = {"Content-Type": "application/json"}

        def read(self, amount: int | None = None) -> bytes:
            if amount is None:
                return self._body
            return self._body[:amount]

        def getcode(self) -> int:
            return self.status

        def __enter__(self) -> "_MockHTTPResponse":
            return self

        def __exit__(self, exc_type, exc, traceback) -> bool:
            return False

    def _mock_urlopen(url_or_request, *args, **kwargs) -> _MockHTTPResponse:
        if isinstance(url_or_request, urllib.request.Request):
            url = url_or_request.full_url
        else:
            url = str(url_or_request)
        if url not in _FILES:
            _log(f"UNEXPECTED {url}")
            raise urllib.error.URLError(f"mock GBFS blocked unexpected URL: {url}")
        filename = _FILES[url]
        if filename == _FAIL_FILENAME:
            _log(
                f"FAIL {url} status={_FAIL_HTTP_STATUS} filename={filename}"
            )
            raise urllib.error.HTTPError(
                url,
                _FAIL_HTTP_STATUS,
                "Injected mock failure",
                None,
                None,
            )
        body = _response_bytes(url)
        (_SERVED_DIR / filename).write_bytes(body)
        _log(
            f"GET {url} bytes={len(body)} "
            f"sha256={hashlib.sha256(body).hexdigest()}"
        )
        return _MockHTTPResponse(body)

    _log(f"sitecustomize_loaded=1 pid={os.getpid()}")
    urllib.request.urlopen = _mock_urlopen
