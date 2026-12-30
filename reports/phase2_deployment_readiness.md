# Phase 2C-1: Continuous Collection Deployment Preparation

Date: 2026-12-29
Scope: deployment preparation only. No cloud resource, account, plan, or payment
was created. No deployment, scheduler, database change, or raw-file deletion was
done. Work stops after Checkpoint 2C-1.

## 1. Actual storage measurements

Measured files:

- Database: `data/processed/station_inventory.sqlite`
- Raw responses: `data/raw/gbfs_snapshots/` (15 JSON files, 3 per snapshot)

### Raw GBFS response sizes

All 5 snapshots have 661 stations. Byte counts are exact file sizes.

| Snapshot | Collected at UTC | Discovery (bytes) | Station information (bytes) | Station status (bytes) | Snapshot total (bytes) |
|---:|---|---:|---:|---:|---:|
| 1 | 2026-12-29T21:58:08Z | 3,589 | 215,934 | 283,227 | 502,750 |
| 2 | 2026-12-29T21:59:42Z | 3,589 | 215,934 | 283,226 | 502,749 |
| 3 | 2026-12-29T22:32:38Z | 3,589 | 215,934 | 283,282 | 502,805 |
| 4 | 2026-12-29T22:33:54Z | 3,589 | 215,934 | 283,283 | 502,806 |
| 5 | 2026-12-29T22:35:10Z | 3,589 | 215,934 | 283,283 | 502,806 |
| **Total** | | **17,945** | **1,079,670** | **1,416,301** | **2,513,916** |

- Discovery file size: 3,589 bytes in all 5 snapshots.
- Station information file size: 215,934 bytes in all 5 snapshots.
- Station status file sizes: 283,226 to 283,283 bytes.
- Total raw snapshot storage: **2,513,916 bytes** (2.514 MB, or 2.397 MiB).
- Average raw JSON storage per snapshot: **502,783.2 bytes** (0.503 MB).
- Raw snapshot range: 502,749 to 502,806 bytes. The range is 57 bytes.

### SQLite database size and growth

- Current file size: **806,912 bytes** (0.807 MB, or 0.769 MiB).
- Page size: 4,096 bytes. Page count: 197. Free-list pages: 0.
- Journal mode: `delete`. Auto-vacuum: 0 (off).
- Schema `PRAGMA user_version`: 1. Snapshots: 5. Observations: 3,305.
- SHA-256:
  `a5df1ce08331a62a65f581badfd26be283980384f40c942be3a0d15465e397d0`.
- Average current database size per stored snapshot, including the shared
  schema and indexes: **161,382.4 bytes**.

To measure marginal growth, copies of the database were made in a temporary
directory. Later snapshots were deleted from each copy, and the copy was
vacuumed. The original database was not changed. Its SHA-256 was the same before
and after the measurement.

| Snapshots kept in compact copy | Observations | Copy size (bytes) | Added by this snapshot (bytes) |
|---:|---:|---:|---:|
| 0 (schema and indexes only) | 0 | 36,864 | - |
| 1 | 661 | 188,416 | 151,552 |
| 2 | 1,322 | 339,968 | 151,552 |
| 3 | 1,983 | 483,328 | 143,360 |
| 4 | 2,644 | 630,784 | 147,456 |
| 5 | 3,305 | 782,336 | 151,552 |

- Compact copy at 5 snapshots: 782,336 bytes.
- Average incremental growth per 661-station snapshot:
  **149,094.4 bytes** (about 0.149 MB).
- Snapshot increments range from 143,360 to 151,552 bytes (35 to 37 pages).
- The live database is 24,576 bytes (3.1%) larger than the vacuumed 5-snapshot
  copy. The extra pages come from normal append layout.
- The lock file adds 261 bytes. It stays on disk by design.

Current combined stored data: 806,912 bytes of database plus 2,513,916 bytes of
raw JSON = **3,320,828 bytes** (3.321 MB).

