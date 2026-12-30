# Phase 2A — Live Station Inventory Collector

**Project:** Bay Wheels Station Availability Forecasting  
**Checkpoint:** 2A — Build the Live Station Inventory Collector  
**Collector:** [`scripts/collect_station_snapshot.py`](../scripts/collect_station_snapshot.py)  
**Database:** `data/processed/station_inventory.sqlite`  
**Raw snapshots:** `data/raw/gbfs_snapshots/`  
**Run date:** 2026-12-29 (UTC)  
**Status:** **Checkpoint 2A passes.** Work stops at 2A.

> **Scope:** This is a manual, one-shot collector. It does not schedule itself, deploy to the cloud, train a model, build labels, add forecasting features, or replace SQLite with PostgreSQL. Existing Phase 0, 1A, and 1B work was preserved.

---

## 1. What Was Built

- A manual GBFS station-inventory collector at `scripts/collect_station_snapshot.py`.
- A SQLite database with two related tables: `snapshots` and `station_observations`.
- Transactional snapshot writes with in-transaction validation and post-commit reopen verification.
- Exact raw JSON preservation for each successful collection.
- Schema-version checks, foreign keys, primary keys, unique snapshot/station protection, CHECK constraints, and indexes.
- Retry handling with HTTP timeouts, clear errors, and logging.
- 18 new mocked tests in `tests/test_collect_station_snapshot.py`.
- Two successful live collection runs, 94 seconds apart.

### Files created or changed

| File | Status | Notes |
|---|---|---|
| `scripts/collect_station_snapshot.py` | **Created** | Full collector, schema management, validation, summary, CLI |
| `tests/test_collect_station_snapshot.py` | **Created** | 18 mocked tests; no live network dependency |
| `app/gbfs_client.py` | **Modified** | Added raw-bytes fetch helper and extra status fields; existing API kept compatible |
| `data/processed/station_inventory.sqlite` | **Created** | SQLite database, schema version 1, 356,352 bytes after two runs |
| `data/raw/gbfs_snapshots/*.json` | **Created** | Six raw JSON files: three feeds × two snapshots |
| `reports/phase2_collector.md` | **Created** | This report |
| `.gitignore` | Unchanged | Existing `data/raw/` and `data/processed/` rules already exclude the raw snapshots and SQLite database |
| `requirements.txt` | Unchanged | No new packages; Python built-in `sqlite3` is used |
| Phase 0 / Phase 1A / Phase 1B scripts and reports | Unchanged | No Phase 1A processed CSVs or reports were modified |

### Change to `app/gbfs_client.py`

- Added `FetchedJSON` and `fetch_json_with_raw(url, label, timeout)`. It returns the validated payload, the original response bytes, URL, and content type. `fetch_json()` now delegates to it and still returns `payload`.
- Added three fields to `StationView`: `num_bikes_disabled`, `num_docks_disabled`, and `num_ebikes_available`. They are parsed from `station_status` when present and remain `None` when absent.
- Existing parsing, join, classification, chart, and app behavior is unchanged. The 24 existing GBFS client and chart tests still pass.

---

## 2. Live GBFS Schema Check Before Implementation

Checked live on **2026-12-29T21:43:01Z** before writing the collector:

| Check | Observed result |
|---|---|
| GBFS version | **2.3** for discovery, station_information, and station_status |
| Discovery URL | `https://gbfs.lyft.com/gbfs/2.3/bay/gbfs.json` |
| Discovered `station_information` URL | `https://gbfs.lyft.com/gbfs/2.3/bay/en/station_information.json` |
| Discovered `station_status` URL | `https://gbfs.lyft.com/gbfs/2.3/bay/en/station_status.json` |
| Feed shape | `data.stations` directly for both station feeds; no language wrapper |
| Station counts | 661 in `station_information`; 661 in `station_status` |
| Matching IDs | 661 matched; 0 information-only; 0 status-only |
| Station ID type | All 661 strings in each feed; 0 duplicate IDs in either feed |
| Information fields | `station_id`, `name`, `short_name`, `lat`, `lon`, `capacity`; 661 present for required fields; `short_name` present on 634, absent on 27 virtual stations |
| Status fields | All 661 records had `station_id`, `is_installed`, `is_renting`, `is_returning`, `last_reported`, `num_bikes_available`, `num_bikes_disabled`, `num_docks_available`, `num_docks_disabled`, `num_ebikes_available` |
| Status flags | Integer `1`/`0` only; `is_installed` all 1; `is_renting` and `is_returning` 657 ones and 4 zeros |
| Coordinates | 0 invalid; latitude 37.309014–37.885341; longitude −122.511208 to −121.863649 |
| Status feed freshness | Feed `last_updated` was 81.5 s before check time against TTL 60 s |
| Stale station reports | 34 reports older than 300 s at check time |

