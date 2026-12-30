# Phase 2B: Collector Reliability, Failure Recovery, and Database Integrity

Date: 2026-12-29
Scope: manual collector reliability only. No scheduling, cloud deployment,
model training, or feature engineering was added.

## 1. Initial reliability audit (before changes)

Reviewed `scripts/collect_station_snapshot.py` (all 1,391 lines),
`app/gbfs_client.py` (all 785 lines), `tests/test_collect_station_snapshot.py`,
the existing SQLite database schema, and the six existing raw JSON files.

### Collection stages

1. `main` validates CLI values and configures logging.
2. `collect_snapshot` fetches the discovery feed, parses the English
   `station_information` and `station_status` URLs, then fetches both station
   feeds. Each request has a timeout, up to three attempts, and exponential
   backoff.
3. `build_collected_snapshot` calls `build_snapshot` to parse and join the three
   documents by string `station_id`, validate feed URLs, normalize UTC
   timestamps, keep unmatched stations, and create metadata and observation rows.
4. `save_collected_snapshot` checks row shapes, writes raw JSON, opens SQLite,
   starts `BEGIN IMMEDIATE`, verifies the schema, inserts snapshot metadata,
   inserts observation rows with `executemany`, validates inside the
   transaction, and commits.
5. `verify_saved_snapshot` reopens the database and validates the saved
   snapshot. `print_collection_summary` prints counts, warnings, and validation.

### Failure points and transaction behavior

- Network failures can occur at any of the three feed requests. Calling
  `fetch_feed_with_retries` retries all `GBFSError` failures, including permanent
  errors.
- Missing required feed fields and duplicate station IDs fail in
  `build_collected_snapshot`, which runs outside the retry loop.
- Raw JSON is written before the database transaction. The database uses
  `isolation_level=None`, `PRAGMA foreign_keys = ON`, `busy_timeout = 30000`,
  and an explicit `BEGIN IMMEDIATE`.
- On an exception after the transaction starts, `save_collected_snapshot`
  sends `ROLLBACK` when `connection.in_transaction` is true, removes raw files
  written for that attempt, and returns a `CollectorError`.
- Before this phase, a raw write failure after opening a file could leave a
  partial file. The path was added to the cleanup list only after the write
  succeeded.
- A hard process exit after raw files are written but before commit can leave
  unused raw files. No automatic raw-file deletion exists because existing raw
  files must be preserved.

### Raw JSON, retries, and freshness before changes

- Raw files contain the exact response bytes and use UTC-stamped names. A
  collision gets a `-02`, `-03`, and later suffix.
- Retries were bounded to three attempts with 0.5 s and 1.0 s backoff. The
  collector did not distinguish retryable network errors from permanent HTTP or
  JSON failures.
- `status_feed_age_seconds` measures collection time minus status feed
  `last_updated`. `status_feed_is_stale` is `1` when that age is greater than
  the status TTL, `0` when within TTL, and `NULL` when TTL is missing.
- Individual station `last_reported_utc` is stored separately. A report is
  stale when its age or lag is greater than `stale_after_seconds` (default 300).
  Missing status rows have `is_stale_report = NULL`.
- `_parse_ttl` treated TTL `0` as missing, although GBFS says TTL `0` means the
  feed should always refresh.
- There was no label for a feed that is significantly outdated beyond its TTL.
- Snapshot validation checked metadata counts, identifiers, flags, coordinates,
  staleness, and timestamps. It did not check that `status_feed_is_stale`
  matched the stored age and TTL, and it did not check that stored raw paths
  resolved to files.

### Simultaneous process behavior before changes

There was no cross-process collector lock. Two simultaneous collectors could
both fetch. SQLite's write lock and 30-second busy timeout would serialize their
commits, but the second collector would still commit a duplicate snapshot.
Raw filename collisions were handled only when both collections used the exact
same second.

## 2. Issues identified

1. No cross-process lock; simultaneous collectors could create overlapping
   snapshots.
