# Phase 0C — Live Bay Wheels Station Map (Proof of Concept)

**Project:** Bay Wheels Station Availability Forecasting  
**Workspace:** `<project-root>`  
**Checkpoint:** 0C — Build a Live Bay Wheels Station Map  
**Decision:** **Checkpoint 0C passes**  
**Run date:** 2026-12-29 (verification window about 20:16–20:23 UTC; 12:16–12:23 PST)

## 1. What Was Built

A small local Streamlit web application that:

1. Fetches the Bay Wheels GBFS discovery document at runtime.
2. Resolves the English `station_information` and `station_status` URLs from `data.en.feeds`.
3. Fetches both station feeds and validates the HTTP and JSON responses.
4. Parses `data.stations` directly from each station feed.
5. Joins station information and status by `station_id`, keeping IDs as strings.
6. Classifies each station as Active, Stale report, Unavailable, or Incomplete data.
7. Shows summary metrics, feed timestamps, data-quality warnings, an interactive Plotly map, and a full station table.
8. Caches the snapshot for up to the published feed TTL, with a visible **Refresh live data** button.
9. Shows a clear error and **no map, metrics, or old timestamps** when a feed fails.

No forecasting, machine-learning training, scheduled collection, historical feature engineering, operator dashboard, FastAPI, React, or PostgreSQL was added.

### Architecture and Data Flow

```text
Browser
  -> app/streamlit_app.py
       -> load_live_snapshot()  [Streamlit cache, TTL 60 s]
            -> app/gbfs_client.fetch_snapshot()
                 1. fetch_json(DISCOVERY_URL)
                 2. parse_discovery(): use only data.en.feeds
                 3. fetch_json(station_information URL from discovery)
                 4. fetch_json(station_status URL from discovery)
                 5. parse station lists at data.stations
                 6. build_snapshot(): union join on station_id
                    - parse flags as 1/0 (booleans accepted, other values invalid)
                    - keep counts/capacity as reported or None
                    - classify Active / Stale report / Unavailable / Incomplete data
                    - compute summary and feed freshness flags
       -> summary metrics + warnings + feed timestamps
       -> app/chart.build_station_map()
            -> Plotly Scattermap traces on OpenStreetMap tiles
       -> station table expander with every record
```

Only the discovery URL is fixed in code: `https://gbfs.lyft.com/gbfs/2.3/bay/gbfs.json`. The station feed URLs are not hardcoded.

### Files Created

| File | Lines | Size | Purpose |
|---|---:|---:|---|
| `requirements.txt` | 2 | 32 B | Direct dependencies only: `streamlit==1.69.0`, `plotly==7.3.0` |
| `app/__init__.py` | 1 | 71 B | Package marker |
| `app/gbfs_client.py` | 743 | 23,983 B | Fetching, validation, parsing, joining, staleness and quality classification |
| `app/chart.py` | 241 | 8,469 B | Plotly interactive map, hover text, legend, color scale |
| `app/streamlit_app.py` | 333 | 13,067 B | Streamlit page, summary cards, selector, filter, refresh, error handling, table |
| `tests/test_gbfs_client.py` | 390 | 16,049 B | 19 tests for parsing, joining, quality rules, and fetch errors |
| `tests/test_chart.py` | 201 | 8,161 B | 5 tests for map traces, colors, hover content, filters, layout |
| `tests/fixtures/discovery.json` | — | 792 B | Discovery fixture with `fr` before `en` to verify English selection |
| `tests/fixtures/station_information.json` | — | 3,070 B | 12 representative station-information records |
| `tests/fixtures/station_status.json` | — | 2,930 B | 12 representative station-status records |
| `reports/phase0_map_poc.md` | — | this file | Phase 0C documentation |

Temporary verification scripts were removed after use.

### Existing Work Preserved

No existing file was overwritten or deleted. Verified sizes after the work:

| Existing file | Size after Checkpoint 0C | Check |
|---|---:|---|
| `.gitignore` | 199 B | Unchanged |
| `reports/phase0_live_feed_inspection.md` | 22,252 B | Unchanged |
| `reports/phase0_historical_trip_inspection.md` | 36,262 B | Unchanged |
| `scripts/inspect_gbfs.py` | 13,303 B | Unchanged |
| `scripts/inspect_gbfs_details.py` | 7,330 B | Unchanged |
| `scripts/inspect_gbfs_quality.py` | 7,846 B | Unchanged |
| `scripts/inspect_trip_data.py` | 33,988 B | Unchanged |
| `data/raw/202611-baywheels-tripdata.zip` | 23,363,338 B | Preserved |

