# Phase 1A — Historical Trip-Data Analysis

**Project:** Bay Wheels Station Availability Forecasting  
**Checkpoint:** 1A — Historical Trip Data Analysis  
**Analysis run:** 2026-12-29 20:45 UTC  
**Primary input:** `data/raw/202611-baywheels-tripdata.zip`  
**Data scope:** 469,832 trips that started in November 2026 (local naive timestamps)  
**Live reference used only for mapping:** Bay Wheels GBFS `station_information`, checked 2026-12-29 20:45:51 UTC (`last_updated` 2026-12-29 20:45:39 UTC; version 2.3)

> **Checkpoint scope:** This report stops at Checkpoint 1A. No visualization development, feature engineering, scheduled collection, or model training was started. The live GBFS feed was used only for exact historical-ID-to-`short_name` mapping; it was not used as a forecasting feature or as historical inventory.

---

## 1. Dataset overview

### 1.1 Source file and schema

| Property | Value |
|---|---|
| File | `data/raw/202611-baywheels-tripdata.zip` |
| Size | 23,363,338 bytes |
| SHA-256 | `72632967c8e9dc1566bda5faa1109d6106fb7537ecda7f3da5a9fd76975e063d` |
| Records | **469,832** trips (all data rows loaded) |
| Columns | **13** — matches the verified Phase 0B schema exactly |
| Loaded dtypes | All fields loaded as strings (`str`) before derived columns were created |
| Duplicate column names | 0 |
| Blank ride IDs | 0 |
| Duplicate ride IDs | 0 (469,832 distinct non-empty IDs) |
| Literal null tokens (`null`, `none`, `na`, `nan`, `n/a`) | 0 in every column |
| Start timestamp range | `2026-11-01 00:00:03.253` to `2026-11-30 23:58:47.402` |
| End timestamp range | `2026-11-01 00:00:57.412` to `2026-12-01 01:22:55.161` |
| Start dates represented | 30 (all days of November 2026) |
| Starts outside November 2026 | 0 |
| Trips ending after November 2026 | **13** (all end on 2026-12-01) |
| Timestamp parse failures | 0 |
| Timestamps with explicit timezone offsets | 0 |

Columns, in file order: `ride_id`, `rideable_type`, `started_at`, `ended_at`, `start_station_name`, `start_station_id`, `end_station_name`, `end_station_id`, `start_lat`, `start_lng`, `end_lat`, `end_lng`, `member_casual`.

### 1.2 Missing values

| Field | Blank rows | Share of 469,832 trips |
|---|---:|---:|
| `start_station_name` | 71,076 | 15.13% |
| `start_station_id` | 71,076 | 15.13% |
| `end_station_name` | 74,702 | 15.90% |
| `end_station_id` | 74,988 | 15.96% |
| `end_lat`, `end_lng` | 400 each | 0.09% |
| All other fields | 0 | 0.00% |

- **286 destination records have a non-empty `end_station_name` but a blank `end_station_id`.** There are 0 records with a start name but blank start ID, and 0 records with an ID but blank name on either leg. The 286 destination records are **not** assigned an ID from their name; they remain untagged destination legs.
- All 400 missing coordinate values are on the destination leg. Coordinate fields contain 0 non-numeric non-blank values.

### 1.3 Station ID formats

- Distinct IDs: **669** in `start_station_id`, **669** in `end_station_id`, **670** in their union, **668** present in both. All 670 distinct IDs appear in at least one station-level table with a non-empty historical name.
- Whitespace check: **0 rows** have a station ID whose raw value differs from its stripped value. Station IDs are preserved as exact strings; no case changes, prefix removal, or trimming of non-blank IDs is applied.
- **13 distinct IDs** do not match the strict pattern `^[A-Z0-9]+(-[A-Z0-9]+)*$`: `GGP-L1.5`, `GGP-L1.7`, `L1.1`, `L1.11`, `L1.20`, `L1.4`, `LW1.6`, `SF Depot`, `SF Depot-2 (Minnesota St Outbound)`, `SF I29-1`, `SF-K15-`, `SF-PFA1.1`, `SF-PFA1.2`. These are retained exactly as recorded and flagged as unusual format, not dropped or repaired.

### 1.4 Processed outputs

Twelve summary tables were written to `data/processed/` (excluded from Git by the existing `.gitignore`):

| File | Rows × columns | Contents |
|---|---:|---|
| `daily_trip_counts.csv` | 30 × 4 | Trips by start date, weekday, share |
| `hourly_trip_counts.csv` | 24 × 5 | Departures by start hour, arrivals by end hour, shares |
| `weekday_trip_counts.csv` | 7 × 6 | Days observed, trips, trips per day, share by weekday |
| `weekday_hour_trip_counts.csv` | 168 × 5 | Departures for each weekday × hour (7 × 24) |
| `weekday_weekend_summary.csv` | 2 × 14 | Day-type trip totals, peak-window counts/shares, durations |
| `rider_type_summary.csv` | 4 × 7 | Rideable type and member/casual segments with durations |
| `duration_summary.csv` | 1 × 24 | Duration statistics, anomaly counts, DST flags |
| `station_departures.csv` | 669 × 6 | Ranked departures for stations with at least one tagged departure |
| `station_arrivals.csv` | 669 × 6 | Ranked arrivals for stations with at least one tagged arrival |
| `station_imbalance.csv` | 670 × 10 | Departures, arrivals, arrivals-minus-departures, absolute gap and share for all 670 IDs |
| `station_peak_flows.csv` | 670 × 9 | Weekday AM/PM window departures and arrivals for all 670 IDs |
| `station_id_mapping.csv` | 670 × 13 | Historical IDs, names, leg counts, exact live `short_name` mapping result and diagnostics |

---

## 2. Data-cleaning decisions

### 2.1 String loading and ID preservation

- The raw CSV inside the ZIP is read with `dtype=str` and `keep_default_na=False`. This prevents numeric coercion of `ride_id` and station IDs, and prevents literal tokens in fields from being silently converted to missing values. No null tokens were present anyway.
- Station IDs are compared and joined as exact strings. Missing IDs stay blank and are never imputed from station names, coordinates, or neighboring records.
- Station names are stripped for display/directory purposes only; station ID keys are not modified. Name variants are listed in `historical_names` rather than collapsed to one guessed name.

### 2.2 Timestamp handling and the November 1 DST fall-back