The status feed lag against its 60 s TTL was also seen repeatedly in Phase 0A. The collector records real feed timestamps and staleness flags. It does not hide or relabel stale data as fresh.

---

## 3. Database Architecture

### Storage design

- **Engine:** SQLite via Python built-in `sqlite3` (SQLite 3.45.1 in this environment).
- **File:** `data/processed/station_inventory.sqlite`.
- **Schema version:** `PRAGMA user_version = 1`.
- **Foreign keys:** enabled on every collector connection with `PRAGMA foreign_keys = ON`.
- **Busy timeout:** 30,000 ms.
- **Write pattern:** one explicit `BEGIN IMMEDIATE ... COMMIT` transaction per snapshot. A failure rolls back both metadata and observations, and removes the raw JSON files written for that failed attempt.
- **Snapshot IDs:** integer primary key, auto-incrementing.
- **Station ID storage:** declared `TEXT` in both schema checks and SQLite type checks. Values are never converted to numbers.
- **Indexes:**
  - `idx_snapshots_collected_at` on `snapshots(collected_at_utc)` for time selection.
  - `idx_station_observations_station_id` on `station_observations(station_id, snapshot_id)` for station history queries.
- **Duplicate protection:**
  - Each feed parser rejects duplicate `station_id` values inside a feed.
  - The join uses unique station IDs and checks for duplicates again.
  - `PRIMARY KEY (snapshot_id, station_id)` blocks duplicate observations within a snapshot at the database level.
- **Raw JSON:** the exact response bytes are saved before the database transaction. The snapshot row stores portable paths to those three files. Failed saves remove the newly written raw files.

### Table `snapshots` (31 columns)

| Column | Type | Meaning / constraint |
|---|---|---|
| `snapshot_id` | INTEGER | Primary key, auto-increment |
| `collected_at_utc` | TEXT NOT NULL | Collection timestamp, normalized UTC ISO-8601 (`Z`) |
| `discovery_url` | TEXT NOT NULL | Discovery document URL used |
| `info_url` | TEXT NOT NULL | Discovered `station_information` URL |
| `status_url` | TEXT NOT NULL | Discovered `station_status` URL |
| `discovery_version` | TEXT | Discovery feed version (2.3 in live runs) |
| `info_version` | TEXT | `station_information` version (2.3) |
| `status_version` | TEXT | `station_status` version (2.3) |
| `discovery_last_updated_utc` | TEXT NOT NULL | Discovery feed `last_updated`, UTC ISO-8601 |
| `info_last_updated_utc` | TEXT NOT NULL | Station-information feed timestamp, UTC ISO-8601 |
| `status_last_updated_utc` | TEXT NOT NULL | Station-status feed timestamp, UTC ISO-8601 |
| `discovery_ttl_seconds` | REAL | Discovery TTL, if published |
| `info_ttl_seconds` | REAL | Information TTL, if published |
| `status_ttl_seconds` | REAL | Status TTL, if published |
| `info_records_received` | INTEGER NOT NULL | Records in `station_information` |
| `status_records_received` | INTEGER NOT NULL | Records in `station_status` |
| `stations_received` | INTEGER NOT NULL | Unique station IDs in the joined snapshot |
| `matched_count` | INTEGER NOT NULL | Stations present in both feeds |
| `info_only_count` | INTEGER NOT NULL | Stations missing status |
| `status_only_count` | INTEGER NOT NULL | Stations missing information |
| `invalid_coordinate_count` | INTEGER NOT NULL | Rows with `coordinates_valid = 0` |
| `missing_status_count` | INTEGER NOT NULL | Equals `info_only_count`; explicit missing-status count |
| `missing_information_count` | INTEGER NOT NULL | Equals `status_only_count`; explicit missing-information count |
| `stale_report_count` | INTEGER NOT NULL | Rows with `is_stale_report = 1` |
| `stale_after_seconds` | INTEGER NOT NULL | Staleness threshold used (300 s) |
| `status_feed_age_seconds` | REAL | `collected_at_epoch − status_last_updated_epoch` |
| `status_feed_is_stale` | INTEGER | `1` if status feed age exceeds published TTL; `0` if not; `NULL` if TTL unknown |
| `raw_discovery_path` | TEXT NOT NULL | Path to saved raw discovery JSON |
| `raw_info_path` | TEXT NOT NULL | Path to saved raw station-information JSON |
| `raw_status_path` | TEXT NOT NULL | Path to saved raw station-status JSON |
| `observations_stored` | INTEGER NOT NULL | Successfully stored observation rows |