The workspace is still not a Git repository. No commits or pushes were made. The existing `.gitignore` already ignores `.venv/`, `data/raw/`, and Python caches.

## 2. Dependencies and Environment

- **Python:** 3.11.9 (existing `python` command; `py` launcher was not used).
- **Virtual environment:** `.venv` created in the project folder with `python -m venv .venv`.
- **Direct dependencies (`requirements.txt`):**
  - `streamlit==1.69.0`
  - `plotly==7.3.0`
- **Standard library used directly:** `urllib.request`, `json`, `dataclasses`, `datetime`, `html`, `math`, `unittest`, `unittest.mock`, `time`.
- **Transitive packages:** pip installed Streamlit's and Plotly's dependencies (including pandas 3.1.2, numpy 2.4.6, pyarrow 26.0.1, altair 6.4.0, requests 2.34.2, narwhals 2.31.0). They are not listed in `requirements.txt` because the app does not import them directly. `st.dataframe` uses Streamlit's own pandas dependency internally.

Verification:

```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install --disable-pip-version-check streamlit plotly
.venv/Scripts/python.exe -m pip install --disable-pip-version-check -r requirements.txt
.venv/Scripts/python.exe -m pip check
```

Actual results:

- The initial install completed successfully with `streamlit-1.69.0` and `plotly-7.3.0`.
- Re-running `pip install -r requirements.txt` exited 0; both pinned requirements were already satisfied.
- `pip check` exited 0: `No broken requirements found.`

## 3. How to Activate and Launch (PowerShell)

Run these commands in PowerShell from any folder:

```powershell
Set-Location "<project-root>"
.\.venv\Scripts\Activate.ps1
python -m streamlit run app\streamlit_app.py
```

Streamlit prints the local URL and normally opens the browser automatically. If it does not open, browse to:

```text
http://localhost:8501
```

Press `Ctrl+C` in the PowerShell window to stop the application.

### If PowerShell blocks the activation script

Use a process-only bypass, then activate:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
python -m streamlit run app\streamlit_app.py
```

Or skip activation and call the environment's Python directly:

```powershell
Set-Location "<project-root>"
.\.venv\Scripts\python.exe -m streamlit run app\streamlit_app.py
```

### If the virtual environment must be recreated

```powershell
Set-Location "<project-root>"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app\streamlit_app.py
```

### Run the automated tests

```powershell
Set-Location "<project-root>"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### PowerShell verification actually performed

- Default execution policy allowed `.\.venv\Scripts\Activate.ps1`: `DEFAULT_POLICY_ACTIVATE_OK`.
- After activation, `python --version` reported `Python 3.11.9`, `python -m streamlit --version` reported `Streamlit, version 1.69.0`, and `Get-Command python` resolved to `<project-root>\.venv\Scripts\python.exe`.
- A PowerShell check dot-sourced `.\.venv\Scripts\Activate.ps1` and ran the launch command on port 8502 with headless mode enabled. The health endpoint returned HTTP 200. The test process was then stopped and the temporary check script was removed.

## 4. Data Connection and Data-Quality Rules

### Fetch and validation

- HTTP timeouts: 15 seconds per request.
- Requests use `urllib.request` with a project `User-Agent` and `Accept: application/json`.
- HTTP errors (for example 503), network errors, timeouts, non-2xx statuses, invalid JSON, non-object JSON roots, missing language/feed entries, and malformed station lists raise a readable `GBFSError`.
- Discovery parsing uses only the `en` language block. A missing `en` block, missing `station_information`, missing `station_status`, or invalid URL raises `GBFSError`.
- Station feed parsing expects `data.stations` directly. It does not assume or accept the discovery feed's language-keyed shape.
- Every station record must be an object and must have a non-empty **string** `station_id`. Duplicate IDs within a feed raise `GBFSError` instead of silently dropping records.
- Station IDs are never converted to integers. The fixture tests leading-zero IDs and a 19-digit ID; live IDs were all strings.
- Status flags are parsed strictly: `1` → `True`, `0` → `False`; other values become `None` and make the record incomplete. Live feeds return integer `1`/`0`, not JSON booleans.

### Join