- Timestamps are parsed with the single format `%Y-%m-%d %H:%M:%S.%f` as **naive local datetimes**. They are not converted to UTC and no timezone offset is added. All 469,832 starts and ends parsed; 0 timestamps contain an explicit offset.
- The file does not declare a timezone. Phase 0B found all 104 negative-duration trips in the 01:00–01:59 hour of 2026-11-01, matching the U.S. Pacific daylight-saving fall-back hour. I therefore flag the local interval **`2026-11-01 01:00:00` ≤ timestamp < `2026-11-01 02:00:00`** and do not repair it.
- Flag results:
  - **1,473 trips** have either `started_at` or `ended_at` inside the fall-back window.
  - **1,274 trips** start inside the window; **1,364 trips** end inside the window.
  - **104 trips** have negative durations. All 104 start inside the fall-back window; 0 negative-duration trips fall outside its start hour.
- These 1,473 trips remain in overall trip, daily, weekday, and hourly counts using their recorded local timestamps. They are flagged in the prepared data for downstream exclusion or sensitivity checks. No timestamp or duration is silently changed.
- Daily counts use the **start date**. Hourly departures use the **start hour**; hourly arrivals use the **end hour**. The 13 trips ending on 2026-12-01 are counted in November's totals and in arrival hours 00 and 01, but do not create a December daily row because daily grouping is by start date.

### 2.3 Duration definition and anomaly treatment

Duration is computed as `ended_at - started_at` in seconds from the naive local datetimes.

| Category | Trips | Treatment |
|---|---:|---|
| Total trips | 469,832 | All records accounted for |
| Valid durations: `0 < duration_seconds <= 86,400` | **469,728** (99.98%) | Included in mean, median, percentiles, and valid-duration counts |
| Negative durations (`< 0`) | **104** (0.02%) | Flagged; **excluded** from duration statistics; not repaired |
| Zero durations (`= 0`) | 0 | Invalid duration class |
| Durations `> 24 hours` | 0 | Invalid duration class |
| Missing or unparseable durations | 0 | None observed |
| Short-duration flag (`0 < duration < 60 s`) | **7,767** | Valid, flagged, and retained in main duration statistics |
| Long-duration flag (`> 2 h`) | **869** | Valid, flagged, retained in main statistics; sensitivity excludes them |
| DST fall-back ambiguous trips (start or end in 01:00–01:59) | **1,473** | Flagged; retained in counts; not repaired |

The valid-duration partition is `469,728 valid + 104 negative + 0 zero + 0 over-24h + 0 missing = 469,832`. The 104 negative trips also have raw durations below 60 seconds; the 7,767 short-duration count above refers only to positive valid trips, so the two overlap concepts are distinct. The 869 trips over 2 hours are valid under the 24-hour rule and are excluded only in the explicitly reported sensitivity statistics.

### 2.4 Station-level handling and meaning of flow differences

- Station departures use non-blank `start_station_id`; station arrivals use non-blank `end_station_id`. Missing IDs are excluded from station tables but remain in overall and time-based trip counts.
- **Origin identified:** 398,756 trips (84.87%). **Destination identified:** 394,844 trips (84.04%). **Both identified:** 348,888 trips (74.26%). **Neither identified:** 25,120 trips (5.35%).
- Station departures sum to 398,756 and station arrivals sum to 394,844, exactly reconciling with identified origin and destination legs.
- `arrivals_minus_departures` is the difference between station-tagged arrival legs and station-tagged departure legs. **It is a trip-flow gap, not a bicycle inventory change.** A positive value means more recorded tagged trips ended at the station than started there in November; it does not show how many bikes or docks were present, whether rebalancing occurred, or whether the station was full or empty.
- Unmatched historical station IDs are retained in all five station tables. Mapping status is recorded alongside them.

### 2.5 Time windows and day type

- All hour assignments use recorded naive local time.
- Day type is based on `started_at` day of week: weekday = Monday–Friday; weekend = Saturday–Sunday.
- Weekday morning commute window = starts at **07:00–09:59** (hours 7, 8, 9). Weekday evening commute window = starts at **16:00–18:59** (hours 16, 17, 18). Midday = **10:00–15:59**.
- `station_peak_flows.csv` counts the origins and destinations of **weekday trips started in those windows**. It does not select on arrival time.
- Shares are rounded to two decimals; sums of rounded percentages may differ slightly from 100.00.

### 2.6 Exact GBFS mapping rule

- Live `station_information` is fetched through the existing `app/gbfs_client.py` path: discovery document → English `station_information` URL → parsed station feed. The run recorded:
  - Live check: **2026-12-29 20:45:51 UTC**
  - Discovery: `https://gbfs.lyft.com/gbfs/2.3/bay/gbfs.json`
  - Information URL: `https://gbfs.lyft.com/gbfs/2.3/bay/en/station_information.json`
  - Feed version: **2.3**; `last_updated`: **2026-12-29 20:45:39 UTC**
- Matching is **exact string equality** between a historical station ID and a live `short_name`. No fuzzy matching, case folding, trimming, prefix/suffix inference, coordinate proximity, or geographic matching is used. Live `station_id` is checked only to report whether it overlaps historical IDs (it does not).
- Because this is a live snapshot, the mapping reflects the feed at check time, not a historical station registry. Unmatched IDs remain in the analysis.

---

## 3. Overall trip statistics

### 3.1 Total and daily volume

- **Total trips:** 469,832.
- **Daily mean:** 15,661.07 trips; **daily median:** 16,528.0 trips.
- **Daily range:** 5,450 (2026-11-29) to 23,424 (2026-11-04); the maximum is **4.30×** the minimum.

| Highest-volume days | Trips | | Lowest-volume days | Trips |
|---|---:|---|---|---:|
| 2026-11-04 (Wednesday) | 23,424 | | 2026-11-29 (Sunday) | 5,450 |
| 2026-11-10 (Tuesday) | 22,779 | | 2026-11-18 (Wednesday) | 7,054 |
| 2026-11-05 (Thursday) | 22,616 | | 2026-11-26 (Thursday) | 7,177 |
| 2026-11-12 (Thursday) | 22,183 | | 2026-11-15 (Sunday) | 8,573 |
| 2026-11-11 (Wednesday) | 21,513 | | 2026-11-27 (Friday) | 8,939 |

**Observation:** Daily volume varies substantially within the month. Four of the five lowest days fall from November 26 through November 29; November 29 is the lowest day. Four of the five highest days fall between November 4 and November 12.

**Interpretation:** The late-November low cluster is consistent with a holiday-period slowdown (U.S. Thanksgiving falls on 2026-11-26), and the early-November highs could reflect weather, events, or other unobserved factors. The dataset contains no weather, holiday, event, or operational labels, and only one month is inspected, so these causes cannot be established from this data. No annual seasonality conclusion is drawn.

### 3.2 Trips by weekday