### Lossless gzip check (for retention comparison)

Every existing raw file was compressed in memory with gzip level 9. Every file
was decompressed and compared byte for byte with the original. All 15 files
matched exactly.

| Feed | Raw bytes per snapshot | gzip bytes per snapshot | gzip share |
|---|---:|---:|---:|
| Discovery | 3,589 | 388 | 10.8% |
| Station information | 215,934 | 35,434.2 | 16.4% |
| Station status | 283,260.2 | 20,098.2 | 7.1% |
| **Total** | **502,783.2** | **55,920.4** | **11.1%** |

Total gzip size would be 279,602 bytes for the 5 snapshots. That is 11.1% of
the raw size, or about 9.0 times smaller. No compressed files were written.

## 2. Projected storage requirements

### Assumptions

- One collection every 5 minutes: 288 per day, 2,016 per week, 8,640 per 30 days,
  and 25,920 per 90 days.
- Raw JSON uses the measured average: 502,783.2 bytes per snapshot.
- SQLite uses 36,864 bytes for the initial schema plus 149,094.4 bytes per
  snapshot. This is the compact average marginal growth from section 1.
- The station count stays at 661. The schema, feed structure, and response
  format do not change.
- 1 GB = 1,000,000,000 bytes in this report. Values are rounded.
- Projections exclude volume filesystem metadata (Railway documents about 2-3%
  of volume size), backups, logs, lock file, temporary SQLite files, and data
  transfer. They also exclude any future change in station count or data size.

### Projection table

| Period | Collections | SQLite | Raw JSON | Total, raw kept | Raw gzip | Total, raw gzipped |
|---|---:|---:|---:|---:|---:|---:|
| 1 day | 288 | 0.043 GB | 0.145 GB | 0.188 GB | 0.016 GB | 0.059 GB |
| 7 days | 2,016 | 0.301 GB | 1.014 GB | 1.314 GB | 0.113 GB | 0.413 GB |
| 30 days | 8,640 | 1.288 GB | 4.344 GB | 5.632 GB | 0.483 GB | 1.771 GB |
| 90 days | 25,920 | 3.865 GB | 13.032 GB | 16.897 GB | 1.449 GB | 5.314 GB |
| 1 year (for context) | 105,120 | 15.673 GB | 52.853 GB | 68.526 GB | 5.878 GB | 21.551 GB |

Byte totals for the required periods:

| Period | SQLite bytes | Raw bytes | Total bytes | Total bytes with gzip raw |
|---|---:|---:|---:|---:|
| 1 day | 42,976,051 | 144,801,562 | 187,777,613 | 59,081,126 |
| 7 days | 300,611,174 | 1,013,610,931 | 1,314,222,106 | 413,346,701 |
| 30 days | 1,288,212,480 | 4,344,046,848 | 5,632,259,328 | 1,771,364,736 |
| 90 days | 3,864,563,712 | 13,032,140,544 | 16,896,704,256 | 5,314,020,480 |

A conservative check uses the current database size per snapshot (161,382.4
bytes instead of 149,094.4 bytes). That gives 1.39 GB of SQLite after 30 days
instead of 1.29 GB. Plan headroom should use the larger value.

### Uncertainty

The sample has only 5 snapshots. They were collected within 37 minutes on the
same day. All have 661 stations. The raw size changed by only 57 bytes across
the sample. This makes short-term raw estimates stable, but it does not cover
longer-term variation.

- Station count changes scale raw and database size roughly linearly. Ten
  percent more stations would add roughly ten percent to both.
- `station_status` contains changing counts. Different data patterns can change
  JSON size and gzip compression ratio.
- Station information is currently the same size in every snapshot. Name or
  coordinate changes, new stations, or feed metadata changes will alter it.
- SQLite growth depends on row content length and page layout. The live file is
  3.1% larger than a vacuumed copy. The collector does not vacuum the database.
