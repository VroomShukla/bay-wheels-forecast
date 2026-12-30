# Bay Wheels Station Availability Forecasting

An independent educational project that works with Bay Wheels bike-share data. It currently combines live GBFS station information, a manual snapshot collector, historical trip analysis, and interactive visualizations.

The long-term goal is to forecast station bicycle and dock availability. **A historical forecasting model is not implemented yet.** The current code builds and checks the data foundation for that work.

## Problem

Bike-share riders and planners need to know whether bicycles and docks will be available at a station. Public GBFS feeds show current station status, and historical trip files show where trips start and end. These sources answer different questions and need cleaning, validation, and storage before they can support a forecasting project. This repository contains the first steps toward that goal: live station visibility, reliable manual snapshots, historical demand analysis, and reproducible reports.

## Main Features

- **Live station map:** A local Streamlit application that reads the Bay Wheels GBFS discovery document, joins station information and station status by `station_id`, shows summary metrics and feed timestamps, and maps available bicycles and docks. It classifies stations as Active, Stale report, Unavailable, or Incomplete data.
- **Manual GBFS collector:** A command-line tool that fetches one station snapshot, validates the feeds, saves raw JSON responses, and writes a transactional snapshot to SQLite. It includes retry handling, a per-database lock, snapshot verification, and a read-only database audit script.
- **Historical trip analysis:** A pandas-based script that reads the November 2026 trip ZIP and writes reconciliation-checked summary tables to `data/processed/`.
- **Interactive visualizations:** Seven self-contained Plotly HTML charts covering daily volume, hourly departures and arrivals, weekday-by-hour demand, weekday versus weekend demand, top arrival and departure stations, and a geographic station demand map.
- **Automated tests:** 85 tests using local fixtures, mocks, and temporary directories. They do not require live network access or production data.
- **Documentation and reports:** Nine Markdown checkpoint reports and seven HTML figures in `reports/`.

## Current Implementation Status

| Area | Status |
|---|---|
| Live Streamlit station map | Implemented as a local proof of concept. Needs an internet connection for live GBFS feeds. |
| Manual GBFS snapshot collector | Implemented and tested manually with live feeds and mocked tests. It runs once per command. |
| SQLite storage and read-only audit | Implemented. Schema version 1 stores snapshots, station observations, and raw-response metadata. |
| Historical trip analysis (November 2026) | Implemented for the downloaded month: 469,832 trips and 12 processed summary tables. |
| HTML visualizations | Implemented. Seven charts are in `reports/figures/`. |
| Automated tests | 85 tests pass in the existing Windows environment. |
| Historical forecasting | **Not implemented.** No features, labels, model training, or forecast output exist yet. |
| Continuous cloud collection | **Not deployed.** No scheduler, cloud service, or automatic five-minute loop is active. The collector currently supports manual execution. |
| Docker / container validation | **Not validated in an actual container.** `Dockerfile` and `.dockerignore` exist for deployment preparation, but the image has not been built or run in a real container. |

## Technology Stack

- **Python 3.11** (tested with Python 3.11.9)
- **Streamlit 1.69.0** for the local live station application
- **Plotly 7.3.0** for the live map and seven standalone HTML visualizations
- **pandas 3.1.2** for historical trip analysis and visualization data preparation
- **SQLite** through Python's standard-library `sqlite3` module
- **Python standard library** for GBFS requests (`urllib`), locking, tests (`unittest`), and file handling
- **Docker** configuration prepared but not validated in a container
- No forecasting or machine-learning framework is included yet

## Project Structure

```text
bay-wheels-forecast/
├── app/
│   ├── __init__.py
│   ├── chart.py                  # Plotly map and station display helpers
│   ├── gbfs_client.py            # Live GBFS fetching, parsing, joining, and quality rules
│   └── streamlit_app.py          # Streamlit live station map
├── data/                         # Local only; excluded by .gitignore
│   ├── raw/
│   │   ├── 202611-baywheels-tripdata.zip
│   │   └── gbfs_snapshots/
│   └── processed/
│       ├── *.csv                 # Generated historical summary tables
│       ├── station_inventory.sqlite
│       └── station_inventory.sqlite.lock
├── reports/
│   ├── figures/                  # Seven standalone Plotly HTML visualizations
│   └── phase*.md                 # Nine checkpoint reports
├── scripts/
│   ├── analyze_trip_data.py      # Historical trip analysis
│   ├── audit_station_database.py # Read-only SQLite audit
│   ├── collect_station_snapshot.py
│   ├── inspect_gbfs.py
│   ├── inspect_gbfs_details.py
│   ├── inspect_gbfs_quality.py
│   ├── inspect_trip_data.py
│   └── visualize_trip_data.py
├── tests/
│   ├── fixtures/                 # Mock GBFS discovery, information, and status JSON
│   ├── collector_process_worker.py
│   └── test_*.py
├── .dockerignore
├── .gitignore
├── Dockerfile
├── README.md
└── requirements.txt
```