| Weekday | Days with trips | Trips | Trips per observed day |
|---|---:|---:|---:|
| Monday | 5 | 84,171 | 16,834.2 |
| Tuesday | 4 | 72,625 | 18,156.2 |
| Wednesday | 4 | 63,983 | 15,995.8 |
| Thursday | 4 | 68,074 | 17,018.5 |
| Friday | 4 | 58,563 | 14,640.8 |
| Saturday | 4 | 62,040 | 15,510.0 |
| Sunday | 5 | 60,376 | 12,075.2 |
| **All days** | **30** | **469,832** | **15,661.1** |

- Weekday total: **347,416 trips over 21 days** = 16,543.6 trips/day, **73.94%** of trips.
- Weekend total: **122,416 trips over 9 days** = 13,601.8 trips/day, **26.06%** of trips.

**Observation:** The observed month contains 21 weekdays and 9 weekend days (4 Saturdays, 5 Sundays). Weekdays average about 2,942 more trips per day than weekend days.

**Interpretation:** The weekday/weekend gap is consistent with commuting contributing to weekday demand, but days are not equal in count or composition, and November holiday effects could influence the weekend and late-month totals. This is an observed difference for one month, not an annual seasonal estimate.

### 3.3 Rideable type and rider type

| Segment type | Segment | Trips | Share of all trips | Valid-duration trips | Mean valid duration (min) | Median valid duration (min) |
|---|---|---:|---:|---:|---:|---:|
| `rideable_type` | `electric_bike` | 394,582 | 83.98% | 394,497 | 11.34 | 8.76 |
| `rideable_type` | `classic_bike` | 75,250 | 16.02% | 75,231 | 12.63 | 8.66 |
| `member_casual` | `member` | 362,405 | 77.14% | 362,360 | 10.58 | 8.49 |
| `member_casual` | `casual` | 107,427 | 22.86% | 107,368 | 14.81 | 9.70 |

**Observation:** Electric bikes are 83.98% of trips. Members are 77.14% of trips. Casual riders have a longer mean (14.81 vs 10.58 min) and median (9.70 vs 8.49 min) valid duration than members. Classic bike trips have a longer mean duration than electric bike trips (12.63 vs 11.34 min), while median durations are close (8.66 vs 8.76 min).

**Interpretation:** Mean and median differences suggest different trip-length profiles between rider and bike segments, but these are unadjusted overall summaries. They do not establish causality and are not broken down by day type or hour in this checkpoint.

### 3.4 Duration statistics and anomalies

| Statistic | Value |
|---|---:|
| Total trips | 469,832 |
| Valid duration trips | 469,728 |
| Mean duration (valid) | **11.55 min** (692.86 s) |
| Median duration (valid) | **8.75 min** (524.80 s) |
| 25th percentile (valid) | 5.27 min |
| 75th percentile (valid) | 13.92 min |
| 95th percentile (valid) | 27.61 min |
| 99th percentile (valid) | 61.61 min |
| Mean excluding valid trips > 2 h | 11.22 min |
| Median excluding valid trips > 2 h | 8.73 min |
| Short-duration valid trips (< 60 s) | 7,767 (flagged, retained in main stats) |
| Long-duration valid trips (> 2 h) | 869 (flagged, retained in main stats; sensitivity above) |
| Negative-duration trips | 104 (excluded; all start in DST fall-back hour) |
| Zero-duration trips | 0 |
| Over-24-hour trips | 0 |
| Missing/unparseable durations | 0 |
| Minimum recorded duration (all trips) | −3,280.035 s |
| Maximum recorded duration (all trips) | 28,869.266 s (about 8 h 1 min) |
| DST fall-back ambiguous trips (start or end in 01:00–01:59) | 1,473 |

**Observation:** Removing valid trips over 2 hours changes the mean by only 0.33 minutes and the median by 0.02 minutes. The 104 negative durations are a tiny share (0.02%) but are geographically/temporally concentrated on the DST fall-back hour. The 7,767 short-duration trips (1.65% of all trips) are retained in the main duration statistics and flagged separately.

**Interpretation:** The duration distribution is right-skewed: mean exceeds median, and the 99th percentile is far above the median. The negative records are consistent with local-clock fall-back artifacts, not ordinary trip durations; they are excluded from duration statistics and preserved as flags rather than repaired.

---

## 4. Hourly and weekday demand findings

### 4.1 Overall hourly departures and arrivals

Hourly departures are counts of `start_hour`; hourly arrivals are counts of `end_hour`. All 469,832 trips appear once in each series.

| Hour | Departures | Departure share | Arrivals | Arrival share |
|---:|---:|---:|---:|---:|
| 08:00 | 36,106 | 7.68% | 34,658 | 7.38% |
| 15:00 | 32,116 | 6.84% | 31,103 | 6.62% |
| 16:00 | 41,414 | 8.81% | 39,313 | 8.37% |
| 17:00 | **46,799** | **9.96%** | **47,892** | **10.19%** |
| 18:00 | 36,358 | 7.74% | 38,929 | 8.29% |
| 02:00 (low) | 1,915 | 0.41% | 2,264 | 0.48% |
| 03:00 (lowest departures) | 751 | 0.16% | 900 | 0.19% |
| 04:00 (low arrivals) | 763 | 0.16% | 719 | 0.15% |

- The top five departure hours are 17:00 (46,799), 16:00 (41,414), 18:00 (36,358), 08:00 (36,106), and 15:00 (32,116).
- The top five arrival hours are 17:00 (47,892), 16:00 (39,313), 18:00 (38,929), 08:00 (34,658), and 15:00 (31,103).
- Overnight volume is very small: 03:00 has 751 departures and 900 arrivals; 04:00 has 763 departures and 719 arrivals.

**Observation:** Both departures and arrivals have afternoon/evening maxima at 16:00–18:00 and a morning secondary peak at 08:00. Arrivals exceed departures in the 09:00 hour (30,806 vs 28,924), 17:00 hour (47,892 vs 46,799), 18:00 hour (38,929 vs 36,358), 19:00 hour (27,343 vs 25,390), and evening hours through 23:00, while departures exceed arrivals in the morning build-up at 06:00–08:00. Full 24-hour counts are in `hourly_trip_counts.csv`.

**Interpretation:** The start-hour and end-hour profiles differ in a way consistent with finite trip durations shifting arrivals later than starts, but this checkpoint does not model individual trip intervals. Hourly departures and arrivals are counts of recorded events, not station occupancy.

### 4.2 Weekday versus weekend patterns

