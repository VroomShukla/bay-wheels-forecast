# Phase 2C-1B: Real Linux Container Validation

**Date:** 2026-12-29

**Status:** PASS — Linux container validation completed; Git clone verification completed.

**Result:** The Docker image builds. The collector CLI, Linux file locking,
`SIGKILL` recovery, controlled failure handling, SQLite integrity checks, and
the read-only database audit passed in Linux containers in the original
validation and in the current Git clone verification. Bind-mounted persistence
passed in the original validation but was not rerun during the Git clone
verification. All validation used mocked GBFS responses and temporary storage.
No production collector code, audit code, or `Dockerfile` was changed. No
deployment was started.

## 1. Scope, preserved files, and Git state

Checkpoint 2C-1B requires real Linux container tests. It does not accept a
Python-only simulation as a substitute. This report replaces the earlier
blocked report after the Docker runtime became available and records the later
verification in the Git repository.

- Host: Windows 11 with Docker Desktop 29.9.3, Linux container mode, `x86_64`.
  The original validation ran from Windows Git Bash. Current Git clone
  verification commands were run in WSL Ubuntu 24.04 from
  `/home/vyomshukla28/bay-wheels-forecast-git`.
- All container runs used `--network none`, a read-only root filesystem, and a
  writable `/tmp` tmpfs. Tests were mounted read-only at `/app/tests`; they are
  not copied into the Docker image.
- No production database or raw JSON file was used, mounted, or changed. The
  repository contains no `data/` directory.
- `scripts/collect_station_snapshot.py`, `scripts/audit_station_database.py`,
  `app/gbfs_client.py`, and `Dockerfile` were not modified during the original
  cleanup or during this Git repository verification.
- Test-only files retained:
  - `tests/container_lock_probe.py`
  - `tests/container_collect_probe.py`
  - `tests/docker_gbfs_mock/sitecustomize.py`
  - `tests/container_failure_probe.py` (new probe for Task 6)
- `.dockerignore` was missing at the start of the original cleanup. It was newly
  created from the current project structure and Docker build requirements. It
  is not a restored historical file; no claim is made about its earlier
  contents.
- `.gitignore` was missing in the Git repository. It was newly created from the
  rules documented in this project: `data/raw/`, `data/processed/`, Python
  caches (`__pycache__/`, `*.py[cod]`, `*$py.class`, `.pytest_cache/`), virtual
  environments (`.venv/`, `venv/`, `env/`, `ENV/`), `.env`, local logs,
  temporary files, database files outside `data/`, and OS files.
- The repository is a Git clone at `/home/vyomshukla28/bay-wheels-forecast-git`
  with one commit: `d65b7bb Initial upload of Bay Wheels forecasting project`.
  That initial commit tracked 15 `__pycache__/*.pyc` files. They are now removed
  from Git tracking with `git rm -r --cached` while the 15 local working files
  remain on disk. Because Git tracks files through the index, those removals
  are staged. No commit or push was made. `.gitignore`, `.dockerignore`, the
  container probes, and `tests/docker_gbfs_mock/` are untracked; `README.md` and
  this report are modified but unstaged.

## 2. Container runtime and image build (Tasks 1–2)

### Runtime

```text
$ docker --version
Docker version 29.9.3, build 5457199

$ docker info --format 'ServerVersion={{.ServerVersion}} OSType={{.OSType}} Architecture={{.Architecture}} OperatingSystem={{.OperatingSystem}}'
ServerVersion=29.9.3 OSType=linux Architecture=x86_64 OperatingSystem=Docker Desktop
```

### Image build

The original validation built the image with
`docker build -t bay-wheels-forecast:test .` and reported a 111.27kB build
context with `.dockerignore` loaded (488B).

The Git clone verification ran a fresh build:

```text
$ docker build --no-cache -t bay-wheels-forecast:test .
#4 [internal] load .dockerignore
#4 transferring context: 488B done
#5 [internal] load build context
#5 transferring context: 235B done
#9 [4/5] COPY app/__init__.py app/gbfs_client.py ./app/
#10 [5/5] COPY scripts/collect_station_snapshot.py scripts/audit_station_database.py ./scripts/
#11 naming to docker.io/library/bay-wheels-forecast:test done
build_exit=0
```

BuildKit reported a 235B context transfer in this run. The image build
succeeded with the new `.dockerignore`. The file excludes `.git`, `.gitignore`,
local `data/`, database and lock files, virtual environments, Python caches,
tests, reports, logs, secrets, and temporary files from the build context.

