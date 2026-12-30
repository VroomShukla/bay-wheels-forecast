"""Phase 0A follow-up: focused consistency checks on live GBFS feeds (stdlib only)."""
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


def main():
    now = datetime.now(timezone.utc)
    print("Run time (UTC):", now.isoformat())
    st, disc = get(DISCOVERY_URL)
    en = disc["data"]["en"]["feeds"]
    urls = {f["name"]: f["url"] for f in en}
    print("Discovery status:", st, "version:", disc["version"], "last_updated UTC:",
          datetime.fromtimestamp(disc["last_updated"], tz=timezone.utc).isoformat())
    ist, info = get(urls["station_information"])
    sst, status = get(urls["station_status"])
    print("info status:", ist, "last_updated UTC:", datetime.fromtimestamp(info["last_updated"], tz=timezone.utc).isoformat())
    print("status status:", sst, "last_updated UTC:", datetime.fromtimestamp(status["last_updated"], tz=timezone.utc).isoformat())
    now2 = datetime.now(timezone.utc).timestamp()
    print("status feed age seconds at parse: %.1f (ttl %s)" % (now2 - status["last_updated"], status["ttl"]))
    stations = info["data"]["stations"]
    statuses = status["data"]["stations"]
    info_by_id = {r["station_id"]: r for r in stations}

    print("\n-- status flag values (raw types) --")
    for f in ["is_installed", "is_renting", "is_returning"]:
        vals = Counter(r.get(f) for r in statuses)
        print(f, dict(vals), "types:", sorted({type(r.get(f)).__name__ for r in statuses}))
        print(f, "count == 1:", sum(1 for r in statuses if r.get(f) == 1), "count == 0:", sum(1 for r in statuses if r.get(f) == 0))

    print("\n-- flags 0 stations --")
    for f in ["is_installed", "is_renting", "is_returning"]:
        zero = [r for r in statuses if r.get(f) == 0]
        print(f, "zero count:", len(zero), "ids:", [r["station_id"] for r in zero][:15])

    print("\n-- last_reported freshness --")
    ages = sorted(((now2 - r["last_reported"], r["station_id"], r["last_reported"]) for r in statuses), reverse=True)
    def utc(ts):
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    print("age < 5 min:", sum(1 for a, _, _ in ages if a < 300))
    print("age 5-60 min:", sum(1 for a, _, _ in ages if 300 <= a < 3600))
    print("age > 1 hour:", sum(1 for a, _, _ in ages if a >= 3600))
    print("10 oldest last_reported:")
    for a, sid, ts in ages[:10]:
        rec = next(r for r in statuses if r["station_id"] == sid)
        nm = info_by_id.get(sid, {}).get("name")
        print(f"  {sid} {nm!r} last_reported={utc(ts)} age={a:.0f}s installed={rec.get('is_installed')} renting={rec.get('is_renting')} returning={rec.get('is_returning')} bikes={rec.get('num_bikes_available')} docks={rec.get('num_docks_available')}")
    print("newest last_reported:", utc(ages[0][2]), "oldest:", utc(ages[-1][2]))
    print("last_reported values older than feed last_updated by >10min:", sum(1 for a, _, _ in ages if a > 600))

    print("\n-- capacity vs bikes+docks --")
    mismatch = []
    diff_counter = Counter()
    disabled_ok = 0
    over_capacity = 0
    for r in statuses:
        sid = r["station_id"]
        cap = info_by_id.get(sid, {}).get("capacity")
        b, d = r.get("num_bikes_available"), r.get("num_docks_available")
        bd, dd = r.get("num_bikes_disabled"), r.get("num_docks_disabled")
        if None in (cap, b, d):
            continue
        diff = (b + d) - cap
        if diff != 0:
            mismatch.append((sid, info_by_id[sid].get("name"), cap, b, d, bd, dd, b + d + (bd or 0) + (dd or 0)))
            diff_counter[diff] += 1
        if b + d > cap:
            over_capacity += 1
        if b + d + (bd or 0) + (dd or 0) == cap:
            disabled_ok += 1
    print("mismatch count:", len(mismatch), "over capacity (bikes+docks>cap):", over_capacity,
          "match when adding disabled bikes+docks:", disabled_ok)
    print("diff (bikes+docks-capacity) values:", dict(sorted(diff_counter.items())))
    print("sample mismatches (sid, name, capacity, bikes, docks, bikes_disabled, docks_disabled, total_incl_disabled):")
    for m in mismatch[:15]:
        print(" ", m)
    print("bikes+docks > capacity examples:", [m for m in mismatch if m[3] + m[4] > m[2]][:5])

    print("\n-- availability sanity --")
    print("bikes min/max:", min(r["num_bikes_available"] for r in statuses), max(r["num_bikes_available"] for r in statuses))
    print("docks min/max:", min(r["num_docks_available"] for r in statuses), max(r["num_docks_available"] for r in statuses))
    print("sum bikes:", sum(r["num_bikes_available"] for r in statuses), "sum docks:", sum(r["num_docks_available"] for r in statuses))
    print("sum capacity (info):", sum(s["capacity"] for s in stations))
    print("stations with 0 bikes:", sum(1 for r in statuses if r["num_bikes_available"] == 0),
          "0 docks:", sum(1 for r in statuses if r["num_docks_available"] == 0),
          "0 bikes and 0 docks:", sum(1 for r in statuses if r["num_bikes_available"] == 0 and r["num_docks_available"] == 0))
    print("num_bikes_available == num_ebikes_available + vehicle_types[1?] check samples skipped")
    vt = Counter()
    for r in statuses:
        v = r.get("vehicle_types_available")
        vt[type(v).__name__] += 1
    print("vehicle_types_available types:", dict(vt))
    print("scooter fields missing count: num_scooters_available missing =",
          sum(1 for r in statuses if "num_scooters_available" not in r),
          "num_scooters_unavailable missing =", sum(1 for r in statuses if "num_scooters_unavailable" not in r))
    # fields with null anywhere
    nulls = Counter()
    for r in statuses:
        for k, v in r.items():
            if v is None:
                nulls[k] += 1
    print("null counts in status:", dict(nulls))
    nulls_i = Counter()
    for r in stations:
        for k, v in r.items():
            if v is None:
                nulls_i[k] += 1
    print("null counts in info:", dict(nulls_i))

    print("\n-- regions / extra info fields --")
    print("region_id counts:", dict(Counter(s.get("region_id") for s in stations)))
    print("address examples:", [(s.get("name"), s.get("address")) for s in stations if "address" in s][:3])
    print("stations missing short_name:", sum(1 for s in stations if "short_name" not in s),
          "missing is_charging:", sum(1 for s in stations if "is_charging" not in s))
    print("info keys by presence: station_id=%d name=%d lat=%d lon=%d capacity=%d region_id=%d short_name=%d address=%d is_charging=%d rental_uris=%d" % tuple(
        sum(1 for s in stations if k in s) for k in ["station_id", "name", "lat", "lon", "capacity", "region_id", "short_name", "address", "is_charging", "rental_uris"]))

    print("\n-- sample 5 status records not yet shown? -- skip; already printed in main script --")
    print("sample info-only station id:", next(iter(set(info_by_id) - {r['station_id'] for r in statuses}), None))


if __name__ == "__main__":
    main()