| Day type | Days | Trips | Share of trips | Trips per day | 07:00–09:59 departures | Midday 10:00–15:59 departures | 16:00–18:59 departures | Mean valid duration (min) | Median valid duration (min) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Weekday | 21 | 347,416 | 73.94% | 16,543.6 | 74,841 (21.54%) | 98,988 (28.49%) | 100,588 (28.95%) | 11.06 | 8.63 |
| Weekend | 9 | 122,416 | 26.06% | 13,601.8 | 11,336 (9.26%) | 61,647 (50.36%) | 23,983 (19.59%) | 12.93 | 9.12 |

Parentheses show the share of that day type's trips falling in the window.

- Weekday valid-duration trips: 347,416 (no negative durations start on weekdays). Weekend valid-duration trips: 122,312; the 104 negative trips are all on Sunday 2026-11-01.
- Busiest start hours by day type:
  - **Weekdays:** 17:00 (38,720), 08:00 (32,471), 16:00 (31,405), 18:00 (30,463), 09:00 (23,003), 15:00 (22,019).
  - **Weekends:** 12:00 (11,282), 13:00 (11,180), 14:00 (10,325), 11:00 (10,247), 15:00 (10,097), 16:00 (10,009).
- Per-weekday timing: all five weekdays peak at **17:00**; Saturday peaks at **13:00** (5,584 departures) and Sunday at **12:00** (5,852 departures). Full weekday × hour counts are in `weekday_hour_trip_counts.csv`.

**Observation:** Weekdays show a bimodal morning/evening pattern: 21.54% of weekday trips start in 07:00–09:59 and 28.95% start in 16:00–18:59, with a lower midday share (28.49%). On weekends the pattern shifts to a broad midday peak: 50.36% of weekend trips start in 10:00–15:59, versus 9.26% in the morning window and 19.59% in the evening window. Weekend trips are longer on average and at the median (12.93 vs 11.06 min mean; 9.12 vs 8.63 min median).

**Interpretation:** The weekday timing is consistent with commute-driven demand, whereas the weekend profile is consistent with midday leisure/recreational riding. The longer weekend durations support a different trip-mix interpretation. These are November 2026 observations; no annual seasonality claim is made.

### 4.3 Weekday morning commute window (07:00–09:59)

- All weekday trips starting in the morning window: **74,841** (21.54% of weekday trips).
- Tagged origins in that window: **63,491**; tagged destinations: **63,354**. These sums match `station_peak_flows.csv` AM departure and arrival totals.

Top weekday AM net receivers (`am_arrivals_minus_departures` = arrivals − departures):

| Station ID | Station name | AM departures | AM arrivals | AM arrivals − departures |
|---|---|---:|---:|---:|
| SF-M30-2 | Terry Francois Blvd at Warriors Way | 52 | 1,016 | **+964** |
| SF-F28-2 | Montgomery St BART | 511 | 1,206 | +695 |
| SF-F28-3 | Sansome St at Sutter St | 300 | 905 | +605 |
| SF-F29 | Beale St at Howard St | 177 | 729 | +552 |
| SF-E28 | Clay St at Battery St | 122 | 657 | +535 |
| SF-F28-1 | Mechanics Monument Plaza | 171 | 686 | +515 |
| SF-G29-1 | Salesforce Transit Center | 248 | 754 | +506 |
| SF-M30 | 4th St at 16th St | 68 | 573 | +505 |

Top weekday AM net senders (departures − arrivals; equivalently negative arrivals − departures):

| Station ID | Station name | AM departures | AM arrivals | AM arrivals − departures |
|---|---|---:|---:|---:|
| SF-K16 | Page St at Masonic Ave | 508 | 107 | −401 |
| SF-K17 | Lyon St at Fell St | 430 | 53 | −377 |
| SF-A22 | North Point St at Polk St | 515 | 163 | −352 |
| SF-E23 | Jackson St at Polk St | 539 | 216 | −323 |
| SF-J17 | McAllister St at Baker St | 436 | 132 | −304 |
| SF-D25 | Taylor St at Pacific Ave | 345 | 44 | −301 |
| SF-F23-3 | Larkin St at California St | 377 | 80 | −297 |
| SF-J16 | Grove St at Masonic Ave | 358 | 71 | −287 |

**Observation:** In the weekday morning window, the largest arrivals-minus-departures surplus is at SF-M30-2 (+964 on 1,068 tagged legs), followed by SF-F28-2 (+695) and SF-F28-3 (+605). The largest departure surpluses are at SF-K16 (−401), SF-K17 (−377), and SF-A22 (−352). The AM net-receiver list is concentrated in downtown/SoMa station names; the AM net-sender list includes residential street locations.

**Interpretation:** The pattern is consistent with morning trips moving from residential neighborhoods toward employment/transit destinations. Because 15% of origin IDs and 16% of destination IDs are missing, and because unmatched IDs are included only where they match analysis IDs, these station flows cover tagged legs only. They are trip-flow differences, not station inventory changes.

### 4.4 Weekday evening commute window (16:00–18:59)

- All weekday trips starting in the evening window: **100,588** (28.95% of weekday trips).
- Tagged origins in that window: **86,192**; tagged destinations: **85,516**. These sums match `station_peak_flows.csv` PM departure and arrival totals.

Top weekday PM net senders (departures − arrivals):

| Station ID | Station name | PM departures | PM arrivals | PM arrivals − departures |
|---|---|---:|---:|---:|
| SF-F28-3 | Sansome St at Sutter St | 768 | 291 | **−477** |
| SF-F28-2 | Montgomery St BART | 1,113 | 638 | −475 |
| SF-M30-4 | 4th St at Gene Friend Way | 783 | 327 | −456 |
| SF-F29 | Beale St at Howard St | 725 | 276 | −449 |
| SF-H29 | 2nd St at Folsom St | 674 | 225 | −449 |
| SF-E28 | Clay St at Battery St | 520 | 151 | −369 |
| SF-F27 | Post St at Kearny St | 584 | 235 | −349 |
| SF-M30 | 4th St at 16th St | 543 | 196 | −347 |

Top weekday PM net receivers (arrivals − departures):

| Station ID | Station name | PM departures | PM arrivals | PM arrivals − departures |
|---|---|---:|---:|---:|
| SF-J22-2 | Grove St at Gough St | 274 | 546 | **+272** |
| SF-C25 | Powell St at Columbus Ave | 203 | 469 | +266 |
| SF-G20 | Post St at Webster St | 285 | 547 | +262 |
| SF-B19 | Bay St at Fillmore St | 132 | 373 | +241 |
| SF-B22 | Chestnut St at Van Ness Ave | 242 | 456 | +214 |
| SF-E23 | Jackson St at Polk St | 520 | 718 | +198 |
| SF-F23-2 | Polk St at Bush St | 285 | 474 | +189 |
| SF-N22-2 | 17th St at Valencia St | 422 | 608 | +186 |

