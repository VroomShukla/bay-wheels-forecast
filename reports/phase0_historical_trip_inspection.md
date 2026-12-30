# Phase 0B — Historical Trip-Data Inspection

**Project:** Bay Wheels Station Availability Forecasting

**Checkpoint:** 0B — Historical Trip-Data Inspection

## 1. Inspection Metadata

- **Inspection date:** 2026-12-29 (Tuesday)
- **Inspection window:** 19:35–19:43 UTC (11:35–11:43 PST; local UTC−8)
- **Workspace:** `<project-root>`
- **Runtime:** Python 3.11.9, standard library only (`urllib.request`, `zipfile`, `csv`, `hashlib`, `zlib`/`zipfile`, `datetime`, `collections`). No packages installed. No virtual environment created.
- **Artifacts created in this checkpoint:**
  - `scripts/inspect_trip_data.py` — reusable streaming inspector for CSV/ZIP trip files, with live GBFS station-ID comparison
  - `reports/phase0_historical_trip_inspection.md` — this report
  - `data/raw/202611-baywheels-tripdata.zip` — the one selected raw dataset (23.36 MB; local only, not committed)
  - `.gitignore` — excludes `data/raw/`, `data/processed/`, Python caches, and virtual environments
- **Phase 0A files were not modified:** `scripts/inspect_gbfs.py`, `scripts/inspect_gbfs_details.py`, `scripts/inspect_gbfs_quality.py`, and `reports/phase0_live_feed_inspection.md` remain as created in Checkpoint 0A.
- **Git:** The workspace is still not a Git repository. No `git init`, commit, or push was run.
- **Raw-data policy:** Only one archive was downloaded. It is stored under `data/raw/`, which is excluded by `.gitignore`.

## 2. Official Historical Data Index (Task 1)

### 2.1 Sources Retrieved

| Source | URL | HTTP | Size | Notes |
|---|---|---|---|---|
| Official download index | `https://s3.amazonaws.com/baywheels-data/index.html` | `200` | 6,430 bytes | `Content-Type: text/html`; `Last-Modified: Fri, 07 Jun 2019 20:52:29 GMT` |
| Underlying S3 bucket listing | `https://s3.amazonaws.com/baywheels-data/?list-type=2&delimiter=/` | `200` | 27,463 bytes | XML `ListBucketResult`; this is what the index page loads with JavaScript |
| Official system-data page | `https://lyft.com/bikes/bay-wheels/system-data` | `200` | 126,897 bytes | HTML page describing the public trip data and license |

The web-fetch tool was temporarily unavailable, so these pages were retrieved directly with `curl`. `index.html` is a small JavaScript shell that requests the S3 bucket listing and renders the file table in the browser. Retrieving the bucket listing XML directly gave the actual list of keys.

**Bucket listing facts:**

- Bucket name: `baywheels-data`
- `KeyCount`: **108**
- `IsTruncated`: `false`
- `CommonPrefixes`: **0** — all files are in the bucket root (no subfolders)
- 108 keys = **107 historical trip-data ZIP files** + `index.html`

### 2.2 Available Historical Data Files

All 107 data files are ZIP archives named by period. They are organized as:

- **2017:** one annual archive (`2017-fordgobike-tripdata.csv.zip`).
- **2018-01 through 2026-11:** monthly archives, with one missing month (**2020-04**), for 106 monthly files.

| Year | Files | Months covered | Total archive size (MB, decimal) | Naming notes |
|---|---:|---|---:|---|
| 2017 | 1 | annual file | 15.15 | `2017-fordgobike-tripdata.csv.zip` |
| 2018 | 12 | Jan–Dec | 58.38 | `YYYYMM-fordgobike-tripdata.csv.zip` |
| 2019 | 12 | Jan–Dec | 82.43 | `fordgobike` Jan–Apr; `baywheels` May–Dec |
| 2020 | 11 | Jan–Mar, May–Dec | 73.34 | April is missing |
| 2021 | 12 | Jan–Dec | 80.94 | `YYYYMM-baywheels-tripdata.csv.zip` |
| 2022 | 12 | Jan–Dec | 99.32 | `202211-baywheeels-tripdata.csv.zip` has a typo (three `e`s) |
| 2023 | 12 | Jan–Dec | 101.67 | `YYYYMM-baywheels-tripdata.csv.zip` |
| 2024 | 12 | Jan–Dec | 137.35 | `YYYYMM-baywheels-tripdata.csv.zip` |
| 2025 | 12 | Jan–Dec | 180.75 | 202503 and 202510 are named `...-tripdata.zip` (no `.csv` in the name) |
| 2026 | 11 | Jan–Nov | 234.28 | 202601, 202604, 202610, 202611 use `...-tripdata.zip`; 202609 is named `202609-lyftbikes-tripdata.zip` |
| **Total** | **107** | **2017 annual + 2018-01 to 2026-11 monthly, except 2020-04** | **~1,063.6** | All 107 have a `.zip` suffix |

