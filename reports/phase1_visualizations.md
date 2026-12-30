# Phase 1B — Historical Demand Visualizations

**Project:** Bay Wheels Station Availability Forecasting  
**Checkpoint:** 1B — Historical Demand Visualizations  
**Visualization run (UTC):** 2026-12-29  
**Script:** [`scripts/visualize_trip_data.py`](../scripts/visualize_trip_data.py)  
**Data scope:** 469,832 Bay Wheels trips that started in November 2026 (local naive timestamps)  
**Primary inputs:** the twelve Phase 1A processed CSV tables in `data/processed/` (read-only, not regenerated)  
**Generated outputs:** seven interactive HTML files in `reports/figures/`

> **Checkpoint scope:** This report stops at Checkpoint 1B. It covers historical demand visualization only. It does not start feature engineering, scheduled data collection, or model training. The Phase 1A report (`reports/phase1_initial_analysis.md`) was not overwritten.

---

## 1. Deliverables

All seven visualizations are interactive Plotly HTML files. Plotly.js is embedded in each file, so each chart opens offline; the geographic map still downloads OpenStreetMap tiles when it is opened with an internet connection.

| # | Visualization | File (relative path) | Main source tables |
|---|---|---|---|
| A | Daily trip volume | [`figures/daily_trip_volume.html`](figures/daily_trip_volume.html) | `daily_trip_counts.csv` |
| B | Hourly departures and arrivals | [`figures/hourly_arrivals_departures.html`](figures/hourly_arrivals_departures.html) | `hourly_trip_counts.csv` |
| C | Weekday × hour heatmap | [`figures/weekday_hour_heatmap.html`](figures/weekday_hour_heatmap.html) | `weekday_hour_trip_counts.csv` |
| D | Weekday vs weekend demand | [`figures/weekday_vs_weekend.html`](figures/weekday_vs_weekend.html) | `weekday_hour_trip_counts.csv`, `weekday_weekend_summary.csv` |
| E1 | Top 20 departure stations | [`figures/top_departure_stations.html`](figures/top_departure_stations.html) | `station_departures.csv` |
| E2 | Top 20 arrival stations | [`figures/top_arrival_stations.html`](figures/top_arrival_stations.html) | `station_arrivals.csv` |
| F | Geographic station demand map | [`figures/geographic_station_demand.html`](figures/geographic_station_demand.html) | `station_id_mapping.csv`, `station_imbalance.csv`, `data/processed/station_information_metadata.csv` |

Supporting files added in this checkpoint:

- [`tests/test_visualize_trip_data.py`](../tests/test_visualize_trip_data.py) — 10 tests for metadata retrieval, exact geographic matching, figure contents, reconciliation, HTML generation, and reproducibility.
- `data/processed/station_information_metadata.csv` — saved GBFS `station_information` snapshot used for map coordinates (661 live stations; provenance in Section 5).

No new packages were installed. The existing `plotly` library was used.

---

## 2. Inputs, matching rule, and validation

- The script inspects and validates the schemas of the twelve Phase 1A processed tables before it builds any chart. It does not assume column names.
- The existing `station_id_mapping.csv` table contains the historical IDs, names, leg counts, and Phase 1A match status, but no coordinates.
- Map coordinates come from the official GBFS `station_information` feed, reached through the discovery document with the existing `app.gbfs_client` helpers. The live snapshot is saved at `data/processed/station_information_metadata.csv`.
- **Map join rule:** a historical station ID must equal a live GBFS `short_name` exactly. The script does not use fuzzy matching, geographic proximity, or the GBFS `station_id` as a join key. Historical station IDs and GBFS identifiers are kept in separate columns and shown separately in the hover text.
- Default runs reuse the saved metadata snapshot. The `--refresh-metadata` flag fetches a new live snapshot and replaces the saved file.
- The script runs **62 validation checks**. It stops before writing HTML if any check fails. All **62/62 checks pass**.
- Trip totals reconcile to **469,832** in the daily, hourly, heatmap, and weekday/weekend sources. Station rankings and mapped leg counts reconcile to the Phase 1A CSVs.