**Observation:** Several stations reverse their AM direction in the PM window: SF-F28-2 goes from +695 AM to −475 PM, SF-F28-3 from +605 to −477, SF-F29 from +552 to −449, and SF-E28 from +535 to −369. SF-E23 is an AM net sender (−323) and a PM net receiver (+198). SF-M30-2 is the largest AM receiver (+964) and is also a PM net sender (−201; 523 departures vs 322 arrivals), so its daily total is still a large net receiver (+906). Overall weekday PM trips (100,588) outnumber AM trips (74,841).

**Interpretation:** The AM-to-PM directional reversals at several downtown/SoMa stations are consistent with a classic commute pattern: riders arrive at employment stations in the morning and depart from them in the afternoon. SF-M30-2 is an outlier that receives heavily in the morning and sends in the evening; its location is consistent with a venue/event or special trip generator, but the dataset has no event labels, so this is a hypothesis only. Again, these are tagged trip flows, not inventory.

---

## 5. Station-level demand findings

### 5.1 Tagged-leg coverage

| Coverage measure | Trips | Share of 469,832 |
|---|---:|---:|
| Origin station ID present | 398,756 | 84.87% |
| Destination station ID present | 394,844 | 84.04% |
| Both origin and destination IDs present | 348,888 | 74.26% |
| Neither origin nor destination ID present | 25,120 | 5.35% |
| Origin ID missing | 71,076 | 15.13% |
| Destination ID missing | 74,988 | 15.96% |

- **669 distinct departure station IDs**, **669 distinct arrival station IDs**, **670 distinct IDs in the union**, **668 present in both**. One station appears only as an arrival and one only as a departure (the union has 670 while each side has 669).
- Station departures sum to 398,756; station arrivals sum to 394,844. Both station sums reconcile with the identified legs.
- Missing IDs are not imputed. The 286 destination records with a station name but blank ID remain excluded from station arrivals rather than being guessed from the name.

### 5.2 Top 10 departure stations

| Rank | Station ID | Station name | Departures | Share of identified departures |
|---:|---|---|---:|---:|
| 1 | SF-J29 | San Francisco Caltrain Station - Townsend St | 4,388 | 1.10% |
| 2 | SF-E29-2 | Market St at Steuart St | 3,609 | 0.91% |
| 3 | SF-G27 | Powell St BART North | 3,449 | 0.86% |
| 4 | SF-E23 | Jackson St at Polk St | 3,049 | 0.76% |
| 5 | SF-J23-1 | Market St at 10th St | 3,014 | 0.76% |
| 6 | SF-K19 | Page St at Scott St | 2,919 | 0.73% |
| 7 | SF-P30 | 22nd St Caltrain Station | 2,857 | 0.72% |
| 8 | SF-F28-2 | Montgomery St BART | 2,832 | 0.71% |
| 9 | SF-J18 | Grove St at Divisadero St | 2,713 | 0.68% |
| 10 | SF-K16 | Page St at Masonic Ave | 2,595 | 0.65% |

### 5.3 Top 10 arrival stations

| Rank | Station ID | Station name | Arrivals | Share of identified arrivals |
|---:|---|---|---:|---:|
| 1 | SF-J29 | San Francisco Caltrain Station - Townsend St | 4,707 | 1.19% |
| 2 | SF-G27 | Powell St BART North | 3,810 | 0.96% |
| 3 | SF-E29-2 | Market St at Steuart St | 3,805 | 0.96% |
| 4 | SF-F28-2 | Montgomery St BART | 3,019 | 0.76% |
| 5 | SF-J23-1 | Market St at 10th St | 2,961 | 0.75% |
| 6 | SF-E23 | Jackson St at Polk St | 2,854 | 0.72% |
| 7 | SF-P30 | 22nd St Caltrain Station | 2,854 | 0.72% |
| 8 | SF-J18 | Grove St at Divisadero St | 2,684 | 0.68% |
| 9 | SF-N22-2 | 17th St at Valencia St | 2,656 | 0.67% |
| 10 | SF-K19 | Page St at Scott St | 2,628 | 0.67% |

*The full top 20 (and all ranked stations) are in `station_departures.csv` and `station_arrivals.csv`.*

**Observation:** SF-J29 (San Francisco Caltrain Station – Townsend St) is the top station for both departures (4,388) and arrivals (4,707), with 9,095 combined tagged legs. SF-G27, SF-E29-2, SF-F28-2, SF-J23-1, SF-E23, SF-P30, SF-J18, SF-N22-2, and SF-K19 appear among the highest-volume stations on both sides. Station shares are modest at the top: the busiest departure station accounts for 1.10% of identified departures.

**Interpretation:** Demand is spread across many stations rather than concentrated in one or two; station-level features likely need normalization by each station's volume. Top-20 lists contain only stations with tagged legs, so true station totals are higher wherever IDs are missing.

### 5.4 Stations with substantial arrival–departure differences

**Observation — largest positive `arrivals_minus_departures`:**

| Station ID | Station name | Departures | Arrivals | Arrivals − departures | Total tagged legs | Absolute gap share |
|---|---|---:|---:|---:|---:|---:|
| SF-M30-2 | Terry Francois Blvd at Warriors Way | 1,327 | 2,233 | **+906** | 3,560 | 25.45% |
| SF-G27 | Powell St BART North | 3,449 | 3,810 | +361 | 7,259 | 4.97% |
| SF-J29 | San Francisco Caltrain Station - Townsend St | 4,388 | 4,707 | +319 | 9,095 | 3.51% |
| SF-F28-1 | Mechanics Monument Plaza | 1,367 | 1,632 | +265 | 2,999 | 8.84% |
| SF-F28-4 | Minna St at 1st St | 894 | 1,135 | +241 | 2,029 | 11.88% |
| SF-I25 | Civic Center BART | 1,830 | 2,066 | +236 | 3,896 | 6.06% |

**Observation — largest negative `arrivals_minus_departures`:**

| Station ID | Station name | Departures | Arrivals | Arrivals − departures | Total tagged legs | Absolute gap share |
|---|---|---:|---:|---:|---:|---:|
| SF-K17-2 | Haight St at Lyon St | 1,394 | 930 | **−464** | 2,324 | 19.97% |
| SF-K16 | Page St at Masonic Ave | 2,595 | 2,143 | −452 | 4,738 | 9.54% |
| SF-K18 | Broderick St at Oak St | 2,121 | 1,707 | −414 | 3,828 | 10.82% |
| SF-F24 | Bush St at Leavenworth St | 1,515 | 1,161 | −354 | 2,676 | 13.23% |
| SF-D24 | Leavenworth St at Broadway | 1,243 | 927 | −316 | 2,170 | 14.56% |
| SF-K20 | Pierce St at Haight St | 2,129 | 1,821 | −308 | 3,950 | 7.80% |