**Date coverage of the archive:** earliest file is the 2017 annual file; monthly coverage runs from **2018-01** through **2026-11**, with **2020-04 missing**. The latest file was last modified on S3 at **2026-12-07T15:05:05Z** (`202611-baywheels-tripdata.zip`). Only the selected 2026-11 file was downloaded and opened; the trip dates inside the other files were not verified.

**Download URLs:** Every file is at the bucket root:

```text
https://s3.amazonaws.com/baywheels-data/<filename>
```

Examples (exact keys from the listing):

- `https://s3.amazonaws.com/baywheels-data/2017-fordgobike-tripdata.csv.zip`
- `https://s3.amazonaws.com/baywheels-data/201801-fordgobike-tripdata.csv.zip`
- `https://s3.amazonaws.com/baywheels-data/201905-baywheels-tripdata.csv.zip`
- `https://s3.amazonaws.com/baywheels-data/202211-baywheeels-tripdata.csv.zip`
- `https://s3.amazonaws.com/baywheels-data/202609-lyftbikes-tripdata.zip`
- `https://s3.amazonaws.com/baywheels-data/202611-baywheels-tripdata.zip`

**Formats:** All 107 data keys end in `.zip`. The selected archive was verified as a valid ZIP containing one CSV. Other archives were not opened in this checkpoint.

**File sizes:** File sizes are available from the S3 listing (`<Size>` in bytes) and from HTTP `HEAD` (`Content-Length`). Across the 107 archives, sizes range from **2,890,294 bytes (2.89 MB, 201802)** to **34,384,597 bytes (34.38 MB, 202610)**. All are below the 250 MB limit; the total archive collection is about **1.06 GB**, which was not downloaded.

### 2.3 Official System-Data Page

The system-data page describes the public trip data and links to the S3 index and the data-license agreement (`https://baywheels-assets.s3.amazonaws.com/data-license-agreement.html`; license terms were not reviewed in this checkpoint).

The page lists these advertised fields:

- Trip Duration (seconds)
- Start Time and Date; End Time and Date
- Start Station ID, Name, Latitude, Longitude
- End Station ID, Name, Latitude, Longitude
- Ride ID
- User Type (Subscriber or Customer)

**The actual downloaded file differs from that description** (verified from the file itself, not assumed):

- There is **no trip-duration column**; duration must be computed as `ended_at - started_at`.
- There is **no `user_type` column**; the actual field is `member_casual` with values `member` / `casual`.
- There is an additional **`rideable_type`** column (`electric_bike` / `classic_bike`).
- There is **no `bike_id`** column.
- The actual timestamp format and station-ID format are described in Section 4 below.

## 3. Selected Dataset and Download (Tasks 2 and 3)

### 3.1 Selection

**Selected file:** `202611-baywheels-tripdata.zip`

**Download URL:** `https://s3.amazonaws.com/baywheels-data/202611-baywheels-tripdata.zip`

**Why this file:**

- It is the **most recent complete month** in the official index (2026-11), published on 2026-12-07. December 2026 is not yet published in the index (inspection date 2026-12-29).
- It is small and manageable: **23.36 MB** (22.28 MiB), well below the 250 MB limit.
- The filename comes directly from the official S3 listing; the URL was built as bucket root + key. No filename or URL was guessed.
- It is a single-month file with a clearly identifiable date range (2026-11), which makes it suitable as a schema, timestamp, and station-ID inspection sample.
- Being the newest published month makes its schema the best available candidate for comparison with the current live GBFS feeds.

**Size check before download (`HTTP HEAD`):**

- `HTTP/1.1 200 OK`
- `Content-Length: 23363338`
- `Content-Type: application/zip`
- `Last-Modified: Mon, 07 Dec 2026 15:05:05 GMT`
- `Accept-Ranges: bytes`
- `ETag: "24df5834a0d9fab6fabd05d7dbeab34a-2"`

**Download and local file:**

| Property | Value |
|---|---|
| Download result | HTTP `200`; 23,363,338 bytes downloaded in 3.43 s (about 6.81 MB/s) |
| Local path | `data/raw/202611-baywheels-tripdata.zip` |
| Local size | 23,363,338 bytes = 23.36 MB (22.28 MiB) |
| SHA-256 | `72632967c8e9dc1566bda5faa1109d6106fb7537ecda7f3da5a9fd76975e063d` |
| Archive CRC check (`ZipFile.testzip()`) | `None` (no bad members) |

### 3.2 Archive Contents

| Member | Uncompressed size | Compressed size | Member timestamp |
|---|---:|---:|---|
| `202611-baywheels-tripdata.csv` | 100,098,934 bytes (100.10 MB) | 23,363,182 bytes | 2026-12-04 14:39:18 |

- Exactly **one** file in the ZIP.
- The member is a **CSV** file.
- First bytes: `"ride_id"...`; **UTF-8 without BOM**.
- Delimiter: comma. Line endings: CRLF (`\r\n`).
- The CSV was streamed row by row from the ZIP; it was not loaded into memory all at once.

## 4. File Inspection Results (Task 3)

### 4.1 Actual Schema

The CSV has **13 columns**. Column names are quoted in the header. There are no duplicate column names, and every data row has all 13 fields (0 row-width anomalies).

