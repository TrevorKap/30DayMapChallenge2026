"""Big Bend blind spots: three modelled 'lost signal' rasters + data-driven blind-spot sites.
Inputs (fetch.py, dem.py): Terrarium z12 DEM, OSM roads/tracks/paths, OSM park polygon, OSM comms mast."""
import json, math, numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as ndi

Z = 12
x0, y0, _ = map(int, open("data/dem_meta.txt").read().split())
dem = np.load("data/dem.npy")
H, W = dem.shape
PX = 33.3  # metres per pixel at lat ~29.3 (z12 web-mercator)
ld = lambda n: json.load(open(f"data/{n}.json", encoding="utf-8"))["elements"]


def ll2px(lon, lat):
    x = (lon + 180) / 360 * 2**Z
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * 2**Z
    return (x - x0) * 256, (y - y0) * 256


def px2ll(px, py):
    lon = (x0 + px / 256) / 2**Z * 360 - 180
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y0 + py / 256) / 2**Z))))
    return lon, lat


# ---- park polygon (stitch outer member ways) ----
rel = [e for e in ld("park") if e["id"] == 16056592][0]
segs = [[(p["lon"], p["lat"]) for p in m["geometry"]] for m in rel["members"] if m["role"] == "outer" and m.get("geometry")]
ring = segs.pop(0)
while segs:
    for i, s in enumerate(segs):
        if s[0] == ring[-1]: ring += s[1:]; break
        if s[-1] == ring[-1]: ring += s[::-1][1:]; break
        if s[-1] == ring[0]: ring = s[:-1] + ring; break
        if s[0] == ring[0]: ring = s[::-1][:-1] + ring; break
    else:
        raise SystemExit("ring did not close")
    segs.pop(i)
lons, lats = zip(*ring)
pad = 0.04
cx0, cy0 = ll2px(min(lons) - pad, max(lats) + pad)
cx1, cy1 = ll2px(max(lons) + pad, min(lats) - pad)
cx0, cy0, cx1, cy1 = int(cx0), int(cy0), int(cx1) + 1, int(cy1) + 1
h, w = cy1 - cy0, cx1 - cx0
print("crop", w, h)

im = Image.new("L", (w, h), 0)
ImageDraw.Draw(im).polygon([(ll2px(*p)[0] - cx0, ll2px(*p)[1] - cy0) for p in ring], fill=1)
park = np.array(im, bool)

# ---- 1. off the map: distance to nearest mapped way ----
ways = ld("roads")
rim = Image.new("L", (w, h), 0); dr = ImageDraw.Draw(rim)
paved = Image.new("L", (w, h), 0); dp = ImageDraw.Draw(paved)
PAVED = {"primary", "secondary", "secondary_link", "tertiary", "unclassified", "residential"}
for e in ways:
    pts = [(ll2px(g["lon"], g["lat"])[0] - cx0, ll2px(g["lon"], g["lat"])[1] - cy0) for g in e["geometry"]]
    dr.line(pts, fill=1)
    if e["tags"]["highway"] in PAVED: dp.line(pts, fill=1)
dist = ndi.distance_transform_edt(np.array(rim) == 0) * PX / 1000  # km
dist_paved = ndi.distance_transform_edt(np.array(paved) == 0) * PX / 1000

# ---- 2. sky blocked: mean horizon elevation angle over 16 azimuths, 2.7 km ----
z = dem[cy0 - 90:cy1 + 90, cx0 - 90:cx1 + 90].astype(np.float32)
steps = [1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 80]
hor = np.zeros_like(z)
for a in np.arange(16) * 2 * math.pi / 16:
    best = np.full_like(z, -90)
    for k in steps:
        dx, dy = round(k * math.cos(a)), round(k * math.sin(a))
        d = k * PX
        ang = np.degrees(np.arctan2(np.roll(z, (-dy, -dx), (0, 1)) - z - d * d / (2 * 8.5e6), d))
        best = np.maximum(best, ang)
    hor += np.maximum(best, 0)
hor = (hor / 16)[90:-90, 90:-90]
elev = dem[cy0:cy1, cx0:cx1]

# ---- 3. radio shadow: line of sight from the only mapped mobile mast (OSM), 30 m AGL ----
mast = [e for e in ld("towers") if e["tags"].get("communication:mobile_phone")][0]
mpx, mpy = ll2px(mast["lon"], mast["lat"])
mi, mj = int(mpy), int(mpx)
obs = dem[mi, mj] + 30
vis = np.zeros((H, W), bool)
n = 16000
th = np.arange(n) * 2 * math.pi / n
runmax = np.full(n, -1e9)
for k in range(1, 1800):
    ii = np.round(mi + k * np.sin(th)).astype(int)
    jj = np.round(mj + k * np.cos(th)).astype(int)
    ok = (ii >= 0) & (ii < H) & (jj >= 0) & (jj < W)
    d = k * PX
    zz = np.where(ok, dem[ii.clip(0, H - 1), jj.clip(0, W - 1)], 0)
    ang = (zz - obs - d * d / (2 * 8.5e6)) / d
    seen = ok & (ang + 1.5 / d >= runmax)  # receiver 1.5 m above ground
    vis[ii[seen], jj[seen]] = True
    runmax = np.where(ok, np.maximum(runmax, ang), runmax)
