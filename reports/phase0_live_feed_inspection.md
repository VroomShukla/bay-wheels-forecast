# Phase 0A — Live GBFS Feed Inspection

**Project:** Bay Wheels Station Availability Forecasting

## 1. Inspection Metadata

- **Inspection window:** 2026-12-29, 19:05:58–19:09:17 UTC (11:05:58–11:09:17 PST; local UTC−8)
- **Workspace:** `<project-root>`
- **Method:** Python 3.11.9 standard library only (`urllib.request`, `json`). No packages installed.
- **Artifacts created:**
  - `scripts/inspect_gbfs.py` — discovery, station_information, station_status fetch and comparison
  - `scripts/inspect_gbfs_details.py` — flags, freshness, capacity, field-sparsity checks
  - `scripts/inspect_gbfs_quality.py` — stale/virtual stations, vehicle-type consistency checks
  - `reports/phase0_live_feed_inspection.md` — this report
- **Raw JSON datasets:** not saved in the repository. Outputs were summarised to the terminal; temporary copies were written only to the system temp folder.

### Workspace State Before Changes (Task 1)

| Check | Result |
|---|---|
| Current working directory | `<project-root>` |
| Files and folders present | None (empty directory) |
| Git repository | No — `fatal: not a git repository (or any of the parent directories): .git` |
| Git branch / working-tree status | Not applicable (not a Git repository) |
| Python version | Python 3.11.9 (`python --version`, `python3 --version`); `py` not found |
| Virtual environment | None exists |
| Existing files to preserve | None existed; nothing was overwritten or deleted |

No Git initialisation, commits, or pushes were performed. Only new files were created.

## 2. Data Sources and Discovery Feed (Task 2)

**Discovery URL:** `https://gbfs.lyft.com/gbfs/2.3/bay/gbfs.json`

| Property | Observed value |
|---|---|
| HTTP status | `200` |
| Content-Type | `application/json` |
| Size | 3,589 bytes |
| GBFS version | `2.3` |
| `last_updated` | `1798571139` = 2026-12-29T19:05:39Z |
| `ttl` | `60` seconds |
| Age at fetch | 19.3 s (fresh, within TTL) |
| Top-level keys | `data`, `last_updated`, `ttl`, `version` |
| Languages advertised | 3: `en`, `es`, `fr` (JSON object order: `en`, `fr`, `es`) |
| Feeds per language | 12 |

Each language block has a `feeds` list of `{ "name": ..., "url": ... }` objects. Feed URLs were discovered from `data.en.feeds`; no station feed URL is hardcoded in the scripts.

### Discovered Station Feed URLs

- **station_information:** `https://gbfs.lyft.com/gbfs/2.3/bay/en/station_information.json`
- **station_status:** `https://gbfs.lyft.com/gbfs/2.3/bay/en/station_status.json`

### All Advertised Feed Names and URLs (`en` block)

| Feed name | URL |
|---|---|
| `gbfs` | `https://gbfs.lyft.com/gbfs/2.3/bay/gbfs.json` |
| `system_information` | `https://gbfs.lyft.com/gbfs/2.3/bay/en/system_information.json` |
| `station_information` | `https://gbfs.lyft.com/gbfs/2.3/bay/en/station_information.json` |
| `station_status` | `https://gbfs.lyft.com/gbfs/2.3/bay/en/station_status.json` |
| `free_bike_status` | `https://gbfs.lyft.com/gbfs/2.3/bay/en/free_bike_status.json` |
| `system_hours` | `https://gbfs.lyft.com/gbfs/2.3/bay/en/system_hours.json` |
| `system_calendar` | `https://gbfs.lyft.com/gbfs/2.3/bay/en/system_calendar.json` |
| `system_regions` | `https://gbfs.lyft.com/gbfs/2.3/bay/en/system_regions.json` |
| `system_pricing_plans` | `https://gbfs.lyft.com/gbfs/2.3/bay/en/system_pricing_plans.json` |
| `system_alerts` | `https://gbfs.lyft.com/gbfs/2.3/bay/en/system_alerts.json` |
| `gbfs_versions` | `https://gbfs.lyft.com/gbfs/2.3/bay/en/gbfs_versions.json` |
| `vehicle_types` | `https://gbfs.lyft.com/gbfs/2.3/bay/en/vehicle_types.json` |