| # | Column | Non-empty rows | Empty rows | Observed values / notes |
|---:|---|---:|---:|---|
| 0 | `ride_id` | 469,832 (100.00%) | 0 | numeric string, 13–19 digits, all unique |
| 1 | `rideable_type` | 469,832 (100.00%) | 0 | `electric_bike` 394,582; `classic_bike` 75,250 |
| 2 | `started_at` | 469,832 (100.00%) | 0 | local timestamp `YYYY-MM-DD HH:MM:SS.mmm` |
| 3 | `ended_at` | 469,832 (100.00%) | 0 | local timestamp `YYYY-MM-DD HH:MM:SS.mmm` |
| 4 | `start_station_name` | 398,756 (84.87%) | 71,076 (15.13%) | text; 1 row has trailing whitespace |
| 5 | `start_station_id` | 398,756 (84.87%) | 71,076 (15.13%) | station short code (string) |
| 6 | `end_station_name` | 395,130 (84.10%) | 74,702 (15.90%) | text; 1 row has trailing whitespace |
| 7 | `end_station_id` | 394,844 (84.04%) | 74,988 (15.96%) | station short code (string) |
| 8 | `start_lat` | 469,832 (100.00%) | 0 | numeric, 37.3–37.88534088973987 |
| 9 | `start_lng` | 469,832 (100.00%) | 0 | numeric, −122.511208 to −121.86 |
| 10 | `end_lat` | 469,432 (99.91%) | 400 (0.09%) | numeric; 37.26–37.93 where present |
| 11 | `end_lng` | 469,432 (99.91%) | 400 (0.09%) | numeric; −122.53 to −121.81 where present |
| 12 | `member_casual` | 469,832 (100.00%) | 0 | `member` 362,405; `casual` 107,427 |

- **No null tokens** (`null`, `none`, `na`, `nan`) were found. Missing values are empty strings.
- `end_station_name` is non-empty on **286 rows where `end_station_id` is empty**. There are **0 rows** with `end_station_id` present and `end_station_name` empty, and **0** such mismatches for start stations.

### 4.2 Sample Records

First two data rows, exact values from the file:

```json
{"ride_id": "9171685389105955783", "rideable_type": "electric_bike", "started_at": "2026-11-11 09:10:29.272", "ended_at": "2026-11-11 09:29:05.704", "start_station_name": "Taylor St at Columbus Ave", "start_station_id": "SF-B24-1", "end_station_name": "Illinois St at 20th St", "end_station_id": "SF-O30-2", "start_lat": "37.80330737378947", "start_lng": "-122.41489757374517", "end_lat": "37.7603435", "end_lng": "-122.387449", "member_casual": "member"}
{"ride_id": "5678484442237767513", "rideable_type": "electric_bike", "started_at": "2026-11-10 17:24:30.705", "ended_at": "2026-11-10 17:44:05.760", "start_station_name": "", "start_station_id": "", "end_station_name": "11th St at Natoma St", "end_station_id": "SF-K24", "start_lat": "37.76", "start_lng": "-122.39", "end_lat": "37.7735069", "end_lng": "-122.4160402", "member_casual": "member"}
```

The first row has both station IDs and high-precision coordinates. The second row has a blank start station and name, rounded start coordinates (2 decimal places), and a tagged end station.

### 4.3 Row Count and Date Coverage

- **Rows inspected:** **469,832 data rows** (all rows streamed; header excluded). The only member (`202611-baywheels-tripdata.csv`) contains all 469,832 rows.
- **started_at coverage:** `2026-11-01 00:00:03.253` to `2026-11-30 23:58:47.402`. All 469,832 starts fall in **2026-11**.
- **ended_at coverage:** `2026-11-01 00:00:57.412` to `2026-12-01 01:22:55.161`. **13** trips that start in November end on **2026-12-01**.
- **Days with trips:** 30 (all days of November 2026).
- **Trips per day:** min **5,450** (2026-11-29), max **23,424** (2026-11-04), mean **15,661.1**.
  - Lowest-trip days: 2026-11-29 (5,450), 2026-11-18 (7,054), 2026-11-26 (7,177; Thanksgiving).
  - Highest-trip days: 2026-11-04 (23,424), 2026-11-10 (22,779), 2026-11-05 (22,616).

### 4.4 Duplicate Findings

- **Ride IDs:** 469,832 rows, 469,832 non-empty IDs, **469,832 distinct IDs**, **0 duplicate ride IDs**, **0 blank ride IDs**.
- Ride ID lengths (characters): 19 digits: 418,536; 18: 46,055; 17: 4,718; 16: 482; 15: 35; 14: 4; 13: 2. All are numeric strings, no non-digit characters.
- Keep `ride_id` as a string; 19-digit values exceed safe integer precision in common numeric types.
- **Duplicate column names:** none. **Row-width anomalies:** none. **Duplicate live GBFS `short_name`:** none.

### 4.5 Timestamp Formats