### Image contents and collector CLI

```text
$ docker run --rm --network none --read-only --tmpfs /tmp:rw,mode=1777 bay-wheels-forecast:test python --version
Python 3.11.18
python_version_exit=0

$ docker run --rm --network none --read-only --tmpfs /tmp:rw,mode=1777 bay-wheels-forecast:test python scripts/collect_station_snapshot.py --help
usage: collect_station_snapshot.py [-h] [--database DATABASE]
                                   [--raw-dir RAW_DIR] [--timeout TIMEOUT]
                                   [--max-attempts MAX_ATTEMPTS]
                                   [--retry-backoff RETRY_BACKOFF]
                                   [--stale-after-seconds STALE_AFTER_SECONDS]
                                   [--lock-wait-seconds LOCK_WAIT_SECONDS]
                                   [--log-level {DEBUG,INFO,WARNING,ERROR}]

Collect one live Bay Wheels GBFS station-inventory snapshot into SQLite.
help_exit=0
```

Image file check (`docker run ... sh -c "ls -R /app"`, rerun in this
verification) listed only:

```text
/app:
app
data
scripts

/app/app:
__init__.py
gbfs_client.py

/app/data:
processed
raw

/app/data/processed:

/app/data/raw:
gbfs_snapshots

/app/data/raw/gbfs_snapshots:

/app/scripts:
audit_station_database.py
collect_station_snapshot.py
image_tree_exit=0
```

The image contains the two required app modules, the collector and audit
scripts, and empty `/app/data` directories. It does not contain tests, reports,
local databases, or raw JSON files.

## 3. Test suite results

### Previous results (original checkpoint; not rerun during this verification)

The original Ubuntu validation command and result recorded for this checkpoint
were:

```text
$ python -m unittest discover -s tests -v
85 tests, 5 skipped, 0 failures
```

The original post-cleanup Windows host check (Python 3.11.9 and 3.14.10,
without `pandas` or `plotly`) was:

```text
$ PYTHONDONTWRITEBYTECODE=1 py -3.11 -m unittest tests.test_gbfs_client tests.test_collect_station_snapshot tests.test_collector_reliability
Ran 63 tests in 9.801s
OK
host_stdlib_unit_exit=0
```

A separate Windows attempt that included `tests.test_chart` failed at import
because `plotly` was not installed on that host. The full 85-test suite was not
run on that Windows host.

### Git clone verification (rerun)

Environment: WSL Ubuntu 24.04,
`/home/vyomshukla28/.venvs/bay-wheels-forecast/bin/python` (Python 3.14.11,
pandas 3.1.2, plotly 7.3.0), run from
`/home/vyomshukla28/bay-wheels-forecast-git`.

The first full-suite run in this Git clone, before `.gitignore` was restored,
failed with one error because `.gitignore` was missing:

```text
$ PYTHONDONTWRITEBYTECODE=1 /home/vyomshukla28/.venvs/bay-wheels-forecast/bin/python -m unittest discover -s tests -v
...
ERROR: test_gitignore_excludes_database_and_raw_snapshots (test_collect_station_snapshot.DatabaseTests)
FileNotFoundError: [Errno 2] No such file or directory: '/home/vyomshukla28/bay-wheels-forecast-git/.gitignore'
...
Ran 85 tests in 8.023s

FAILED (errors=1, skipped=5)
```

The traceback ended at `tests/test_collect_station_snapshot.py:902`.

After `.gitignore` was created from the documented rules, the full suite was
rerun in this repository:

```text
$ PYTHONDONTWRITEBYTECODE=1 /home/vyomshukla28/.venvs/bay-wheels-forecast/bin/python -m unittest discover -s tests -v
...
Ran 85 tests in 7.751s

OK (skipped=5)
unit_exit=0
```

The five skipped tests are `test_visualize_trip_data.ActualOutputTests` cases
that require the Phase 1A processed tables and saved GBFS metadata snapshot.
Those data files are intentionally excluded from Git. No failures or errors
remained after `.gitignore` was restored.

## 4. Docker validation probes

### 4.1 Linux locking and SIGKILL recovery (Task 5)

Previously completed during the original checkpoint and rerun successfully in
this Git clone.

Command (WSL Ubuntu):

```bash
docker run --rm --network none --read-only --tmpfs /tmp:rw,mode=1777 \
  -v "$(pwd)/tests:/app/tests:ro" -w /app \
  bay-wheels-forecast:test python tests/container_lock_probe.py
```