All count columns have `CHECK (... >= 0)`. `status_feed_is_stale` is `NULL`/`0`/`1`. `stale_after_seconds > 0`.

### Table `station_observations` (22 columns)

| Column | Type | Meaning / constraint |
|---|---|---|
| `snapshot_id` | INTEGER NOT NULL | Part of composite PK; FK to `snapshots(snapshot_id)` with `ON DELETE CASCADE` |
| `station_id` | TEXT NOT NULL | Exact string station ID; part of composite PK |
| `station_name` | TEXT | Historical/current station name; `NULL` if no information record |
| `short_name` | TEXT | Optional short code; `NULL` when absent (for example virtual stations) |
| `latitude` | REAL | Valid WGS84 latitude or `NULL`; CHECK −90 to 90 |
| `longitude` | REAL | Valid WGS84 longitude or `NULL`; CHECK −180 to 180 |
| `nominal_capacity` | INTEGER | Nominal capacity as reported, or `NULL`; CHECK ≥ 0; never recalculated |
| `available_bikes` | INTEGER | `num_bikes_available`, or `NULL` if missing/invalid |
| `available_docks` | INTEGER | `num_docks_available`, or `NULL` if missing/invalid |
| `disabled_bikes` | INTEGER | `num_bikes_disabled`, or `NULL` if missing/invalid |
| `disabled_docks` | INTEGER | `num_docks_disabled`, or `NULL` if missing/invalid |
| `available_ebikes` | INTEGER | `num_ebikes_available`, or `NULL` if missing/invalid |
| `is_installed` | INTEGER | `1` or `0` from integer flag; `NULL` if missing/invalid |
| `is_renting` | INTEGER | `1` or `0` from integer flag; `NULL` if missing/invalid |
| `is_returning` | INTEGER | `1` or `0` from integer flag; `NULL` if missing/invalid |
| `last_reported_utc` | TEXT | Station `last_reported` converted to UTC ISO-8601, or `NULL` |
| `has_information` | INTEGER NOT NULL | `1` if matched to `station_information`; CHECK 0/1 |
| `has_status` | INTEGER NOT NULL | `1` if matched to `station_status`; CHECK 0/1 |
| `coordinates_valid` | INTEGER NOT NULL | `1` only when information exists and both coordinates are valid; CHECK 0/1 |
| `report_age_seconds` | REAL | `collected_at_epoch − last_reported_epoch`, or `NULL` for no status |
| `is_stale_report` | INTEGER | `1` if report is stale or status time missing; `0` if fresh; `NULL` if no status |
| `data_quality_notes` | TEXT | Semicolon-separated notes for missing/invalid fields and unmatched records |

Additional table constraints:

- `station_observations` primary key is `(snapshot_id, station_id)`.
- `coordinates_valid = 1` requires `has_information = 1`, `latitude IS NOT NULL`, and `longitude IS NOT NULL`.
- Rows with `has_status = 0` must have all status fields `NULL`.
- Status flags allow only `NULL`, `0`, or `1`.
- Count columns allow only `NULL` or non-negative integers.

---

## 4. Collector Workflow