- Both `started_at` and `ended_at` use exactly one pattern for all 469,832 rows:
  - **`YYYY-MM-DD HH:MM:SS.mmm`** (space between date and time; 3 fractional-second digits; no `T`, no timezone name, no `Z`, no UTC offset).
  - Example: `2026-11-11 09:10:29.272`.
- **Fractional digits:** 3 for all rows; **timestamps with explicit UTC offset:** 0; **parse failures:** 0.
- **Timezone is not declared in the file.** Evidence indicates the timestamps are local Pacific time:
  - 104 trips have `ended_at` earlier than `started_at`, and **all 104 start on 2026-11-01 between 01:00 and 01:59** — the hour of the US Pacific daylight-saving fall-back (clocks go back from 02:00 PDT to 01:00 PST).
  - Hour-of-day counts peak at 08:00 and 17:00, consistent with local commute times.
  - The file itself does not state a timezone or DST rule. Treat times as local Pacific time only after confirming this for the project; handle the repeated 01:00–01:59 hour explicitly.
- **Duration** (computed, since there is no duration column):
  - mean **692.2 s** (11.5 min); min **−3,280.035 s**; max **28,869.266 s** (about 8 h 1 min).
  - negative: **104** (0.02%; all at the DST fall-back described above); zero: 0; > 2 hours: **869** (0.18%); > 24 hours: 0.
  - Negative-duration example: ride `3362205206587719080`, `started_at` `2026-11-01 01:37:43.007`, `ended_at` `2026-11-01 01:12:23.504` (−1,519.503 s).

### 4.6 Station ID Formats

Station IDs in this file are **short station codes** (strings), not the UUID/numeric `station_id` values in the live GBFS `station_information` feed.

- **Distinct IDs:** 669 distinct `start_station_id`, 669 distinct `end_station_id`, 668 in common, **670 distinct IDs in union**.
- **Missing IDs:** 71,076 blank `start_station_id` (15.13%), 74,988 blank `end_station_id` (15.96%).
- **Format:** mostly uppercase letters, digits, and hyphens with a two-letter prefix (e.g., `SF-B24-1`, `SF-O30-2`, `SF-K24`, `BK-A0`, `SJ-M7-1`). No whitespace padding on IDs.
- **Most frequent shapes for `start_station_id` (distinct IDs):** `AA-A99` 259, `AA-A9` 177, `AA-A99-9` 124, `AA-A9-9` 39, `AA-AA99` 14, `AA-99` 9, `AA-A` 7, `AA-AA9` 6, `AA-AAA-99` 5, `AA-A99-A9` 5.
- **Prefixes before the first hyphen (start IDs):** SF 390, OK 104, SJ 81, BK 48, EM 15, DC 9, TI 7, GGP 2, `SF Depot` 2, LYFT 2 (plus dot-coded IDs without a prefix hyphen such as `L1.1`, `LW1.6`).
- **Lengths (distinct IDs):** 4 chars: 9; 5: 189; 6: 268; 7: 55; 8: 130; 9: 18; 34: 1.
- **13 of 670 IDs do not match `[A-Z0-9]+(-[A-Z0-9]+)*`:**
  - Dot-coded virtual-station IDs: `GGP-L1.5`, `GGP-L1.7`, `L1.1`, `L1.4`, `L1.11`, `L1.20`, `LW1.6`, `SF-PFA1.1`, `SF-PFA1.2`
  - `SF Depot` (space), `SF Depot-2 (Minnesota St Outbound)` (34 characters, spaces and parentheses), `SF I29-1` (space), `SF-K15-` (trailing hyphen)
  - `SF I29-1` and `SF-K15-` also exist **exactly** as live GBFS `short_name` values, so do not normalize those strings; exact string matching works.
- **ID-to-name conflicts:** 2 IDs map to more than one station name in the month — `SF-G23` (`Ellis St at Polk St` / `Myrtle St at Polk St`) and `BK-D1` (`Addison St at Fourth St` / `University Ave at Fourth St`). Both live GBFS names currently are `Ellis St at Polk St` and `University Ave at Fourth St`.
- **Use IDs as strings, not numbers**, and preserve exact characters (including spaces/punctuation where present) when joining.

### 4.7 Coordinates and Categories

- **Start coordinates:** 469,832 numeric (no missing, no non-numeric); `start_lat` 37.3–37.88534088973987; `start_lng` −122.511208 to −121.86.
- **End coordinates:** 400 missing (0.09%; both `end_lat` and `end_lng`); 469,432 numeric; `end_lat` 37.26–37.93; `end_lng` −122.53 to −121.81.
- All coordinates fall within a broad Bay Area range (37.0–38.5 lat, −123.0 to −121.5 lng); 0 out-of-range values.
- **Blank station ID but coordinates present:** start 71,076; end 74,588. All blank-ID coordinate values are rounded to **1 or 2 decimal places** (start: 11,966 at 1 dp, 59,110 at 2 dp; end: 12,509 at 1 dp, 62,079 at 2 dp). Station-tagged rows have high-precision coordinates. This means blank-ID trips cannot be reliably assigned to a station by nearest-coordinate matching without a separate rule.
- The 400 rows with missing end coordinates all have an empty `end_station_id` (0 rows have an end station ID with missing end latitude). Their computed durations range from 236.4 s to 14,398.3 s; 214 of the 400 are longer than 2 hours.
- **Rideable type:** `electric_bike` 394,582 (83.98%); `classic_bike` 75,250 (16.02%).
- **Member type:** `member` 362,405 (77.14%); `casual` 107,427 (22.86%).

