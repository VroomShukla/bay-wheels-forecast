#!/usr/bin/env python3
"""Phase 0B: inspect a Bay Wheels historical trip dataset (standard library only).

Streams the CSV (directly or from a .zip) and reports:
- archive contents, file size, SHA-256
- actual column names and row count
- missing values and row-width anomalies
- duplicate ride IDs
- timestamp formats, date coverage, durations
- station ID formats, station-level counts, ID/name consistency
- coordinate ranges and categorical values
- hour-of-day and weekday counts
- comparison of historical station IDs with current live GBFS IDs
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import urllib.request
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone

GBFS_DISCOVERY_URL = "https://gbfs.lyft.com/gbfs/2.3/bay/gbfs.json"
HEADERS = {"User-Agent": "bay-wheels-phase0-inspection/1.0", "Accept": "application/json"}
NULL_TOKENS = {"null", "none", "na", "nan", "n/a"}
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
EXPECTED_FIELDS = [
    "ride_id", "rideable_type", "started_at", "ended_at",
    "start_station_name", "start_station_id", "end_station_name", "end_station_id",
    "start_lat", "start_lng", "end_lat", "end_lng", "member_casual",
]
TS_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?([+-]\d{2}:?\d{2}|Z)?$"
)


def pct(part, total):
    return f"{(100.0 * part / total):.2f}%" if total else "n/a"


def shape(value):
    """Make a compact pattern label by replacing digits/letters with placeholders."""
    s = re.sub(r"[0-9]", "9", value)
    s = re.sub(r"[A-Z]", "A", s)
    s = re.sub(r"[a-z]", "a", s)
    return s


def time_shape(value):
    return re.sub(r"[0-9]", "N", value)


def decimal_places(value):
    v = value.strip()
    if not v:
        return None
    return len(v.split(".", 1)[1]) if "." in v else 0


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def parse_timestamp(value):
    m = TS_RE.match(value)
    if not m:
        raise ValueError("format not recognized")
    dt = datetime.fromisoformat(value)
    frac_digits = len(m.group(7) or "")
    has_tz = bool(m.group(8))
    return dt, time_shape(value), frac_digits, has_tz


def fetch_json(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def iter_csv_members(path):
    """Yield (member_name, binary_stream_factory) for each CSV member."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            infos = [
                i for i in zf.infolist()
                if not i.is_dir() and i.filename.lower().endswith(".csv")
            ]
        for info in infos:
            yield info.filename, True, info
    else:
        yield os.path.basename(path), False, None


def open_member(path, is_zip, info):
    if is_zip:
        zf = zipfile.ZipFile(path)
        return zf, zf.open(info)
    return None, open(path, "rb")