- The join is a union of `station_id` values from both feeds by exact string match.
- Every record is preserved:
  - information-only → Incomplete data; has metadata/coordinates, counts and flags Unknown;
  - status-only → Incomplete data; keeps counts/flags, has no coordinates and is not plotted;
  - matched → merged and classified.
- In the live runs, all 661 information records matched all 661 status records; 0 unmatched and 0 not plotted.

### Classifications

| Map category | Rule | Map marker |
|---|---|---|
| **Active** | Fresh report, `is_installed=1`, `is_renting=1`, `is_returning=1`, valid bike and dock counts, and matching station information | Filled circle, colored by the selected count (`YlGnBu` scale) |
| **Stale report** | `last_reported` is missing/invalid, or the report is more than 5 minutes old relative to fetch time, or its lag behind `station_status.last_updated` is more than 5 minutes | Gray open diamond |
| **Unavailable** | A status record exists and any of `is_installed`, `is_renting`, `is_returning` is `0` | Red `X` |
| **Incomplete data** | A required field is missing/invalid, or an information/status match is missing (and the station is not already Unavailable or Stale) | Orange open square |

Details:

- **Stale threshold:** 300 seconds (`STALE_AFTER_SECONDS` in `app/gbfs_client.py`). The check uses `last_reported` against both the fetch time and the status feed's `last_updated`.
- **Precedence:** If a station has both a stale report and a `0` flag, its map category is **Unavailable**; `is_stale` remains true in hover text and the table. This is why the live UI can show more stale reports in the quality line than gray stale markers in the legend.
- **Feed freshness warning:** Each feed's `last_updated` and `ttl` are compared with the fetch time. If a feed is older than its published TTL, the UI displays a warning but still shows the data with its actual timestamps. During verification the status feed was often about 70–80 seconds old against a 60-second TTL, matching the Phase 0A finding.
- **Summary definitions:**
  - **Total stations retrieved:** unique station IDs in the union join, including unplottable records.
  - **Stations currently renting / returning:** fresh (not stale) status records with `is_installed=1` and the matching `is_renting=1` / `is_returning=1`.
  - **Stations with no available bikes / no available docks:** fresh, available stations (`is_installed`, `is_renting`, `is_returning` all `1`) reporting `0` for that count. Stale stations, unavailable stations, and missing counts are not counted as ordinary zero counts.
- **Missing values:** missing or invalid counts stay `None` and display as `Unknown`; they are never replaced with `0`. Missing or invalid coordinates keep the station in the data and counts but mark it as not plotted. The UI reports the unplotted count and shows every record in the table.
- **Capacity:** `capacity` is kept exactly as reported. It is never recalculated from bikes + docks. The hover label says "Capacity (nominal, as reported)". A live snapshot had 142 stations where capacity did not equal available bikes + available docks; those values were preserved.
- **Coordinates:** latitude must be numeric, finite, and in [-90, 90]; longitude must be numeric, finite, and in [-180, 180]. Live stations were all plottable in the Bay Area.

### Caching and refresh

- `load_live_snapshot` uses `st.cache_data(ttl=60)`.
- The effective cache window is `min(snapshot.cache_ttl_seconds, 60)`, where `snapshot.cache_ttl_seconds` is the smallest positive published TTL among discovery, station information, and station status (60 seconds in live data).
- Reruns from the color selector or filter use the cached snapshot. When the cache expires or its effective window has passed, the app clears the cache and fetches again before rendering.
- **Refresh live data** clears the cache before fetching. If that fetch fails, no cached snapshot is reused and no old data is displayed.

### Feed failure behavior

If discovery, station information, or station status fails:

- The app shows an error: "Could not load the current Bay Wheels feeds. The map is not shown because live data is unavailable. No older data is presented as current."
- The specific error is shown in a code block, followed by a retry instruction.
- No map, summary metrics, feed timestamp block, or station table is rendered.
- The refresh button remains available. A later successful refresh restores the page.

## 5. What the Map Displays

### Header and summary

- Page title: **Bay Wheels Live Station Map**.
- **Refresh live data** button.
- **Feed timestamps (UTC):** station status last updated, station information last updated, discovery last updated, and data fetched time.
- **Feed freshness warning** when any feed is older than its published TTL.
- **Data quality warning** with counts of stale reports, unavailable stations, incomplete stations, and not-plotted stations. It states that no records were removed and that these records are not treated as fresh empty/full stations.
- **Five summary cards:**
  1. Total stations retrieved
  2. Stations currently renting
  3. Stations currently returning
  4. Stations with no available bikes
  5. Stations with no available docks