**Reproduce the outputs:**

```bash
.venv/Scripts/python.exe scripts/visualize_trip_data.py
# Optional live metadata refresh:
.venv/Scripts/python.exe scripts/visualize_trip_data.py --refresh-metadata
# Tests:
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

---

## 3. Visualization descriptions and observed findings

### A. Daily trip volume

**File:** [`figures/daily_trip_volume.html`](figures/daily_trip_volume.html)  
**Chart:** Bar chart with one bar for each of the 30 dates in November 2026. The horizontal axis is the start date; the vertical axis is the number of trips. The busiest and least-busy days are annotated on the chart.  
**Data:** `daily_trip_counts.csv`. Sum of daily trips = **469,832**.

**Observed results:**

- **Busiest day:** 2026-11-04 (Wednesday), **23,424 trips** (4.99% of monthly trips).
- **Least-busy day:** 2026-11-29 (Sunday), **5,450 trips** (1.16% of monthly trips).
- Next busiest days: 2026-11-10 (Tuesday, 22,779), 2026-11-05 (Thursday, 22,616), 2026-11-12 (Thursday, 22,183), 2026-11-11 (Wednesday, 21,513). All five top days are weekdays.
- Other low days: 2026-11-18 (Wednesday, 7,054), 2026-11-26 (Thursday, 7,177), 2026-11-15 (Sunday, 8,573), and 2026-11-27 (Friday, 8,939).
- Daily mean = **15,661.1 trips**; daily median = **16,528 trips**.
- Observed weekday average = **16,543.6 trips/day** over 21 days; observed weekend average = **13,601.8 trips/day** over 9 days.
- Highest weekend day: 2026-11-07 (Saturday), **20,408 trips**.

**Interpretation (not proven by this chart):** Weekday demand is higher and more consistent than weekend demand, which is consistent with commute travel. The low values on 2026-11-26 through 2026-11-29 fall in the U.S. Thanksgiving period, and the midweek low on 2026-11-18 is unusual for a Wednesday; these are patterns to investigate with weather, holiday, and service context, not conclusions from trip counts alone.

---

### B. Hourly departures and arrivals

**File:** [`figures/hourly_arrivals_departures.html`](figures/hourly_arrivals_departures.html)  
**Chart:** Two line series across all 24 hours (0–23): **Departures** (tagged trip starts) and **Arrivals** (tagged trip ends). Each series sums to **469,832**.

**Observed results:**

- **Peak hour:** 17:00 for both series — **46,799 departures** (9.96% of trips) and **47,892 arrivals** (10.19% of trips).
- Lowest departure hour: 03:00 with **751**; lowest arrival hour: 04:00 with **719**.
- Demand rises sharply from 06:00 to 08:00 (departures 8,127 → 21,147 → 36,106). Departures stay at 23,313–27,492 per hour from 10:00 through 14:59, then rise again at 15:00 and peak at 17:00.
- Arrivals and departures differ in timing:
  - Departures exceed arrivals most at **07:00** (+3,285 departures; 21,147 vs 17,862), **16:00** (+2,101; 41,414 vs 39,313), and **08:00** (+1,448; 36,106 vs 34,658).
  - Arrivals exceed departures most at **18:00** (+2,571 arrivals; 38,929 vs 36,358), **19:00** (+1,953; 27,343 vs 25,390), **09:00** (+1,882; 30,806 vs 28,924), and **17:00** (+1,093; 47,892 vs 46,799).

**Interpretation (not proven by this chart):** The morning departure lead and the evening arrival lead are consistent with trips starting near homes in the morning and ending near workplaces or activity centers in the evening. These are citywide hourly totals; they do not show direction or location, and they do not measure bicycle or dock inventory.

---

### C. Weekday/hour heatmap

**File:** [`figures/weekday_hour_heatmap.html`](figures/weekday_hour_heatmap.html)  
**Chart:** Heatmap of departure counts with weekdays in logical order **Monday through Sunday** on the vertical axis and hours 0–23 on the horizontal axis. Color intensity represents trip volume. The panel sums to **469,832** departures.

**Observed results:**

- **Busiest cell:** Monday 17:00, **10,208 departures**.
- **Quietest cell:** Wednesday 03:00, **48 departures**.
- Top cells after Monday 17:00: Monday 08:00 (8,602), Tuesday 17:00 (8,180), Monday 18:00 (7,850), Monday 16:00 (7,729), Thursday 17:00 (7,476), Tuesday 08:00 (7,443), Wednesday 17:00 (6,865).
- Weekday peak hour is **17:00 on Monday through Friday**. Weekend peak hours are later and mid-day: **Saturday 13:00** (5,584) and **Sunday 12:00** (5,852).
- Row totals: Monday 84,171; Tuesday 72,625; Wednesday 63,983; Thursday 68,074; Friday 58,563; Saturday 62,040; Sunday 60,376.
- Monday and Sunday each include **5 observed dates** in November 2026; Tuesday through Saturday each include **4**. Monday has the largest raw row total, but Tuesday has the highest trips per observed day (18,156.2 vs Monday 16,834.2).

**Interpretation (not proven by this chart):** The bright weekday 08:00 and 16:00–18:00 bands show a commute pattern. Saturday and Sunday concentrate demand in the middle of the day. The heatmap shows raw totals, so weekday rows are not directly normalized by the number of observed dates; see the day-averaged profiles in Visualization D and the limitation in Section 7.

---

### D. Weekday vs weekend demand

**File:** [`figures/weekday_vs_weekend.html`](figures/weekday_vs_weekend.html)  
**Chart:** Four traces in two groups:
1. Hourly demand profiles: average departures per observed day for each hour, weekday (21 observed days) vs weekend (9 observed days).
2. Period shares: percentage of each day type's trips in four periods — **Morning 07:00–09:59**, **Midday 10:00–15:59**, **Evening 16:00–18:59**, and **Other hours 19:00–06:59**. Each day type's four shares sum to 100%.

**Observed results:**

| Measure | Weekday | Weekend |
|---|---:|---:|
| Trips | 347,416 (73.94%) | 122,416 (26.06%) |
| Observed days | 21 | 9 |
| Average trips per day | 16,543.6 | 13,601.8 |
| Morning share (07:00–09:59) | **21.54%** (74,841 trips) | **9.26%** (11,336 trips) |
| Midday share (10:00–15:59) | **28.49%** (98,988 trips) | **50.36%** (61,647 trips) |
| Evening share (16:00–18:59) | **28.95%** (100,588 trips) | **19.59%** (23,983 trips) |
| Other hours share (19:00–06:59) | 21.02% (72,999 trips) | 20.79% (25,450 trips) |

- Average hourly peak: weekday **17:00** at **1,843.8 trips/day**; weekend **12:00** at **1,253.6 trips/day**.
- Weekday hourly peaks after 17:00: 08:00 (1,546.2), 16:00 (1,495.5), 18:00 (1,450.6), and 09:00 (1,095.4) average trips per day.
- Weekend demand stays high from late morning through mid-afternoon: 11:00 (1,138.6), 12:00 (1,253.6), 13:00 (1,242.2), 14:00 (1,147.2), and 15:00 (1,121.9) average trips per day.

**Interpretation (not proven by this chart):** Weekday demand has a two-peak commute shape (morning and evening) with a higher evening peak. Weekend demand has a single broad midday shape, with half of all weekend trips between 10:00 and 15:59. The charts show average demand per observed day; they do not explain why any specific day differs.

---

### E. Top 20 departure and arrival stations

**Files:** [`figures/top_departure_stations.html`](figures/top_departure_stations.html) and [`figures/top_arrival_stations.html`](figures/top_arrival_stations.html)  
**Charts:** Two separate horizontal bar charts. Rank 1 is at the top; bars show departure or arrival volume. Labels use the historical station name (with rank); hover text adds the historical station ID and share of identified station-tagged departures or arrivals.  
**Data:** `station_departures.csv` and `station_arrivals.csv`.

**Observed results:**

- **Top 20 departures:** 53,998 tagged departures, **13.54%** of the 398,756 identified departure legs. Rank 20 threshold: 2,059 departures.
- **Top 20 arrivals:** 53,769 tagged arrivals, **13.62%** of the 394,844 identified arrival legs. Rank 20 threshold: 2,066 arrivals.
- **Rank 1 in both charts:** `SF-J29` — San Francisco Caltrain Station - Townsend St — **4,388 departures** and **4,707 arrivals**.
- Top five departures: `SF-J29` (4,388); `SF-E29-2` Market St at Steuart St (3,609); `SF-G27` Powell St BART North (3,449); `SF-E23` Jackson St at Polk St (3,049); `SF-J23-1` Market St at 10th St (3,014).
- Top five arrivals: `SF-J29` (4,707); `SF-G27` Powell St BART North (3,810); `SF-E29-2` Market St at Steuart St (3,805); `SF-F28-2` Montgomery St BART (3,019); `SF-J23-1` Market St at 10th St (2,961).
- **17 stations appear in both top-20 lists.**
  - Departure-only top 20: `SF-K20` Pierce St at Haight St (rank 17, 2,129); `SF-K18` Broderick St at Oak St (rank 18, 2,121); `SF-I21` Fulton St at Laguna St (rank 20, 2,059).
  - Arrival-only top 20: `SF-M30-2` Terry Francois Blvd at Warriors Way (rank 14, 2,233); `SF-E29-1` San Francisco Ferry Building (rank 16, 2,154); `SF-I25` Civic Center BART (rank 20, 2,066).
- All 20 top departure stations and all 20 top arrival stations are among the 633 mapped stations on the geographic map.

**Interpretation (not proven by this chart):** High-demand stations cluster around rail and transit hubs, downtown, and dense neighborhoods. The 17-of-20 overlap suggests that the highest-demand stations serve both origins and destinations. Differences between the two rankings are not inventory signals. For example, `SF-M30-2` has 2,233 arrivals vs 1,327 departures (+906), while `SF-K17-2` has 1,394 departures vs 930 arrivals (-464); these gaps show tagged trip ends vs starts only and may reflect commuter direction, events, or nearby land use. They do not show bicycle or dock levels.

---

### F. Geographic station demand map

**File:** [`figures/geographic_station_demand.html`](figures/geographic_station_demand.html)  
**Chart:** Interactive OpenStreetMap map with **633 historical stations** placed at their current GBFS coordinates. Marker **color** uses a linear scale and marker **size** uses a square-root scale; both encode the selected metric. Two map layers are included: **Show departures** (default) and **Show arrivals**, switched with the buttons above the map. Hover text shows the historical station ID, historical station name, GBFS `short_name`, separate GBFS `station_id`, GBFS station name, and the selected demand count. Coverage cards, provenance, and a collapsible table of all 37 excluded stations are part of the HTML page.

**Data and join:** `station_id_mapping.csv` (historical IDs, names, tagged leg counts), `station_imbalance.csv` (display names), and the GBFS metadata snapshot `data/processed/station_information_metadata.csv`. Matching is exact: historical `station_id` == GBFS `short_name`.

**Observed results:**

- **Mapped stations:** **633 of 670** historical station IDs (**94.48%**).
- **Excluded stations:** **37** (**5.52%**). All 37 have `No exact GBFS short_name match`; there are 0 ambiguous duplicate `short_name` matches and 0 invalid-coordinate exclusions among the historical IDs.
- **Plotted tagged legs:** **785,540 of 793,600** identified station legs (**98.98%**).
  - Departures: **394,824 of 398,756** (**99.01%**).
  - Arrivals: **390,716 of 394,844** (**98.95%**).
- **Excluded tagged legs:** **8,060** total — **3,932** departures and **4,128** arrivals (**1.02%** of identified station legs).
  - **29 virtual-style station IDs** contribute **3,883 legs**. Largest: `SF-E29-V1` VIRTUAL STATION: Ferry Plaza (882), `SF-F29-V1` Howard St at Beale St (363), `SF-F28-V1` Salesforce Tower (347), `GGP-L1.7` 30th Ave (250), `G29-V1` Salesforce Transit Center (248).
  - **8 other unmatched IDs** contribute **4,177 legs**. They are listed in the table below.
- **Mapped coordinate bounds:** latitude 37.309014 to 37.885341; longitude -122.511208 to -121.863649. All 633 mapped coordinate pairs are valid numbers inside the Bay Area bounds; no locations were guessed.
- **Top mapped stations** include `SF-J29` (4,707 arrivals / 4,388 departures), `SF-G27` (3,810 / 3,449), and `SF-E29-2` (3,805 / 3,609).

**Other unmatched IDs (8):**

| Historical station ID | Historical station name | Departures | Arrivals | Total tagged legs |
|---|---|---:|---:|---:|
| `SF-D29` | Pier 1/2 at The Embarcadero | 1,207 | 1,278 | 2,485 |
| `SF-O22` | Mission Playground | 767 | 783 | 1,550 |
| `SF Depot-2 (Minnesota St Outbound)` | SF Depot-2 (Minnesota St Incoming) | 50 | 0 | 50 |
| `SF Depot` | Minnesota St Depot (Outgoing) | 46 | 3 | 49 |
| `DC-05` | Westlake Library | 10 | 7 | 17 |
| `MM-26` | Micromobility 2026 | 3 | 13 | 16 |
| `LYFT-SF01` | Howard Internal Monolith | 3 | 5 | 8 |
| `LYFT-SF02` | Firmware Test Charging Internal Howard | 1 | 1 | 2 |

The full list of all 37 excluded stations, with leg counts and reasons, is in the map HTML under **"Excluded unmatched stations (37)"**.

**GBFS metadata provenance:**

- Snapshot file: `data/processed/station_information_metadata.csv` (661 rows; SHA-256 `8f8989c841db9d07ef3534e08b66522ee13c46e029b015a2a818ca16351d55a0`).
- Retrieved at: **2026-12-29T21:19:00Z**.
- Discovery document: `https://gbfs.lyft.com/gbfs/2.3/bay/gbfs.json`.
- `station_information` feed: `https://gbfs.lyft.com/gbfs/2.3/bay/en/station_information.json`.
- Feed version: 2.3; feed `last_updated`: **2026-12-29 21:18:39 UTC**.
- The snapshot has 661 live stations: 634 with a non-empty `short_name`, 27 without; 0 duplicate `station_id` values, 0 duplicate `short_name` values, and 0 invalid coordinate rows.
- The 633 exact matches agree with the Phase 1A exact-matching results; no new fuzzy or guessed matches were added.