## 5. Data Usefulness Check (Task 4)

### 5.1 Required Information

| Analysis need | Present? | Observed evidence |
|---|---|---|
| Trip departure times | **Yes** | `started_at` present and parseable for **469,832 / 469,832 (100%)** rows; millisecond precision; local time (no offset). |
| Trip arrival times | **Yes** | `ended_at` present and parseable for **469,832 / 469,832 (100%)** rows; 13 trips end on 2026-12-01. |
| Origin stations | **Partial** | `start_station_id` present on **398,756 / 469,832 (84.87%)** trips; 669 distinct origin IDs; **71,076 trips (15.13%) have no origin station ID**. |
| Destination stations | **Partial** | `end_station_id` present on **394,844 / 469,832 (84.04%)** trips; 669 distinct destination IDs; **74,988 trips (15.96%) have no destination station ID**. |
| Station-level departures and arrivals | **Yes, for station-tagged trips** | Departure counts by `start_station_id` and arrival counts by `end_station_id` are computable. **348,888 trips (74.26%) have both IDs**; 49,868 (10.61%) only start; 45,956 (9.78%) only end; **25,120 (5.35%) have neither**. |
| Hour-of-day and weekday patterns | **Yes** | All 24 hours and all 7 weekdays have trips; distributions follow below. |

**Station-assignment combinations:**

- Both origin and destination station IDs: **348,888 (74.26%)**
- Start only: **49,868 (10.61%)**
- End only: **45,956 (9.78%)**
- Neither: **25,120 (5.35%)**
- Blank station IDs are concentrated in electric bikes: blank start IDs are 71,048 electric / 28 classic; blank end IDs are 74,513 electric / 475 classic.

### 5.2 Hour-of-Day and Weekday Patterns

**Start hour (`started_at`, local time from the file):**

| Hour | Trips | Share | Hour | Trips | Share |
|---:|---:|---:|---:|---:|---:|
| 00 | 4,795 | 1.02% | 12 | 26,810 | 5.71% |
| 01 | 3,820 | 0.81% | 13 | 26,987 | 5.74% |
| 02 | 1,915 | 0.41% | 14 | 27,492 | 5.85% |
| 03 | 751 | 0.16% | 15 | 32,116 | 6.84% |
| 04 | 763 | 0.16% | 16 | 41,414 | 8.81% |
| 05 | 2,434 | 0.52% | 17 | **46,799** | **9.96%** |
| 06 | 8,127 | 1.73% | 18 | 36,358 | 7.74% |
| 07 | 21,147 | 4.50% | 19 | 25,390 | 5.40% |
| 08 | **36,106** | **7.68%** | 20 | 18,450 | 3.93% |
| 09 | 28,924 | 6.16% | 21 | 14,653 | 3.12% |
| 10 | 23,313 | 4.96% | 22 | 10,673 | 2.27% |
| 11 | 23,917 | 5.09% | 23 | 6,678 | 1.42% |

The day has clear commute peaks at **08:00** and **17:00**, with the lowest counts at 03:00–04:00.

**Weekday (`started_at`, Monday first):**

| Weekday | Trips | Share |
|---|---:|---:|
| Monday | 84,171 | 17.92% |
| Tuesday | 72,625 | 15.46% |
| Wednesday | 63,983 | 13.62% |
| Thursday | 68,074 | 14.49% |
| Friday | 58,563 | 12.46% |
| Saturday | 62,040 | 13.20% |
| Sunday | 60,376 | 12.85% |

All weekdays and all hours are represented, so hour-of-day and weekday features can be built. This is one month only (November 2026, including Thanksgiving and the DST change), so seasonal and holiday generalization is not established.

### 5.3 Station-Level Counts

- Departures per station range from **1 to 4,388**; arrivals per station range from **1 to 4,707**.
- Top origin stations (departures):

| `start_station_id` | Name | Departures |
|---|---|---:|
| `SF-J29` | San Francisco Caltrain Station - Townsend St | 4,388 |
| `SF-E29-2` | Market St at Steuart St | 3,609 |
| `SF-G27` | Powell St BART North | 3,449 |
| `SF-E23` | Jackson St at Polk St | 3,049 |
| `SF-J23-1` | Market St at 10th St | 3,014 |

- Top destination stations (arrivals):

| `end_station_id` | Name | Arrivals |
|---|---|---:|
| `SF-J29` | San Francisco Caltrain Station - Townsend St | 4,707 |
| `SF-G27` | Powell St BART North | 3,810 |
| `SF-E29-2` | Market St at Steuart St | 3,805 |
| `SF-F28-2` | Montgomery St BART | 3,019 |
| `SF-J23-1` | Market St at 10th St | 2,961 |