def compare_gbfs(start_counts, end_counts, start_names, end_names):
    print("\n=== CURRENT LIVE GBFS COMPARISON ===")
    print("Live check time (UTC):", datetime.now(timezone.utc).isoformat())
    print("Discovery URL:", GBFS_DISCOVERY_URL)
    try:
        dstatus, disc = fetch_json(GBFS_DISCOVERY_URL)
        feeds = disc["data"]["en"]["feeds"]
        info_url = next(f["url"] for f in feeds if f.get("name") == "station_information")
        istatus, info = fetch_json(info_url)
        stations = info["data"]["stations"]
    except Exception as e:  # noqa: BLE001
        print("GBFS comparison failed:", f"{type(e).__name__}: {e}")
        return

    print("Discovery HTTP:", dstatus, "version:", disc.get("version"))
    print("station_information URL:", info_url)
    print("station_information HTTP:", istatus, "last_updated UTC:",
          datetime.fromtimestamp(info["last_updated"], tz=timezone.utc).isoformat())
    live_sid = {s["station_id"] for s in stations if "station_id" in s}
    short_map = {}
    for s in stations:
        sn = s.get("short_name")
        if sn is not None:
            short_map[str(sn)] = s
    short_names = set(short_map)
    print("Live stations:", len(stations), "unique station_id:", len(live_sid),
          "with short_name:", sum(1 for s in stations if s.get("short_name") is not None),
          "unique short_name:", len(short_names))
    print("Live station_id shapes (top 5):", Counter(shape(x) for x in live_sid).most_common(5))
    print("Live short_name shapes (top 5):", Counter(shape(x) for x in short_names).most_common(5))
    print("Live examples (station_id, short_name, name):")
    for s in stations[:3]:
        print(" ", json.dumps({"station_id": s.get("station_id"), "short_name": s.get("short_name"),
                               "name": s.get("name")}, ensure_ascii=True))

    hist_ids = set(start_counts) | set(end_counts)
    in_sid = hist_ids & live_sid
    in_short = hist_ids & short_names
    unmatched = hist_ids - live_sid - short_names
    print("Historical distinct station IDs (union):", len(hist_ids))
    print("Exact match to live station_id:", len(in_sid), pct(len(in_sid), len(hist_ids)))
    print("Exact match to live short_name:", len(in_short), pct(len(in_short), len(hist_ids)))
    print("Match to neither:", len(unmatched), pct(len(unmatched), len(hist_ids)))
    print("Overlap between live station_id set and live short_name set:", len(live_sid & short_names))

    for label, counter, names_map in [
        ("Origin station IDs (start_station_id)", start_counts, start_names),
        ("Destination station IDs (end_station_id)", end_counts, end_names),
    ]:
        total = sum(counter.values())
        m_short = sum(c for k, c in counter.items() if k in short_names)
        m_sid = sum(c for k, c in counter.items() if k in live_sid)
        miss = total - sum(c for k, c in counter.items() if k in short_names or k in live_sid)
        print(f"{label}: trips with non-empty ID={total}; matched by short_name={m_short} ({pct(m_short, total)});"
              f" matched by station_id={m_sid} ({pct(m_sid, total)}); unmatched={miss} ({pct(miss, total)})")

    print("Example historical IDs matched to live short_name -> live station_id/name:")
    shown = 0
    for sid, c in Counter({k: start_counts.get(k, 0) + end_counts.get(k, 0) for k in hist_ids}).most_common():
        if sid in short_names and shown < 5:
            s = short_map[sid]
            print(" ", json.dumps({"historical_station_id": sid, "trips": c,
                                   "live_station_id": s.get("station_id"),
                                   "live_station_name": s.get("name"),
                                   "live_short_name": s.get("short_name")}, ensure_ascii=True))
            shown += 1

    print("Top historical IDs not found in live station_id or short_name (by trip count):")
    combined = Counter()
    combined.update(start_counts)
    combined.update(end_counts)
    shown = 0
    for sid, c in combined.most_common():
        if sid not in short_names and sid not in live_sid and shown < 15:
            n = sorted(start_names.get(sid, set()) | end_names.get(sid, set()))
            print(" ", json.dumps({"historical_station_id": sid, "trips_origin_plus_destination": c,
                                   "historical_names": n[:3]}, ensure_ascii=True))
            shown += 1
    def is_virtual(sid):
        return any(n.startswith("VIRTUAL STATION") for n in (start_names.get(sid, set()) | end_names.get(sid, set())))

    virt = [sid for sid in unmatched if is_virtual(sid)]
    other = [sid for sid in unmatched if not is_virtual(sid)]
    print("Unmatched IDs summary: VIRTUAL STATION names =", len(virt), "trips =", sum(combined[k] for k in virt),
          "; other names =", len(other), "trips =", sum(combined[k] for k in other))
    print("Unmatched IDs with non-virtual historical names:")
    for sid in sorted(other, key=lambda k: -combined[k]):
        print(" ", json.dumps({"historical_station_id": sid, "trips_origin_plus_destination": combined[sid],
                               "historical_names": sorted(start_names.get(sid, set()) | end_names.get(sid, set()))[:2]},
                              ensure_ascii=True))
    print("Live short_names not seen in historical file:", len(short_names - hist_ids), sorted(short_names - hist_ids)[:10])
    print("Live short_name duplicates:", [(k, c) for k, c in Counter(
        str(s.get("short_name")) for s in stations if s.get("short_name") is not None).items() if c > 1][:10])