Result: exit `0`.

```text
probe_temp_dir=/tmp/collector-lock-probe-eh5o197x
lock_path=/tmp/collector-lock-probe-eh5o197x/station_inventory.sqlite.lock
database_exists=False (database is not opened)
PASS simultaneous race: holder_pid=8, contended_pids=[7, 9, 10]
PASS parent contention while race winner holds the lock
PASS reacquired after release by new process pid=11
PASS fresh process blocked while parent holds lock (contended_pid=12)
PASS parent released lock cleanly
PASS lock released after SIGKILL (holder_pid=13, rc=-9) and reacquired
ALL CONTAINER LOCK PROBE CHECKS PASSED
lock_probe_exit=0
```

The probe uses four simultaneous Linux processes, checks that exactly one holds
the lock, checks contention messages and holder metadata, checks reacquisition
after release, and checks release after `SIGKILL`. It never opens a database and
removes its temporary directory.

### 4.2 Mocked end-to-end collector execution (Task 3)

Previously completed during the original checkpoint and rerun successfully in
this Git clone.

Command (WSL Ubuntu):

```bash
docker run --rm --network none --read-only --tmpfs /tmp:rw,mode=1777 \
  -v "$(pwd)/tests:/app/tests:ro" -w /app \
  bay-wheels-forecast:test python tests/container_collect_probe.py
```

The probe runs the actual collector CLI with fixture-backed mocked GBFS
responses:

```text
/usr/local/bin/python scripts/collect_station_snapshot.py \
  --database /tmp/collector-e2e-elt1vrb_/station_inventory.sqlite \
  --raw-dir /tmp/collector-e2e-elt1vrb_/raw/gbfs_snapshots \
  --max-attempts 1 --retry-backoff 0 --timeout 2 --log-level INFO
```

Result: exit `0`.

- Collector exit code `0`; snapshot 1 saved at `2026-12-30T04:12:24Z`.
- 13 observations stored: matched 11, info-only 1, status-only 1, invalid
  coordinates 2, stale station reports 3.
- Collector printed `Database validation: PASS` with `integrity_check=ok`,
  `duplicate_station_ids=0`, `station_id_type=TEXT`, and valid UTC timestamps.
- Three raw JSON files were written. Their bytes exactly matched the mocked
  responses:
  - discovery: 792 bytes, SHA-256 `8f2cc8d451ed979abce02325a54be39015e2cd2ccb914b063ef3d9ec93ec177a`
  - station_information: 3,070 bytes, SHA-256 `11ae0e81816ab2d6c4025711145c7e0c092296654c94ac8189cd54084879d6ce`
  - station_status: 2,930 bytes, SHA-256 `d6c4dc20e9b3792d7d2cc3961a2f4ee254bfe675b65250e9a7a69ce7fa4b2b36`
- Mock HTTP log showed exactly three expected `GET` requests and no unexpected
  URLs. The test-only mock replaced `urllib.request.urlopen` in the collector
  process.
- SQLite checks: `PRAGMA integrity_check=['ok']`, foreign-key violations `0`,
  `PRAGMA user_version=1`, snapshot count `1`, observation count `13`, all
  `station_id` values stored as `TEXT`.
- Sample station `00123`: `Active Fresh Station`, 9 bikes, 11 docks.
- Audit script exit `0`, `Database integrity audit: PASS`; database size 36,864
  bytes; SHA-256 `a7f53c3981b84ddb76977d903bac6ac32bce33d18110cbc89af304d8041c6c12`;
  `Snapshots: 1; observations: 13`; no duplicate station IDs; no orphaned
  observations.
- Cleanup verified: `/tmp/collector-e2e-elt1vrb_ exists=False`.
- Final output: `ALL CONTAINER COLLECTOR WORKFLOW CHECKS PASSED`.

### 4.3 Controlled failing feed (Task 6)

Previously completed during the original checkpoint and rerun successfully in
this Git clone. The Task 6 acceptance criterion is:

> Use a controlled failing feed inside the container; check for partial
> snapshots, unchanged earlier data, orphan rows, and misleading output.

A new test-only probe implements this check. It uses the same mock and
temporary `/tmp` storage. First it saves a successful baseline snapshot. Then it
runs the collector CLI with the `station_status` mock returning HTTP `503`.

Command (WSL Ubuntu):

```bash
docker run --rm --network none --read-only --tmpfs /tmp:rw,mode=1777 \
  -v "$(pwd)/tests:/app/tests:ro" -w /app \
  bay-wheels-forecast:test python tests/container_failure_probe.py
```