The `fr` and `es` blocks advertise the same 12 feed names. Their URLs are identical to the `en` URLs except for the language segment (`/en/` becomes `/fr/` or `/es/`); the `gbfs` URL is the same for all three. Only the `en` station feeds were inspected in detail.

## 3. Station Information Feed (Task 3)

- **URL:** `https://gbfs.lyft.com/gbfs/2.3/bay/en/station_information.json`
- **HTTP status:** `200`, Content-Type `application/json`, 215,934 bytes
- **Version:** `2.3`
- **`last_updated`:** `1798571139` = 2026-12-29T19:05:39Z (age 19.5 s, ttl 60 s)
- **Response shape:** top-level keys `data`, `last_updated`, `ttl`, `version`; `data` is an object with one key, `stations`, whose value is a list. There are no language keys inside this feed.
- **Station records:** **661**

### Actual Field Names

| Field | Records containing field | Observed type / notes |
|---|---|---|
| `station_id` | 661 / 661 | string; UUID-like or 19-digit numeric string |
| `name` | 661 / 661 | string |
| `lat` | 661 / 661 | number |
| `lon` | 661 / 661 | number |
| `capacity` | 661 / 661 | integer, range 2–200 |
| `rental_uris` | 661 / 661 | object with keys `android`, `ios` |
| `short_name` | 634 / 661 | string; absent on all 27 virtual stations |
| `is_charging` | 634 / 661 | boolean; absent on all 27 virtual stations |
| `region_id` | 626 / 661 | string; absent on 27 virtual + 8 other stations |
| `address` | 27 / 661 | string; present only on virtual stations |

### Example Records (first five records returned, 19:05:58 UTC)

```json
{"capacity": 27, "is_charging": false, "lat": 37.360854155253826, "lon": -121.90683424472809, "name": "Kerley Dr at Rosemary St", "region_id": "5", "rental_uris": {"android": "https://sfo.lft.to/lastmile_qr_scan", "ios": "https://sfo.lft.to/lastmile_qr_scan"}, "short_name": "SJ-F10", "station_id": "ab8cc22e-0f34-4476-bf81-293cbbb2e69c"}
{"capacity": 19, "is_charging": false, "lat": 37.3233446905968, "lon": -121.91349685192107, "name": "San Carlos St at Meridian Ave", "region_id": "5", "rental_uris": {"android": "https://sfo.lft.to/lastmile_qr_scan", "ios": "https://sfo.lft.to/lastmile_qr_scan"}, "short_name": "SJ-M4", "station_id": "68c89d1f-407a-4550-a2b7-ecf0ad7ee422"}
{"capacity": 23, "is_charging": false, "lat": 37.3371223728942, "lon": -121.88321471214294, "name": "San Fernando St at 7th St", "region_id": "5", "rental_uris": {"android": "https://sfo.lft.to/lastmile_qr_scan", "ios": "https://sfo.lft.to/lastmile_qr_scan"}, "short_name": "SJ-M11-2", "station_id": "ed707a89-a68d-4921-a4cb-16c268e45a5b"}
{"capacity": 19, "is_charging": false, "lat": 37.346480293729044, "lon": -121.86856960181206, "name": "23rd St at Santa Clara St", "region_id": "5", "rental_uris": {"android": "https://sfo.lft.to/lastmile_qr_scan", "ios": "https://sfo.lft.to/lastmile_qr_scan"}, "short_name": "SJ-M14", "station_id": "c53990d7-f965-40f4-b305-3435e1c95a71"}
{"capacity": 19, "is_charging": false, "lat": 37.3600013909666, "lon": -121.87877833843231, "name": "23rd St at Taylor St", "region_id": "5", "rental_uris": {"android": "https://sfo.lft.to/lastmile_qr_scan", "ios": "https://sfo.lft.to/lastmile_qr_scan"}, "short_name": "SJ-I14", "station_id": "7d59176c-49dd-4b07-a5ab-bcc109974db3"}
```

Virtual station record variant (no `short_name`, `is_charging`, or `region_id`; has `address`):