- Among **279 stations with at least 1,000 tagged legs**, the maximum absolute gap share is **25.45%** (SF-M30-2); **16 stations** have an absolute gap share ≥ 10%, and **2 stations** have ≥ 20% (SF-M30-2 at 25.45% and SF-B24-1 Taylor St at Columbus Ave at 20.47%, with 724 departures and 478 arrivals; SF-K17-2 is 19.97%).
- The full ranking of all 670 IDs is in `station_imbalance.csv`. `abs_difference_share_pct = |arrivals − departures| / total tagged legs × 100`.

**Interpretation:** Net tagged arrivals exceed departures at SF-M30-2 by 906 over the month, while SF-K17-2 has 464 more departures than arrivals. These gaps can arise from directional commuting, venue/event trips, or other local trip generators, and unmatched IDs are included in these counts. They are **not** evidence of bikes piling up or running out, because no inventory, dock-capacity, or rebalancing data is present. Missing station IDs (about 15% per side) also mean these station totals undercount total station activity by an unknown amount.

---

## 6. Historical station ID mapping results

### 6.1 Mapping summary (exact `short_name` match)

| Metric | Result |
|---|---:|
| Live GBFS stations total | 661 |
| Live stations with a non-empty `short_name` | 634 |
| Live stations without `short_name` (not mappable by this rule) | 27 |
| Live duplicate `short_name` values | 0 |
| Live `short_name` values that equal a live `station_id` | 0 |
| Historical distinct station IDs | 670 |
| **Matched historical IDs** | **633 (94.48%)** |
| Ambiguous historical IDs (more than one live station with the same `short_name`) | **0 (0.00%)** |
| **Unmatched historical IDs** | **37 (5.52%)** |
| Historical IDs matching a live `station_id` (diagnostic only; not used) | 0 |
| Live `short_name` values not present in historical IDs | 1 (`SF-C27`) |

### 6.2 Station-leg and trip-level matching coverage

**Identified station legs:**

| Coverage measure | Matched | Total | Coverage |
|---|---:|---:|---:|
| Origin (departure) legs | 394,824 | 398,756 | 99.01% |
| Destination (arrival) legs | 390,716 | 394,844 | 98.95% |
| All identified station legs | 785,540 | 793,600 | **98.98%** |
| Unmatched identified station legs | 8,060 | 793,600 | 1.02% |

**Unique trips (denominator = all 469,832 source trips unless noted):**

| Trip-level measure | Trips | Share of all 469,832 trips |
|---|---:|---:|
| Trips with matched origin | 394,824 | 84.04% |
| Trips with identified origin | 398,756 | 84.87% |
| Trips with matched destination | 390,716 | 83.16% |
| Trips with identified destination | 394,844 | 84.04% |
| Trips with **both** origin and destination matched | 342,476 | 72.89% |
| Trips with both origin and destination identified | 348,888 | 74.26% |
| Both-identified trips whose both legs matched (of 348,888) | 342,476 | 98.16% |
| Trips with at least one matched station | 443,064 | 94.30% |
| Trips with at least one unmatched identified station ID | 7,790 | 1.66% |

- Among trips with an identified origin, 99.01% (394,824 / 398,756) have a matched origin. Among trips with an identified destination, 98.95% (390,716 / 394,844) have a matched destination.
- Unmatched identified legs: 3,932 origins + 4,128 destinations = 8,060 legs. These belong to 7,790 distinct trips with at least one unmatched identified station leg (a small number of trips have two unmatched legs or one unmatched leg plus one missing ID).
- No historical station leg is dropped from station tables because its live mapping is unmatched; the 37 unmatched IDs appear with `mapping_status = unmatched`.

### 6.3 Unmatched historical IDs and missing/ambiguous mappings

The 37 unmatched IDs account for **8,060 tagged legs** and split into:

| Group | IDs | Tagged legs | Share of unmatched legs | Notes |
|---|---:|---:|---:|---|
| Virtual station IDs | 29 | 3,883 | 48.18% | Historical names contain `VIRTUAL STATION` |
| Other unmatched IDs | 8 | 4,177 | 51.82% | Listed below |

**The 8 non-virtual unmatched IDs:**

| Station ID | Historical name | Departure legs | Arrival legs | Total tagged legs |
|---|---|---:|---:|---:|
| SF-D29 | Pier 1/2 at The Embarcadero | 1,207 | 1,278 | 2,485 |
| SF-O22 | Mission Playground | 767 | 783 | 1,550 |
| SF Depot-2 (Minnesota St Outbound) | SF Depot-2 (Minnesota St Incoming) | 50 | 0 | 50 |
| SF Depot | Minnesota St Depot (Outgoing) | 46 | 3 | 49 |
| DC-05 | Westlake Library | 10 | 7 | 17 |
| MM-26 | Micromobility 2026 | 3 | 13 | 16 |
| LYFT-SF01 | Howard Internal Monolith | 3 | 5 | 8 |
| LYFT-SF02 | Firmware Test Charging Internal Howard | 1 | 1 | 2 |

**Largest virtual-ID unmatched groups:** SF-E29-V1 (882 legs, VIRTUAL STATION: Ferry Plaza), SF-F29-V1 (363), SF-F28-V1 (347), GGP-L1.7 (250), G29-V1 (248), L1.4 (229), LW1.6 (195), L1.1 (183), GGP-L1.5 (175), SF-D29-V1 (140). The complete list of all 37 unmatched IDs with names and leg counts is in `station_id_mapping.csv`.

**Missing and ambiguous mappings:**

- **Ambiguous mappings: 0.** No live `short_name` is duplicated, so no historical ID maps to more than one live station under exact matching.
- **Unmatched historical IDs: 37** (listed above and in the CSV). The top unmatched IDs by tagged legs are SF-D29 (2,485), SF-O22 (1,550), and SF-E29-V1 (882).
- **Live stations without `short_name`: 27.** These live stations cannot be matched by the exact `short_name` rule. No alternative identifier was substituted.
- **Live-only `short_name`: 1** (`SF-C27`), meaning a current short name has no historical trips in this November file.
- **Historical IDs with multiple historical names: 2.**
  - `SF-G23`: `Ellis St at Polk St | Myrtle St at Polk St` (2 name variants; matched to live `SF-G23`, whose name is `Ellis St at Polk St`).
  - `BK-D1`: `Addison St at Fourth St | University Ave at Fourth St` (2 name variants; matched to live `BK-D1`, whose name is `University Ave at Fourth St`).