- Text fields such as `data_quality_notes` can add rows of different lengths.
- Actual stored snapshots will be fewer than the target if runs fail or are
  skipped. Railway can also start cron jobs a few minutes away from the exact
  minute.
- Backups, volume metadata, and filesystem block overhead are not in the table.
  Railway says a volume uses about 2-3% of its size for filesystem metadata.

## 3. Raw data retention options

No retention policy was implemented. No raw file was deleted or compressed.
Existing raw files remain exact original bytes.

### Option A: Keep every raw response indefinitely

This is the current behavior. It keeps the strongest record of what the
publisher returned. Any snapshot can be audited or replayed from its original
JSON. There is no code change and no risk of losing original bytes.

Projected storage:

- 30 days: 5.63 GB total (1.29 GB database + 4.34 GB raw).
- 90 days: 16.90 GB total (3.87 GB database + 13.03 GB raw).
- 1 year: 68.53 GB total.
- A 5 GB volume would fill in about **27 days**.

This approach needs a plan whose volume cap fits the data. Railway Hobby has a
5 GB maximum. Pro starts at 50 GB and can grow to 1 TB.

### Option B: Compress raw responses losslessly

Store each exact response as a compressed file, for example
`<stamp>_station_status.json.gz`. Decompression must return the exact original
bytes.

Measured gzip result:

- 502,783 bytes per snapshot becomes 55,920 bytes on average.
- That is 11.1% of the original size (about 9.0 times smaller).
- All 15 existing files passed an exact byte round-trip check.
- Raw stays available for every snapshot if kept indefinitely.

Projected storage with gzip raw and SQLite:

- 30 days: 1.77 GB total.
- 90 days: 5.31 GB total.
- 1 year: 21.55 GB total.
- A 5 GB volume would fill in about **85 days**.

This option needs code changes. The collector must write compressed bytes. The
snapshot validator and database audit must read both old `.json` files and new
`.json.gz` files. Tests must cover old and new formats. The database schema can
stay at version 1 because raw paths are stored as `TEXT`. Existing `.json` files
must remain readable. CPU cost is small for these file sizes. This is a
lossless storage change, not a retention deletion. It was not implemented in
this checkpoint.

### Option C: Keep SQLite indefinitely, keep raw JSON for a limited period

SQLite alone grows by about 1.29 GB per 30 days and 3.87 GB per 90 days. Raw
storage grows by 4.34 GB per 30 days.

| Retention policy | 30 days | 90 days | 1 year | First point over 5 GB |
|---|---:|---:|---:|---:|
| All raw kept (uncompressed) | 5.63 GB | 16.90 GB | 68.53 GB | About 27 days |
| All raw kept, gzip | 1.77 GB | 5.31 GB | 21.55 GB | About 85 days |
| Raw kept 7 days, uncompressed | 2.30 GB | 4.88 GB | 16.69 GB | About 93 days |
| Raw kept 30 days, uncompressed | 5.63 GB | 8.21 GB | 20.02 GB | About 27 days |
| Raw kept 7 days, gzip | 1.40 GB | 3.98 GB | 15.79 GB | About 114 days |

Raw kept 30 days adds 4.34 GB to the database at steady state. Raw kept 7 days
adds 1.01 GB uncompressed, or 0.113 GB gzipped.

Consequences of deleting old raw files:

- Replay and full raw-history audit end for expired snapshots. The normalized
  observations remain, but the original publisher bytes are gone.
- The current snapshot validator requires all three raw files to exist.
  The current database audit also requires every stored raw path to exist.
  Both would fail for snapshots whose raw files were deleted. The audit and
  validation rules would need a documented archive or expiry rule first.
- The database stores raw file paths. A backup of the database without raw files
  cannot restore a complete raw-plus-database snapshot.
- Deletion is hard to undo. A documented policy must define the retention
  window, an off-volume archive or hash manifest, and restore tests before any
  automatic deletion is added.
