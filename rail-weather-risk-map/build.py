"""Fetch public data and build data.js for index.html.  Run: python build.py  (needs numpy)

FRA Form 54 accidents (data.transportation.gov 85tf-25kj), NOAA GHCN-Daily airport
stations (NCEI), BTS/NTAD North American Rail Network lines. Downloads cache in data/raw.
"""
import csv, io, json, urllib.parse, urllib.request
from datetime import date, timedelta
from pathlib import Path
import numpy as np

ROOT = Path(__file__).parent
RAW = ROOT / "data" / "raw"
RAW.mkdir(parents=True, exist_ok=True)
START, END = date(2002, 1, 1), date(2025, 12, 31)   # FRA coordinates are blank before 2002
SPLIT = date(2016, 1, 1)                            # earlier years vs. holdout years
EAST_LIMIT = -87.5                                  # western network: drop the Alabama tail
MAX_KM = 80                                         # accident to weather station
NDAYS = (END - START).days + 1

# hazard: FRA primary cause codes, weather measure, threshold (fixed before looking), sign
HAZARDS = {
    "wind":  dict(codes={"M105", "M102"},         var="WSF2", cut=35,  sign=1),   # mph, fastest 2-min
    "heat":  dict(codes={"T109"},                 var="TMAX", cut=95,  sign=1),   # F
    "water": dict(codes={"T001", "T002", "M103"}, var="RAIN", cut=1.5, sign=1),   # in, 2-day total
    "cold":  dict(codes={f"T{n}" for n in range(200, 224)} | {"T299"},
                                                  var="TMIN", cut=0,   sign=-1),  # F, broken rail
}


def get(name, url, params=None):
    f = RAW / name
    if not f.exists():
        if params:
            url += "?" + urllib.parse.urlencode(params)
        with urllib.request.urlopen(url, timeout=300) as r:
            f.write_bytes(r.read())
    return f.read_text(encoding="utf-8")


def accidents():
    rows = json.loads(get("fra.json", "https://data.transportation.gov/resource/85tf-25kj.json", {
        "$where": 'maintenancerailroadcode="BNSF" and year>="2002" and year<="2025"',
        "$select": "incidentkey,date,latitude,longitude,primaryaccidentcausecode,"
                   "station,stateabbr,countyname",
        "$limit": 50000}))
    # about half the rows carry 0,0 coordinates: borrow the median position of other
    # BNSF accidents at the same named station, else in the same county
    good = lambda r: 25 < float(r.get("latitude", 0)) < 50 and -125 < float(r.get("longitude", 0)) < -80
    at_station, at_county = {}, {}
    for r in rows:
        if good(r):
            xy = (float(r["latitude"]), float(r["longitude"]))
            at_station.setdefault((r.get("stateabbr"), r.get("station", "").strip().upper()), []).append(xy)
            at_county.setdefault((r.get("stateabbr"), r.get("countyname")), []).append(xy)
    seen, out = set(), []
    for r in rows:
        key = (r["incidentkey"], r["date"])          # the feed repeats some accidents
        hz = next((h for h, c in HAZARDS.items() if r.get("primaryaccidentcausecode") in c["codes"]), None)
        if hz is None or key in seen:
            continue
        seen.add(key)
        approx, xy = 0, None
        if good(r):
            xy = (float(r["latitude"]), float(r["longitude"]))
        else:
            st = (r.get("stateabbr"), r.get("station", "").strip().upper())
            near = at_station.get(st) if st[1] else None
            near = near or at_county.get((r.get("stateabbr"), r.get("countyname")))
            if near:
                approx, xy = 1, tuple(np.median(near, 0))
        if xy is None:
            print("unplaced:", hz, r.get("stateabbr"), r.get("station"))
        elif xy[1] < EAST_LIMIT:
            out.append(dict(h=hz, lat=float(xy[0]), lon=float(xy[1]), approx=approx,
                            d=date.fromisoformat(r["date"][:10])))
    return out