2. Retry logic retried invalid JSON and permanent HTTP 4xx errors.
3. A partial raw JSON file could remain after a write failure.
4. `status_feed_is_stale` was not validated against its age and TTL inputs.
5. Raw file references were not checked during snapshot validation.
6. Freshness labels did not distinguish a feed past its TTL from a feed more
   than five minutes old, and TTL `0` was not accepted.
7. No repeatable whole-database audit existed for all snapshots, raw files, and
   chronological station history.

## 3. Changes implemented

Modified existing files:

- `scripts/collect_station_snapshot.py`
  - Added `CollectorLock`, `collector_lock()`, `collector_lock_path()`, and
    `CollectorLockError` using standard-library operating-system locks.
  - `main` now acquires the per-database lock before `collect_snapshot` and
    releases it after save and verification. It supports
    `--lock-wait-seconds` (default `0`, fail immediately).
  - Added `classify_feed_freshness()` and reporting labels. Metadata and database
    columns did not change.
  - Added freshness and raw-path checks to `validate_snapshot`.
  - Raw write cleanup now records a path before writing, so partial files are
    removed.
  - Rollback failure is tracked separately in the error message; normal
    rollback still removes raw files.
  - Collection summary explains feed TTL age, five-minute reference, station
    report staleness, and missing-status counts separately.
- `app/gbfs_client.py`
  - Added `retryable` to `GBFSError`.
  - Network errors, timeouts, HTTP 408/429, and HTTP 5xx are retryable. Other
    HTTP 4xx, invalid JSON, and non-object JSON roots are not retryable.
  - `_parse_ttl` now accepts TTL `0`; negative TTL values remain invalid.

Created files:

- `scripts/audit_station_database.py`: read-only database integrity audit.
- `tests/test_collector_reliability.py`: 26 new mocked tests.
- `tests/collector_process_worker.py`: test-only subprocess worker using fixture
  JSON. It makes no live network request.

No database schema migration was done. `PRAGMA user_version` remains `1`.
Existing snapshots, raw JSON, reports, dependencies, and requirements were not
deleted or replaced. The lock file is new at
`data/processed/station_inventory.sqlite.lock`; it is covered by the existing
`data/processed/` ignore rule.

## 4. Locking mechanism and concurrency test

- Lock file path: the database path with `.lock` added, for example
  `data/processed/station_inventory.sqlite.lock`.
- On Windows, the collector uses `msvcrt.locking` on byte 0 with non-blocking
  mode. On POSIX systems, it uses `fcntl.flock` with exclusive non-blocking
  mode.
- The operating system owns the lock. Closing the file or ending the process
  releases it, including an unexpected exit or kill. The file itself stays on
  disk. A leftover file with no live OS lock does not block a new collector.
- Metadata for the holder (PID and UTC acquisition time) is stored after the
  locked byte. On Windows this lets a waiting process read it without touching
  the locked byte.
- A second process by default gets this clear error and exit code `1`:

  `ERROR: Collection failed: Another collector process is already collecting; could not acquire lock <path>. ...`

  A caller can use `--lock-wait-seconds N` instead to poll until the holder
  finishes, up to `N` seconds.

### Concurrency tests (genuine separate processes)

The tests start real Python subprocesses with `subprocess.Popen`. They use
fixture responses, not live network.

- Two processes start for the same database. The first takes the lock, starts
  discovery, signals a marker, and pauses for 2.5 seconds. The second starts
  after the marker. It exits `1` with the clear lock message and creates no
  snapshot.
- After the first finishes, the database has exactly 1 snapshot and 13
  observation rows, and 3 raw files. `PRAGMA integrity_check` is `ok`, and
  `PRAGMA foreign_key_check` is empty.
- A third process then runs. It uses the same database while the lock file is
  still on disk. It acquires the OS lock, creates snapshot 2, and the database
  has 2 snapshots, 26 rows, 6 raw files, and passes the full audit.
- A separate test starts a second process with `--lock-wait-seconds 10`. It
  waits for the first to finish, then completes normally with 2 snapshots.
- Another test holds the lock in a subprocess, kills that process, and then
  acquires the lock immediately. This confirms OS release after an unexpected
  exit.
- A stale lock file containing a dead PID does not block acquisition.

All lock tests passed. The concurrency and wait tests ran on Windows using the
actual Windows locking path.