Station-level departures and arrivals can be computed from `start_station_id` / `end_station_id` and `started_at`. Trips with blank station IDs are not attributable to a station from the ID fields. **No historical station inventory was reconstructed; that is outside this checkpoint.**

### 5.4 Comparison with Live GBFS Station IDs

**Live check:** 2026-12-29T19:39:25 UTC (GBFS `station_information` `last_updated` 2026-12-29T19:38:39Z; discovery HTTP 200; GBFS version 2.3). The station_information URL was discovered dynamically from `gbfs.json` (`https://gbfs.lyft.com/gbfs/2.3/bay/en/station_information.json`).

| Check | Result |
|---|---|
| Live stations | 661, 661 unique `station_id` |
| Live `station_id` formats | 484 UUID strings + 177 pure 19-digit numeric strings |
| Live `short_name` | 634 present (all unique); 27 virtual stations have no `short_name` |
| Overlap of live `station_id` set and live `short_name` set | 0 |
| Historical distinct station IDs (union) | 670 |
| Historical IDs matching live `station_id` exactly | **0 (0.00%)** |
| Historical IDs matching live `short_name` exactly | **633 (94.48%)** |
| Historical IDs matching neither | **37 (5.52%)** |
| Origin-tagged trips matching live `short_name` | **394,824 / 398,756 (99.01%)**; unmatched 3,932 (0.99%) |
| Destination-tagged trips matching live `short_name` | **390,716 / 394,844 (98.95%)**; unmatched 4,128 (1.05%) |
| Live `short_name` values absent from historical file | 1 (`SF-C27`) |

**The historical station IDs must be joined to live GBFS through `short_name`, not `station_id`.** The historical `start_station_id` / `end_station_id` values use the same format and, for 633 of 670 IDs, the exact same strings as live GBFS `short_name`. Matching historical IDs to live `station_id` gives zero matches. Examples of the mapping:

| Historical station ID | Trips (origin + destination) | Live `station_id` | Live name |
|---|---:|---|---|
| `SF-J29` | 9,095 | `ea11aa7f-c070-46a4-a074-70604340efa2` | San Francisco Caltrain Station - Townsend St |
| `SF-E29-2` | 7,414 | `84b1ea89-19b6-4f78-92e2-2a161f75e67e` | Market St at Steuart St |
| `SF-G27` | 7,259 | `1b13a386-c5f4-42cc-bc3b-ded95982e090` | Powell St BART North |
| `SF-J23-1` | 5,975 | `a9c46d92-b21e-489a-b922-3deb4ec1ab35` | Market St at 10th St |
| `SF-E23` | 5,903 | `ed438146-1615-45c6-bf54-07e2de0adcf1` | Jackson St at Polk St |

**The 37 unmatched historical IDs:**

- **29 IDs have virtual-station names** (`VIRTUAL STATION: ...`), covering 3,883 origin+destination legs. These include dot-coded IDs such as `GGP-L1.5`, `L1.4`, `LW1.6`, and `SF-PFA1.1`. The live GBFS has 27 virtual stations with numeric `station_id` values and **no `short_name`**, so those historical virtual IDs cannot be matched to current live stations by `short_name`.
- **8 other IDs** cover 4,177 legs:
  - `SF-D29` — Pier 1/2 at The Embarcadero — 2,485 legs
  - `SF-O22` — Mission Playground — 1,550 legs
  - `SF Depot-2 (Minnesota St Outbound)` — 50 legs
  - `SF Depot` — 49 legs
  - `DC-05` — Westlake Library — 17 legs
  - `MM-26` — Micromobility 2026 — 16 legs
  - `LYFT-SF01` — Howard Internal Monolith — 8 legs
  - `LYFT-SF02` — Firmware Test Charging Internal Howard — 2 legs

These unmatched IDs include retired/renamed stations, depot/event records, and internal test stations. Any historical-to-live station mapping must decide how to handle them (map by name/coordinates where possible, or exclude), while leaving records unassigned rather than silently dropping them.

**Live `short_name` format notes:** live short names mostly follow the same short-code pattern. Two live short names do not match `[A-Z0-9]+(-[A-Z0-9]+)*` — `SF I29-1` (Bryant St at 2nd St) and `SF-K15-` (Fell St at Stanyan St) — and both appear identically in the historical file. Match strings exactly; do not strip spaces or trailing hyphens.

## 6. Data-Quality Problems and Limitations