- **Matched ID whose live name differs from all recorded historical names: 1.**
  - `SF-G20`: historical name `Post St at Webster St`; live name `Webster St at Post St`. Matching still succeeds because `short_name` is exactly `SF-G20`; the name difference is recorded, not used to change the match.
- No fuzzy, case-insensitive, trimmed, geographic, or `station_id`-based matching was applied. Live `station_id` overlap with historical IDs is 0, confirming the two identifier namespaces are distinct.

**Observation:** Exact `short_name` matching resolves 633 of 670 historical IDs (94.48%) and 98.98% of all identified station legs. Unmatched IDs are concentrated in virtual-station labels, two larger non-virtual stations (SF-D29 and SF-O22), depot/internal IDs, and small event IDs. Trip-level exact matching covers 84.04% of all source trips on the origin and 83.16% on the destination; both legs match for 72.89% of all trips.

**Interpretation:** Among legs that already have a historical station ID, live `short_name` coverage is high. The lower trip-level percentages against all 469,832 trips are driven mainly by missing historical station IDs, not by failed live matching. Because this is a live GBFS snapshot from 2026-12-29, the 37 unmatched IDs could include historical/temporary stations no longer listed as current stations; they must stay flagged rather than be guessed. The mapping is not a historical station inventory.

---

## 7. Data-quality limitations

1. **One month only.** November 2026 is the only trip month analyzed. Day-level counts show large variation within the month, but monthly or annual seasonality cannot be estimated from one month. No annual seasonality claim is made.
2. **Station ID missingness is substantial and potentially non-random.** 15.13% of origin IDs and 15.96% of destination IDs are blank; 25.74% of trips have at least one missing station ID, and both IDs are present for 74.26% of trips. Station-level tables cover only identified legs. Missingness may differ by station, time, rider type, or trip type; bias has not been measured in this checkpoint. No IDs are imputed from names or coordinates.
3. **Name-only destinations are excluded.** 286 trips have a destination station name but no destination station ID. They remain in trip/time counts but do not appear in station arrival counts, because assigning an ID from a name would be guessing.
4. **Naive local timestamps and DST ambiguity.** The file has no timezone offsets. The November 1 fall-back hour (01:00–01:59 local) is ambiguous: 1,473 trips have start or end timestamps in it (1,274 starts, 1,364 ends). All 104 negative-duration trips start in that hour. Negative durations are flagged and excluded from duration statistics; positive trips with a timestamp in that hour remain in counts and may have durations offset by one hour. No silent repair was applied. 13 trips end on 2026-12-01 and are counted under their November start date and their recorded end hour.
5. **Station mapping is a live snapshot.** Exact matching uses current GBFS `station_information` (checked 2026-12-29 20:45 UTC), not a historical registry. 37 historical IDs (8,060 tagged legs) are unmatched; 27 current live stations lack a `short_name`; one current live `short_name` (`SF-C27`) has no November historical trips. Live feed content can change, so mapping tables can change across runs if the feed changes.
6. **No historical inventory or station status.** This dataset contains trips only. Departure/arrival counts and their differences are not bicycle inventory, dock availability, rebalancing, or capacity. No historical station status feed was obtained or fabricated in this checkpoint.
7. **Unobserved context.** Weather, holidays, events, station closures, operational changes, and pricing are not in the dataset. Daily and station-level variations may reflect these factors; they are not identifiable from these columns alone.
8. **Format irregularities preserved.** 13 station IDs do not match a strict alphanumeric/hyphen pattern (spaces, periods, parentheses, trailing hyphen), and 400 destination coordinate pairs are blank. No unusual-format ID was dropped or repaired; coordinates were not used for matching.
9. **Dependency on live network for mapping.** The analysis script fetches live GBFS `station_information` for mapping. If the feed changes between runs, `station_id_mapping.csv` and station table `matched_live_short_name` flags can change even though the trip-data tables are unchanged. The run metadata (check time, feed version, `last_updated`) is printed by the script.

---

## 8. Interesting findings that could inform future forecasting features

These are observations and candidate directions only. **No feature engineering or model training was performed.**

1. **Weekday bimodal vs weekend midday timing.**
   - **Observation:** Weekday start-hour volume peaks at 17:00 (38,720) and 08:00 (32,471); 21.54% of weekday trips start in 07:00–09:59 and 28.95% in 16:00–18:59. Weekend starts peak at 12:00 (11,282), with 50.36% in 10:00–15:59 and only 9.26% in 07:00–09:59.
   - **Interpretation / possible feature direction:** Hour-of-day and day-type interactions (weekday vs weekend, day-of-week, 15/30/60-minute bins) are likely more informative than hour alone. Weekend trips also have longer mean and median durations (12.93/9.12 min vs 11.06/8.63 min on weekdays), consistent with a different trip mix.

2. **Directional AM/PM station reversals.**
   - **Observation:** SF-F28-2 (+695 AM, −475 PM), SF-F28-3 (+605 AM, −477 PM), SF-F29 (+552 AM, −449 PM), and SF-E28 (+535 AM, −369 PM) are morning net receivers and evening net senders. SF-E23 flips from −323 AM to +198 PM. SF-M30-2 is the largest AM receiver (+964) and a PM net sender (−201).
   - **Interpretation / possible feature direction:** Directional flow variables by time window and day type are promising. SF-M30-2 may repay separate inspection because its pattern differs from the typical commute reversal; no event/venue conclusion is possible from these columns alone. Net trip flow must not be treated as inventory or availability.

3. **Station volume concentration and asymmetry.**
   - **Observation:** SF-J29 is the busiest station on both sides (4,388 departures, 4,707 arrivals; 9,095 legs). Among 279 stations with ≥1,000 tagged legs, 16 have an absolute arrival–departure gap share ≥10% and 2 are ≥20% (SF-M30-2 25.45%; SF-B24-1 20.47%).
   - **Interpretation / possible feature direction:** Station-level demand varies widely in scale and directional balance, so later models should use per-station normalization and station-specific features. Station-level targets will need an explicit policy for untagged legs and unmatched IDs.

4. **Rider and bike-type segmentation.**
   - **Observation:** Members make up 77.14% of trips; casual riders have longer mean and median valid durations (14.81 vs 10.58 min; 9.70 vs 8.49 min). Electric bikes account for 83.98% of trips, while classic-bike trips have a longer mean duration (12.63 vs 11.34 min) but similar median duration (8.66 vs 8.76 min).
   - **Interpretation / possible feature direction:** Rider type and bike type may help explain demand composition and duration, but they were not cross-tabulated by day type or hour in this checkpoint. Any use in forecasting should first check whether those differences persist across days and months.