- SQLite-only storage still grows forever. At this rate it reaches 5 GB in about
  116 days and 15.7 GB in one year. It does not solve long-term storage by
  itself.

Recommendation for now: keep all raw files. Use a plan with enough volume for
the chosen retention period. Decide on lossless compression before considering
deletion. Do not add automatic deletion without the safeguards above.

## 4. Hosting provider evaluation: Railway

Official Railway documentation was retrieved on 2026-12-29:

- Cron jobs: https://docs.railway.com/cron-jobs
- Volumes: https://docs.railway.com/volumes
- Volume limits and pricing: https://docs.railway.com/volumes/reference
- Volume backups: https://docs.railway.com/volumes/backups
- Pricing: https://docs.railway.com/pricing
- Plans: https://docs.railway.com/pricing/plans
- Free plan and trial: https://docs.railway.com/pricing/free-plan
- Cost control: https://docs.railway.com/pricing/cost-control

### Cron job checks

| Question | Current Railway documentation | Result for this collector |
|---|---|---|
| Minimum interval | Scheduled runs must be at least 5 minutes apart in UTC. This applies across hour changes. | `*/5 * * * *` is valid. |
| Time zone | Cron schedules use UTC. | Use UTC. Database timestamps are already UTC. |
| Can runs overlap? | Railway runs the service start command for each scheduled time. Services must exit when done. | The collector exits after one snapshot. |
| Previous run still active | Railway does not terminate it. If a previous run is still active when the next run is due, Railway skips the new cron job. | A slow or stuck run can cause a skipped collection. The collector's lock is a second guard. |
| Timing precision | Railway does not guarantee execution to the exact minute. Runs can vary by a few minutes. | Do not assume exact 5-minute spacing. Use a gap tolerance in monitoring. |
| Long-running process | Cron jobs are not for long-running services that do not exit. | Use one-shot collections only. Do not add an internal scheduler or web server. |
| Plan availability | Free plan does not include cron jobs. Trial and paid plans do. | Hobby or higher is required for continuous use. Trial is short-term only. |

### Volume checks

| Question | Current Railway documentation | Result for this collector |
|---|---|---|
| Mount path | If the app writes to `./data`, mount the volume at `/app/data`. | Matches the proposed path. |
| Mount time | Volumes mount when the container starts, not at build time. | Data is created at runtime. Do not write data at build time. |
| Available sizes | Free and Trial: 0.5 GB. Hobby: 5 GB. Pro: 50 GB default, expandable up to 1 TB. | Hobby is too small for long uncompressed retention. Pro fits the projections. |
| Resize | Paid plans support live resize. Hobby is capped at 5 GB. Pro can grow to 1 TB. Down-sizing is not supported. | Choose enough space early. 100% full can cause an offline resize and restart. |
| Replicas and deploys | One volume per service. Replicas cannot use volumes. Railway prevents two active deployments from mounting the same volume, so redeploys have a short downtime. | Keep one service and one replica. Accept brief downtime on deploy. |
| Permissions | Volumes mount as `root`. Images that run as a non-root user need `RAILWAY_RUN_UID=0`. | The image runs as root by default. It has no exposed ports. |
| Auto-grow | Automatic growth applies only to Railway high-availability database clusters, not a normal service volume. | Monitor volume use and resize manually before it fills. |
| Backups | Manual and scheduled daily, weekly, or monthly backups. Daily keeps 6 days; weekly keeps 27 days; monthly keeps 89 days. Manual backups are limited to 50% of volume size. Backups are billed like volumes. | Enable scheduled backups after deployment. Test restore. Use off-platform copies too. |
| Deletion | A deleted volume can be restored for 48 hours. Cancelled plans delete data after 30/60/90 days depending on plan. | Keep independent backups. |

### Suitability