1. **No timezone label; DST ambiguity.** Timestamps are `YYYY-MM-DD HH:MM:SS.mmm` with no offset. **104 negative-duration trips** all start on 2026-11-01 at 01:00–01:59, matching the Pacific daylight-saving fall-back. The repeated hour cannot be ordered from naive timestamps, and any local-to-UTC conversion must handle DST. Evidence points to local Pacific time, but the file does not state this.
2. **About 15% of trips lack station IDs.** 71,076 trips (15.13%) have no `start_station_id`; 74,988 (15.96%) have no `end_station_id`; 25,120 (5.35%) have neither. Only 348,888 trips (74.26%) have both. Those rows have rounded coordinates (1–2 decimal places), so station attribution by nearest station is unreliable without an explicit rule. Station-level demand analysis must either restrict to station-tagged trips or define a separate handling rule.
3. **Some end-station fields are inconsistent.** 286 rows have an `end_station_name` but an empty `end_station_id`; 0 rows have an end ID with an empty name. Two rows contain the whitespace-padded station name `'Firmware Test Charging Internal Howard '` (test station).
4. **Missing end coordinates in 400 trips (0.09%).** All 400 have empty `end_station_id`, and 214 last longer than 2 hours. They cannot be used for destination-location analysis and likely represent incomplete/unreturned trips.
5. **Long and negative durations.** 869 trips (0.18%) last more than 2 hours (max about 8 h); 104 durations are negative because of the DST transition. The file has no duration column, so duration is derived from two naive timestamps. Define rules for excluding or flagging these records.
6. **Mixed and unusual station-ID formats.** Although 633 of 670 IDs match live `short_name`, 13 historical IDs contain dots, spaces, parentheses, or a trailing hyphen; 2 station IDs (`SF-G23`, `BK-D1`) map to two different names during the month; 37 IDs (including 29 virtual-station IDs) match neither live `station_id` nor `short_name`.
7. **Virtual and test/depot records in the public file.** Historical virtual-station IDs have no live `short_name` counterpart. Depot (`SF Depot*`), internal (`LYFT-SF01/02`), event (`MM-26`), and test-charging records appear in the trip data. These should not be treated as regular demand stations without an explicit decision.
8. **Actual schema differs from the system-data page description.** No duration column, no `user_type`; actual fields include `rideable_type` and `member_casual`. The selected file has 13 columns; older years (2017–2020) were not inspected and may have different schemas or extra columns (for example, bike IDs in older Bay Wheels files). Only this 2026-11 file is verified.
9. **Single-month sample.** 2026-11 includes Thanksgiving, seasonal weather effects, and the DST change. Results such as weekday totals, top stations, and 15% missing station IDs describe this month only, not all months or years.
10. **Archive naming and coverage irregularities.** 2020-04 is absent. Some files omit `.csv` from the name, 2022-11 has a typo (`baywheeels`), and 2026-09 uses `lyftbikes`. Use the exact bucket keys rather than constructing names from a single pattern. All 107 archives are `.zip` by filename; only the selected one was verified as a valid ZIP/CSV.
11. **Live GBFS comparison is point-in-time.** Live station set and short names were checked on 2026-12-29. Station closures, renames, and short-name changes after that date are not reflected. 37 historical IDs do not map to live stations at this time.
12. **License terms were not reviewed.** The system-data page points to the Lyft Bike License Agreement; no legal interpretation is made here.
13. **Limitation of the raw-data handling.** The downloaded archive is kept only in `data/raw/` (local workspace) and is ignored by `.gitignore`; no raw data was committed.

## 7. Suitability and Checkpoint Decision

**Is the dataset suitable for the planned historical demand analysis? Yes, with the limits below.**

- It provides **complete, parseable departure and arrival timestamps** for all 469,832 trips, with millisecond precision, enabling hour-of-day, weekday, and duration analysis.
- It provides **origin and destination station IDs for 84.87% and 84.04% of trips**, respectively, and **both IDs for 74.26%**, enabling station-level departures and arrivals and station/hour/weekday demand features for station-tagged trips. All 24 hours and all 7 weekdays are populated.
- It maps to current live stations through **live GBFS `short_name`**: 633 of 670 historical IDs (94.48%) match, covering 99.01% of origin-tagged and 98.95% of destination-tagged trips. Direct matching to live GBFS `station_id` fails (0 matches), so the join key must be `short_name` with exact string matching.
- It does **not** assign about 15% of trips to stations; those records need exclusion or a separate rule. It has no timezone offset and contains a DST transition, 400 missing end-coordinate rows, 286 end-name-without-ID rows, and a small number of anomalous station IDs and test/depot records.
- It contains **no station inventory or capacity counts**, and no inventory was reconstructed. Inventory is a separate live-feed concern.
- Because only one month was inspected, conclusions about schema and mapping apply to 2026-11; earlier files need schema checks before use.

**Checkpoint 0B passes.**

- The official historical data index is accessible (HTTP 200) and the S3 listing was retrieved: 107 historical ZIP files plus `index.html`, spanning 2017 annual and monthly 2018-01 to 2026-11 except 2020-04.
- One manageable dataset was identified and downloaded: `202611-baywheels-tripdata.zip`, 23.36 MB, from its official S3 URL, with size confirmed by HEAD before download.
- The archive is valid ZIP containing one 100.10 MB CSV; its actual 13-column schema was verified from the file, not assumed.
- All 469,832 rows were streamed and inspected for missing values, duplicates, timestamps, station IDs, coordinates, and categories.
- The data contains useful departure/arrival, station, hour-of-day, and weekday information for station-level demand analysis with documented exclusions.
- Timestamps and station identifiers were inspected, and the historical station IDs were compared with live GBFS identifiers (`short_name` mapping, 94.48% of distinct IDs; 0% match to `station_id`).
- Limitations and data-quality problems are documented above.