```json
{"address": "1801 Ocean Ave, San Francisco, CA 94112, United States", "capacity": 5, "lat": 37.7249138, "lon": -122.4614828, "name": "VIRTUAL STATION: Ocean Ave West: To Fairfield Way", "rental_uris": {"android": "https://sfo.lft.to/lastmile_qr_scan", "ios": "https://sfo.lft.to/lastmile_qr_scan"}, "station_id": "1880193329986742734"}
```

### Quality Checks

- **Station IDs unique:** yes — 661 records, 661 unique values, 0 duplicates.
- **Missing / null values:** no JSON `null` or empty-string values in any field. Optional keys are simply omitted on some records (counts above).
- **Station names:** available for all 661 records; 0 missing/empty; 0 duplicate names.
- **Coordinates:** available for all 661 records, all numeric, 0 out-of-area values. `lat` range 37.309014–37.885341; `lon` range −122.511208 to −121.863649.
- **Capacity:** available for all 661 records, all numeric, 0 zero values, range 2–200.
- **`short_name`:** 634 present, all unique; 27 virtual stations lack it.
- **`region_id`:** 626 present, all strings. Observed values: `"3"` (379), `"12"` (103), `"5"` (81), `"14"` (48), `"13"` (15), missing (35 = 27 virtual + 8 other).
- **`is_charging`:** 634 present; `false` 629, `true` 5; 27 virtual stations omit the key.
- **`address`:** present on exactly the 27 virtual stations and no other stations.

## 4. Station Status Feed (Task 4)

- **URL:** `https://gbfs.lyft.com/gbfs/2.3/bay/en/station_status.json`
- **HTTP status:** `200`, Content-Type `application/json`, 282,927 bytes
- **Version:** `2.3`
- **`last_updated`:** `1798571080` = 2026-12-29T19:04:40Z (age 78.6 s at fetch; ttl 60 s — older than TTL)
- **Response shape:** top-level keys `data`, `last_updated`, `ttl`, `version`; `data` has one key, `stations`, whose value is a list. No language keys.
- **Station records:** **661**

### Actual Field Names

| Field | Records containing field | Observed type / notes |
|---|---|---|
| `station_id` | 661 / 661 | string |
| `is_installed` | 661 / 661 | integer `1` or `0` (not boolean); all 661 were `1` |
| `is_renting` | 661 / 661 | integer `1` or `0`; 654 = `1`, 7 = `0` (19:06:59 UTC) |
| `is_returning` | 661 / 661 | integer `1` or `0`; 654 = `1`, 7 = `0` (19:06:59 UTC) |
| `last_reported` | 661 / 661 | Unix epoch seconds (integer) |
| `num_bikes_available` | 661 / 661 | integer, range 0–33 |
| `num_bikes_disabled` | 661 / 661 | integer |
| `num_docks_available` | 661 / 661 | integer, range 0–200 |
| `num_docks_disabled` | 661 / 661 | integer |
| `num_ebikes_available` | 661 / 661 | integer |
| `vehicle_types_available` | 661 / 661 | list of `{"vehicle_type_id": str, "count": int}`; always 2 entries (`"1"`, `"2"`) |
| `num_scooters_available` | 628 / 661 | integer; key absent on 33 records at primary fetch (34 at 19:06:59 UTC) |
| `num_scooters_unavailable` | 628 / 661 | integer; same missing pattern |

**Important:** `is_charging_station` is **not present** in this feed (0 / 661 records). The charging field actually returned by Bay Wheels is `is_charging` inside `station_information`. The flags `is_installed`, `is_renting`, and `is_returning` are numeric `1`/`0`, not JSON booleans.

### Example Records (first five records returned, 19:05:58 UTC)

