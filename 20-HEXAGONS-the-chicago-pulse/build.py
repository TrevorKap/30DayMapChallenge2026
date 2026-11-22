"""Build The Chicago Pulse: CTA 'L' weekday entries per hexagon, month by month.

Inputs (data/, fetched keyless):
  stops.json     CTA List of 'L' Stops (data.cityofchicago.org 8pix-ypme)
  monthly.json   CTA 'L' Station Entries, Monthly Day-Type Averages (t2rn-p8d7), 2019-01 on
  city.geojson   Boundaries - City (qqq8-j68g)
  parks_osm.json OpenStreetMap leisure=park / nature_reserve via Overpass
Output: index.html from template.html.
"""
import json, math
from collections import defaultdict
from shapely.geometry import shape, Point, Polygon, MultiPolygon
from shapely.ops import unary_union

D = "data/"
LAT0 = 41.85
M_PER_UNIT = 40.0
LON_MIN, LAT_MAX = -87.95, 42.085
KX = 111320 * math.cos(math.radians(LAT0)) / M_PER_UNIT
KY = 111320 / M_PER_UNIT

def proj(lon, lat):
    return ((lon - LON_MIN) * KX, (LAT_MAX - lat) * KY)

# ---- ridership ----
stops = json.load(open(D + "stops.json"))
loc = defaultdict(list)
for s in stops:
    loc[s["map_id"]].append((float(s["location"]["longitude"]), float(s["location"]["latitude"])))
loc = {k: (sum(p[0] for p in v) / len(v), sum(p[1] for p in v) / len(v)) for k, v in loc.items()}

rows = json.load(open(D + "monthly.json"))
months = sorted({r["month_beginning"][:7] for r in rows})
mi = {m: i for i, m in enumerate(months)}
series = defaultdict(lambda: [0.0] * len(months))
names = {}
for r in rows:
    series[r["station_id"]][mi[r["month_beginning"][:7]]] = float(r["avg_weekday_rides"])
    names[r["station_id"]] = r["stationame"]
# Randolph/Wabash closed in 2017; its one 2019 row is zero, so drop stations with no riders at all.
for s in [s for s in series if not any(series[s])]:
    del series[s]
missing = [names[s] for s in series if s not in loc]
assert not missing, missing

# ---- city outline ----
city = unary_union([shape(f["geometry"]) for f in json.load(open(D + "city.geojson"))["features"]])

def proj_geom(g):
    polys = g.geoms if isinstance(g, MultiPolygon) else [g]
    out = []
    for p in polys:
        ext = [proj(*c) for c in p.exterior.coords]
        holes = [[proj(*c) for c in h.coords] for h in p.interiors]
        out.append(Polygon(ext, holes))
    return MultiPolygon(out) if len(out) > 1 else out[0]

city_p = proj_geom(city).simplify(0.6)