- Caption with matched/unmatched record counts and the cache window with published TTLs.

### Controls

- **Color active station markers by:** radio selector with **Available bikes** and **Available docks**. Default is Available bikes.
- **Stations shown on the map:** selectbox with:
  - All plottable stations
  - Active only
  - Stale reports only
  - Unavailable only
  - Incomplete data only

### Map and legend

- Plotly `Scattermap` over OpenStreetMap tiles (`open-street-map`); no Mapbox token is required.
- Initial center and zoom fit the visible stations. For all live stations, this frames the Bay Area.
- Scroll zoom is enabled; drag to pan. `uirevision` preserves zoom/pan when only the color metric changes; changing the filter resets the framing to the filtered stations.
- **Active** markers are filled circles on a `YlGnBu` color scale (pale yellow = low, dark blue = high) with a colorbar labeled "Available bikes (active stations)" or "Available docks (active stations)".
- **Stale report** markers are gray open diamonds; **Unavailable** markers are red `X`; **Incomplete data** markers are orange open squares.
- The Plotly legend shows each marker group with its plotted count, for example `Active (n=625)`, `Stale report (n=29)`, `Unavailable (n=7)`.
- Hovering an active marker shows the station name, station ID, map status, available bikes, available docks, renting (Yes/No/Unknown), returning, installed, nominal capacity as reported, last reported time, report age at fetch, whether the report is stale, and any data notes. Hover text for stale/unavailable/incomplete markers includes the same fields plus the quality flags.

### Station table

The "Station data and data-quality details" expander contains:

- The classification rules and precedence.
- Record counts: information records, status records, matched, information-only, status-only.
- The discovery, station_information, and station_status URLs actually resolved at runtime.
- The full station table with name, string station ID, map status, stale flag, bikes, docks, renting, returning, installed, nominal capacity, last reported UTC, coordinate usability, and data notes. Missing values display as `Unknown`.

## 6. Verification Performed and Actual Results

### 6.1 Automated tests

Command:

```bash
.venv/Scripts/python.exe -m compileall -q app tests
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

Actual result after the final code edits:

- `COMPILE_OK`
- **24 tests ran; all passed; `OK`; exit code 0; 0.555 s.**

Test coverage:

- Discovery selects the `en` feeds even when `fr` appears first.
- Discovery rejects a missing English block or missing station feeds.
- Station parsing reads `data.stations` directly and rejects a language-wrapped shape.
- Non-string, missing, and duplicate station IDs are rejected.
- Union join keeps information-only and status-only records, leading-zero IDs, and 19-digit string IDs.
- Integer flags 1/0 map to booleans; invalid flag value 2 becomes unknown and Incomplete.
- Stale rules use `last_reported`, fetch time, and status feed timestamp; missing `last_reported` is stale.
- Unavailable and stale zero-bike stations are excluded from "no available bikes"; the active empty station is counted.
- Missing bike/dock counts stay `None` and are not counted as zero.
- Missing capacity stays `None`; capacity 19 with bikes 17 + docks 3 stays 19 and is not recomputed.
- Missing coordinates keep the station in counts and mark it not plottable.
- Data-quality category counts and summary counts match the fixture.
- Cache window follows the published TTL.
- HTTP 503/500, timeouts, invalid JSON, and non-2xx statuses produce clear `GBFSError` messages.
- `fetch_snapshot` uses only discovery-resolved URLs; a failure in the last feed propagates and returns no partial snapshot.
- Map traces, valid coordinates, plottable-only filtering, color changes for bikes vs docks, colorbar titles, hover content, marker styles, legend, map style, and zoom/center framing are correct.

### 6.2 Live data client check

At **2026-12-29 20:16:51 UTC**:

- Discovery feed was fetched and resolved to:
  - `https://gbfs.lyft.com/gbfs/2.3/bay/en/station_information.json`
  - `https://gbfs.lyft.com/gbfs/2.3/bay/en/station_status.json`
- `station_information` records: 661; `station_status` records: 661.
- Joined stations: 661; matched: 661; information-only: 0; status-only: 0.
- All station IDs were strings.
- All 661 stations had valid, plottable Bay Area coordinates; not plotted: 0; out-of-Bay coordinates: 0.
- Categories: Active 623, Stale report 31, Unavailable 7, Incomplete data 0.
- Stale reports overall: 37 (including 6 that were also Unavailable).
- Renting now: 623; returning now: 623; no available bikes: 12; no available docks: 22.
- Feed age: status feed 71.9 s old against TTL 60 s; old data warning shown by the app.
- Capacity mismatches preserved: 142 stations had `capacity != bikes + docks`.