```json
{"is_installed": 1, "is_renting": 1, "is_returning": 1, "last_reported": 1798571043, "num_bikes_available": 9, "num_bikes_disabled": 0, "num_docks_available": 18, "num_docks_disabled": 0, "num_ebikes_available": 6, "num_scooters_available": 0, "num_scooters_unavailable": 0, "station_id": "ab8cc22e-0f34-4476-bf81-293cbbb2e69c", "vehicle_types_available": [{"count": 3, "vehicle_type_id": "1"}, {"count": 6, "vehicle_type_id": "2"}]}
{"is_installed": 1, "is_renting": 1, "is_returning": 1, "last_reported": 1798571046, "num_bikes_available": 15, "num_bikes_disabled": 0, "num_docks_available": 4, "num_docks_disabled": 0, "num_ebikes_available": 11, "num_scooters_available": 0, "num_scooters_unavailable": 0, "station_id": "68c89d1f-407a-4550-a2b7-ecf0ad7ee422", "vehicle_types_available": [{"count": 4, "vehicle_type_id": "1"}, {"count": 11, "vehicle_type_id": "2"}]}
{"is_installed": 1, "is_renting": 1, "is_returning": 1, "last_reported": 1798571017, "num_bikes_available": 14, "num_bikes_disabled": 0, "num_docks_available": 1, "num_docks_disabled": 0, "num_ebikes_available": 10, "num_scooters_available": 0, "num_scooters_unavailable": 0, "station_id": "bae9be55-04d4-4641-9781-3d1c4b6950f1", "vehicle_types_available": [{"count": 4, "vehicle_type_id": "1"}, {"count": 10, "vehicle_type_id": "2"}]}
{"is_installed": 1, "is_renting": 1, "is_returning": 1, "last_reported": 1798571020, "num_bikes_available": 7, "num_bikes_disabled": 0, "num_docks_available": 16, "num_docks_disabled": 0, "num_ebikes_available": 0, "num_scooters_available": 0, "num_scooters_unavailable": 0, "station_id": "ed707a89-a68d-4921-a4cb-16c268e45a5b", "vehicle_types_available": [{"count": 7, "vehicle_type_id": "1"}, {"count": 0, "vehicle_type_id": "2"}]}
{"is_installed": 1, "is_renting": 1, "is_returning": 1, "last_reported": 1798571026, "num_bikes_available": 0, "num_bikes_disabled": 0, "num_docks_available": 19, "num_docks_disabled": 0, "num_ebikes_available": 0, "num_scooters_available": 0, "num_scooters_unavailable": 0, "station_id": "c53990d7-f965-40f4-b305-3435e1c95a71", "vehicle_types_available": [{"count": 0, "vehicle_type_id": "1"}, {"count": 0, "vehicle_type_id": "2"}]}
```

(`last_reported` values 1798571043, 1798571046, 1798571017, 1798571020, 1798571026 equal 2026-12-29T19:04:03Z, 19:04:06Z, 19:03:37Z, 19:03:40Z, 19:03:46Z.)

### Quality Checks

- **Station IDs unique:** yes — 661 records, 661 unique values, 0 duplicates.
- **Missing / null values:** no JSON `null` values; no empty strings. Keys are fully present except `num_scooters_available` and `num_scooters_unavailable`, missing on 33 records at the primary fetch (34 at 19:06:59 UTC).
- **Bike and dock counts:** available for all 661 records. At 19:05:58 UTC: total bikes **5,877**, total docks **8,204**; `num_bikes_available` 0–33; `num_docks_available` 0–200; 39 stations with 0 bikes, 22 with 0 docks, 1 with 0 of both, 601 with both > 0. (Live values shifted slightly in later snapshots: e.g., 5,873 bikes / 8,207 docks at 19:06:59 UTC.)
- **Renting and returning status:** available for all 661 records (integers 1/0). At 19:06:59 UTC: `is_renting` 1 for 654, 0 for 7; `is_returning` 1 for 654, 0 for 7; `is_installed` 1 for 661.
- **`last_reported` range:** 1790021535 = 2026-09-21T20:12:15Z (oldest) to 1798571069 = 2026-12-29T19:04:29Z (newest). Age at fetch ranged from 89.6 s to 8,549,623.6 s (about 99 days); mean 327,721.5 s.

## 5. Consistency Between the Feeds (Task 5)

| Check | Result |
|---|---|
| Stations in `station_information` | 661 (unique IDs: 661) |
| Stations in `station_status` | 661 (unique IDs: 661) |
| Matching station IDs | **661** |
| Only in `station_information` | 0 |
| Only in `station_status` | 0 |
| Metadata usable | Yes — names, coordinates, capacity, region for most stations |
| Availability populated and sensible | Yes — all 661 have bike and dock counts, values and totals are plausible |

### Data-Quality Findings