## 5. Failure recovery results

All 10 required failure cases were tested through `main` with a baseline
snapshot already present. For each failure, the test checked:

- exit code `1` and a useful error message;
- exact logical equality of the earlier snapshot metadata and all observations;
- no new snapshot or partial observations;
- `PRAGMA integrity_check = ok` and no foreign-key violations;
- raw directory bytes equal to the baseline three files only;
- the lock is free after the failure.

| Failure case | Injection | Result |
|---|---|---|
| Discovery network failure | Mocked network error on discovery | Exit 1; baseline unchanged |
| Station information failure | Discovery succeeds, information raises network error; status is not requested | Exit 1; baseline unchanged |
| Station status failure | Discovery and information succeed, status raises HTTP 503 | Exit 1; baseline unchanged |
| Invalid JSON | Mocked HTTP 200 with HTML bytes; `--max-attempts 3` | Exit 1; 1 request only; non-retryable error |
| Missing required feed fields | `station_status.data.stations` removed; `--max-attempts 3` | Exit 1; each URL fetched once; baseline unchanged |
| Duplicate station IDs | Duplicate ID in station information; `--max-attempts 3` | Exit 1; each URL fetched once; baseline unchanged |
| Database insertion halfway | 5 observations inserted in the open transaction, then `sqlite3.OperationalError` | Rollback; no metadata or observations committed; new raw files removed |
| Commit failure | Wrapped connection raises on `COMMIT` after validation | Rollback; no snapshot committed; new raw files removed |
| Raw JSON write failure | Second raw file opens, writes a partial prefix, then raises `OSError` | First file and partial second file removed; no database change |
| Retry exhaustion | Every discovery request raises a transient network error, 3 attempts | Exit 1 after 3 calls; baseline unchanged; lock released |

Recovery was also checked for transient success: discovery failed once, station
information failed twice, and station status failed once. With three allowed
attempts, the collection succeeded with 1 snapshot and 13 rows. HTTP 404 was
attempted once (not retried); HTTP 429 was retried once and then succeeded.
Validation failures happen outside the retry loop and are not retried.

## 6. Freshness interpretation

The collector keeps these measurements separate:

| Measurement | Meaning | Storage / use |
|---|---|---|
| Collection timestamp | Collector's UTC clock time after all three fetches finish | `snapshots.collected_at_utc`; used to calculate ages |
| Feed `last_updated` | Publisher's timestamp for that feed | Stored for discovery, station information, and station status separately |
| Feed `ttl` | Advertised refresh interval | Stored for all three feeds; TTL `0` means always refresh |
| Status feed age | Collection time minus status `last_updated` | `snapshots.status_feed_age_seconds` |
| `status_feed_is_stale` | `1` only when status feed age is greater than its TTL; `0` when within TTL; `NULL` when TTL is missing | Existing column retained; it is a refresh-overdue flag, not a data-validity rejection |
| Significant outdated | Status feed age is greater than 300 seconds | Derived label from stored age; no new database column |
| Station `last_reported` | When the station reported its status to the operator backend | `station_observations.last_reported_utc` |
| Station report stale | Report age, or lag relative to feed `last_updated`, is greater than `stale_after_seconds` (default 300); missing report time with status is also stale | `is_stale_report` |
| Missing station status | Information exists, but no status record exists in the feed | `has_status = 0`; status fields and staleness are `NULL` |

The five-minute reference comes from the GBFS data-quality guidance at
`https://gbfs.org/documentation/data-quality/` (retrieved 2026-12-29). It says
near-real-time endpoints should be as close to real time as possible and in no
case more than 5 minutes out of date. It also distinguishes `last_updated`
(publisher's knowledge of system state) from `last_reported` (when a station
reported to the backend), and says TTL should be set from the feed's refresh
rate. The 300-second label is a reporting threshold from that guidance. It is
not a guarantee that every station value is correct or that data must be
discarded.

Derived feed labels are:

- `within_ttl`: feed age is at most its TTL and not over 300 seconds.
- `past_ttl`: feed age is over its TTL but at most 300 seconds.
- `significantly_outdated`: feed age is over 300 seconds (takes priority over
  TTL).