def rail():
    base = ("https://services.arcgis.com/xOi1kZaI0eWDREZv/arcgis/rest/services/"
            "NTAD_North_American_Rail_Network_Lines/FeatureServer/0/query")
    lines, offset = [], 0
    while True:
        j = json.loads(get(f"rail_{offset}.json", base, {
            "where": "RROWNER1='BNSF' AND COUNTRY='US'", "outFields": "SUBDIV,MILES",
            "outSR": 4326, "maxAllowableOffset": 0.005, "geometryPrecision": 3,
            "resultOffset": offset, "resultRecordCount": 2000, "orderByFields": "OBJECTID", "f": "geojson"}))
        for f in j["features"]:
            g = f["geometry"]
            if not g:
                continue
            for part in (g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]):
                if part[0][0] < EAST_LIMIT:
                    lines.append((f["properties"]["SUBDIV"] or "", part))
        if len(j["features"]) < 2000:
            return lines
        offset += 2000


def station_list():
    inv = get("inventory.txt", "https://www.ncei.noaa.gov/pub/data/ghcn/daily/ghcnd-inventory.txt")
    st = {}
    for line in inv.splitlines():
        i, lat, lon, el, first, last = line.split()
        if i.startswith("USW") and el in ("WSF2", "TMAX", "PRCP") and int(first) <= 2006 and int(last) >= 2025:
            st.setdefault(i, [float(lat), float(lon), set()])[2].add(el)
    return {i: (v[0], v[1]) for i, v in st.items() if len(v[2]) == 3}


def nearest(pts, ids, xy):
    """Nearest station id and distance (km) for each (lat, lon). Equirectangular is fine here."""
    p = np.array(pts)
    dx = (p[:, None, 1] - xy[None, :, 1]) * np.cos(np.radians(p[:, 0]))[:, None]
    km = 111.2 * np.hypot(p[:, None, 0] - xy[None, :, 0], dx)
    j = km.argmin(1)
    return [ids[k] for k in j], km[np.arange(len(p)), j]


def weather(sid):
    """Daily arrays over START..END, NaN where missing."""
    text = get(f"wx_{sid}.csv", "https://www.ncei.noaa.gov/access/services/data/v1", {
        "dataset": "daily-summaries", "stations": sid, "startDate": START, "endDate": END,
        "dataTypes": "TMAX,TMIN,PRCP,WSF2", "units": "standard", "format": "csv"})
    w = {v: np.full(NDAYS, np.nan) for v in ("TMAX", "TMIN", "PRCP", "WSF2")}
    for r in csv.DictReader(io.StringIO(text)):
        k = (date.fromisoformat(r["DATE"]) - START).days
        for v in w:
            if (r.get(v) or "").strip():
                w[v][k] = float(r[v])
    w["RAIN"] = w["PRCP"] + np.concatenate([[np.nan], w["PRCP"][:-1]])
    return w


def control_days():
    """For each day index: same calendar window (+/- 7 days) in every other year."""
    out = {}
    def for_day(d):
        if d not in out:
            idx = []
            for y in range(START.year, END.year + 1):
                if y == d.year:
                    continue
                mid = date(y, d.month, min(d.day, 28))
                k = (mid - START).days
                idx.extend(i for i in range(k - 7, k + 8) if 0 <= i < NDAYS)
            out[d] = np.array(idx)
        return out[d]
    return for_day


def summarize(cases, rng):
    """cases: (hit 0/1, expected share, percentile of case among its controls)."""
    if not cases:
        return None
    a = np.array(cases)
    boot = a[rng.integers(0, len(a), (4000, len(a)))].mean(1)
    ratio = boot[:, 0] / boot[:, 1]
    return dict(n=len(a), hits=int(a[:, 0].sum()),
                observed=round(float(a[:, 0].mean()), 3), expected=round(float(a[:, 1].mean()), 3),
                ratio=round(float(a[:, 0].mean() / a[:, 1].mean()), 1),
                ci=[round(float(x), 1) for x in np.percentile(ratio, [2.5, 97.5])],
                auc=round(float(a[:, 2].mean()), 2))