1. **Station status feed is older than its TTL at fetch.** Across three fetches (19:05:58, 19:06:59, 19:08:00 UTC) `station_status.last_updated` was 78.6–80.3 s behind request time while `ttl` was 60 s. Discovery and station_information were fresh (about 19 s old when fetched). This looks like an update or caching lag in the status feed. For modelling, record the fetch time and use per-station `last_reported`; do not assume status data is under 60 s old.

2. **Stale station records.** At 19:08:00 UTC, 32 of 661 `station_status` records had `last_reported` older than 1 hour (plus 1 record between 5 and 60 minutes old). Of the 32 stale records, **27 are "VIRTUAL STATION" entries** and 5 are regular stations. Stale virtual stations date mostly from 2026-09-21 (24 records), with 1 each from 2026-10-01, 2026-11-30, and 2026-12-17. Example: `VIRTUAL STATION: San Francisco Public Library` (`last_reported` 2026-09-21T20:12:15Z, bikes 0, docks 12).

3. **Virtual stations have different metadata.** There are 27 stations whose name starts with `VIRTUAL STATION:` (out of 661). All 27 lack `short_name`, `is_charging`, and `region_id`, and they are the only stations that carry `address`. All 27 have stale status records, yet 26 of them still report `is_renting = 1` and `is_returning = 1` (1 reports 0 for both). Status for these stations should not be treated as live.

4. **Seven stations cannot rent or return.** At 19:08:00 UTC, `is_renting = 0` and `is_returning = 0` for 7 stations (all have `is_installed = 1` and 0 bikes available):
   - `10th St at Empire St` — last reported 2026-12-29T14:03:00Z
   - `Brockhurst St at San Pablo Ave` — 2026-12-29T14:35:57Z
   - `45th Ave at Noriega St` — 2026-12-29T10:20:14Z
   - `Yerba Buena Center for the Arts` — 2026-12-29T19:04:57Z (fresh; 0 bikes, 0 docks, capacity 19)
   - `Alcatraz Ave at Shattuck Ave` — 2026-12-29T07:41:53Z
   - `Ellis St at Leavenworth St` — 2026-12-29T14:51:24Z
   - `VIRTUAL STATION: Pier 1/2 at The Embarcadero` — 2026-12-17T16:11:56Z

   The five stale non-virtual entries are `10th St at Empire St`, `Brockhurst St at San Pablo Ave`, `45th Ave at Noriega St`, `Alcatraz Ave at Shattuck Ave`, and `Ellis St at Leavenworth St`. `Yerba Buena Center for the Arts` reported recently but is also closed (0 bikes, 0 docks). A station can be installed but closed for renting/returning.

5. **Capacity is nominal, not an exact slot count.** At 19:06:59 UTC, 141 of 661 stations had `capacity != num_bikes_available + num_docks_available`; adding `num_bikes_disabled` and `num_docks_disabled` made 599 of 661 match. The differences were mostly −1 (104 stations) or −2 (22 stations), with a few larger gaps (up to −21), and 4 stations had `bikes + docks` exceed capacity by 1. Example: `23rd St at Taylor St`, capacity 19, bikes 13, docks 3, disabled bikes 3 → 19 when disabled included; `Delmas Ave and San Fernando St`, capacity 19, bikes 17, docks 3 → 20. Treat `capacity` as an approximate station size.

6. **Vehicle-type breakdown is not always internally consistent.** Every record has two `vehicle_types_available` entries (IDs `"1"` and `"2"`). In the 19:09:17 UTC snapshot, 6 of 661 stations had a sum of type counts not equal to `num_bikes_available` and type-`"2"` count not equal to `num_ebikes_available` (e.g., `Delmas Ave and San Fernando St`: `num_bikes_available` 17, `num_ebikes_available` 15, type counts 2 + 14 = 16; `Beale St at Howard St`: 19 bikes, 11 e-bikes, type counts 8 + 10 = 18). An earlier snapshot showed 2 such stations. Validate before relying on the sub-type breakdown; `num_bikes_available` and `num_docks_available` are complete and consistent across stations.

7. **Station ID format is mixed.** IDs are strings; most look like UUIDs, but some are 19-digit numeric strings (for example `1781564836591126776`, `1880193329986742734`). Keep `station_id` as a string type.

