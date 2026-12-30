"""Phase 0A: inspect live Bay Wheels GBFS feeds (standard library only)."""
import json
import sys
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone

DISCOVERY_URL = "https://gbfs.lyft.com/gbfs/2.3/bay/gbfs.json"
TIMEOUT = 30
HEADERS = {"User-Agent": "bay-wheels-phase0-inspection/1.0", "Accept": "application/json"}


def fetch(url):
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read()
            status = resp.status
            content_type = resp.headers.get("Content-Type")
    except urllib.error.HTTPError as e:
        return {"url": url, "error": f"HTTPError {e.code} {e.reason}", "body": None}
    except Exception as e:  # noqa: BLE001
        return {"url": url, "error": f"{type(e).__name__}: {e}", "body": None}
    try:
        data = json.loads(body.decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        return {"url": url, "error": f"JSON decode failed: {e}", "status": status, "body": None}
    return {"url": url, "status": status, "content_type": content_type, "body": body, "data": data}


def summarize_feed_meta(label, res, data):
    print(f"\n=== {label} ===")
    print("URL:", res["url"])
    print("HTTP status:", res.get("status"))
    print("Content-Type:", res.get("content_type"))
    print("Bytes:", len(res.get("body") or b""))
    if "error" in res:
        print("ERROR:", res["error"])
    if not data:
        return
    top_keys = sorted(data.keys())
    print("Top-level keys:", top_keys)
    print("GBFS version:", data.get("version"))
    print("last_updated (raw):", data.get("last_updated"))
    lu = data.get("last_updated")
    if isinstance(lu, (int, float)):
        try:
            print("last_updated (UTC):", datetime.fromtimestamp(lu, tz=timezone.utc).isoformat())
        except Exception:  # noqa: BLE001
            pass
    print("ttl:", data.get("ttl"))
    ttl = data.get("ttl")
    if isinstance(lu, (int, float)) and isinstance(ttl, (int, float)):
        age = datetime.now(timezone.utc).timestamp() - lu
        print(f"Feed age at fetch: {age:.1f}s (ttl {ttl}s, fresh={age <= ttl})")
    payload = data.get("data")
    print("data container type:", type(payload).__name__)
    if isinstance(payload, dict):
        print("data keys:", sorted(payload.keys()))
        for lang, block in payload.items():
            if isinstance(block, dict) and "feeds" in block:
                print(f"Language block '{lang}': {len(block['feeds'])} feeds")
                for f in block["feeds"]:
                    print(f"  - name={f.get('name')!r} url={f.get('url')!r}")
            elif isinstance(block, list):
                print(f"data['{lang}'] is a list of length {len(block)}")
            elif isinstance(block, dict):
                print(f"data['{lang}'] keys:", sorted(block.keys()))
            else:
                print(f"data['{lang}'] type:", type(block).__name__)
    elif isinstance(payload, list):
        print("data is a list of length", len(payload))


def language_block(data):
    """Return preferred 'en' language block from the discovery feed."""
    blocks = data.get("data", {})
    if "en" in blocks and isinstance(blocks["en"], dict):
        return "en", blocks["en"]
    lang = next(iter(blocks))
    return lang, blocks[lang]


def stations_from(data):
    """Extract the stations list from a station feed using its actual shape."""
    payload = data.get("data")
    if isinstance(payload, dict) and isinstance(payload.get("stations"), list):
        return payload["stations"]
    # Fallback: language-keyed shape (not observed here, but do not assume)
    if isinstance(payload, dict):
        for block in payload.values():
            if isinstance(block, dict) and isinstance(block.get("stations"), list):
                return block["stations"]
    return []


def field_report(label, records, important):
    print(f"\n=== {label} field analysis ===")
    print("Number of records:", len(records))
    key_counter = Counter()
    for r in records:
        if isinstance(r, dict):
            key_counter.update(r.keys())
    print("Keys present in each record (count):")
    for k, c in sorted(key_counter.items()):
        print(f"  {k}: {c}/{len(records)}")
    all_keys = sorted(key_counter.keys())
    print("All keys seen:", all_keys)
    print("Important field presence:")
    for f in important:
        present = sum(1 for r in records if f in r)
        nulls = sum(1 for r in records if f in r and r[f] is None)
        empty = sum(1 for r in records if f in r and r[f] == "")
        print(f"  {f}: present={present}, null={nulls}, empty_string={empty}")
    ids = [r.get("station_id") for r in records if isinstance(r, dict)]
    print("station_id present:", sum(1 for i in ids if i is not None))
    print("station_id null:", sum(1 for i in ids if i is None))
    print("station_id duplicates (count):", sum(1 for v in Counter(ids).values() if v > 1))
    print("unique station_id values:", len(set(ids)))


def main():
    print("Inspection time (UTC):", datetime.now(timezone.utc).isoformat())
    print("Inspection time (local):", datetime.now().astimezone().isoformat())

    disc = fetch(DISCOVERY_URL)
    if disc.get("body") is None:
        print("DISCOVERY FAILED:", disc.get("error"))
        sys.exit(1)
    summarize_feed_meta("DISCOVERY FEED", disc, disc["data"])
    lang, block = language_block(disc["data"])
    feeds = block.get("feeds", [])
    by_name = {f.get("name"): f.get("url") for f in feeds}
    info_url = by_name.get("station_information")
    status_url = by_name.get("station_status")
    print("\nDiscovered station_information URL:", info_url)
    print("Discovered station_status URL:", status_url)
    if not info_url or not status_url:
        print("Could not find station feeds in discovery JSON")
        sys.exit(1)

    info_res = fetch(info_url)
    info_data = info_res.get("data")
    if info_data:
        summarize_feed_meta("STATION_INFORMATION", info_res, info_data)
        stations = stations_from(info_data)
        print("Stations list length:", len(stations))
        print("First 5 station records:")
        for r in stations[:5]:
            print(json.dumps(r, ensure_ascii=True, sort_keys=True))
        field_report("STATION_INFORMATION", stations, ["station_id", "name", "lat", "lon", "capacity", "region_id", "short_name"])
        # capability checks
        caps = [r.get("capacity") for r in stations]
        numeric_caps = [c for c in caps if isinstance(c, (int, float))]
        print("capacity numeric count:", len(numeric_caps), "min:", min(numeric_caps) if numeric_caps else None,
              "max:", max(numeric_caps) if numeric_caps else None, "zero:", sum(1 for c in numeric_caps if c == 0))
        lats = [r.get("lat") for r in stations if isinstance(r.get("lat"), (int, float))]
        lons = [r.get("lon") for r in stations if isinstance(r.get("lon"), (int, float))]
        print("lat numeric count:", len(lats), "min:", min(lats) if lats else None, "max:", max(lats) if lats else None)
        print("lon numeric count:", len(lons), "min:", min(lons) if lons else None, "max:", max(lons) if lons else None)
        print("bad coords (lat out 37-39 or lon out -123--121):",
              sum(1 for r in stations if not (isinstance(r.get("lat"), (int, float)) and isinstance(r.get("lon"), (int, float))
                                              and 37 <= r["lat"] <= 39 and -123 <= r["lon"] <= -121)))
        names = [r.get("name") for r in stations]
        print("name missing/null/empty:", sum(1 for n in names if n in (None, "")))
    else:
        print("STATION_INFORMATION FAILED:", info_res.get("error"))
        stations = []

    status_res = fetch(status_url)
    status_data = status_res.get("data")
    if status_data:
        summarize_feed_meta("STATION_STATUS", status_res, status_data)
        statuses = stations_from(status_data)
        print("Stations list length:", len(statuses))
        print("First 5 station records:")
        for r in statuses[:5]:
            print(json.dumps(r, ensure_ascii=True, sort_keys=True))
        field_report("STATION_STATUS", statuses, [
            "station_id", "num_bikes_available", "num_docks_available",
            "is_installed", "is_renting", "is_returning", "last_reported",
            "num_bikes_disabled", "num_docks_disabled", "is_charging_station",
        ])
        # availability checks
        for field in ["num_bikes_available", "num_docks_available", "is_renting", "is_returning", "is_installed", "last_reported"]:
            vals = [r.get(field) for r in statuses]
            nulls = sum(1 for v in vals if v is None)
            if vals and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
                print(f"{field}: numeric count={len(vals) - nulls}, null={nulls}, min={min(v for v in vals if v is not None)}, max={max(v for v in vals if v is not None)}")
            elif vals and all(isinstance(v, bool) for v in vals if v is not None):
                print(f"{field}: bool counts true={sum(1 for v in vals if v is True)}, false={sum(1 for v in vals if v is False)}, null={nulls}")
            else:
                print(f"{field}: null={nulls}, distinct sample={list(dict.fromkeys(vals))[:5]}")
        bikes = [r.get("num_bikes_available") for r in statuses if isinstance(r.get("num_bikes_available"), (int, float))]
        docks = [r.get("num_docks_available") for r in statuses if isinstance(r.get("num_docks_available"), (int, float))]
        print("bikes total:", sum(bikes), "docks total:", sum(docks))
        print("stations with 0 bikes:", sum(1 for b in bikes if b == 0), "stations with 0 docks:", sum(1 for d in docks if d == 0))
        print("stations with bikes>0 and docks>0:", sum(1 for r in statuses if isinstance(r.get("num_bikes_available"), (int, float)) and isinstance(r.get("num_docks_available"), (int, float)) and r["num_bikes_available"] > 0 and r["num_docks_available"] > 0))
        renting_true = sum(1 for r in statuses if r.get("is_renting") is True)
        returning_true = sum(1 for r in statuses if r.get("is_returning") is True)
        installed_true = sum(1 for r in statuses if r.get("is_installed") is True)
        print(f"is_renting true={renting_true}, is_returning true={returning_true}, is_installed true={installed_true} of {len(statuses)}")
        lr = [r.get("last_reported") for r in statuses if isinstance(r.get("last_reported"), (int, float))]
        if lr:
            now = datetime.now(timezone.utc).timestamp()
            print("last_reported min UTC:", datetime.fromtimestamp(min(lr), tz=timezone.utc).isoformat())
            print("last_reported max UTC:", datetime.fromtimestamp(max(lr), tz=timezone.utc).isoformat())
            ages = [now - x for x in lr]
            print(f"last_reported age seconds: min={min(ages):.1f} max={max(ages):.1f} mean={sum(ages)/len(ages):.1f}")
    else:
        print("STATION_STATUS FAILED:", status_res.get("error"))
        statuses = []

    if stations and statuses:
        print("\n=== CONSISTENCY ===")
        info_ids = set(r.get("station_id") for r in stations)
        status_ids = set(r.get("station_id") for r in statuses)
        print("station_information count:", len(stations), "unique ids:", len(info_ids))
        print("station_status count:", len(statuses), "unique ids:", len(status_ids))
        print("matching ids:", len(info_ids & status_ids))
        only_info = sorted(info_ids - status_ids)
        only_status = sorted(status_ids - info_ids)
        print("only in station_information:", len(only_info), only_info[:50])
        print("only in station_status:", len(only_status), only_status[:50])
        info_by_id = {r.get("station_id"): r for r in stations}
        unmatched_info = [info_by_id[i] for i in only_info[:10]]
        print("sample info records not in status:", json.dumps(unmatched_info, ensure_ascii=True, sort_keys=True))
        # Capacity vs bikes + docks for matching stations
        mismatches = []
        for r in statuses:
            sid = r.get("station_id")
            if sid in info_by_id:
                cap = info_by_id[sid].get("capacity")
                b = r.get("num_bikes_available")
                d = r.get("num_docks_available")
                if isinstance(cap, (int, float)) and isinstance(b, (int, float)) and isinstance(d, (int, float)):
                    if b + d != cap:
                        mismatches.append((sid, cap, b, d))
        print("matching stations where capacity != bikes+docks:", len(mismatches), "sample:", mismatches[:10])
        # status records with station_id in info but installed false
        print("installed true stations:", sum(1 for r in statuses if r.get("is_installed") is True))
        # Sample 3 merged records
        print("\nSample merged records (info + status):")
        shown = 0
        for r in statuses:
            sid = r.get("station_id")
            if sid in info_by_id and shown < 3:
                print(json.dumps({"info": info_by_id[sid], "status": r}, ensure_ascii=True, sort_keys=True))
                shown += 1


if __name__ == "__main__":
    main()