5. **Large within-month daily variation.**
   - **Observation:** Daily trips range from 5,450 (Nov 29) to 23,424 (Nov 4), a 4.30× range. November 26–29 are all among the five lowest days; November 4–12 include all five highest days.
   - **Interpretation / possible feature direction:** Calendar, weather, event, and holiday context could add explanatory value, and the late-November dip warns against treating every weekday as alike. The dataset does not contain those context fields and covers only one month, so this requires additional data before modeling.

6. **Data-quality flags are likely to matter.**
   - **Observation:** 1,473 trips touch the DST fall-back hour; 104 have negative durations; 71,076 origins and 74,988 destinations lack station IDs; 37 historical IDs (8,060 tagged legs) are unmatched to live `short_name`. Only 72.89% of all trips have both origin and destination matched.
   - **Interpretation / possible feature direction:** Time alignment near DST transitions and station coverage will need explicit flags or exclusion rules. Unmatched IDs should be treated as their own known category while history is available rather than silently dropped; missing IDs should stay unknown.

7. **Arrivals lag departures in the daily cycle.**
   - **Observation:** Total departures peak at 17:00 (46,799) while arrivals peak at the same hour with a higher count (47,892). Arrivals exceed departures at 09:00 (30,806 vs 28,924), 17:00–19:00, and later evening hours; departures exceed arrivals at 06:00–08:00.
   - **Interpretation / possible feature direction:** Departure/arrival history at different lags (for example, prior 15–60 minute flows) may help forecast near-term availability. Measuring that properly requires time-aligned station inventory observations, which are not part of this checkpoint.

---

## 9. Recommendations for the next analysis checkpoint

1. **Define a station-ID and missingness policy before feature work.** Quantify how missing origin/destination IDs vary by hour, weekday/weekend, rider type, and origin/destination, and document inclusion rules for station-level modeling. Run sensitivity checks with and without unmatched/virtual IDs (37 IDs; 8,060 tagged legs) and with the 286 name-only destinations excluded. Keep exact matching; do not infer missing IDs from names or coordinates.
2. **Extend the time window and add context cautiously.** Phase 0B identified additional monthly trip archives in the official S3 listing. Comparing several additional months, and joining calendar/weather/event data if in scope, would allow month-level and weekday patterns to be separated from November 2026 specifics. Only after that should seasonal behavior be assessed.
3. **Adopt an explicit timestamp/DST protocol.** Decide how the 2026-11-01 01:00–01:59 local interval (1,473 flagged trips; 104 negative durations) is handled in later analyses; document start-hour vs end-hour binning and the 13 trips ending on 2026-12-01. Do not silently repair negative durations.
4. **Version and review the live station mapping.** Save the live `station_information` metadata with future mapping refreshes, review the 37 unmatched IDs with a station data dictionary or historical feed, and track name variants (SF-G20, SF-G23, BK-D1) and the 27 live stations without `short_name`. Keep mapping status explicit in downstream tables; do not switch to fuzzy or geographic matching without a separate, documented decision.
5. **Locate historical station-availability data for the actual forecasting target.** The 15/30/60-minute availability target needs time-aligned station inventory/status history; this trip file alone cannot provide it. Do not construct or fabricate historical inventory from net trip flows. Once availability data is available, compare directional trip-flow signals with observed availability changes.
6. **Scope forecasting experiments later.** After the above checks, evaluate time-of-week features, station-level directional flows, rider/bike-type composition, and missingness handling with transparent baselines and time-based validation. Do not begin feature engineering, scheduled collection, visualization development, or model training in this checkpoint.

---

## Appendix A — Reproducibility, validation, and preservation

### A.1 Commands

```bash
# Run the full Phase 1A analysis (fetching live GBFS station_information for mapping)
.venv/Scripts/python.exe scripts/analyze_trip_data.py

# Run all tests
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

- Input defaults: `data/raw/202611-baywheels-tripdata.zip`.
- Output directory defaults to `data/processed/` (excluded from Git by `.gitignore`).
- No new packages were installed; the script uses the existing virtual environment (`pandas`, `numpy`, standard library, and existing `app/gbfs_client.py`). `requirements.txt` was not changed.

### A.2 Validation results

| Check | Result |
|---|---|
| Script run from start to finish | Exit code 0 on two consecutive runs |
| Reconciliation checks in script | **23 / 23 PASS** |
| All source records accounted for | 469,832 / 469,832 |
| Duration partition | 469,728 valid + 104 negative + 0 zero + 0 >24h + 0 missing = 469,832 |
| Daily, hourly departures, hourly arrivals, weekday, weekday-hour, day-type tables | Each sums to 469,832 |
| Rideable-type and member/casual summaries | Each segment family sums to 469,832 |
| Station departures / arrivals | 398,756 / 394,844 = identified origin / destination legs |
| Mapping leg counts | 398,756 departure legs, 394,844 arrival legs, 793,600 total; 670 distinct IDs reconcile with imbalance table |
| Peak-flow sums | AM departures 63,491; AM arrivals 63,354; PM departures 86,192; PM arrivals 85,516 — each equals identified weekday-window legs in the prepared data |
| Reproducibility | Two consecutive runs (run at 20:45 UTC) produced **byte-identical SHA-256 hashes for all 12 CSVs** |
| Live mapping metadata | Recorded in console output: check time, discovery URL, info URL, feed version, `last_updated` |
| Existing tests | 24 tests passed before this checkpoint; all still pass |
| New Phase 1A tests | 7 tests in `tests/test_analyze_trip_data.py`; total **31 tests, all passing** |
| Phase 0 files | Not modified; all three Phase 0 reports and Phase 0 scripts remain in place |
| Raw data | Unchanged; SHA-256 matches Phase 0B (`72632967…063d`) |
| Fabrication check | No future information or historical inventory was added; the only external call was the live `station_information` mapping fetch |

### A.3 New and changed files in Checkpoint 1A

- **Created:** `scripts/analyze_trip_data.py` — reusable load/validate/analyze/map/write script with 23 automated reconciliation checks.
- **Created:** `tests/test_analyze_trip_data.py` — 7 synthetic tests covering validation, DST/duration flags, missing station IDs, exact `short_name` matching, ambiguity, unmatched IDs, and deterministic outputs.
- **Created:** `reports/phase1_initial_analysis.md` — this report.
- **Created:** 12 processed CSV tables under `data/processed/` (listed in Section 1.4).
- **Unchanged:** raw ZIP; Phase 0 scripts and reports; `app/gbfs_client.py`; `requirements.txt`; `.gitignore`.

The temporary exploratory script from this checkpoint was removed after the analysis script was validated.