8. **Optional fields vary.** `num_scooters_available` / `num_scooters_unavailable` are absent on 33–34 status records; `address`, `short_name`, `is_charging`, and `region_id` are absent on subsets of `station_information`. Missing means key absent, not `null`.

## 6. Errors and Limitations

- **Script error encountered and fixed:** The first run of `scripts/inspect_gbfs.py` failed with `AttributeError: 'list' object has no attribute 'get'` at `stations = iblock.get("stations", [])`. Cause: the initial script assumed the station feeds use the same language-keyed `data` structure as the discovery feed. The real feeds return `data: {"stations": [...]}`. The script was corrected and the rerun exited with code 0. This is recorded because it shows the schema was verified from live data rather than assumed.
- **Boolean-check mistake in the first summary:** checking `is True` reported 0 for renting/returning/installed flags because the feed returns integers `1`/`0`. Follow-up checks counted `== 1` / `== 0` correctly (654/7 and 661/0).
- **HTTP/JSON errors:** none on the final runs. Discovery, station_information, and station_status all returned HTTP 200 with valid JSON.
- **Other feeds not inspected:** Only `station_information` and `station_status` (English) were inspected. The other 10 advertised feeds and the `fr`/`es` variants were listed from discovery but not fetched.
- **Single inspection window:** This is a point-in-time check (about 4 minutes of snapshots), not a time-series study. Staleness, feed lag, and count drift were observed but not characterised over a longer period.
- **Not saved:** Raw JSON responses were not stored in the repository; counts and samples in this report are the observed findings.

## 7. Conclusion

**Checkpoint 0A passes.**

- The GBFS discovery feed is reachable (HTTP 200) and reports version 2.3.
- `station_information` and `station_status` URLs are discovered dynamically from the discovery JSON.
- Both station feeds are reachable (HTTP 200) and parse correctly.
- The actual schemas are known: 10 fields in station information and 13 fields in station status (with optional keys noted). In particular, `is_charging_station` is not in the status feed, `is_charging` is in the information feed, and the three status flags are integers 1/0.
- Both feeds contain 661 stations with 661 matching IDs (no missing IDs on either side).
- Coordinates, names, capacity, bike counts, dock counts, and renting/returning flags are present for all stations.

**Suitability:** the live data is suitable for the Bay Wheels forecasting project, with these handling rules for later phases: use the discovered URLs at runtime; key on `station_id` as a string; account for the status feed's roughly 80 s lag against its 60 s TTL; use `last_reported` and `is_renting` / `is_returning` to filter stale or closed stations (especially the 27 stale virtual stations); treat `capacity` as approximate; and validate the `vehicle_types_available` breakdown before using it.

## 8. Commands Used (PowerShell / Git Bash compatible)

```bash
pwd && echo "---GIT---" && git rev-parse --is-inside-work-tree 2>&1; git branch --show-current 2>&1; git status --short 2>&1; echo "---PYTHON---"; python --version 2>&1; py --version 2>&1; python3 --version 2>&1; echo "---VENV---"; ls -la 2>&1

python scripts/inspect_gbfs.py 2>&1
# (first run failed with AttributeError; script fixed)

python scripts/inspect_gbfs.py > "$TEMP/gbfs_inspection.txt" 2>&1; echo "EXIT=$?"; cat "$TEMP/gbfs_inspection.txt"
awk 'NR>=95' "$TEMP/gbfs_inspection.txt" | cut -c1-1000

python scripts/inspect_gbfs_details.py > "$TEMP/gbfs_details.txt" 2>&1; echo "EXIT=$?"; wc -l "$TEMP/gbfs_details.txt"; sed -n '1,60p' "$TEMP/gbfs_details.txt"
sed -n '60,90p' "$TEMP/gbfs_details.txt"

python scripts/inspect_gbfs_quality.py > "$TEMP/gbfs_quality.txt" 2>&1; echo "EXIT=$?"; wc -l "$TEMP/gbfs_quality.txt"; cut -c1-1500 "$TEMP/gbfs_quality.txt"

python scripts/inspect_gbfs_quality.py > "$TEMP/gbfs_quality2.txt" 2>&1; echo "EXIT=$?"; awk '/-- vehicle type consistency --/,0' "$TEMP/gbfs_quality2.txt" | cut -c1-1200
```