**Interpretation (not shown by this chart):** The mapped markers show where station-tagged trip starts and ends cluster geographically. They show demand, not bicycle or dock availability. Arrivals minus departures is not a bicycle or dock inventory change. Also, the map covers 98.98% of **identified station legs**, not 98.98% of all 469,832 trips: 71,076 trips (15.13%) have no origin station ID and 74,988 trips (15.96%) have no destination station ID in the historical data, and untagged legs are not part of the station-level tables.

---

## 4. Geographic mapping coverage summary

| Coverage measure | Count | Share |
|---|---:|---:|
| Historical station IDs in Phase 1A mapping | 670 | 100.00% |
| Mapped to current GBFS coordinates | **633** | **94.48%** |
| Excluded (documented) | **37** | **5.52%** |
| Identified departure legs plotted | 394,824 / 398,756 | 99.01% |
| Identified arrival legs plotted | 390,716 / 394,844 | 98.95% |
| Identified station legs plotted | **785,540 / 793,600** | **98.98%** |
| Excluded tagged legs | 8,060 | 1.02% of identified station legs |

All excluded IDs are documented with a reason. The map does not discard them silently, and no coordinates are guessed.

---

## 5. Overall interpretation: observed results vs interpretation

**Observed in the processed data and charts:**

- November 2026 has 469,832 trips. Weekdays account for 347,416 trips (73.94%) over 21 observed dates; weekends account for 122,416 trips (26.06%) over 9 observed dates.
- Weekday demand has morning and evening peaks (21.54% morning, 28.95% evening) and a 28.49% midday share. Weekend demand is concentrated in midday (50.36% from 10:00 through 15:59).
- The busiest single hour is 17:00 for both departures (46,799) and arrivals (47,892). Arrivals exceed departures in the late afternoon and evening (17:00–20:00), while departures exceed arrivals in the early morning (06:00–08:00) and at 16:00.
- The busiest cell in the weekday/hour heatmap is Monday 17:00 (10,208 departures). The quietest is Wednesday 03:00 (48 departures). Weekend heatmap peaks are at 13:00 Saturday and 12:00 Sunday.
- The highest-volume stations are concentrated around transit hubs, downtown, and dense neighborhoods. `SF-J29` ranks first for both departures (4,388) and arrivals (4,707). 17 stations appear in both top-20 lists.
- 633 of 670 historical station IDs (94.48%) map exactly to current GBFS `short_name` values and have valid coordinates. These mapped stations cover 98.98% of identified station-tagged legs.