def main():
    acc, lines, st = accidents(), rail(), station_list()
    ids = list(st)
    xy = np.array([st[i] for i in ids])

    a_sid, a_km = nearest([(a["lat"], a["lon"]) for a in acc], ids, xy)
    mids = [(p[len(p) // 2][1], p[len(p) // 2][0]) for _, p in lines]
    if any(len(p) == 2 for _, p in lines):   # midpoint of a 2-vertex piece, not its end
        mids = [((p[0][1] + p[1][1]) / 2, (p[0][0] + p[1][0]) / 2) if len(p) == 2 else m
                for m, (_, p) in zip(mids, lines)]
    l_sid, l_km = nearest(mids, ids, xy)

    need = sorted({s for s, k in zip(a_sid, a_km) if k <= MAX_KM} | set(l_sid))
    print(f"{len(acc)} accidents, {len(lines)} track pieces, {len(need)} stations", flush=True)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(6) as ex:
        wx = dict(zip(need, ex.map(weather, need)))

    controls, rng = control_days(), np.random.default_rng(0)
    stats, points = {}, []
    for h, c in HAZARDS.items():
        cases = {"early": [], "late": []}
        for a, sid, km in zip(acc, a_sid, a_km):
            if a["h"] != h:
                continue
            hit = None
            if km <= MAX_KM:
                x = wx[sid][c["var"]] * c["sign"]
                v = x[(a["d"] - START).days]
                ctl = x[controls(a["d"])]
                ctl = ctl[~np.isnan(ctl)]
                if not np.isnan(v) and len(ctl) >= 100:
                    cut = c["cut"] * c["sign"]
                    hit = int(v >= cut)
                    pct = (ctl < v).mean() + 0.5 * (ctl == v).mean()
                    cases["late" if a["d"] >= SPLIT else "early"].append((hit, (ctl >= cut).mean(), pct))
            points.append([round(a["lon"], 3), round(a["lat"], 3), h, a["d"].year, hit, a["approx"]])
        stats[h] = dict(total=sum(p[2] == h for p in points),
                        all=summarize(cases["early"] + cases["late"], rng),
                        early=summarize(cases["early"], rng), late=summarize(cases["late"], rng))

    # days per year each station crosses each threshold (share of reported days x 365.25)
    days = {}
    for sid, w in wx.items():
        days[sid] = {}
        for h, c in HAZARDS.items():
            x = w[c["var"]] * c["sign"]
            x = x[~np.isnan(x)]
            days[sid][h] = (float((x >= c["cut"] * c["sign"]).mean() * 365.25)
                            if len(x) > 0.7 * NDAYS else None)

    def line_days(sid, km, mid, h):
        if km <= MAX_KM * 2 and days[sid][h] is not None:
            return round(days[sid][h], 1)
        return None

    track = [[p, sub, [line_days(s, k, m, h) for h in HAZARDS]]
             for (sub, p), s, k, m in zip(lines, l_sid, l_km, mids)]
    states = json.loads(get("states.json",
        "https://raw.githubusercontent.com/PublicaMundi/MappingAPI/master/data/geojson/us-states.json"))
    out = dict(hazards=list(HAZARDS), stats=stats, points=points, track=track,
               states=[f["geometry"] for f in states["features"]
                       if f["properties"]["name"] not in ("Alaska", "Hawaii", "Puerto Rico")])
    (ROOT / "data.js").write_text("window.DATA=" + json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print(json.dumps(stats, indent=1))
    assert all(s["all"]["n"] > 50 for s in stats.values()), "a hazard group is too thin to report"
    assert len(track) > 1000


if __name__ == "__main__":
    main()
