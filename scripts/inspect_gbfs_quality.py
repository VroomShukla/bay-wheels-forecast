"""Phase 0A: targeted data-quality checks (stdlib only)."""
import json
import urllib.request
from collections import Counter
from datetime import datetime, timezone

DISCOVERY_URL = "https://gbfs.lyft.com/gbfs/2.3/bay/gbfs.json"
HEADERS = {"User-Agent": "bay-wheels-phase0-inspection/1.0", "Accept": "application/json"}


def get(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def utc(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def main():
    now = datetime.now(timezone.utc)
    print("Check time (UTC):", now.isoformat())
    _, disc = get(DISCOVERY_URL)
    urls = {f["name"]: f["url"] for f in disc["data"]["en"]["feeds"]}
    ist, info = get(urls["station_information"])
    sst, status = get(urls["station_status"])
    print("HTTP info:", ist, "HTTP status:", sst)
    print("info last_updated UTC:", utc(info["last_updated"]), "ttl:", info["ttl"])
    print("status last_updated UTC:", utc(status["last_updated"]), "ttl:", status["ttl"],
          "age_s: %.1f" % (now.timestamp() - status["last_updated"]))
    stations = info["data"]["stations"]
    statuses = status["data"]["stations"]
    info_by_id = {r["station_id"]: r for r in stations}
    now_ts = now.timestamp()

    print("\n-- 7 stations with is_renting=0 / is_returning=0 --")
    for r in statuses:
        if r.get("is_renting") == 0 or r.get("is_returning") == 0:
            s = info_by_id.get(r["station_id"], {})
            print(json.dumps({
                "station_id": r["station_id"], "name": s.get("name"), "short_name": s.get("short_name"),
                "last_reported_utc": utc(r["last_reported"]), "age_s": round(now_ts - r["last_reported"]),
                "is_installed": r.get("is_installed"), "is_renting": r.get("is_renting"),
                "is_returning": r.get("is_returning"), "bikes": r.get("num_bikes_available"),
                "docks": r.get("num_docks_available"), "capacity": s.get("capacity"),
            }, ensure_ascii=True))

    print("\n-- stale station_status records (last_reported age > 1 hour) --")
    stale = [r for r in statuses if now_ts - r["last_reported"] > 3600]
    names = [info_by_id.get(r["station_id"], {}).get("name", "") for r in stale]
    virtual = [n for n in names if n.startswith("VIRTUAL STATION")]
    print("stale count:", len(stale), "VIRTUAL STATION names:", len(virtual), "other names:", len(names) - len(virtual))
    print("non-virtual stale (name, last_reported, age_s, bikes, docks, renting, returning):")
    for r in stale:
        n = info_by_id.get(r["station_id"], {}).get("name", "")
        if not n.startswith("VIRTUAL STATION"):
            print(" ", n, utc(r["last_reported"]), round(now_ts - r["last_reported"]),
                  r["num_bikes_available"], r["num_docks_available"], r["is_renting"], r["is_returning"])
    print("stale last_reported date counts:", dict(Counter(utc(r["last_reported"])[:10] for r in stale)))
    mid = [r for r in statuses if 300 <= now_ts - r["last_reported"] < 3600]
    print("5-60 min old count:", len(mid))
    for r in mid:
        n = info_by_id.get(r["station_id"], {}).get("name", "")
        print(" ", n, utc(r["last_reported"]), round(now_ts - r["last_reported"]), "age_s")
    print("newest last_reported UTC:", utc(max(r["last_reported"] for r in statuses)),
          "age_s: %.1f" % (now_ts - max(r["last_reported"] for r in statuses)))
    print("status feed last_updated minus newest last_reported (s):", status["last_updated"] - max(r["last_reported"] for r in statuses))

    print("\n-- station_information field sparsity --")
    virtual_info = [s for s in stations if s.get("name", "").startswith("VIRTUAL STATION")]
    non_virtual = [s for s in stations if not s.get("name", "").startswith("VIRTUAL STATION")]
    print("VIRTUAL STATION count:", len(virtual_info), "other stations:", len(non_virtual))
    for field in ["address", "short_name", "is_charging", "region_id", "rental_uris"]:
        missing = [s for s in stations if field not in s]
        missing_virtual = sum(1 for s in missing if s.get("name", "").startswith("VIRTUAL STATION"))
        with_field = [s for s in stations if field in s]
        val_types = Counter(type(s[field]).__name__ for s in with_field)
        print(f"{field}: present={len(with_field)} missing={len(missing)} (missing among virtual={missing_virtual}) types={dict(val_types)}")
    print("address examples non-virtual:", [s.get("address") for s in non_virtual if "address" in s][:3])
    print("name prefixes of address-present stations:", Counter("VIRTUAL" if s["name"].startswith("VIRTUAL") else "OTHER" for s in stations if "address" in s))
    print("region_id values among non-virtual:", dict(Counter(s.get("region_id") for s in non_virtual)))
    print("is_installed/status flags for virtual: installed=1, renting/returning distribution:",
          dict(Counter((r.get("is_renting"), r.get("is_returning")) for r in statuses if info_by_id.get(r["station_id"], {}).get("name", "").startswith("VIRTUAL"))))
    print("sample virtual info record:", json.dumps(next(s for s in stations if s["name"].startswith("VIRTUAL")), ensure_ascii=True, sort_keys=True))
    print("sample virtual status record:", json.dumps(next(r for r in statuses if info_by_id.get(r["station_id"], {}).get("name", "").startswith("VIRTUAL")), ensure_ascii=True, sort_keys=True))

    print("\n-- vehicle type consistency --")
    vt_ids = Counter()
    bike_sum_mismatch = 0
    ebike_mismatch = 0
    vt_len = Counter()
    for r in statuses:
        v = r.get("vehicle_types_available") or []
        vt_len[len(v)] += 1
        counts = {}
        for item in v:
            vt_ids[item.get("vehicle_type_id")] += 1
            counts[item.get("vehicle_type_id")] = item.get("count")
        if sum(counts.values()) != r.get("num_bikes_available"):
            bike_sum_mismatch += 1
        if counts.get("2") != r.get("num_ebikes_available"):
            ebike_mismatch += 1
    print("vehicle_type_id counts across stations:", dict(vt_ids))
    print("vehicle_types_available list lengths:", dict(vt_len))
    print("stations where sum(vehicle_types counts) != num_bikes_available:", bike_sum_mismatch)
    print("stations where count(type 2) != num_ebikes_available:", ebike_mismatch)
    for r in statuses:
        v = r.get("vehicle_types_available") or []
        counts = {item.get("vehicle_type_id"): item.get("count") for item in v}
        if sum(counts.values()) != r.get("num_bikes_available") or counts.get("2") != r.get("num_ebikes_available"):
            print("  mismatch station:", json.dumps({
                "station_id": r["station_id"], "name": info_by_id.get(r["station_id"], {}).get("name"),
                "num_bikes_available": r.get("num_bikes_available"), "num_ebikes_available": r.get("num_ebikes_available"),
                "vehicle_types_available": v, "last_reported_utc": utc(r["last_reported"]),
            }, ensure_ascii=True))
    print("sample vehicle_types_available:", json.dumps(statuses[0].get("vehicle_types_available")))
    print("-- is_charging values --")
    print("is_charging counts:", dict(Counter(s.get("is_charging") for s in stations)))
    print("rental_uris sample keys:", sorted({k for s in stations for k in (s.get("rental_uris") or {})}))

    print("\n-- station names / short_name uniqueness --")
    print("duplicate names:", [(k, c) for k, c in Counter(s["name"] for s in stations).items() if c > 1][:10])
    sn = [s.get("short_name") for s in stations if s.get("short_name") is not None]
    print("short_name present:", len(sn), "unique:", len(set(sn)), "duplicates:", [(k, c) for k, c in Counter(sn).items() if c > 1][:10])


if __name__ == "__main__":
    main()