- `ttl_unknown` / `unknown`: TTL or age is missing or invalid.

The collector still stores observations when a feed is past TTL or
significantly outdated. It prints warnings and records real timestamps and
flags. Tests confirm that snapshots with `within_ttl`, `past_ttl`, and
`significantly_outdated` labels are all saved. Metadata validation rejects a
mismatch between `status_feed_is_stale`, feed age, and TTL. Live snapshot 4
was past TTL and was kept, as described below.

## 7. Additional live collection results

Three additional live collections ran on 2026-12-29. Each used the manual
collector with a 75-second wait between runs (measured collection spacing was
76 seconds). Runs used the Windows Python interpreter from Git Bash. All three
exited `0` and printed `Database validation: PASS`.

Feed metadata:

| Snapshot | Collected at UTC | Discovery last_updated (age) | Information last_updated (age) | Status last_updated (age) | TTL | Freshness | Past TTL flag |
|---:|---|---|---|---|---:|---|---:|
| 3 | 22:32:38Z | 22:31:39Z (59 s) | 22:31:40Z (58 s) | 22:31:40Z (58.1 s) | 60.0 s for all feeds | `within_ttl` | 0 |
| 4 | 22:33:54Z | 22:33:39Z (15 s) | 22:33:40Z (14 s) | 22:32:40Z (74.4 s) | 60.0 s for all feeds | `past_ttl` | 1 |
| 5 | 22:35:10Z | 22:34:39Z (31 s) | 22:34:39Z (31 s) | 22:34:40Z (30.8 s) | 60.0 s for all feeds | `within_ttl` | 0 |

All feeds were GBFS version `2.3`. Snapshot 4 was 14.4 seconds past the
published status TTL. The collector recorded the warning and saved the snapshot;
it did not discard usable observations. No status feed exceeded 300 seconds.

Station and count results:

| Snapshot | Info records received | Status records received | Stored observations | Matched | Info-only / status-only | Missing status | Missing information | Invalid coordinates | Stale station reports | Available bikes | Available docks | Available e-bikes | Validation |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 3 | 661 | 661 | 661 | 661 | 0 / 0 | 0 | 0 | 0 | 31 | 5,958 | 8,150 | 3,471 | PASS |
| 4 | 661 | 661 | 661 | 661 | 0 / 0 | 0 | 0 | 0 | 30 | 5,965 | 8,150 | 3,475 | PASS |
| 5 | 661 | 661 | 661 | 661 | 0 / 0 | 0 | 0 | 0 | 31 | 5,968 | 8,149 | 3,476 | PASS |

All three snapshots had 661 installed, 658 renting, and 658 returning stations.
No live unmatched or missing station records occurred. Each run's summary
reported `integrity_check=ok`, metadata present, 661 observations, zero
duplicates, `TEXT` station IDs, and valid UTC timestamps. Each new snapshot has
three raw JSON files (9 new files); the 6 earlier raw files remain. The database
now holds 5 snapshots and 3,305 observation rows.

Run commands:

```powershell
# PowerShell run command for one manual collection
.\.venv\Scripts\python.exe scripts\collect_station_snapshot.py

# Optional waiting policy when another collector holds the lock
.\.venv\Scripts\python.exe scripts\collect_station_snapshot.py --lock-wait-seconds 10

# Read-only database audit
.\.venv\Scripts\python.exe scripts\audit_station_database.py
```

PowerShell `--help` and the read-only audit command were executed and exited
`0`. The three live collections were executed from Git Bash on the same Windows
Python installation.

## 8. SQLite integrity results

Before the live runs, the audit ran on the existing database and passed with
2 snapshots, 1,322 observations, and SHA-256
`221acff84dcdd3b5bf3a537a3223dbcd49c3cc3946f286eb1eab73138fdd1263`. This matches
the Phase 2A accepted database hash. The code changes did not modify existing
records before new collections were added.

After the three live runs, `.venv/Scripts/python.exe scripts/audit_station_database.py`
reported `Database integrity audit: PASS`:

- Database size: 806,912 bytes; SHA-256
  `a5df1ce08331a62a65f581badfd26be283980384f40c942be3a0d15465e397d0`.
- Schema `PRAGMA user_version`: `1`.
- `PRAGMA integrity_check`: `ok`.
- `PRAGMA foreign_key_check`: 0 violations.
- Snapshots: 5; observations: 3,305 (661 per snapshot).
- Duplicate station IDs within snapshots: 0; orphaned observations: 0.
- Station ID storage: all `TEXT`.
- Status flag values: all valid SQLite integers in `0`/`1` or `NULL`.
- UTC timestamps: 593 distinct stored values checked, all valid `YYYY-MM-DDTHH:MM:SSZ`.
- Raw JSON references: 15 of 15 resolve; each raw file is valid JSON; raw feed
  `last_updated`, version, TTL, and station counts match snapshot metadata.
- Observation counts match `observations_stored` and `stations_received`;
  matched/info-only/status-only counts reconcile with metadata.
- Primary key and foreign key constraints remain unchanged and are checked by
  schema verification. Existing cascade and constraint tests still pass.
- Chronological station history query used station
  `003d58af-e449-4800-aa6d-eb1bba8ad68d`: 5 rows in ascending collection order
  (`21:58:08Z`, `21:59:42Z`, `22:32:38Z`, `22:33:54Z`, `22:35:10Z`). The audit
  reported `ordered=True`.
- Earlier snapshots 1 and 2 keep their original 661 rows, counts, and totals;
  the original 6 raw files remain in `data/raw/gbfs_snapshots/`.

The only modification to the existing database was appending snapshots 3, 4,
and 5 through normal validated transactions. No table was dropped, recreated,
or migrated. No raw JSON file was deleted.

## 9. Full test-suite results

Command:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Result: exit code `0`; **85 tests total, 85 passed, 0 failed, 0 errors, 0 skipped**;
run time 25.948 seconds.

- 59 existing tests were preserved and passed.
- 26 new tests were added and passed:
  - 5 freshness tests;
  - 2 retry-policy tests;
  - 10 failure-recovery tests;
  - 6 lock and concurrency tests;
  - 3 database-audit tests.
- All tests use mocks or local fixtures. They do not require live network access.
- Existing tests were not weakened or edited. No test was skipped.
- `tests/test_collector_reliability.py` covers the required failure cases,
  genuine two-process locking, crash lock release, freshness labels, partial raw
  cleanup, and read-only database audit.
- `tests/collector_process_worker.py` is a test helper and is not discovered as
  a test module.

## 10. Remaining limitations

- The collector is still manual. No scheduler or cloud deployment was added.
- The cross-process lock covers the CLI entry point `main`, which includes
  collection, raw writing, database save, and verification. Direct Python calls
  to `save_collected_snapshot` bypass the lock; programmatic callers must use
  `collector_lock` or run `main`.
- The lock is per database path. It relies on local operating-system file lock
  behavior. Network filesystems were not tested.
- A hard kill after raw files are written and before commit can leave unused
  raw files. Normal exceptions remove all new raw files, including partial
  writes, but an automatic crash cleanup is not used because existing raw files
  must not be deleted.
- The lock file remains after use by design. Its old PID text is metadata only;
  the OS lock controls access.
- The 300-second "significantly outdated" label is a derived reporting
  threshold based on GBFS guidance, not a guarantee about data accuracy.
  Discovery and information feed ages are calculated from stored timestamps,
  not stored as separate columns; the schema was kept unchanged.
- One of three new live status feeds was past its 60-second TTL. It was saved
  with warnings. All were within the five-minute reference. No live significant
  outdated feed, unmatched station, missing status, or invalid coordinate
  occurred; those paths are covered by mocked tests.
- Console log timestamps use local machine time. Database and summary
  timestamps are UTC.
- `validate_snapshot` runs `PRAGMA integrity_check` during each save. This is
  acceptable at the current size and becomes slower as the database grows.
- Backup automation and retention policies are not part of Checkpoint 2B.

**Checkpoint 2B passes.** Work stops here. Scheduling, cloud deployment, model
training, and forecasting features were not started.