Result: exit `0`.

- Baseline collector exit `0`; snapshot 1 at `2026-12-30T04:12:28Z`; 13
  observations; three raw JSON files.
- Failing collector command used the same temporary database and raw directory.
  Mock request log showed:
  - two successful `GET` requests (discovery and station_information),
  - one `FAIL` request for `station_status` with `status=503`,
  - no unexpected URLs and no served `station_status` file.
- Failing collector exit code `1`. Stderr contained:

  ```text
  ERROR: Collection failed: station_status feed fetch failed after 1 attempt(s): station_status feed request failed with HTTP 503 Injected mock failure (https://example.test/en/station_status.json).
  ```

- Failing stdout was empty. The output contained none of the success markers:
  `BAY WHEELS STATION INVENTORY SNAPSHOT`, `Snapshot ID:`, `Raw JSON files:`,
  or `Database validation: PASS`.
- Database state after failure was identical to the baseline state:
  snapshots `1`, observations `13`, raw files `3`, orphan rows `0`, duplicate
  station IDs `0`. All snapshot metadata and all observation rows were
  unchanged. Raw file names and SHA-256 hashes were unchanged.
- The lock was released and could be acquired again immediately.
- Read-only audit exit `0`, `Database integrity audit: PASS`;
  `PRAGMA integrity_check: ok`; foreign-key violations `0`;
  `PRAGMA user_version: 1`; `Snapshots: 1; observations: 13`; database size
  36,864 bytes; SHA-256
  `8002eaa6db22be105307c078d121d930e13a1446693be5a7e15a37f0796e146e`.
- Cleanup verified: `/tmp/collector-failure-18ogpzuu exists=False`.
- Final output: `ALL CONTAINER FAILURE PATH CHECKS PASSED`.

## 5. Bind-mounted persistence (Tasks 3–4)

This persistence check was previously completed during the original validation;
it was not rerun during the Git clone verification.

A temporary host directory was mounted at `/app/data`. Two separate
`docker run --rm` containers used the same mount. The first created a new
database and snapshot 1. The second started from that persisted state and
appended snapshot 2. The collector used default `/app/data` paths.

Commands (WSL Ubuntu equivalents of the original Windows Git Bash commands):

```bash
TMPDIR_HOST="$(pwd)/.tmp_phase2c1b_persistence"
mkdir -p "$TMPDIR_HOST"
HOST_MOUNT="$(cd "$TMPDIR_HOST" && pwd)"
TESTS_MOUNT="$(pwd)/tests"

# Run twice, each in a separate container:
docker run --rm --network none --read-only --tmpfs /tmp:rw,mode=1777 \
  -v "$HOST_MOUNT:/app/data" -v "$TESTS_MOUNT:/app/tests:ro" -w /app \
  -e PYTHONPATH=/app/tests/docker_gbfs_mock \
  -e GBFS_MOCK_FIXTURES=/app/tests/fixtures \
  -e GBFS_MOCK_REQUEST_LOG=/tmp/mock_requests.log \
  -e GBFS_MOCK_SERVED_DIR=/tmp/mock_served \
  -e GBFS_MOCK_REBASE_TIMESTAMPS=1 \
  bay-wheels-forecast:test python scripts/collect_station_snapshot.py \
    --max-attempts 1 --retry-backoff 0 --timeout 2 --log-level INFO

# Read-only audit in a third container with the same bind mount:
docker run --rm --network none --read-only --tmpfs /tmp:rw,mode=1777 \
  -v "$HOST_MOUNT:/app/data" -w /app \
  bay-wheels-forecast:test python scripts/audit_station_database.py
```

Previously recorded results (not rerun during this verification):

- Container 1 exit `0`: `Snapshot ID: 1`, collected
  `2026-12-30T03:28:13Z`, 13 observations, `Database validation: PASS`.
- Container 2 exit `0`: `Snapshot ID: 2`, collected
  `2026-12-30T03:28:16Z`, 13 observations, `Database validation: PASS`.
- Audit exit `0`:
  - database size 36,864 bytes; SHA-256
    `929d32d3f184d7860bd736c7a555d8d6d965a9bcc303eb2f5dfb39ca740b7f3d`
  - `Schema user_version: 1`
  - `PRAGMA integrity_check: ok`
  - `PRAGMA foreign_key_check violations: 0`
  - `Snapshots: 2; observations: 26; duplicate station IDs: 0; orphaned observations: 0`
  - both snapshots had `raw_files=3`; chronological station query had 2 rows
    and `ordered=True`
  - `Database integrity audit: PASS`
