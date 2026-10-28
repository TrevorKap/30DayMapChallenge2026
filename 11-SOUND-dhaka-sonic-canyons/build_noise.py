"""Model a Dhaka noise surface from OSM (no measured data) -> data/*.json.
Source levels are class-based estimates (dB at 10 m) tuned to published Dhaka
roadside surveys; propagation = geometric spreading + excess attenuation."""
import json, math, os
import numpy as np
from scipy import ndimage as ndi
from shapely.geometry import LineString, Polygon, mapping
import shapely

S, W, N, E = 23.62, 90.22, 23.95, 90.60
KX, KY = 111320 * math.cos(math.radians(23.78)), 110600.0
CELL, F = 100, 4                       # output cell (m), fine-grid oversample
NX, NY = int((E - W) * KX // CELL), int((N - S) * KY // CELL)
FX, FY = NX * F, NY * F
FC = CELL / F
R = lambda n: json.load(open(f"_raw/{n}.json"))["elements"]

def xy(lon, lat): return ((lon - W) * KX, (lat - S) * KY)
def ll(x, y): return (round(W + x / KX, 5), round(S + y / KY, 5))
def geom(e): return [xy(p["lon"], p["lat"]) for p in e["geometry"]]
def inside(e): return "geometry" in e and len(e["geometry"]) > 1

def raster_pts(pts_m):
    m = np.zeros((FY, FX), bool)
    for x, y in pts_m:
        i, j = int(y // FC), int(x // FC)
        if 0 <= i < FY and 0 <= j < FX: m[i, j] = True
    return m

def densify(line_xy, step=FC / 2):
    ls = LineString(line_xy); n = max(2, int(ls.length // step) + 1)
    return [ls.interpolate(t, normalized=True).coords[0] for t in np.linspace(0, 1, n)]

def poly_mask(pxy):
    p = Polygon(pxy)
    if not p.is_valid: p = p.buffer(0)
    m = np.zeros((FY, FX), bool)
    x0, y0, x1, y1 = p.bounds
    j0, j1 = max(0, int(x0 // FC)), min(FX, int(x1 // FC) + 2)
    i0, i1 = max(0, int(y0 // FC)), min(FY, int(y1 // FC) + 2)
    if i1 <= i0 or j1 <= j0: return m
    jj, ii = np.meshgrid(np.arange(j0, j1), np.arange(i0, i1))
    m[i0:i1, j0:j1] = shapely.contains_xy(p, (jj + .5) * FC, (ii + .5) * FC)
    return m

def energy(mask, L0, k, alpha=0.015, d0=10.0):
    if not mask.any(): return np.zeros((FY, FX))
    d = np.maximum(ndi.distance_transform_edt(~mask) * FC, d0)
    return 10 ** ((L0 - k * np.log10(d / d0) - alpha * (d - d0)) / 10)

# --- busyness (shop density) -> 0..1, drives honking / commercial hum
shops = np.zeros((FY, FX))
for e in R("busy"):
    x, y = xy(e["lon"], e["lat"]); i, j = int(y // FC), int(x // FC)
    if 0 <= i < FY and 0 <= j < FX: shops[i, j] += 1
dens = ndi.gaussian_filter(shops, 250 / FC)
x0, y0 = xy(90.335, 23.695); x1, y1 = xy(90.455, 23.875)   # normalise on the original core so busy=1 means 'downtown'
core = dens[int(y0 // FC):int(y1 // FC), int(x0 // FC):int(x1 // FC)]
busy = np.clip(dens / np.percentile(core, 98), 0, 1)
def busy_at(x, y): return float(busy[min(FY - 1, max(0, int(y // FC))), min(FX - 1, max(0, int(x // FC)))])

# --- traffic
ROAD_L = {"motorway": 82, "trunk": 80, "primary": 76, "secondary": 72, "tertiary": 69, "residential": 60, "unclassified": 60}
rmask = {k: np.zeros((FY, FX), bool) for k in ROAD_L}
roads_out = []
for e in R("roads") + R("roads_minor"):
    if not inside(e): continue
    hw = e["tags"]["highway"].replace("_link", "")
    if hw not in ROAD_L: continue
    g = geom(e)
    rmask[hw] |= raster_pts(densify(g))
    if hw in ("residential", "unclassified"): continue
    t = e["tags"]; mid = g[len(g) // 2]
    roads_out.append({"type": "Feature", "properties": {"name": t.get("name:en") or t.get("name") or t.get("ref") or "Unnamed " + hw, "cls": hw, "L": round(ROAD_L[hw] + 4 * busy_at(*mid), 1), "bridge": 1 if t.get("bridge") else 0},
                      "geometry": mapping(LineString([ll(*p) for p in g]).simplify(0.00004))})
Et = sum(energy(m, ROAD_L[k], 10) for k, m in rmask.items()) * 10 ** (4 * busy / 10)

# --- transit (rail, runway, taxiway)
rail = np.zeros((FY, FX), bool); rwy = rail.copy(); txy = rail.copy()
for e in R("rail"):
    if inside(e) and e["tags"].get("railway") != "construction": rail |= raster_pts(densify(geom(e)))
for e in R("air"):
    if not inside(e): continue
    a = e["tags"].get("aeroway")
    if a == "runway": rwy |= raster_pts(densify(geom(e)))
    elif a == "taxiway": txy |= raster_pts(densify(geom(e)))
Er = energy(rail, 76, 10) + energy(rwy, 92, 10, 0.01) + energy(txy, 76, 10)

# --- activity: construction, industry, markets, bus stations
Ea = np.zeros((FY, FX)); hot = []; foot = []
def centroid(e):
    if "center" in e: return xy(e["center"]["lon"], e["center"]["lat"])
    if "lat" in e: return xy(e["lon"], e["lat"])
    g = geom(e); return (sum(p[0] for p in g) / len(g), sum(p[1] for p in g) / len(g))
def add_act(e, kind, L0, label):
    global Ea
    t = e.get("tags", {}); area = 0; closed = False
    if inside(e):
        g = geom(e); closed = g[0] == g[-1] and len(g) > 3
        if closed:
            area = Polygon(g).area; m = poly_mask(g)
            if not m.any(): m = raster_pts([centroid(e)])
        else:
            m = raster_pts(densify(g))
            if kind == "construction": L0 = 83
    else:
        m = raster_pts([centroid(e)])
    if area > 10000: L0 += 3
    Ea += energy(m, L0, 20)
    cx, cy = centroid(e); name = t.get("name:en") or t.get("name") or label
    hot.append({"type": "Feature", "properties": {"name": name, "kind": kind, "L": L0, "ha": round(area / 1e4, 2)}, "geometry": {"type": "Point", "coordinates": ll(cx, cy)}})
    if closed and area > 300:
        foot.append({"type": "Feature", "properties": {"kind": kind, "name": name}, "geometry": mapping(Polygon([ll(*q) for q in g]).simplify(0.00002))})

for e in R("construction"):
    t = e.get("tags", {})
    if "proposed" in (t.get("landuse"), t.get("building"), t.get("highway")): continue
    if not (t.get("landuse") == "construction" or t.get("building") == "construction" or t.get("highway") == "construction" or t.get("railway") == "construction" or "construction" in t): continue
    add_act(e, "construction", 85, "Construction site")
for e in R("activity"):
    t = e.get("tags", {})
    if t.get("amenity") == "marketplace": add_act(e, "market", 80, "Market")
    elif t.get("amenity") == "bus_station" or t.get("landuse") == "railway": add_act(e, "transport", 82, "Bus terminal" if t.get("amenity") else "Rail yard")
    elif t.get("landuse") == "industrial": add_act(e, "industry", 78, "Industrial zone")

# --- sanctuaries: up to -9 dB with depth into parks/campuses, library discs
green = np.zeros((FY, FX), bool); sanct = []
KIND = {"park": "Park", "garden": "Garden", "nature_reserve": "Nature reserve", "cemetery": "Cemetery", "recreation_ground": "Recreation ground", "university": "University campus"}
for e in R("green"):
    if e["type"] != "way" or not inside(e): continue
    t = e["tags"]; k = t.get("leisure") or t.get("landuse") or t.get("amenity")
    if k not in KIND: continue
    g = geom(e)
    if g[0] != g[-1] or len(g) < 4: continue
    p = Polygon(g)
    if p.area < 3000: continue
    m = poly_mask(g); green |= m
    sanct.append({"type": "Feature", "properties": {"name": t.get("name:en") or t.get("name") or "Unnamed " + KIND[k].lower(), "kind": KIND[k], "ha": round(p.area / 1e4, 2)},
                  "geometry": mapping(Polygon([ll(*q) for q in g]).simplify(0.00002)), "_m": m})
libs = np.zeros((FY, FX), bool); lib_pts = []
yy, xx = np.ogrid[:FY, :FX]
for e in R("libraries"):
    c = centroid(e); i, j = int(c[1] // FC), int(c[0] // FC)
    if not (0 <= i < FY and 0 <= j < FX): continue
    libs |= ((yy - i) ** 2 + (xx - j) ** 2) * FC ** 2 <= 40 ** 2
    t = e.get("tags", {})
    lib_pts.append({"type": "Feature", "properties": {"name": t.get("name:en") or t.get("name") or "Library", "kind": "Library", "ha": 0}, "geometry": {"type": "Point", "coordinates": ll(*c)}, "_ij": (i, j)})
depth = ndi.distance_transform_edt(green) * FC
att = np.maximum(np.minimum(9, 0.16 * depth), 7 * libs)
ambatt = np.maximum(np.minimum(5, 0.08 * depth), 4 * libs)
Eamb = 10 ** ((48 + 12 * busy) / 10)
fine = {"t": Et * 10 ** (-att / 10), "a": Ea * 10 ** (-att / 10), "r": Er * 10 ** (-att / 10), "b": Eamb * 10 ** (-ambatt / 10)}
coarse = {k: v.reshape(NY, F, NX, F).mean(axis=(1, 3)) for k, v in fine.items()}
db = lambda v: 10 * np.log10(np.maximum(v, 1e-3))
L = {k: np.maximum(np.round(db(v) * 10).astype(int), 0) for k, v in coarse.items()}
tot = db(sum(coarse.values()))
print("grid", NX, NY, "dB mean/min/max", tot.mean().round(1), tot.min().round(1), tot.max().round(1), "share>70", (tot > 70).mean().round(3))

# sanctuary components (dB per source group) so the client can rebuild any hour
for s in sanct:
    mf = s.pop("_m"); s["properties"].update({"c" + k: round(float(db(fine[k][mf].mean())), 1) for k in "tarb"})
for s in lib_pts:
    i, j = s.pop("_ij"); i, j = min(NY - 1, i // F), min(NX - 1, j // F)
    s["properties"].update({"c" + k: round(float(db(coarse[k][i, j])), 1) for k in "tarb"})
sanct.sort(key=lambda s: -s["properties"]["ha"])   # big first so small ones draw on top

os.makedirs("data", exist_ok=True)
fc = lambda f: {"type": "FeatureCollection", "features": f}
for name, f in dict(roads=roads_out, sanctuaries=sanct + lib_pts, hotspots=hot, footprints=foot).items():
    json.dump(fc(f), open(f"data/{name}.geojson", "w"), separators=(",", ":"))
# grid rows north->south, dB x10 per source group
json.dump({"w": W, "s": S, "e": E, "n": N, "nx": NX, "ny": NY, **{k: L[k][::-1].ravel().tolist() for k in "tarb"}}, open("data/grid.json", "w"), separators=(",", ":"))
print({n: len(v) for n, v in dict(roads=roads_out, sanct=sanct, libs=lib_pts, hot=hot, foot=foot).items()})