def path_d(g, min_area=0):
    polys = g.geoms if isinstance(g, MultiPolygon) else [g]
    parts = []
    for p in polys:
        if p.area < min_area:
            continue
        for ring in [p.exterior, *p.interiors]:
            cs = list(ring.coords)
            parts.append("M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in cs) + "Z")
    return " ".join(parts)

# ---- hex grid (flat-top, matches hexVertex in the page) ----
R = 10.0  # circumradius in units = 400 m
minx, miny, maxx, maxy = city_p.bounds
for sid in series:
    x, y = proj(*loc[sid])
    minx, miny, maxx, maxy = min(minx, x), min(miny, y), max(maxx, x), max(maxy, y)
W, H = math.ceil(maxx + 40), math.ceil(maxy + 40)
dx, dy = 1.5 * R, math.sqrt(3) * R

def center(c, r):
    return (c * dx, r * dy + (dy / 2 if c % 2 else 0))

def nearest_cell(x, y):
    c0 = round(x / dx)
    best = None
    for c in (c0 - 1, c0, c0 + 1):
        r0 = round((y - (dy / 2 if c % 2 else 0)) / dy)
        for r in (r0 - 1, r0, r0 + 1):
            cx, cy = center(c, r)
            d = (cx - x) ** 2 + (cy - y) ** 2
            if best is None or d < best[0]:
                best = (d, c, r)
    return best[1], best[2]

cell_h = defaultdict(lambda: [0.0] * len(months))
cell_st = defaultdict(list)
for sid, s in series.items():
    key = nearest_cell(*proj(*loc[sid]))
    cell_h[key] = [a + b for a, b in zip(cell_h[key], s)]
    cell_st[key].append(names[sid])

cells = []
for c in range(int(W / dx) + 2):
    for r in range(int(H / dy) + 2):
        cx, cy = center(c, r)
        has = (c, r) in cell_h
        if not has and not city_p.contains(Point(cx, cy)):
            continue
        cell = {"x": round(cx, 2), "y": round(cy, 2), "mn": 1, "h": None}
        if has:
            cell["h"] = [round(v) for v in cell_h[(c, r)]]
            cell["s"] = cell_st[(c, r)]
        cells.append(cell)

# ---- parks ----
osm = json.load(open(D + "parks_osm.json"))["elements"]
park_polys = []
for e in osm:
    t = e.get("tags", {})
    if t.get("leisure") not in ("park", "nature_reserve"):
        continue
    rings = []
    if e["type"] == "way" and "geometry" in e:
        rings = [e["geometry"]]
    elif e["type"] == "relation":
        rings = [m["geometry"] for m in e.get("members", []) if m.get("role") == "outer" and "geometry" in m]
    for g in rings:
        if len(g) < 4 or g[0] != g[-1]:
            continue
        p = Polygon([proj(q["lon"], q["lat"]) for q in g])
        if p.is_valid and p.area > 12:  # ~2 ha
            park_polys.append((p.simplify(0.5), t.get("name", "")))
def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;")
parks_svg = "".join(
    f'<path class="park" d="{path_d(p)}">' + (f"<title>{esc(n)}</title>" if n else "") + "</path>"
    for p, n in park_polys)

# ---- labels ----
LABELS = [("The Loop", -87.6290, 41.8820, 120), ("O'Hare", -87.9047, 41.9786, 0),
          ("Midway", -87.7376, 41.7868, 0), ("Evanston", -87.6850, 42.0450, 0),
          ("95th/Dan Ryan", -87.6245, 41.7220, 0)]
labels = []
for t, lon, lat, lead in LABELS:
    x, y = proj(lon, lat)
    lab = {"x": round(x + lead, 1), "y": round(y - 14, 1), "t": t}
    if lead:
        lab.update(lx=round(x + 8, 1), ly=round(y - 14, 1), y=round(y - 14, 1))
    labels.append(lab)

total = [round(sum(s[i] for s in series.values())) for i in range(len(months))]
data = {"vb": [0, 0, W, H], "hexR": R, "months": months, "total": total, "cells": cells, "labels": labels}

html = open("template.html", encoding="utf-8").read()
for k, v in {"{{VB}}": f"0 0 {W} {H}", "{{W}}": str(W), "{{H}}": str(H),
             "{{CITY}}": path_d(city_p, min_area=4), "{{PARKS}}": parks_svg,
             "{{DATA}}": json.dumps(data, separators=(",", ":"))}.items():
    assert k in html, k
    html = html.replace(k, v)
open("index.html", "w", encoding="utf-8", newline="\n").write(html)

# ---- facts for copy (printed, checked by hand) ----
if __name__ == "__main__":
    station_cells = sum(1 for c in cells if c["h"])
    print(f"grid {W}x{H}, {len(cells)} hexes, {station_cells} with stations, {len(series)} stations, {len(park_polys)} parks")
    print("months", months[0], months[-1], len(months))
    lo = min(range(len(months)), key=lambda i: total[i])
    print("trough", months[lo], total[lo])
    last = len(months) - 1
    same19 = mi["2019-" + months[last][5:]]
    print("latest", months[last], total[last], "vs", months[same19], total[same19], f"{total[last] / total[same19]:.3f}")
    rec = sorted(((series[s][last] / series[s][same19], names[s], series[s][same19], series[s][last])
                  for s in series if series[s][same19] > 1500), reverse=True)
    print("most recovered", rec[:5])
    print("least recovered", rec[-5:])
    peak = max(cells, key=lambda c: max(c["h"]) if c["h"] else 0)
    print("max cell", max(peak["h"]), peak["s"])
    # self-check: every station's riders land in exactly one cell
    assert sum(sum(c["h"]) for c in cells if c["h"]) - sum(sum(s) for s in series.values()) < len(cells)