1. Parse CLI options and configure logging. Defaults: database `data/processed/station_inventory.sqlite`, raw directory `data/raw/gbfs_snapshots`, timeout 15 s, 3 attempts per feed, initial retry backoff 0.5 s, stale threshold 300 s.
2. Fetch the GBFS discovery document with `fetch_json_with_raw` through `fetch_feed_with_retries`. Log every attempt. Retry `GBFSError` up to `--max-attempts`, with exponential backoff (0.5 s, then 1.0 s by default). Exhausted retries fail the run with a clear error.
3. Parse the English discovery feeds with the existing `parse_discovery()`. Resolve `station_information` and `station_status` URLs at runtime.
4. Fetch `station_information` and `station_status` with the same retry and timeout rules.
5. Validate and join through the existing `build_snapshot()` logic:
   - validates `data.stations`, string `station_id`, and duplicate IDs;
   - joins by exact string `station_id` union;
   - keeps information-only and status-only records;
   - parses integer flags `1`/`0` strictly;
   - parses counts and coordinates; invalid values become `NULL` with notes;
   - records missing stations in both directions.
6. Validate feed-level timestamps. Discovery, information, and status `last_updated` values must be valid Unix epoch numbers. Missing/invalid feed timestamps fail the collection; the collector never invents a timestamp.
7. Normalize every timestamp to UTC ISO-8601 (`YYYY-MM-DDTHH:MM:SSZ`): collection time, three feed timestamps, and each station `last_reported_utc`.
8. Build snapshot metadata and one observation per station. Compute counts: matched, info-only, status-only, invalid coordinates, missing status, missing information, stale reports, status feed age, and status feed staleness.
9. Write the exact raw response bytes to:
   - `data/raw/gbfs_snapshots/<UTC collection stamp>_discovery.json`
   - `..._station_information.json`
   - `..._station_status.json`
   
   The collection stamp format is `YYYY-MM-DDTHH-MM-SSZ` (colons replaced with hyphens for Windows). If a name already exists, a `-02`, `-03`, ... suffix is added.
10. Open SQLite with foreign keys enabled, start `BEGIN IMMEDIATE`, create or verify the schema, insert one `snapshots` row, and insert all observations with one `executemany()`.
11. Run in-transaction validation before commit:
    - snapshot metadata exists and matches expected values;
    - stored row count equals metadata and joined station count;
    - no duplicate station IDs;
    - every `station_id` has SQLite type `text`;
    - all flags are integer `0`/`1` or `NULL`;
    - all counts are non-negative;
    - missing status and missing information counts reconcile;
    - coordinate flags and ranges are valid;
    - timestamps are valid UTC ISO strings;
    - every stored observation column equals the parsed in-memory value;
    - `PRAGMA integrity_check = ok` and `PRAGMA foreign_key_check` returns no rows.
12. Commit. On any failure, roll back the transaction and remove the three raw files from that attempt.
13. Reopen the database, verify the saved snapshot again, print a clear summary, and exit 0. On error, print the error and exit 1.

### Logging and error handling

- `logging` messages show fetch attempts, raw file saves, commits, retries, and failures.
- Log timestamps use the local machine time; database and summary timestamps are UTC.
- Errors are explicit: invalid discovery, malformed station feeds, duplicate IDs, missing/invalid feed timestamps, HTTP/JSON errors after retries, raw file write failures, database failures, and validation failures.
- A failed run leaves no new snapshot rows, no new observation rows, and no new raw files.

---

## 5. Live Collection Results

Two live runs were executed manually on 2026-12-29. They were separated by **94 seconds**.