**Interpretation (supported by the patterns, but not proven by these charts alone):**

- The weekday two-peak pattern is consistent with commute travel: departures lead arrivals in the morning, and arrivals lead departures in the late afternoon and evening.
- The weekend midday peak is consistent with leisure, shopping, and social travel; it differs clearly from the weekday commute shape.
- Transit-hub and downtown stations act as high-volume origins and destinations. A small number of stations show larger departure-vs-arrival gaps (for example, `SF-M30-2` has 906 more arrivals than departures; `SF-K17-2` has 464 more departures than arrivals). These gaps are consistent with directional travel patterns, but this report does not test causes and does not treat the gaps as inventory.
- The low trip counts on 2026-11-26 through 2026-11-29 are consistent with reduced travel around Thanksgiving, but holiday, weather, and service effects are not tested here.

**Not claimed:** Annual or seasonal patterns, causal effects, weather effects, or bicycle/dock inventory changes. These charts use one month of data and station-tagged trip starts and ends only.

---

## 6. Limitations

1. **One month only:** All results cover trips that started in November 2026. They do not establish annual, seasonal, or long-term patterns.
2. **Trip demand is not inventory:** Departures and arrivals are counts of tagged trip starts and ends. Arrivals minus departures is not a bicycle or dock inventory change, and it does not show whether a station was empty or full. No dock availability data is included in these figures.
3. **Missing station IDs:** Across all 469,832 trips, 71,076 origins (15.13%) and 74,988 destinations (15.96%) have no station ID. Station-level rankings and the map use identified legs only; the map covers 98.98% of identified station legs, not 98.98% of all trips.
4. **Unmapped historical stations:** 37 historical IDs (5.52% of 670) have no exact current GBFS `short_name` match. Most excluded legs belong to 8 non-virtual IDs, especially `SF-D29` (2,485 legs) and `SF-O22` (1,550 legs). No coordinates were guessed. Some excluded IDs are virtual or internal stations.
5. **GBFS snapshot timing and live coordinates:** Coordinates come from the live GBFS feed retrieved at 2026-12-29T21:19:00Z. They are current live coordinates, not a historical station-location archive from November 2026; a station may have moved or changed name. Matching is exact and intentionally strict.
6. **Heatmap is raw counts:** `weekday_hour_trip_counts.csv` holds total departures for each weekday × hour. Monday and Sunday include 5 observed dates; Tuesday through Saturday include 4. Row totals therefore reflect exposure as well as per-day demand. Visualization D uses average trips per observed day to address this.
7. **Time aggregation:** Hourly charts combine all dates, and daily charts combine all hours. Averages can hide day-to-day changes, special events, weather, and holiday effects.
8. **No causal context:** Weather, holidays, events, station outages, transit disruptions, and bike/dock availability are not included. Statements about causes are interpretations only.
9. **Weekday/weekend comparison:** The comparison uses observed days in this month: 21 weekdays and 9 weekend days (the observed weekend share of days is 9/30, while its trip share is 26.06%). Period shares use the Phase 1A windows; the "Other hours" share is the residual to 100%.
10. **Self-contained HTML size:** Inline Plotly.js makes each chart large (about 4.7–5.3 MB) but lets the chart open offline. The geographic map still needs internet access to load OpenStreetMap tiles.
11. **Snapshot file excluded from version control:** `data/processed/` is ignored by the existing `.gitignore`; the metadata snapshot must be regenerated with `--refresh-metadata` if it is missing.