Railway is suitable if the project uses one cron service with one volume, a plan
that fits the storage, and monitoring for skipped runs and volume use. The
5-minute minimum interval is an exact match for the target schedule. The
collector's short-lived, exit-on-completion design matches Railway cron rules.

Railway is not suitable on the Free plan because cron jobs are not included.
The 30-day Trial has only a 0.5 GB volume. The current uncompressed data would
fill that in about 2.7 days. The Trial is only useful for a short test. The
Hobby plan is $5/month, but its 5 GB volume fills in about 27 days with all raw
data. Long-term deployment with all raw files needs Pro ($20/month), or a later
compression/archival change.

## 5. Recommended deployment architecture

- One Railway service built from the repository `Dockerfile`.
- One persistent volume mounted at `/app/data`.
- Cron schedule: `*/5 * * * *` (UTC).
- Start command: the image default, `python scripts/collect_station_snapshot.py`.
- One replica. No web server, public domain, or internal scheduler.
- No extra environment variables are needed. The collector fetches public GBFS
  feeds and has no secrets.
- Use the default fail-fast lock behavior (`--lock-wait-seconds 0`). A skipped
  cron run or a manual overlap should be visible, not hidden.
- Start on Pro for uncompressed raw retention, or on Hobby only for a short
  evaluation with an accepted risk of hitting 5 GB. Lossless gzip can extend
  Hobby life, but still needs Pro or an archive after about 85 days.
- Enable Railway volume backups, test a restore, and keep a separate off-volume
  backup. Backups do not replace monitoring.
- Run the read-only audit after restoring a backup and after deployment changes.
- Keep local manual collection off the cloud database. Do not run two services
  against one database.

The collector remains manual in this checkpoint. No service or schedule was
created.

## 6. Docker configuration

Added files: `Dockerfile` and `.dockerignore`.

`Dockerfile`:

- Base image: `python:3.11-slim`.
- No package install. The collector uses only the Python standard library plus
  its local `app/gbfs_client.py` module. `requirements.txt` contains Streamlit
  and Plotly for the app and is not needed in the collector image.
- Working directory: `/app`.
- Copies only `app/__init__.py`, `app/gbfs_client.py`,
  `scripts/collect_station_snapshot.py`, and `scripts/audit_station_database.py`.
  The audit script is included for operations and backup checks.
- Creates empty `/app/data/processed` and `/app/data/raw/gbfs_snapshots`
  directories. No local database, JSON, tests, reports, or virtual environment
  are copied.
- Default command:
  `CMD ["python", "scripts/collect_station_snapshot.py"]`.
- Runs as root. This matches Railway's root-mounted volumes and avoids the
  non-root permission failure described in the Railway docs. The container has
  no open listening ports.

`.dockerignore` excludes local `data/`, SQLite files, lock files, virtual
environments, tests, reports, caches, and temporary files. This keeps the build
context small and prevents accidental inclusion of local data.

### Code review of the existing collector for container use

- Imports: standard library plus `app.gbfs_client`. The client uses only the
  standard library (`urllib`, `json`, etc.). No third-party package is needed.
- Paths: `PROJECT_ROOT` comes from `scripts/collect_station_snapshot.py`.
  Default database: `PROJECT_ROOT/data/processed/station_inventory.sqlite`.
  Default raw directory: `PROJECT_ROOT/data/raw/gbfs_snapshots`.
- CLI: existing collector CLI is unchanged. It supports `--database`,
  `--raw-dir`, timeout, retry, staleness, lock wait, and log-level options.
- Locking: Windows uses `msvcrt.locking`. Linux and other POSIX systems use
  `fcntl.flock` with an exclusive, non-blocking lock on byte 0. The lock is per
  database path (`<database>.lock`). The OS releases it when the process exits.
- Empty database: `initialize_database` creates the tables, indexes, and
  `PRAGMA user_version = 1` inside the save transaction.
- No overwrite: snapshots are inserted with increasing IDs. Raw files open with
  exclusive-create mode (`"xb"`) and add `-02`, `-03`, and later suffixes on a
  name collision. Existing snapshots and raw files are not replaced.