Live counts moved slightly between fetches (for example, 625–627 renting/returning and 28–33 stale-category stations) as station reports crossed the 5-minute threshold. This is expected for live feeds.

### 6.3 Streamlit app test-runner checks

Using Streamlit's `AppTest` against the real app and live feeds:

- Initial load: no exceptions; 661 total, 626 renting, 626 returning, 12 with no bikes, 22 with no docks; one Plotly chart; 626 Active, 28 Stale report, 7 Unavailable; 661 plotted coordinates.
- **Color selector:** switching from Available bikes to Available docks changed the colorbar title to "Available docks (active stations)". The "Data fetched" timestamp stayed `2026-12-29 20:18:38 UTC`, proving the rerun used the cache instead of fetching again.
- **Stale filter:** choosing "Stale reports only" produced only the `Stale report (n=28)` trace; all hover texts included `Stale report: Yes`; the figure's `uirevision` changed to the stale-filter value.
- **Active filter:** choosing "Active only" produced only the `Active (n=626)` trace.
- **Refresh:** after waiting, clicking **Refresh live data** changed the fetched timestamp from `2026-12-29 20:18:38 UTC` to `2026-12-29 20:18:45 UTC` while keeping 5 metrics and 3 traces.
- **Simulated station_status failure:** patched `fetch_snapshot` to raise `GBFSError("simulated station_status outage for test")` and clicked refresh. Actual result:
  - error banner: "Could not load the current Bay Wheels feeds. The map is not shown because live data is unavailable. No older data is presented as current."
  - error detail: `simulated station_status outage for test`
  - Plotly charts on page: **0**; metrics on page: **0**
  - no old feed-timestamp block and no old cache-window caption
- **Recovery:** the next refresh succeeded, restored 3 traces and 5 metrics, and showed fetched time `2026-12-29 20:18:46 UTC`.

After the final code edits, a fresh AppTest load at about 20:21:58 UTC showed no exceptions, 661 stations, 627 renting, 627 returning, 12 with no bikes, 22 with no docks, 1 chart, and cache window 60 s.

### 6.4 Local Streamlit server and real browser check

Command used for the local server:

```bash
.venv/Scripts/python.exe -m streamlit run app/streamlit_app.py --server.headless true --server.port 8501 --browser.gatherUsageStats false
```

Actual results:

- `GET http://localhost:8501/_stcore/health` returned HTTP **200** with body `ok`.
- Server log showed Uvicorn listening and the local URL `http://localhost:8501`.
- A headless Chrome browser (driven through the Chrome DevTools Protocol) loaded the page and waited for the data and chart:
  - Document title: `Bay Wheels Live Station Map`.
  - Data fetched: `2026-12-29 20:19:50 UTC`.
  - Metrics shown: **661**, **625**, **625**, **12**, **22** with the five requested labels.
  - Plotly chart present; MapLibre canvas rendered at 1104×632 CSS pixels; WebGL canvases present.
  - Map style: `open-street-map`; **30** OpenStreetMap tile resources loaded from `https://tile.openstreetmap.org/...`.
  - Chart traces in the browser: `Active (n=625)` with colorbar "Available bikes (active stations)", `Stale report (n=29)`, `Unavailable (n=7)`; total **661** points.
  - All plotted latitude values were numeric within 37–39; all longitude values were numeric within -123 to -121.
  - Hover text and hover templates were verified in the app test-runner chart spec and unit tests. A screenshot was reviewed to confirm the header, warnings, metrics, selector, filter, legend, colorbar, map tiles, and station markers were visible.
  - Clicking the visible **Available docks** radio in the real browser changed the colorbar title to "Available docks (active stations)".
- Feed warning during this load: status feed 70 s old and discovery feed 71 s old at fetch against 60 s TTL; both were shown clearly. Station information was fresh (10 s old).
- After verification, the server process was stopped; `/_stcore/health` then returned connection failure (`000`).

### 6.5 What failed or was not observed live