---

## 7. Patterns worth investigating later

1. **Low weekday counts:** Study 2026-11-18 (Wednesday, 7,054 trips) and the Thanksgiving-period lows (2026-11-26 through 2026-11-29) against weather, school and work calendars, transit service, and station closures.
2. **Station-level commute direction:** Compare morning vs evening flows by station type (residential, employment, transit hub) using `station_peak_flows.csv`, and check whether stations such as `SF-M30-2` and `SF-K17-2` have consistent directional gaps across dates.
3. **Weekday differences:** Tuesday has the highest trips per observed day (18,156.2), while Monday has the highest raw total because it has 5 observed dates. Normalize weekday/hour counts by observed dates and compare day-to-day variation.
4. **Weekend midday demand:** Identify which stations drive the 50.36% weekend midday share and whether weekend patterns differ near parks, waterfronts, and event venues.
5. **Unmatched stations:** Determine whether `SF-D29` (Pier 1/2 at The Embarcadero) and `SF-O22` (Mission Playground) are retired, renamed, or missing from the current feed by checking historical station records; do not add guessed coordinates.
6. **Virtual and internal IDs:** Exclude or report virtual stations, depots, and internal test stations explicitly in future station-level modeling.
7. **Exogenous context:** Add weather, holiday, and event data only in a later phase, with clear separation from observed trip-demand charts.