def main():
    parser = argparse.ArgumentParser(description="Inspect a Bay Wheels historical trip file (CSV or ZIP of CSV).")
    parser.add_argument("path", nargs="?", default="data/raw/202611-baywheels-tripdata.zip",
                        help="path to a .csv or .zip file")
    parser.add_argument("--skip-gbfs", action="store_true", help="skip the live GBFS station ID comparison")
    args = parser.parse_args()

    path = args.path
    if not os.path.isfile(path):
        print("File not found:", path)
        sys.exit(1)

    print("Inspection time (UTC):", datetime.now(timezone.utc).isoformat())
    print("File:", path)
    file_size = os.path.getsize(path)
    print(f"File size: {file_size} bytes ({file_size / 1_000_000:.2f} MB; {file_size / (1024 * 1024):.2f} MiB)")
    print("SHA-256:", sha256_file(path))

    is_zip = zipfile.is_zipfile(path)
    print("Format:", "ZIP archive" if is_zip else "plain text CSV")
    if is_zip:
        with zipfile.ZipFile(path) as zf:
            print("CRC test (testzip):", zf.testzip())
            for info in zf.infolist():
                print(f"  member={info.filename!r} uncompressed={info.file_size} compressed={info.compress_size}"
                      f" date={info.date_time}")

    base = os.path.basename(path)
    m = re.search(r"(20\d{2})(0[1-9]|1[0-2])", base)
    expected_month = f"{m.group(1)}-{m.group(2)}" if m else None
    print("Expected month from filename:", expected_month)

    header = None
    idx = {}
    rows = 0
    member_row_counts = Counter()
    width_counts = Counter()
    width_examples = []
    samples = []
    missing = Counter()
    null_tokens = Counter()
    whitespace = Counter()

    seen_rids = set()
    dup_rids = Counter()
    rid_blank = 0
    rid_lengths = Counter()
    rid_nondigit = 0

    start_fmt = Counter()
    end_fmt = Counter()
    start_frac = Counter()
    end_frac = Counter()
    start_parse_fail = Counter()
    end_parse_fail = Counter()
    tz_aware = 0
    start_valid = end_valid = 0
    start_min = start_max = end_min = end_max = None
    start_dates = Counter()
    end_dates = Counter()
    start_months = Counter()
    end_months = Counter()
    start_outside = end_outside = 0
    hour_counts = Counter()
    weekday_counts = Counter()
    dur_count = 0
    dur_sum = 0.0
    dur_min = dur_max = None
    dur_negative = dur_zero = dur_gt_2h = dur_gt_24h = 0

    start_counts = Counter()
    end_counts = Counter()
    start_names = defaultdict(set)
    end_names = defaultdict(set)
    start_id_blank_name = 0
    start_name_blank_id = 0
    end_id_blank_name = 0
    end_name_blank_id = 0
    both_ids = only_start = only_end = neither_id = 0
    start_blank_with_lat = end_blank_with_lat = 0
    start_id_without_lat = end_id_without_lat = 0
    id_whitespace = 0
    blank_start_by_type = Counter()
    blank_end_by_type = Counter()
    blank_both_by_type = Counter()
    start_blank_coord_decimals = Counter()
    end_blank_coord_decimals = Counter()
    negative_examples = []
    missing_end_coord_examples = []
    name_whitespace_examples = []
    end_name_no_id_examples = []

    coord = {k: {"missing": 0, "numeric": 0, "nonnumeric": 0, "min": None, "max": None,
                 "out_of_range": 0, "examples": []}
             for k in ("start_lat", "start_lng", "end_lat", "end_lng")}
    coord_range = {"start_lat": (37.0, 38.5), "start_lng": (-123.0, -121.5),
                   "end_lat": (37.0, 38.5), "end_lng": (-123.0, -121.5)}
    cat_counts = {f: Counter() for f in ("rideable_type", "member_casual")}

    for member_name, member_is_zip, info in iter_csv_members(path):
        zf, raw = open_member(path, member_is_zip, info)
        try:
            with raw:
                prefix = raw.read(4)
                print(f"CSV member: {member_name!r}; first bytes: {prefix!r}; BOM: {prefix.startswith(bytes([0xEF, 0xBB, 0xBF]))}")
            raw2 = (zf.open(info) if member_is_zip else open(path, "rb"))
            with raw2:
                text = io.TextIOWrapper(raw2, encoding="utf-8-sig", newline="")
                reader = csv.reader(text)
                try:
                    m_header = next(reader)
                except StopIteration:
                    print("  member has no header; skipped")
                    continue
                if header is None:
                    header = m_header
                    idx = {name: i for i, name in enumerate(header)}
                    print("Columns:", len(header))
                    for i, name in enumerate(header):
                        print(f"  [{i}] {name!r}")
                    print("Duplicate column names:", [k for k, v in Counter(header).items() if v > 1])
                    print("Expected fields absent:", [f for f in EXPECTED_FIELDS if f not in idx])
                    print("Extra fields not in expected list:", [f for f in header if f not in EXPECTED_FIELDS])
                    ncols = len(header)
                elif m_header != header:
                    print("  WARNING: header differs in member", member_name, "- skipped")
                    continue

                def col(row, name):
                    i = idx.get(name)
                    return row[i] if i is not None and i < len(row) else ""

                for row in reader:
                    rows += 1
                    member_row_counts[member_name] += 1
                    if len(row) != ncols:
                        width_counts[len(row)] += 1
                        if len(width_examples) < 5:
                            width_examples.append((rows, len(row)))
                    if len(samples) < 5:
                        samples.append(dict(zip(header, row)))

                    for i, name in enumerate(header):
                        v = row[i] if i < len(row) else ""
                        if v.strip() == "":
                            missing[name] += 1
                        elif v.strip().lower() in NULL_TOKENS:
                            null_tokens[name] += 1
                        if v != v.strip():
                            whitespace[name] += 1

                    # ride_id
                    rid = col(row, "ride_id")
                    if rid.strip() == "":
                        rid_blank += 1
                    else:
                        if rid in seen_rids:
                            dup_rids[rid] += 1
                        else:
                            seen_rids.add(rid)
                        rid_lengths[len(rid)] += 1
                        if not rid.isdigit():
                            rid_nondigit += 1

                    # timestamps and durations
                    sv = col(row, "started_at")
                    ev = col(row, "ended_at")
                    sdt = edt = None
                    dur_current = None
                    if sv.strip():
                        try:
                            sdt, sig, frac, aware = parse_timestamp(sv)
                            start_fmt[sig] += 1
                            start_frac[frac] += 1
                            if aware:
                                tz_aware += 1
                            sdt = sdt.replace(tzinfo=None)
                            start_valid += 1
                            if start_min is None or sdt < start_min:
                                start_min = sdt
                            if start_max is None or sdt > start_max:
                                start_max = sdt
                            start_dates[sdt.date()] += 1
                            ym = sdt.strftime("%Y-%m")
                            start_months[ym] += 1
                            if expected_month and ym != expected_month:
                                start_outside += 1
                            hour_counts[sdt.hour] += 1
                            weekday_counts[sdt.weekday()] += 1
                        except ValueError:
                            start_parse_fail[sv[:60]] += 1
                    if ev.strip():
                        try:
                            edt, sig, frac, aware = parse_timestamp(ev)
                            end_fmt[sig] += 1
                            end_frac[frac] += 1
                            if aware:
                                tz_aware += 1
                            edt = edt.replace(tzinfo=None)
                            end_valid += 1
                            if end_min is None or edt < end_min:
                                end_min = edt
                            if end_max is None or edt > end_max:
                                end_max = edt
                            end_dates[edt.date()] += 1
                            ym = edt.strftime("%Y-%m")
                            end_months[ym] += 1
                            if expected_month and ym != expected_month:
                                end_outside += 1
                        except ValueError:
                            end_parse_fail[ev[:60]] += 1
                    if sdt is not None and edt is not None:
                        dur = (edt - sdt).total_seconds()
                        dur_current = dur
                        dur_count += 1
                        dur_sum += dur
                        if dur_min is None or dur < dur_min:
                            dur_min = dur
                        if dur_max is None or dur > dur_max:
                            dur_max = dur
                        if dur < 0:
                            dur_negative += 1
                        if dur == 0:
                            dur_zero += 1
                        if dur > 7200:
                            dur_gt_2h += 1
                        if dur > 86400:
                            dur_gt_24h += 1

                    # station IDs and names
                    rideable = col(row, "rideable_type").strip()
                    sid_s = col(row, "start_station_id")
                    sname_raw = col(row, "start_station_name")
                    sname = sname_raw.strip()
                    sid_e = col(row, "end_station_id")
                    ename_raw = col(row, "end_station_name")
                    ename = ename_raw.strip()
                    if sname_raw != sname and len(name_whitespace_examples) < 5:
                        name_whitespace_examples.append({"row": rows, "field": "start_station_name", "raw": repr(sname_raw)})
                    if ename_raw != ename and len(name_whitespace_examples) < 5:
                        name_whitespace_examples.append({"row": rows, "field": "end_station_name", "raw": repr(ename_raw)})
                    if sid_s != sid_s.strip() or sid_e != sid_e.strip():
                        id_whitespace += 1
                    sid_s = sid_s.strip()
                    sid_e = sid_e.strip()
                    if sid_s:
                        start_counts[sid_s] += 1
                        if sname:
                            start_names[sid_s].add(sname)
                        else:
                            start_id_blank_name += 1
                    else:
                        blank_start_by_type[rideable] += 1
                        d = decimal_places(col(row, "start_lat"))
                        if d is not None:
                            start_blank_coord_decimals[d] += 1
                        if sname:
                            start_name_blank_id += 1
                        if col(row, "start_lat").strip():
                            start_blank_with_lat += 1
                    if sid_s and not col(row, "start_lat").strip():
                        start_id_without_lat += 1
                    if sid_e:
                        end_counts[sid_e] += 1
                        if ename:
                            end_names[sid_e].add(ename)
                        else:
                            end_id_blank_name += 1
                    else:
                        blank_end_by_type[rideable] += 1
                        d = decimal_places(col(row, "end_lat"))
                        if d is not None:
                            end_blank_coord_decimals[d] += 1
                        if ename:
                            end_name_blank_id += 1
                            if len(end_name_no_id_examples) < 5:
                                end_name_no_id_examples.append({
                                    "row": rows, "rideable_type": rideable, "started_at": sv,
                                    "end_station_name": ename, "end_lat": col(row, "end_lat"),
                                    "end_lng": col(row, "end_lng"),
                                })
                        if col(row, "end_lat").strip():
                            end_blank_with_lat += 1
                    if sid_e and not col(row, "end_lat").strip():
                        end_id_without_lat += 1
                    if not sid_s and not sid_e:
                        blank_both_by_type[rideable] += 1
                    if dur_current is not None and dur_current < 0 and len(negative_examples) < 5:
                        negative_examples.append({
                            "row": rows, "ride_id": rid, "rideable_type": rideable,
                            "started_at": sv, "ended_at": ev, "duration_seconds": round(dur_current, 3),
                            "start_station_id": sid_s, "end_station_id": sid_e,
                            "start_station_name": sname, "end_station_name": ename,
                        })
                    if sid_s and sid_e:
                        both_ids += 1
                    elif sid_s:
                        only_start += 1
                    elif sid_e:
                        only_end += 1
                    else:
                        neither_id += 1

                    # coordinates
                    for field in ("start_lat", "start_lng", "end_lat", "end_lng"):
                        v = col(row, field).strip()
                        c = coord[field]
                        if not v:
                            c["missing"] += 1
                            continue
                        try:
                            x = float(v)
                        except ValueError:
                            c["nonnumeric"] += 1
                            if len(c["examples"]) < 3:
                                c["examples"].append(v)
                            continue
                        c["numeric"] += 1
                        c["min"] = x if c["min"] is None else min(c["min"], x)
                        c["max"] = x if c["max"] is None else max(c["max"], x)
                        lo, hi = coord_range[field]
                        if not (lo <= x <= hi):
                            c["out_of_range"] += 1
                    if (not col(row, "end_lat").strip() or not col(row, "end_lng").strip()) and len(missing_end_coord_examples) < 5:
                        missing_end_coord_examples.append({
                            "row": rows, "ride_id": rid, "started_at": sv, "ended_at": ev,
                            "rideable_type": rideable, "start_station_id": sid_s, "end_station_id": sid_e,
                            "end_lat": col(row, "end_lat"), "end_lng": col(row, "end_lng"),
                        })

                    # categoricals
                    cat_counts["rideable_type"][col(row, "rideable_type").strip() or "(empty)"] += 1
                    cat_counts["member_casual"][col(row, "member_casual").strip() or "(empty)"] += 1
        finally:
            if zf is not None:
                zf.close()

    print("\n=== ROW COUNTS ===")
    print("Total data rows:", rows)
    print("Rows per CSV member:", dict(member_row_counts))
    print("Row width anomalies (width: count):", dict(width_counts), "examples (row_no, width):", width_examples)

    print("\n=== SAMPLE RECORDS (first 5) ===")
    for i, r in enumerate(samples, 1):
        print(f"  row {i}:", json.dumps(r, ensure_ascii=True))

    print("\n=== MISSING VALUES (important column check) ===")
    for name in header:
        empty = missing.get(name, 0)
        tok = null_tokens.get(name, 0)
        ws = whitespace.get(name, 0)
        print(f"  {name}: empty={empty} ({pct(empty, rows)}), null_token={tok}, whitespace_only_or_padded={ws}")
    print("Columns with zero empty values:", [n for n in header if missing.get(n, 0) == 0])

    print("\n=== RIDE ID ===")
    nonblank = rows - rid_blank
    print("Rows with blank ride_id:", rid_blank)
    print("Rows with non-empty ride_id:", nonblank, "distinct:", len(seen_rids))
    print("ride_id lengths (characters):", dict(sorted(rid_lengths.items())))
    print("Non-numeric ride_ids:", rid_nondigit)
    print("Distinct ride_ids repeated:", len(dup_rids), "extra occurrences beyond first:", sum(dup_rids.values()))
    for rid, extra in dup_rids.most_common(10):
        print(f"  duplicate ride_id={rid!r} extra_occurrences={extra} total_occurrences={extra + 1}")

    print("\n=== TIMESTAMPS ===")
    print("started_at format patterns:", dict(start_fmt))
    print("ended_at format patterns:", dict(end_fmt))
    print("started_at fractional-second digits:", dict(sorted(start_frac.items())))
    print("ended_at fractional-second digits:", dict(sorted(end_frac.items())))
    print("Timestamps with explicit UTC offset:", tz_aware)
    print("started_at parse failures:", sum(start_parse_fail.values()), list(start_parse_fail.items())[:5])
    print("ended_at parse failures:", sum(end_parse_fail.values()), list(end_parse_fail.items())[:5])
    print("started_at valid/parseable:", start_valid, "min:", start_min, "max:", start_max)
    print("ended_at valid/parseable:", end_valid, "min:", end_min, "max:", end_max)
    print("started_at months:", dict(sorted(start_months.items())))
    print("ended_at months:", dict(sorted(end_months.items())))
    print("started_at rows outside expected month:", start_outside, "ended_at rows outside expected month:", end_outside)
    days = sorted(start_dates)
    if days:
        counts = [start_dates[d] for d in days]
        print("started_at date coverage: first day:", days[0], "last day:", days[-1], "days with trips:", len(days))
        print("Trips per day: min=%d max=%d mean=%.1f" % (min(counts), max(counts), sum(counts) / len(counts)))
        print("Lowest-trip days:", [(str(d), c) for d, c in sorted(start_dates.items(), key=lambda kv: kv[1])[:3]])
        print("Highest-trip days:", [(str(d), c) for d, c in sorted(start_dates.items(), key=lambda kv: kv[1], reverse=True)[:3]])
    print("started_at hours (0-23):")
    for h in range(24):
        c = hour_counts.get(h, 0)
        print(f"  {h:02d}: {c} ({pct(c, start_valid)})")
    print("started_at weekday (Monday first):")
    for i, name in enumerate(WEEKDAYS):
        c = weekday_counts.get(i, 0)
        print(f"  {name}: {c} ({pct(c, start_valid)})")
    print("Duration seconds (ended_at - started_at), rows with both valid:", dur_count)
    if dur_count:
        print("  min=%s max=%s mean=%.1f" % (dur_min, dur_max, dur_sum / dur_count))
        print("  negative=%d zero=%d >2h=%d >24h=%d" % (dur_negative, dur_zero, dur_gt_2h, dur_gt_24h))
        print("Negative-duration examples (first 5):")
        for ex in negative_examples:
            print(" ", json.dumps(ex, ensure_ascii=True))

    print("\n=== STATION IDs ===")
    start_ids = set(start_counts)
    end_ids = set(end_counts)
    print("Trips with blank start_station_id:", rows - sum(start_counts.values()), "blank end_station_id:",
          rows - sum(end_counts.values()))
    print("Trips with both station IDs:", both_ids, pct(both_ids, rows),
          "| only start:", only_start, "| only end:", only_end, "| neither:", neither_id)
    print("Distinct start_station_id:", len(start_ids), "distinct end_station_id:", len(end_ids),
          "union:", len(start_ids | end_ids), "overlap:", len(start_ids & end_ids))
    print("Whitespace-padded station IDs:", id_whitespace)
    bad_shape_ids = sorted(x for x in (start_ids | end_ids) if not re.fullmatch(r"[A-Z0-9]+(?:-[A-Z0-9]+)*", x))
    print("Station IDs not matching [A-Z0-9]+(-[A-Z0-9]+)*:", len(bad_shape_ids))
    for sid in bad_shape_ids[:25]:
        print(" ", json.dumps({"id": sid, "length": len(sid), "trips": start_counts.get(sid, 0) + end_counts.get(sid, 0),
                               "names": sorted(start_names.get(sid, set()) | end_names.get(sid, set()))[:2]}, ensure_ascii=True))
    print("Blank start_station_id by rideable_type:", dict(blank_start_by_type))
    print("Blank end_station_id by rideable_type:", dict(blank_end_by_type))
    print("Blank both station IDs by rideable_type:", dict(blank_both_by_type))
    for label, ids in [("start_station_id", start_ids), ("end_station_id", end_ids)]:
        print(f"{label} format summary (distinct IDs):")
        print("  shapes:", Counter(shape(x) for x in ids).most_common(10))
        print("  lengths:", dict(sorted(Counter(len(x) for x in ids).items())))
        print("  prefixes before '-':", Counter(x.split("-")[0] for x in ids).most_common(10))
        print("  all uppercase?", all(x == x.upper() for x in ids),
              "all alphanumeric+hyphen?", all(re.fullmatch(r"[A-Za-z0-9-]+", x) for x in ids))
        print("  examples:", sorted(ids)[:8])
    print("start_station_id present but start_station_name empty:", start_id_blank_name,
          "start name present but ID empty:", start_name_blank_id)
    print("end_station_id present but end_station_name empty:", end_id_blank_name,
          "end name present but ID empty:", end_name_blank_id)
    print("End-name-without-ID examples (first 5):")
    for ex in end_name_no_id_examples:
        print(" ", json.dumps(ex, ensure_ascii=True))
    print("Whitespace-padded station name examples:", name_whitespace_examples)
    for label, mapping in [("start", start_names), ("end", end_names)]:
        conflicts = {k: sorted(v) for k, v in mapping.items() if len(v) > 1}
        print(f"{label} station IDs mapping to >1 name:", len(conflicts), list(conflicts.items())[:3])
    print("Top origin stations (start_station_id, departures):")
    for sid, c in start_counts.most_common(10):
        print(f"  {sid}: {c} ({pct(c, rows)} of trips) names={sorted(start_names.get(sid, set()))[:1]}")
    print("Top destination stations (end_station_id, arrivals):")
    for sid, c in end_counts.most_common(10):
        print(f"  {sid}: {c} ({pct(c, rows)} of trips) names={sorted(end_names.get(sid, set()))[:1]}")
    print("Station-level departures range: min=%d max=%d; arrivals range: min=%d max=%d" % (
        min(start_counts.values()) if start_counts else 0, max(start_counts.values()) if start_counts else 0,
        min(end_counts.values()) if end_counts else 0, max(end_counts.values()) if end_counts else 0))

    print("\n=== COORDINATES ===")
    for field in ("start_lat", "start_lng", "end_lat", "end_lng"):
        c = coord[field]
        print(f"  {field}: missing={c['missing']} numeric={c['numeric']} nonnumeric={c['nonnumeric']} "
              f"min={c['min']} max={c['max']} out_of_range={c['out_of_range']} examples={c['examples']}")
    print("Blank start_station_id but start_lat present:", start_blank_with_lat,
          "| start_station_id present but start_lat missing:", start_id_without_lat)
    print("Blank end_station_id but end_lat present:", end_blank_with_lat,
          "| end_station_id present but end_lat missing:", end_id_without_lat)
    print("Blank-ID start coordinate decimal places:", dict(sorted(start_blank_coord_decimals.items())))
    print("Blank-ID end coordinate decimal places:", dict(sorted(end_blank_coord_decimals.items())))
    print("Rows missing end coordinates:", coord["end_lat"]["missing"], "examples (first 5):")
    for ex in missing_end_coord_examples:
        print(" ", json.dumps(ex, ensure_ascii=True))

    print("\n=== CATEGORICAL VALUES ===")
    for field, counter in cat_counts.items():
        print(f"  {field}:", dict(counter.most_common()))

    print("\n=== USEFULNESS ASSESSMENT ===")
    print("Departure time (started_at) available and parseable:", start_valid, "/", rows, f"({pct(start_valid, rows)})")
    print("Arrival time (ended_at) available and parseable:", end_valid, "/", rows, f"({pct(end_valid, rows)})")
    print("Origin station ID available:", sum(start_counts.values()), "/", rows, f"({pct(sum(start_counts.values()), rows)})")
    print("Destination station ID available:", sum(end_counts.values()), "/", rows, f"({pct(sum(end_counts.values()), rows)})")
    print("Distinct origin stations:", len(start_ids), "; distinct destination stations:", len(end_ids))
    print("Trips assignable to both origin and destination station:", both_ids, f"({pct(both_ids, rows)})")
    print("Hour-of-day bins with trips:", len(hour_counts), "of 24; weekday bins with trips:", len(weekday_counts), "of 7")

    if not args.skip_gbfs:
        compare_gbfs(start_counts, end_counts, start_names, end_names)
    else:
        print("\n=== CURRENT LIVE GBFS COMPARISON ===\nSkipped (--skip-gbfs).")


if __name__ == "__main__":
    main()