| Measure | Snapshot 1 | Snapshot 2 |
|---|---:|---:|
| Snapshot ID | **1** | **2** |
| Collected at (UTC) | **2026-12-29T21:58:08Z** | **2026-12-29T21:59:42Z** |
| Discovery feed `last_updated` (UTC) | 2026-12-29T21:56:39Z | 2026-12-29T21:58:39Z |
| `station_information` `last_updated` (UTC) | 2026-12-29T21:57:39Z | 2026-12-29T21:58:40Z |
| `station_status` `last_updated` (UTC) | 2026-12-29T21:56:40Z | 2026-12-29T21:58:40Z |
| Feed versions (discovery / info / status) | 2.3 / 2.3 / 2.3 | 2.3 / 2.3 / 2.3 |
| Published TTLs (discovery / info / status) | 60 / 60 / 60 s | 60 / 60 / 60 s |
| Status feed age at collection | **88.5 s** | **62.3 s** |
| Status feed older than TTL (`status_feed_is_stale`) | **1 (yes)** | **1 (yes)** |
| `station_information` records received | 661 | 661 |
| `station_status` records received | 661 | 661 |
| Unique stations in join | 661 | 661 |
| Observations stored | **661** | **661** |
| Matched stations | 661 | 661 |
| Information-only / missing status | 0 | 0 |
| Status-only / missing information | 0 | 0 |
| Invalid coordinates | 0 | 0 |
| Missing `short_name` (optional) | 27 | 27 |
| Stale station reports older than 300 s | **34** | **34** |
| Installed / renting / returning | 661 / 657 / 657 | 661 / 657 / 657 |
| Total available bikes | **5,958** | **5,962** |
| Total available docks | **8,152** | **8,152** |
| Total available e-bikes | **3,472** | **3,476** |
| Total disabled bikes / disabled docks | 122 / 23 | 122 / 23 |
| Total nominal capacity (as reported) | 14,319 | 14,319 |
| Raw JSON files | 3 | 3 |

### Raw JSON files saved

| Collection | File | Size (bytes) |
|---|---|---:|
| Snapshot 1 | `data/raw/gbfs_snapshots/2026-12-29T21-58-08Z_discovery.json` | 3,589 |
| Snapshot 1 | `data/raw/gbfs_snapshots/2026-12-29T21-58-08Z_station_information.json` | 215,934 |
| Snapshot 1 | `data/raw/gbfs_snapshots/2026-12-29T21-58-08Z_station_status.json` | 283,227 |
| Snapshot 2 | `data/raw/gbfs_snapshots/2026-12-29T21-59-42Z_discovery.json` | 3,589 |
| Snapshot 2 | `data/raw/gbfs_snapshots/2026-12-29T21-59-42Z_station_information.json` | 215,934 |
| Snapshot 2 | `data/raw/gbfs_snapshots/2026-12-29T21-59-42Z_station_status.json` | 283,226 |

- Each raw file parses as valid JSON. The raw discovery, information, and status files contain stations with 0, 661, and 661 records respectively. Their `last_updated` values match the database metadata.
- The database stores relative paths to these files; all six paths resolve to existing files.
- SQLite database SHA-256 after the two runs: `221acff84dcdd3b5bf3a537a3223dbcd49c3cc3946f286eb1eab73138fdd1263` (356,352 bytes).

### Observed changes between the two snapshots

- Both snapshots have **661 unique station IDs**; no station was added or removed between runs.
- Total available bikes increased by **4** (5,958 → 5,962); available e-bikes increased by **4** (3,472 → 3,476); total available docks stayed at 8,152.
- Most stations had no change in the two totals; small ±1 changes were observed (for example, 5th St at Howard St: 3 → 4 bikes and 21 → 20 docks; Parque Ninos Unidos: 22 → 21 bikes and 0 → 1 dock).
- Both snapshots had **657 renting** and **657 returning** stations; the four non-renting/non-returning stations were the same in both runs (45th Ave at Noriega St; 10th St at Empire St; Ellis St at Leavenworth St; VIRTUAL STATION: Pier 1/2 at The Embarcadero).
- The **34 stale reports** per snapshot include virtual stations with very old status records; for example, VIRTUAL STATION: San Francisco Public Library had `last_reported_utc = 2026-09-21T20:12:15Z`. These rows are stored and flagged with `is_stale_report = 1`, not treated as fresh.

---

## 6. Database Validation Results

Checked after both collections by reopening the SQLite database read-only and by the collector's built-in `verify_saved_snapshot()` check.