`data/` is not present in a fresh clone because raw and processed data are excluded from Git.

## Windows Setup

These steps use PowerShell. Run all commands from the project root.

### Prerequisites

1. Windows 10 or 11.
2. Python 3.11 installed and available as `python`. Check with:

   ```powershell
   python --version
   ```

   If Python is not found, install Python 3.11 from python.org and enable the option to add Python to `PATH`.

3. Internet access for live GBFS requests. No API key is required.

### Create a Virtual Environment and Install Dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip check
```

If PowerShell blocks the activation script, either allow it for this process:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Or skip activation and call the environment's Python directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The commands below call `.\.venv\Scripts\python.exe` directly, so activation is optional. In Git Bash, use `.venv/Scripts/python.exe` instead.

`requirements.txt` lists the direct third-party packages only: `streamlit`, `plotly`, and `pandas`, each pinned to the version used in this project.

## Launch the Streamlit Application

```powershell
.\.venv\Scripts\python.exe -m streamlit run app\streamlit_app.py
```

Streamlit normally opens the app in a browser. If it does not, open `http://localhost:8501`. Press `Ctrl+C` in the terminal to stop it.

The application fetches live GBFS feeds. It caches a snapshot for up to 60 seconds and provides a **Refresh live data** button. If a feed request fails, it shows an error instead of stale map data.

## Run the Live GBFS Collector

The collector performs one manual collection per command. It is not scheduled.

```powershell
.\.venv\Scripts\python.exe scripts\collect_station_snapshot.py
```

By default, one run writes:

- Raw JSON responses to `data\raw\gbfs_snapshots\`
- The SQLite database to `data\processed\station_inventory.sqlite`
- The lock file to `data\processed\station_inventory.sqlite.lock`

The collector creates missing parent directories and requires internet access. To see all options:

```powershell
.\.venv\Scripts\python.exe scripts\collect_station_snapshot.py --help
```

Options include `--database`, `--raw-dir`, `--timeout`, `--max-attempts`, `--retry-backoff`, `--stale-after-seconds`, `--lock-wait-seconds`, and `--log-level`. Use temporary paths when experimenting if you do not want to change your local collection database.

Run the read-only database audit with:

```powershell
.\.venv\Scripts\python.exe scripts\audit_station_database.py
```

No scheduler or continuous cloud collection is configured. Do not treat this command as a production scheduled job.

## Run the Historical Analysis

The default input is `data\raw\202611-baywheels-tripdata.zip`. The script writes 12 summary CSV tables and runs reconciliation checks.

```powershell
.\.venv\Scripts\python.exe scripts\analyze_trip_data.py
```

This step requires internet access because it fetches current GBFS `station_information` through the discovery document for exact historical station-ID mapping. It does not train a model or create forecasts. Optional arguments include `--input` and `--output-dir`; use `--help` for details.

The input file used in the included reports has 469,832 trips for November 2026. See `reports/phase1_initial_analysis.md` for the data-quality findings and processed table descriptions.

## Run the Visualization Generation Script

After the historical analysis tables exist in `data\processed\`, run:

```powershell
.\.venv\Scripts\python.exe scripts\visualize_trip_data.py
```

This writes seven HTML files to `reports\figures\`. It reads the saved station metadata snapshot at `data\processed\station_information_metadata.csv`. If that file is missing, or if you pass `--refresh-metadata`, the script fetches live GBFS `station_information` and saves a new snapshot.

The script validates the input tables and geographic mapping before writing figures. Optional arguments include `--processed-dir`, `--figures-dir`, `--metadata`, and `--refresh-metadata`; use `--help` for details. See `reports/phase1_visualizations.md` for the chart descriptions and known coverage limits.

## Run the Automated Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The suite currently contains 85 tests. The tests use mocked feeds, local fixtures, and temporary directories. They do not need live network access or the local production database.

## Data Sources and Attribution

- **Live Bay Wheels GBFS 2.3:** Discovery feed at `https://gbfs.lyft.com/gbfs/2.3/bay/gbfs.json`. The station_information and station_status URLs are resolved from the English block of the discovery feed at runtime.
- **Bay Wheels historical trip data:** The November 2026 trip archive from the Bay Wheels public data bucket: `https://s3.amazonaws.com/baywheels-data/202611-baywheels-tripdata.zip`. The official data index is `https://s3.amazonaws.com/baywheels-data/index.html`, and the system-data page is `https://lyft.com/bikes/bay-wheels/system-data`.
- **Basemap tiles:** The geographic map uses OpenStreetMap tiles. Follow OpenStreetMap's attribution and usage requirements when using or publishing that visualization.