## 7. Persistent volume layout

With the image at `/app` and a volume at `/app/data`:

```text
/app/
  app/
    __init__.py
    gbfs_client.py
  scripts/
    collect_station_snapshot.py
    audit_station_database.py
  data/                         <- volume mount point
    processed/
      station_inventory.sqlite
      station_inventory.sqlite.lock
    raw/
      gbfs_snapshots/
        2026-..._discovery.json
        2026-..._station_information.json
        2026-..._station_status.json
```

Path checks:

- Database path `/app/data/processed/station_inventory.sqlite` is under the
  mount.
- Raw directory `/app/data/raw/gbfs_snapshots` is under the mount.
- Stored raw paths remain portable, for example
  `data/raw/gbfs_snapshots/<stamp>_station_status.json`.
- The audit resolves relative raw paths from `PROJECT_ROOT` (`/app`), so it
  finds `/app/data/raw/...` inside the container.
- The mounted `/app/data` replaces only the data directory. Code and modules in
  `/app/app` and `/app/scripts` stay from the image.

Empty volume behavior:

- The collector's lock code creates `/app/data/processed`.
- `write_raw_feeds` creates `/app/data/raw/gbfs_snapshots`.
- `connect_database` creates the SQLite file and its parent directory.
- The first save creates schema version 1 and snapshot 1.

Deployment update behavior:

- The volume is mounted at runtime, not stored in the image. A new image deploy
  does not replace the database on the mounted volume.
- The local database and raw files are excluded from the image, so a build
  cannot copy over the volume.
- If the volume is missing or the mount path is wrong, the collector creates a
  new empty database in container storage. That data is not persistent and will
  be lost on restart. This must be checked at deployment time.
- Railway prevents two active deployments from mounting the same volume. Expect
  a short downtime during a redeploy.

## 8. Cost and storage limitations

Railway prices from the official pages on 2026-12-29:

- Free: $0/month, $5 usage included, no cron jobs, 0.5 GB volume.
- Trial: 30 days, $5 one-time credit, 0.5 GB volume.
- Hobby: $5/month with $5 resource usage included, 5 GB volume limit.
- Pro: $20/month with $20 resource usage included, 50 GB default volume,
  expandable up to 1 TB.
- Resource rates: volume storage $0.15/GB/month; RAM $10/GB/month; CPU
  $20/vCPU/month; network egress $0.05/GB. Usage is billed by the minute.
- Backups are incremental and billed at the volume storage rate. Volume
  filesystem metadata uses about 2-3% of the volume size.

Storage cost at the month-end stored volume (before backups and metadata):

| Period | Total with raw kept | Monthly storage cost | Total with gzip raw | Monthly storage cost |
|---|---:|---:|---:|---:|
| 30 days | 5.63 GB | About $0.84 | 1.77 GB | About $0.27 |
| 90 days | 16.90 GB | About $2.53 | 5.31 GB | About $0.80 |
| 1 year | 68.53 GB | About $10.28 | 21.55 GB | About $3.23 |

These are run-rate figures at the end of each period, not the total bill. Cost
is lower while the volume is still growing because billing is per minute.

Compute cost is variable. Railway bills actual CPU and memory use while a cron
run is active. The collector exits after each run, so it is idle between runs.
Illustrative examples use 288 runs per day and published rates:

- 10 seconds per run at 0.5 GB RAM and 0.25 vCPU: about $0.33/month.
- 30 seconds per run at 0.5 GB RAM and 0.25 vCPU: about $0.99/month.
- 30 seconds per run at 0.5 GB RAM and 1 vCPU: about $2.47/month.

Actual run time and resource use are not measured on Railway yet. A typical run
is a few short HTTP requests plus local writes. The worst case with 3 attempts
and 15-second timeouts per feed is about 140 seconds across all three feeds
before database work. The collector's per-save and post-save integrity checks
will get slower as the database grows. Monitor run duration after deployment.