| Check | Result |
|---|---|
| `PRAGMA integrity_check` | `ok` |
| `PRAGMA foreign_key_check` | No rows (0 violations) |
| `PRAGMA user_version` | 1 |
| Snapshot metadata rows | 2 (IDs 1 and 2) |
| Distinct collection timestamps | 2 (timestamps differ by 94 s) |
| Total observation rows | **1,322** (661 per snapshot) |
| Stored rows per snapshot vs metadata | 661 = `observations_stored` = `stations_received` for both |
| Duplicate station IDs within a snapshot | 0 |
| Station IDs stored as TEXT | All 1,322 rows (`typeof(station_id) = 'text'`) |
| Distinct stations across both snapshots | 661 |
| Status flags stored as SQLite INTEGER | All 1,322 rows × 3 flags (`integer`) |
| Invalid flag values | 0 |
| Missing available bikes / docks / e-bikes / disabled bikes / disabled docks / last_reported | 0 each |
| Missing `short_name` | 54 rows (27 virtual stations × 2 snapshots) |
| Missing status / missing information records | 0 / 0 |
| Invalid coordinates | 0 |
| `status_feed_is_stale` | 1 for both snapshots |
| Stale report rows (`is_stale_report = 1`) | 34 per snapshot; matches `stale_report_count` |
| Raw file paths in metadata | All 6 files exist and match snapshot IDs |
| Timestamps valid UTC ISO-8601 (`Z`) | Yes for metadata, feed timestamps, and all non-null `last_reported_utc` |
| `verify_saved_snapshot()` after each live save | PASS for snapshot 1 and snapshot 2 |

All validation queries were run with a read-only SQLite connection. The collector also performs the same checks inside the save transaction before commit.

---

## 7. Automated Tests and Test Results

### New collector tests

`tests/test_collect_station_snapshot.py` has **18 tests**. They use mocked fixtures and do not use the live network.

Coverage:

- Discovery feed selects the English `station_information` and `station_status` URLs dynamically; invalid discovery fails before other feeds are fetched.
- Raw JSON fetch helper preserves the exact original response bytes.
- Station information and status parsing: names, short names, coordinates, capacity, available bikes/docks, disabled bikes/docks, available e-bikes, status flags, and `last_reported`.
- String station IDs are preserved, including a leading-zero ID and a 19-digit ID.
- Station join keeps information-only and status-only records with `has_information` / `has_status` flags and quality notes.
- Missing optional fields (for example `short_name`, `num_docks_available`, `num_ebikes_available`, capacity, longitude) do not reject the station; they are stored as `NULL` and flagged where appropriate.
- Duplicate `station_id` values inside a feed are rejected; database composite primary key rejects duplicate observations.
- Database transaction behavior: duplicate observation save and simulated validation failure roll back metadata and observations and delete newly written raw files.
- UTC timestamp handling: feed timestamps are required and normalized; missing/invalid feed timestamps fail; `last_reported` is stored as UTC ISO-8601.
- Integer status flags: `1`/`0` are stored as integers; invalid flag `2` becomes `NULL` with a note.
- SQLite schema integrity: tables, column order/types, primary keys, foreign key cascade, indexes, `PRAGMA integrity_check`, `PRAGMA foreign_key_check`, CHECK constraints, missing observation detection.
- Retry behavior with exponential backoff and clear failure after maximum attempts.
- CLI success with mocked feeds writes raw files and database and prints a summary with the stale-feed warning.
- CLI failure returns nonzero and writes no database or raw files.
- Multiple snapshots in the same second get unique raw filenames with a `-02` suffix.
- `.gitignore` excludes `data/raw/` and `data/processed/`.

### Results

- New collector tests: **18 tests ran, all passed** (`OK`, 0.251 s).
- Full test suite command: `.venv/Scripts/python.exe -m unittest discover -s tests -v`
- Full test suite result: **59 tests ran, all passed** (`OK`, 18.313 s, exit 0). This is 41 existing Phase 0/1A/1B tests plus 18 new collector tests.
- The existing GBFS client and chart test modules (24 tests) still pass after the `app/gbfs_client.py` changes.

---

## 8. Errors and Limitations

### Errors and observations during work