## 8. Commands Used

Core commands executed (Git Bash on Windows; Python 3.11.9). Auxiliary parsing of the index/bucket XML, system-data page text, zip header samples, DST/coordinate details, and live GBFS format counts was done with inline `python - <<'PY' ... PY` standard-library snippets; those snippets are not saved as files. The reusable inspector is `scripts/inspect_trip_data.py`. Temporary outputs were written under `/tmp/bw0b` (outside the repository).

```bash
# 1. Fetch the official index page and system-data page
mkdir -p /tmp/bw0b && curl -sS -L -D /tmp/bw0b/index_headers.txt -o /tmp/bw0b/index.html -w "INDEX http_code=%{http_code} size=%{size_download} time=%{time_total}\n" https://s3.amazonaws.com/baywheels-data/index.html && curl -sS -L -A "Mozilla/5.0" -o /tmp/bw0b/system_data.html -w "SYSTEM_DATA http_code=%{http_code} size=%{size_download} time=%{time_total}\n" https://lyft.com/bikes/bay-wheels/system-data; ls -la /tmp/bw0b

# 2. Fetch the S3 bucket XML listing that index.html loads, and parse it with inline Python
TMPW=$(cygpath -w /tmp/bw0b)
curl -sS -L -o /tmp/bw0b/bucket_root.xml -w "BUCKET_ROOT http_code=%{http_code} size=%{size_download}\n" "https://s3.amazonaws.com/baywheels-data/?list-type=2&delimiter=/"
head -c 3000 /tmp/bw0b/bucket_root.xml
# Inline Python (stdlib) parsed /tmp/bw0b/system_data.html and /tmp/bw0b/bucket_root.xml
# and printed the 108 keys, sizes, year totals, month coverage, and missing months.

# 3. Verify size of the selected file, download it, hash it, inspect the archive
curl -sS -I "https://s3.amazonaws.com/baywheels-data/202611-baywheels-tripdata.zip" | tr -d '\r' | grep -Ei 'HTTP/|Content-Length|Last-Modified|Content-Type|ETag|Accept-Ranges'
mkdir -p data/raw
curl -sS -L -o data/raw/202611-baywheels-tripdata.zip -w "http_code=%{http_code} size_download=%{size_download} time=%{time_total}s speed=%{speed_download}B/s\n" "https://s3.amazonaws.com/baywheels-data/202611-baywheels-tripdata.zip"
ls -l data/raw/202611-baywheels-tripdata.zip; sha256sum data/raw/202611-baywheels-tripdata.zip
python -m zipfile -l data/raw/202611-baywheels-tripdata.zip

# 4. Stream-inspect the CSV and compare station IDs with live GBFS
python scripts/inspect_trip_data.py data/raw/202611-baywheels-tripdata.zip > /tmp/bw0b/trip_inspection.txt 2>&1; echo "EXIT=$?"; wc -l /tmp/bw0b/trip_inspection.txt
python scripts/inspect_trip_data.py data/raw/202611-baywheels-tripdata.zip > /tmp/bw0b/trip_inspection2.txt 2>&1; echo "EXIT=$?"; wc -l /tmp/bw0b/trip_inspection2.txt

# 5. Inline Python checks for the DST/negative-duration cluster, blank-ID coordinate rounding,
#    and live GBFS station ID format counts.

# 6. Verify workspace and ignore rules
find . -maxdepth 3 -type f -printf '%p %s bytes\n' | sort
find data -maxdepth 2 -type d -print
cat .gitignore
```

Both runs of `python scripts/inspect_trip_data.py ...` exited with code `0` (output 223 and 274 lines respectively). The initial retrieval attempt with the web-fetch tool failed because the tool was temporarily unavailable; direct `curl` retrieval succeeded (HTTP 200). An initial inline Python read of `/tmp/bw0b/system_data.html` failed with `FileNotFoundError` because Git Bash `/tmp` and Windows Python use different paths; resolving the path with `cygpath -w` fixed it. No dataset, archive, or parsing errors occurred.

## 9. Workspace State After Checkpoint 0B

```text
.gitignore                              199 bytes
data/raw/202611-baywheels-tripdata.zip  23,363,338 bytes (raw download; ignored by .gitignore)
reports/phase0_live_feed_inspection.md  Phase 0A report (unchanged)
reports/phase0_historical_trip_inspection.md  Phase 0B report (this file)
scripts/inspect_gbfs.py                 Phase 0A script (unchanged)
scripts/inspect_gbfs_details.py         Phase 0A script (unchanged)
scripts/inspect_gbfs_quality.py         Phase 0A script (unchanged)
scripts/inspect_trip_data.py            Phase 0B reusable streaming inspector (new)
```

`.gitignore` contents:

```gitignore
# Raw and processed datasets (never commit data files)
data/raw/
data/processed/

# Python cache files
__pycache__/
*.py[cod]
*$py.class
.pytest_cache/

# Virtual environments
.venv/
venv/
env/
ENV/
```

No files from Phase 0A were modified or overwritten. No commit or push was made. No model training, feature engineering, scheduling, or application development was started.