Limitations:

- Hobby's 5 GB cap is the main limit. Uncompressed raw-plus-database reaches it
  in about 27 days. Hobby cannot be expanded to Pro sizes.
- Trial's 0.5 GB volume is too small for a long test. It fills in about 2.7
  days with uncompressed data.
- Free has no cron jobs.
- Pro default is 50 GB. The 90-day projection fits, and the 1-year projection
  fits. Pro can be expanded to 1 TB if needed.
- Railway cron times can move by a few minutes. Some runs may be skipped if the
  previous run is still active. The target is 288 collections per day, not a
  guarantee.
- Railway volume backups have retention limits and extra cost. Manual backups
  are limited to 50% of volume size. An off-platform backup is still needed for
  protection against account or project loss.
- Volumes have 3,000 read and 3,000 write IOPS. This is far above the small
  write load of one snapshot every 5 minutes. SQLite has one writer and the
  collector uses a process lock.

Expected plan choice: Pro at $20/month is the simplest fit for keeping all raw
files without changes. The $20 included usage should cover the projected
storage and small compute use. Usage alerts and a budget limit should still be
set, and the first week of real usage should be reviewed.

## 9. Local verification results

### Docker status

Docker is not installed on this computer. `docker --version` returned
`command not found` (exit 127). No Docker executable was found in the standard
installation paths. `podman` and `nerdctl` were also not found. WSL has no
installed distribution. Therefore:

- **The Docker image was not built.**
- **No container was started, stopped, or restarted.**
- The Linux `fcntl.flock` path was not run on a Linux kernel in this checkpoint.
- No Railway connection was made.

### Static Docker and code checks

All static checks passed:

- Base image is `python:3.11-slim`.
- Working directory is `/app`.
- Copy lines include only the two app files and two collector/audit scripts.
- No `data/`, SQLite, JSON, or raw path is copied.
- Command is the existing collector CLI.
- `.dockerignore` excludes `data/`, SQLite files, lock files, and `.venv/`.
- AST import check found no package outside the Python standard library and the
  local `app` / `scripts` modules for the collector, audit script, and client.
- The collector and audit scripts ran with `python -S`, which disables
  site-packages, proving that no virtual-environment package was needed for the
  tested paths.

### Python-level container simulation

A temporary directory simulated the deployment layout. The selected deployment
files were copied into it. The `data` directory started empty. The collector
was run with fixture feeds, not live network calls. Each run used a separate
Python process and `-S`. All simulation checks passed:

1. A holder process acquired the database lock and stayed alive.
2. A second collector process exited `1` with `could not acquire lock`. It
   created no database and no raw files.
3. The holder was killed abruptly. The OS released the lock.
4. A new process with default paths exited `0`. It created
   `data/processed/station_inventory.sqlite`,
   `data/processed/station_inventory.sqlite.lock`, three raw JSON files under
   `data/raw/gbfs_snapshots/`, and 13 observations in snapshot 1. Schema
   `user_version` was 1. `PRAGMA integrity_check` was `ok`.
5. The read-only audit exited `0` and printed `Database integrity audit: PASS`.
6. Another separate process ran after the first process exited. It exited `0`
   and appended snapshot 2. The database then had 2 snapshots, 26 observations,
   and 6 raw files. Snapshot 1 metadata and observations were unchanged. The
   audit passed again.
7. The lock file stayed on disk after the process exited. It did not block the
   next process.
8. Stored raw paths were relative (`data/raw/gbfs_snapshots/...`), as required.

This simulation uses the real collector code and real OS file locking. It does
not replace a Docker/Linux test. The simulated environment is Windows, so it
used the Windows `msvcrt` lock path. The POSIX branch uses standard-library
`fcntl.flock` on Linux and is ready for a container test.

### Existing project checks