- No application defects were found in the final checks. The app launched, fetched, joined, rendered, filtered, refreshed, and failed closed as intended.
- The first direct headless `chrome --screenshot` attempt captured Streamlit's loading skeleton before the WebSocket-delivered page arrived. This was a test-method issue; using the DevTools Protocol to wait for `.js-plotly-plot`, metric cards, and the MapLibre canvas produced the real rendered page.
- Two temporary verification-script assertions were wrong (AppTest metric values are strings; the detailed error is in a Streamlit code block rather than the error banner list). They were fixed; the temporary scripts were removed. These were not application failures.
- An actual live GBFS outage was not encountered. Feed failure behavior was verified with mocked HTTP errors/timeouts and an injected `station_status` failure in the running app.
- Real mouse hover, drag-pan, and wheel-zoom gestures were not automated in the browser. The map is a Plotly MapLibre scattermap with `scrollZoom` enabled. Hover text was verified in the app test-runner chart data and unit tests; selector changes were verified in the app test runner and by clicking the selector in the real browser.

## 7. Known Limitations

1. **Snapshot only:** the app shows the current feed snapshot; there is no history, forecasting, model, or scheduled collector.
2. **Live feed lag:** the status feed can be older than its 60-second TTL. The UI warns about this and shows feed timestamps; station reports older than 5 minutes are marked stale. Data can still change within the feed's own update lag.
3. **Cache window:** interaction reruns reuse data for up to 60 seconds (or the published TTL if smaller). New data appears after cache expiry or after **Refresh live data**. Clearing the cache is app-wide, which is fine for this local single-user proof of concept but would affect all sessions in a shared deployment.
4. **Fixed stale threshold:** 300 seconds is a constant, not adjustable in the UI. "Stale" means old data, not necessarily closed; unavailable flags are tracked separately.
5. **Unavailable + stale precedence:** a stale station with a `0` flag is mapped as Unavailable, not as a gray stale marker. Its stale state remains visible in hover text and the table, and the quality line counts it in "stale station reports"; the legend count for gray stale markers therefore can be lower.
6. **Clock dependency:** feed freshness and report ages compare server epoch timestamps with the local machine clock. A large local clock error would skew ages and freshness warnings.
7. **External internet dependencies:** live JSON feeds, Plotly's map rendering assets, and OpenStreetMap tiles require internet access. The map is not usable offline. OpenStreetMap tile usage is acceptable for this small proof of concept; a production app would need an appropriate tile provider or caching plan.
8. **Missing-data paths fixture-tested only:** the live feeds had no missing coordinates, missing counts, unmatched records, or incomplete flags during these runs. Those paths were verified with representative fixtures and unit tests.
9. **Browser scope:** tested on Windows with Chrome at a 1440×1400 viewport. Other browsers, mobile layouts, and accessibility tooling were not tested.
10. **English feeds only:** only the `en` block is used. The `fr` and `es` feeds discovered in Phase 0A are not used.
11. **No persistence or authentication:** this is a local proof of concept, not an operator dashboard.

## 8. Scope Check and Checkpoint Decision

Scope restrictions respected:

- No machine-learning training, forecasting, historical feature engineering, scheduled snapshot collector, operator dashboard, FastAPI, React, or PostgreSQL.
- No changes to Phase 0A/0B scripts, reports, `.gitignore`, or the raw historical ZIP.
- No commits or pushes (workspace is not a Git repository).

### Acceptance criteria

| # | Criterion | Result |
|---|---|---|
| 1 | The application launches locally | **Pass** — Streamlit health 200; PowerShell launch verified on Windows |
| 2 | Retrieves live feeds through GBFS discovery | **Pass** — discovery fetched; English URLs resolved at runtime; both station feeds fetched |
| 3 | Correctly joins station information and status | **Pass** — 661/661 matched live; union-join fixtures preserve unmatched and string IDs |
| 4 | Displays stations on an interactive map | **Pass** — MapLibre/Plotly map rendered in Chrome with OSM tiles and 661 station points |
| 5 | Station bike and dock counts are visible | **Pass** — summary metrics, hover text, colorbar, and table show counts |
| 6 | Stale and unavailable stations are distinguishable | **Pass** — separate traces, markers, legend, filters, hover, table, and quality counts |
| 7 | Handles feed failures without misleading information | **Pass** — injected feed failure produced an error with no map, metrics, or old timestamps; recovery worked |
| 8 | Run instructions work on Windows | **Pass** — default-policy PowerShell activation succeeded; activated launch command returned HTTP 200 |

**Checkpoint 0C passes.** Work stops here as requested. No Phase 1 work has started.