---

## 8. Validation, tests, and reproducibility

**Script validation:**

- `scripts/visualize_trip_data.py` prints **62/62 PASS** and exits 0.
- Validation covers processed table schemas, reconciliation of total trips (469,832), daily/hourly/weekday totals, station ranking totals, top-20 consistency, heatmap totals, weekday/weekend period sums, geographic coordinate validity, mapped vs excluded counts, metadata provenance, and Phase 1A exact-match consistency.
- The script refuses to write figures if any validation check fails.

**Automated tests:**

- Command: `.venv/Scripts/python.exe -m unittest discover -s tests -v`
- Result: **41 tests ran, all passed** (`OK`, 37.477 s).
- This includes the 31 pre-existing Phase 0/1A tests and **10 new tests** in `tests/test_visualize_trip_data.py`:
  - metadata fetch uses the discovery URL and records provenance;
  - snapshot reuse and explicit refresh behavior;
  - exact matching, case sensitivity, unmatched/ambiguous/invalid-coordinate exclusions, documented reasons, and reconciliation of mapped/excluded leg counts;
  - provenance consistency checks;
  - actual figure values against processed CSVs (daily, hourly, heatmap, weekday/weekend, top 20, geographic map);
  - all seven HTML files generated in `reports/figures/`, with expected content and reproducibility;
  - two consecutive CLI runs produce byte-identical HTML files.

**Reproducibility check:**

- Two consecutive default runs (with the saved metadata snapshot) produced identical SHA-256 hashes for all seven HTML files. The generated HTML files do not depend on the run timestamp.
- Output files: seven HTML files in `reports/figures/`, about 4.7–5.3 MB each.

**Scope status:** **Checkpoint 1B passes its defined checks.** Work stops at Checkpoint 1B. No feature engineering, scheduled collection, or model training has started.

---

*Generated for Checkpoint 1B. Phase 1A inputs were reused without modification; the Phase 1A report remains at [`reports/phase1_initial_analysis.md`](phase1_initial_analysis.md).*