The data-license agreement referenced by the official system-data page is `https://baywheels-assets.s3.amazonaws.com/data-license-agreement.html`. Its terms were not reviewed during the data-inspection checkpoints.

## Data and Licensing Notes

This is an independent educational project. It is not affiliated with or endorsed by Lyft or Bay Wheels. Bay Wheels and Lyft names and marks belong to their respective owners.

Raw Bay Wheels datasets are excluded from this repository. Users must review the current data license before redistributing data or publishing derived materials. This project does not claim that the license permits any specific use, redistribution, or publication. No project-wide license file has been added yet; the repository is private initially.

## Why Raw and Processed Data Are Excluded from Git

The `.gitignore` rules intentionally exclude:

- `data/raw/` — the historical trip ZIP and raw GBFS JSON snapshots
- `data/processed/` — processed CSV tables, the SQLite database, and the database lock file
- `.venv/` and Python cache files
- local logs, temporary files, secrets, and database files outside `data/`

These files are kept local because they are large, change over time, may contain licensed data, and are not needed to run the code. The SQLite database and lock file are mutable local state. Do not force-add them to Git.

## Obtain or Regenerate the Required Data

A fresh clone does not contain a `data/` folder. Create the folders before downloading the historical archive:

```powershell
New-Item -ItemType Directory -Force -Path data\raw\gbfs_snapshots, data\processed | Out-Null
```

### 1. Historical Trip Archive

Download the November 2026 archive from the official source:

```powershell
curl.exe -L -o data\raw\202611-baywheels-tripdata.zip "https://s3.amazonaws.com/baywheels-data/202611-baywheels-tripdata.zip"
```

The copy used in the included reports has size 23,363,338 bytes and SHA-256:

```text
72632967c8e9dc1566bda5faa1109d6106fb7537ecda7f3da5a9fd76975e063d
```

Check the current official source before relying on that version. The upstream filename or content can change.

### 2. Processed Historical Tables

Run the historical analysis as shown above:

```powershell
.\.venv\Scripts\python.exe scripts\analyze_trip_data.py
```

This creates 12 CSV tables in `data\processed\`. It needs internet access for live GBFS station mapping.

### 3. Station Metadata and HTML Figures

Run the visualization script:

```powershell
.\.venv\Scripts\python.exe scripts\visualize_trip_data.py
```

If `data\processed\station_information_metadata.csv` is absent, the script fetches and saves the metadata snapshot. Use `--refresh-metadata` to replace an existing snapshot with current GBFS data. The output is written to `reports\figures\`.

### 4. Live GBFS Snapshots and Collector Database

Run the collector manually:

```powershell
.\.venv\Scripts\python.exe scripts\collect_station_snapshot.py
```

This creates raw JSON files under `data\raw\gbfs_snapshots\` and the SQLite database under `data\processed\`. It requires internet access and adds one snapshot per run.

### 5. Automated Tests Without Local Data

The automated tests do not need the downloaded archive, the production database, or live feeds. They create their own temporary fixtures and paths.

## Known Limitations and Future Work

### Current Limitations

- **No historical forecast is available.** Feature engineering, label design, model training, backtesting, and forecast delivery have not started.
- **No continuous collection is deployed.** The collector is manual and has no built-in schedule, cloud deployment, or monitoring. Cloud preparation is documented only; no cloud resources were created.
- **Docker is not validated.** The `Dockerfile` was prepared for the collector, but no real image build or Linux container test has been completed. The Linux `fcntl` lock path has not been tested in an actual Linux container.
- **Historical scope is one month.** The current reports analyze November 2026 only, with 469,832 trips. They are not a general forecasting dataset.
- **Missing station tags:** Some historical trips have no origin or destination station ID. Station-level tables include tagged legs only; exact ID matching is used and no coordinates are guessed.
- **Timestamps:** Historical timestamps are kept as naive local times, not converted to UTC. The reports document the related duration anomalies and DST handling.
- **Feed quality:** Live GBFS reports can be stale or delayed. The collector stores the real feed timestamps and flags stale records, but does not guarantee real-time accuracy.
- **Manual collector limits:** One writer is allowed per database path. The lock covers the normal CLI path, raw files can remain after a hard kill, and the lock file stays on disk as metadata after a run.
- **No retention or backup automation:** Raw-file retention, database backups, and restore procedures are not implemented.
- **Visualization coverage:** The map uses exact historical ID to GBFS `short_name` matches. Some stations are excluded and listed in the map page.

### Planned Future Work

- Build historical features and labels for station availability.
- Develop and backtest a forecasting model, then document its accuracy limits.
- Validate the collector in a real Linux container and test persistence and locking across container restarts.
- Add a scheduling and retention plan after deployment requirements are approved.
- Add backups, monitoring, and operational checks if continuous collection is enabled.
- Expand historical coverage beyond the current November 2026 dataset.