- No live collection failed. Both live runs exited 0 and passed validation.
- The live schema was rechecked before implementation and matched the expected GBFS 2.3 structure, with one extra check added: `num_bikes_disabled`, `num_docks_disabled`, and `num_ebikes_available` were confirmed present on all 661 status records and are now stored.
- The upstream `station_status` feed was older than its published 60 s TTL in both live runs (88.5 s and 62.3 s old). This is feed lag, not a collector error. The collector records `status_feed_is_stale = 1`, stores the real feed timestamp, and prints a warning. It does not label the snapshot as fresh.
- During test/query development, two temporary SQL inspection queries used `returning` as a SQL alias, which is a reserved keyword in SQLite. The queries were corrected; this did not affect the collector code or stored data.
- Two earlier test-side issues were corrected before the final run (a metadata key that is added only when saving, and a CLI test that patched a default argument). All 59 tests pass after the corrections.
- The workspace is not a Git repository. No commits or pushes were made.

### Limitations

1. **Manual only:** The collector runs once per command. No scheduler, cloud deployment, daemon, or automatic five-minute loop is configured. Continuous scheduling was intentionally left out for this checkpoint.
2. **Feed lag and stale records:** The status feed can lag beyond its 60 s TTL. Stale station records remain in the database with `is_stale_report = 1`. Reports older than 300 s (and records with missing `last_reported`) are flagged. Consumers must filter or model this staleness explicitly.
3. **Clock dependency:** Feed age and report age use the local machine clock compared with feed epoch timestamps. A large local clock error would change age and staleness values.
4. **Limited schema fields:** The database stores the required inventory fields plus raw JSON. It does not store optional extra fields such as `vehicle_types_available`, scooter counts, `rental_uris`, `is_charging`, `region_id`, or `address`. Those remain available in the raw JSON files. `short_name` is stored as `NULL` for the 27 virtual stations that do not provide it.
5. **Live edge cases not observed:** Both live runs had all 661 stations matched, all coordinates valid, and all required status fields present. Missing information/status, invalid coordinates, duplicate ID handling, and malformed feed paths were verified with mocked tests, not observed live during these two runs.
6. **Single writer:** SQLite allows one writer at a time. The connection uses a 30 s busy timeout, but there is no service-level lock to prevent two collector processes starting at the same time. This should be considered before scheduling.
7. **Retry scope:** Retries cover all `GBFSError` failures up to the configured maximum attempts, including validation errors that are unlikely to resolve on retry. The bound is small (3 attempts by default) and every attempt is logged.
8. **Timezone display:** Log lines use local machine time; database values and the printed summary use UTC. The stored data and summary timestamps are consistently UTC.
9. **No continuous history yet:** Two live snapshots exist in this checkpoint. No forecasting, label creation, feature engineering, or reliability testing over a long schedule has started.

---

## 9. Exact PowerShell Commands to Run the Collector Manually

Open PowerShell in the project folder and run one of the following.

### One live collection with defaults

```powershell
Set-Location "<project-root>"
.\.venv\Scripts\python.exe scripts\collect_station_snapshot.py
```

This writes to `data\processed\station_inventory.sqlite` and `data\raw\gbfs_snapshots\`. It prints the snapshot summary and exits 0 on success.

### One live collection with explicit options

```powershell
Set-Location "<project-root>"
.\.venv\Scripts\python.exe scripts\collect_station_snapshot.py --database data\processed\station_inventory.sqlite --raw-dir data\raw\gbfs_snapshots --timeout 15 --max-attempts 3 --retry-backoff 0.5 --stale-after-seconds 300 --log-level INFO
```

### Run the automated tests

```powershell
Set-Location "<project-root>"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### If the virtual environment must be recreated

```powershell
Set-Location "<project-root>"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\collect_station_snapshot.py
```

No activation script is required when calling `.venv\Scripts\python.exe` directly. Do not schedule this command yet; scheduling is for a later checkpoint.

---

## 10. How to Query the Database

The project does not assume a standalone `sqlite3` command-line tool. Use the project Python environment, which includes `sqlite3` in the standard library.

### Quick snapshot list (PowerShell)

This exact command was run and returned the two live snapshots:

```powershell
Set-Location "<project-root>"
.\.venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect('data/processed/station_inventory.sqlite'); print(c.execute('SELECT snapshot_id, collected_at_utc, observations_stored FROM snapshots ORDER BY snapshot_id').fetchall()); c.close()"
```

Observed output:

```text
[(1, '2026-12-29T21:58:08Z', 661), (2, '2026-12-29T21:59:42Z', 661)]
```