- 6 existing cross-process lock tests passed: exclusive lock, holder metadata,
  two-process exclusion, waiting process, killed holder, and stale lock file.
- Full test suite: **85 tests passed, 0 failed, 0 errors, 0 skipped** in 25.203
  seconds (exit 0).
- Collector `--help`: exit 0.
- Read-only audit of the original database: exit 0,
  `Database integrity audit: PASS`.
- Original database is unchanged: 806,912 bytes, SHA-256
  `a5df1ce08331a62a65f581badfd26be283980384f40c942be3a0d15465e397d0`,
  5 snapshots, 3,305 observations, schema version 1.
- All 15 original raw files are present, totaling 2,513,916 bytes.

## 10. Remaining tasks before actual deployment

1. Create or select the Railway workspace and plan. Do not start until billing
   and the plan choice are approved. Pro is recommended for all-raw retention.
2. Decide the raw storage policy: all raw with Pro, gzip raw with code changes,
   or limited raw with an archive. No deletion policy should start before its
   warning, archive, and audit rules are written and tested.
3. Build the Docker image on a machine with Docker or in a Linux environment.
   Run it with a temporary empty volume and a temporary non-production database.
   Test one mocked collection, lock contention, and persistence after stop and
   restart. Explicitly test the Linux `fcntl.flock` path.
4. Create the Railway service, set the `*/5 * * * *` UTC cron schedule, attach
   one volume at `/app/data`, and keep one replica. Do not set a custom database
   path. Do not create a public domain or an internal scheduler.
5. Before the first live scheduled run, verify that the volume is mounted at
   `/app/data` and that the first live snapshot is stored on the volume. Confirm
   a redeploy keeps the data.
6. Configure and test backups: Railway scheduled backups plus an off-platform
   SQLite backup and raw-file archive. Test a restore into a temporary location
   and run the audit. Keep the backup restore steps in the operations notes.
7. Add monitoring and alerts for failed runs, skipped runs, snapshot gaps, and
   volume use. Add a read-only gap check using stored `collected_at_utc` values.
   Set Railway usage alerts and a hard limit. Set service memory/CPU limits only
   after measuring a real run.
8. Measure live run duration and database size for the first week. Recheck the
   storage projections. Watch the per-run integrity-check time as the database
   grows. Add a plan for resize or archive before 80% volume use.
9. Stop or avoid local scheduled collection and local writes to the cloud
   database. Manual checks must use the read-only audit or run with the same
   database lock.
10. Review Railway's volume deletion and plan-cancellation behavior. Keep
    independent backups even while the service is healthy.

### Monitoring reference

Failed runs should be found from the collector exit status and logs. The
collector prints a clear error and returns exit code 1. Railway shows the run
status and logs. No alert integration exists yet.

Missed collections should be checked from stored UTC timestamps. Because Railway
does not guarantee exact 5-minute timing, allow tolerance. For example, inspect
gaps greater than 600 seconds:

```sql
WITH ordered AS (
  SELECT snapshot_id,
         collected_at_utc,
         LAG(collected_at_utc) OVER (
           ORDER BY collected_at_utc, snapshot_id
         ) AS previous_utc
  FROM snapshots
)
SELECT snapshot_id,
       previous_utc,
       collected_at_utc,
       CAST(strftime('%s', collected_at_utc) AS INTEGER)
         - CAST(strftime('%s', previous_utc) AS INTEGER) AS gap_seconds
FROM ordered
WHERE previous_utc IS NOT NULL
  AND CAST(strftime('%s', collected_at_utc) AS INTEGER)
      - CAST(strftime('%s', previous_utc) AS INTEGER) > 600
ORDER BY collected_at_utc;
```

That query is a reference only. No monitor or alert was added in this
checkpoint.

**Checkpoint 2C-1 passes.** Work stops here. No hosting was provisioned, no
billing was enabled, no deployment or schedule was created, and no historical
data was deleted or changed.