- Host-mounted files: `processed/station_inventory.sqlite` (36,864 bytes),
  `processed/station_inventory.sqlite.lock` (257 bytes), and six raw JSON files
  (three per snapshot, 792 / 3,070 / 2,930 bytes per set).
- Temporary host directory cleanup verified: `temp_removed=True`.

## 6. Database integrity and production data

- Container databases passed `PRAGMA integrity_check`, foreign-key checks,
  duplicate/orphan checks, schema version checks, and the read-only audit.
- No production database or raw JSON file exists in this repository, and none
  was accessed or modified during validation. `.gitignore` excludes `data/raw/`
  and `data/processed/`.
- No cloud resource, account, billing plan, scheduler, Railway deployment, or
  model training was created or started.

## 7. Remaining limitations

1. The GBFS mock replaces `urllib.request.urlopen` inside the collector process.
   It is not a real HTTP/TLS server. The container runs used `--network none`.
2. Fixture timestamps are rebased to the current test time by the mock. Raw
   files were verified byte-for-byte against the served mock bytes, not against
   live GBFS responses.
3. Bind-mounted persistence was previously tested with a local Docker Desktop
   bind mount on Windows. It was not rerun during the Git clone verification
   and was not tested on a Railway volume or a network filesystem.
4. The Task 6 probe covers one controlled failure mode: `station_status` HTTP
   503. Other failure modes are covered by the existing unit tests, not by
   separate container probes.
5. The first full-suite run in this Git clone produced 85 tests, 5 skipped, and
   1 error because `.gitignore` was missing. After `.gitignore` was created, the
   rerun produced 85 tests, 5 skipped, and 0 failures (`unit_exit=0`). The five
   skipped tests need Phase 1A processed tables and saved metadata, which are
   excluded from Git. The earlier Ubuntu validation and 63-test Windows check
   are historical results; they were not rerun during this verification.
6. Git state remains uncommitted. The repository has one commit
   (`d65b7bb Initial upload of Bay Wheels forecasting project`). The 15
   `__pycache__/*.pyc` files were removed from the index with `git rm -r --cached`
   but remain on disk; that removal is staged because Git tracks files through
   the index. No commit or push was made. `.gitignore`, `.dockerignore`, the
   probe scripts, and `tests/docker_gbfs_mock/` are untracked; `README.md` and
   this report are modified and unstaged. `git diff --check` exited `0` with no
   output; it does not check untracked files.
7. `.dockerignore` and `.gitignore` were newly created during cleanup and
   verification because they were missing. No historical file content was
   recovered or claimed; `.gitignore` follows the rules documented in this
   repository.

## 8. Final decision

| # | Question | Decision | Detail |
|---|---|---|---|
| 1 | Does Docker build successfully? | **Yes** | Image built; Python 3.11.18 confirmed; only runtime files copied; collector `--help` exits 0. |
| 2 | Does the collector work inside Linux? | **Yes** | Actual collector CLI ran in the Linux container with mocked feeds and passed validation. |
| 3 | Does persistent storage survive container replacement? | **Yes (previously tested; not rerun)** | Two separate containers shared a temporary host `/app/data` mount in the earlier validation; snapshot 1 and snapshot 2 were both present and audited. Not rerun during the Git clone verification. |
| 4 | Does Linux cross-process locking work? | **Yes** | Four-process race, contention, release, fresh-process blocking, and `SIGKILL` recovery all passed under `fcntl.flock`. |
| 5 | Is database integrity preserved? | **Yes** | Integrity, foreign keys, duplicates, orphans, schema version, and audit passed in the current success and failure probes. The persistence case was audited in the earlier validation. |
| 6 | Does a controlled failing feed preserve data and report clearly? | **Yes** | HTTP 503 on `station_status` exited 1 with a clear error, no success output, unchanged database/raw files, no orphans, and the lock released. |

**Overall:** Checkpoint 2C-1B passes the real Linux container validation
criteria. The Docker build, lock probe, successful collector probe, controlled
HTTP 503 failure probe, full unittest suite after `.gitignore` was restored, and
`git diff --check` passed in this Git clone. Bind-mounted persistence passed in
the earlier validation and was not rerun during this verification. Deployment
has not started. Git changes remain uncommitted and unpushed; the initial
commit still contains the tracked `__pycache__` files, while their removal is
staged in the index.