### Per-snapshot station and inventory totals (PowerShell)

```powershell
@'
import sqlite3
conn = sqlite3.connect("data/processed/station_inventory.sqlite")
conn.row_factory = sqlite3.Row
rows = conn.execute("""
    SELECT snapshot_id,
           COUNT(*) AS stations,
           SUM(available_bikes) AS bikes,
           SUM(available_docks) AS docks,
           SUM(available_ebikes) AS ebikes
    FROM station_observations
    GROUP BY snapshot_id
    ORDER BY snapshot_id
""").fetchall()
for row in rows:
    print(dict(row))
conn.close()
'@ | .\.venv\Scripts\python.exe -
```

Observed output:

```text
{'snapshot_id': 1, 'stations': 661, 'bikes': 5958, 'docks': 8152, 'ebikes': 3472}
{'snapshot_id': 2, 'stations': 661, 'bikes': 5962, 'docks': 8152, 'ebikes': 3476}
```

### Useful SQL queries

If you use a SQLite client, these queries read the same database:

```sql
-- All snapshots with freshness and quality counts
SELECT snapshot_id, collected_at_utc, info_records_received, status_records_received,
       observations_stored, matched_count, invalid_coordinate_count,
       stale_report_count, status_feed_age_seconds, status_feed_is_stale
FROM snapshots
ORDER BY snapshot_id;

-- Station history for one station (example: Saint James Park)
SELECT snapshot_id, station_name, available_bikes, available_docks,
       disabled_bikes, disabled_docks, available_ebikes,
       is_installed, is_renting, is_returning,
       last_reported_utc, is_stale_report, data_quality_notes
FROM station_observations
WHERE station_id = 'bae9be55-04d4-4641-9781-3d1c4b6950f1'
ORDER BY snapshot_id;

-- Latest snapshot: stations with the most available bikes
SELECT station_id, station_name, available_bikes, available_docks, available_ebikes
FROM station_observations
WHERE snapshot_id = (SELECT MAX(snapshot_id) FROM snapshots)
ORDER BY available_bikes DESC, station_id
LIMIT 10;

-- Rows from a snapshot that need quality attention
SELECT station_id, station_name, has_information, has_status,
       coordinates_valid, is_stale_report, data_quality_notes
FROM station_observations
WHERE snapshot_id = (SELECT MAX(snapshot_id) FROM snapshots)
  AND (coordinates_valid = 0 OR is_stale_report = 1
       OR has_information = 0 OR has_status = 0);
```

---

## 11. Acceptance Summary

| Requirement | Result |
|---|---|
| Verify current live schema before implementation | Done at 2026-12-29T21:43:01Z; GBFS 2.3, 661 stations in each feed |
| SQLite database at `data/processed/station_inventory.sqlite` | Created; schema version 1 |
| Snapshot metadata and station observations schema | Both tables present with required fields, PKs, FK, CHECK constraints, indexes |
| One observation per station per snapshot | Composite primary key; 0 duplicates in 2 × 661 rows |
| Transactional writes | `BEGIN IMMEDIATE` / `COMMIT`; rollback and raw cleanup verified by tests |
| Fetch discovery dynamically and resolve both station URLs | Done; URLs resolved from English discovery feeds |
| Validate responses, timestamps, station IDs, flags, joins | Done; missing/unmatched records kept and flagged |
| Preserve raw JSON responses | Six exact-byte files for two successful runs |
| Exclude data from version control | Existing `.gitignore` covers `data/raw/` and `data/processed/` |
| Live collection runs | 2 successful runs 94 seconds apart: snapshot 1 at 21:58:08Z, snapshot 2 at 21:59:42Z |
| Database validation after collection | `PRAGMA integrity_check = ok`, no FK violations, counts reconcile, TEXT IDs, valid UTC timestamps |
| Mocked automated tests | 18 new tests pass; full suite 59 tests pass (18.313 s) |
| PowerShell commands and query examples | Verified; included above |
| Scope limits | No scheduling, cloud deployment, forecasting model, training labels, new features, or PostgreSQL |

**Checkpoint 2A passes.** Work stops here. No continuous scheduling, reliability testing, feature engineering, or model training has started.