vis[mi, mj] = True
vis = ndi.binary_closing(vis, iterations=1)[cy0:cy1, cx0:cx1]

# ---- classes & composite ----
R_BREAKS = [1, 3, 6, 10]      # km to nearest mapped way
S_BREAKS = [5, 10, 15, 25]    # mean horizon angle, degrees
remote = dist > 2
sky = hor >= 10
dark = ~vis
# signal bars 0-5: mast line of sight (3) + road access within 2 km (1) + open sky, horizon <10 deg (1)
comp = 3 * vis.astype(int) + (dist < 2) + (hor < 10)
stats = {"area_km2": float(park.sum() * PX**2 / 1e6)}
for k, m in [("remote", remote), ("sky", sky), ("radio", dark)]:
    stats[k] = float((m & park).sum() / park.sum())
stats["bars"] = [float(((comp == i) & park).sum() / park.sum()) for i in range(6)]
stats["maxdist"] = float(dist[park].max())
print(stats)


# ---- render PNGs ----
def ramp(cls, cols):
    out = np.zeros((h, w, 4), np.uint8)
    for i, c in enumerate(cols):
        if c: out[cls == i] = c
    out[~park] = 0
    return Image.fromarray(out)


SEQ = [None, (92, 74, 120, 120), (152, 82, 130, 165), (214, 86, 100, 205), (248, 150, 60, 235), (255, 214, 90, 250)]
ramp(comp, [(104, 110, 116, 215), (122, 146, 126, 215), (104, 172, 116, 222), (76, 200, 104, 232), (46, 226, 90, 242), (25, 255, 106, 250)]).save("data/layers/composite.png", optimize=True)
ramp(np.digitize(dist, R_BREAKS), SEQ).save("data/layers/remote.png", optimize=True)
ramp(np.digitize(hor, S_BREAKS), SEQ).save("data/layers/sky.png", optimize=True)
ramp(dark.astype(int), [None, (150, 90, 200, 150)]).save("data/layers/radio.png", optimize=True)

# ---- data-driven blind-spot sites ----
poi = [e for e in ld("poi") if e["tags"].get("name")]


def nearest_name(lon, lat):
    best = min(poi, key=lambda e: (e["lon"] - lon) ** 2 * 0.76 + (e["lat"] - lat) ** 2)
    return best["tags"]["name"], math.hypot((best["lon"] - lon) * 97.0, (best["lat"] - lat) * 111.0)


def pick(score, n, sep_km, mask):
    s = np.where(mask, score, -1e9).copy(); out = []
    for _ in range(n):
        i, j = np.unravel_index(np.argmax(s), s.shape)
        if s[i, j] < -1e8: break
        out.append((i, j)); r = int(sep_km * 1000 / PX)
        s[max(0, i - r):i + r, max(0, j - r):j + r] = -1e9
    return out


inner = ndi.binary_erosion(park, iterations=6)
sites = []


def add(kind, i, j):
    lon, lat = px2ll(j + cx0 + .5, i + cy0 + .5)
    nm, nd = nearest_name(lon, lat)
    sites.append(dict(kind=kind, lon=round(lon, 5), lat=round(lat, 5), near=nm, near_km=round(nd, 1),
                      dist=round(float(dist[i, j]), 1), dist_paved=round(float(dist_paved[i, j]), 1),
                      hor=round(float(hor[i, j]), 1), sky=round(float(100 * math.cos(math.radians(min(hor[i, j], 89))) ** 2)),
                      elev=int(elev[i, j]), radio=bool(dark[i, j]), bars=int(comp[i, j])))


for i, j in pick(dist, 6, 9, inner): add("remote", i, j)
for i, j in pick(hor, 6, 6, park): add("canyon", i, j)
print(*[(s["kind"], s["near"], s["near_km"], s["dist"], s["hor"]) for s in sites], sep="\n")

# ---- vectors ----
def inbox(g):
    x, y = ll2px(g["lon"], g["lat"])
    return cx0 <= x <= cx1 and cy0 <= y <= cy1


feats = []
for e in ways:
    g = e["geometry"]
    if not any(inbox(p) for p in g[::max(1, len(g) // 5)]): continue
    t = e["tags"]["highway"]
    if t in ("residential", "service", "footway"): continue
    feats.append({"type": "Feature", "properties": {"c": "paved" if t in PAVED else ("trail" if t == "path" else "track")},
                  "geometry": {"type": "LineString", "coordinates": [[round(p["lon"], 5), round(p["lat"], 5)] for p in g]}})
tl, br = px2ll(cx0, cy0), px2ll(cx1, cy1)
json.dump({
    "quad": [[tl[0], tl[1]], [br[0], tl[1]], [br[0], br[1]], [tl[0], br[1]]],
    "park": {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [[[round(a, 5), round(b, 5)] for a, b in ring]]}},
    "routes": {"type": "FeatureCollection", "features": feats},
    "mast": [mast["lon"], mast["lat"]],
    "sites": {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": s, "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]}} for s in sites]},
    "stats": stats, "breaks": {"R": R_BREAKS, "S": S_BREAKS},
    "bounds": [[min(lons) - .02, min(lats) - .02], [max(lons) + .02, max(lats) + .02]],
}, open("data/data.json", "w"), separators=(",", ":"))
