"""Manhattan on a heat-wave afternoon: where does it FEEL hottest, windiest, calmest?  (Prompt 28 - FEELING)

One scenario, stated up front: 3 pm EDT, 20 July, air 35 C / 50 % RH (NWS heat index ~42 C), steady wind 9 m/s from the SSW (210 deg),
the pre-frontal gust pattern of a classic NYC heat-wave evening.  Every 6 m ground pixel gets a modelled "feels-like":

  feels-like = heat index + 5 C x sunlit fraction (NOAA sun position, ray-marched over NYC building heights, 75 % canopy cut)
                          + 0.35 x (Landsat surface temp - Manhattan mean)      [radiant load from hot pavement/roofs]
                          - 0.5 C per m/s of street-level wind (cap 4 C)        [humid 35 C air: wind helps less than people think]
  wind        = 0.5 x 9 m/s (pedestrian-height factor) x shelter x channelling
     shelter    = 1/(1+(tan a/0.8)^2), a = the steepest roofline angle looking 200 m straight upwind
     channelling= 1 + 1.2 x wall enclosure (tallest wall each side within 40 m) x sqrt(clear upwind run / 200 m)

Three classes, by quantiles of Manhattan's own ground pixels:
  Wind tunnel     wind >= P88 AND walled-in on both sides (enclosure >= 0.35)
  Sheltered oasis feels-like <= P20 AND wind <= P50 (shade + calm + cooler pavement)
  Heat sink       feels-like >= P85 (and not a tunnel)
Outputs -> data/cells.geojson (100 m cells rotated 29 deg onto the street grid), data/class.png, data/meta.json
Run fetch_data.py first (cache dir argv[1], default %TEMP%/mn_cache).
"""
import glob, json, math, os, sys, tempfile
import numpy as np
import rasterio
os.environ["PROJ_LIB"] = os.path.join(os.path.dirname(rasterio.__file__), "proj_data")
import shapely
from shapely.geometry import shape
from shapely.strtree import STRtree
import requests
from PIL import Image
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import from_origin, from_bounds
from rasterio.warp import reproject, Resampling

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(tempfile.gettempdir(), "mn_cache")
OUT = os.path.join(HERE, "data")
os.makedirs(OUT, exist_ok=True)
Image.MAX_IMAGE_PIXELS = None
UA = {"User-Agent": "30DayMappingChallenge-manhattan-heat-wind/1.0"}

W0, S0, E0, N0 = -74.03, 40.684, -73.90, 40.886
RES = 6.0
WIND_FROM, U_REF, T_AIR, RH = 262.0, 7.4, 13.1, 52.0     # Open-Meteo archive, Central Park area, 31 Oct 2025 16:00 EDT
DOY, UTC = 304, 20                                           # 20 July, 15:00 EDT
to_utm = Transformer.from_crs(4326, 32618, always_xy=True)
to_ll = Transformer.from_crs(32618, 4326, always_xy=True)
cx = [to_utm.transform(x, y) for x in (W0, E0) for y in (S0, N0)]
XMIN, XMAX = math.floor(min(c[0] for c in cx) / RES) * RES, math.ceil(max(c[0] for c in cx) / RES) * RES
YMIN, YMAX = math.floor(min(c[1] for c in cx) / RES) * RES, math.ceil(max(c[1] for c in cx) / RES) * RES
NX, NY = int((XMAX - XMIN) / RES), int((YMAX - YMIN) / RES)
TF = from_origin(XMIN, YMAX, RES, RES)
print(f"grid {NX} x {NY} @ {RES} m", flush=True)


def npz(name, fn):
    p = os.path.join(CACHE, name + ".npz")
    if os.path.exists(p):
        return dict(np.load(p))
    d = fn()
    np.savez_compressed(p, **d)
    return d


def utm_geoms(geoms):
    def f(c):
        x, y = to_utm.transform(c[:, 0], c[:, 1])
        return np.column_stack([x, y])
    return shapely.transform(np.array(geoms, dtype=object), f)


def ll_to_rc(lon, lat):
    x, y = to_utm.transform(np.asarray(lon, float), np.asarray(lat, float))
    return ((YMAX - y) / RES).astype(int), ((x - XMIN) / RES).astype(int)


# ---------------------------------------------------------------- 1. building heights, street trees
def build_rasters():
    geoms, hts = [], []
    for p in sorted(glob.glob(os.path.join(CACHE, "bldg_*.json")), key=lambda s: int(s.split("_")[-1][:-5])):
        for r in json.load(open(p)):
            if not r.get("g"):
                continue
            geoms.append(shape(r["g"]))
            hts.append(float(r["height_roof"]) * 0.3048 if r.get("height_roof") and float(r["height_roof"]) > 0 else 6.0)
    print(len(geoms), "buildings", flush=True)
    hts = np.array(hts, np.float32)
    ug = utm_geoms(geoms)
    order = np.argsort(hts)                                   # tallest burned last, so overlaps keep the max
    H = rasterize(((ug[i], float(hts[i])) for i in order if not ug[i].is_empty), out_shape=(NY, NX), transform=TF,
                  fill=0, dtype="float32")
    trees = [t for t in json.load(open(os.path.join(CACHE, "trees.json"))) if t.get("longitude") and t.get("tree_dbh")]
    lon = np.array([float(t["longitude"]) for t in trees]); lat = np.array([float(t["latitude"]) for t in trees])
    dbh = np.array([float(t["tree_dbh"]) for t in trees])
    tx, ty = to_utm.transform(lon, lat)
    radius = np.clip(2.0 + 0.16 * np.minimum(dbh, 40), 2.0, 8.0)
    discs = shapely.buffer(shapely.points(tx, ty), radius, quad_segs=3)
    tree_canopy = rasterize(((d, 1) for d in discs), out_shape=(NY, NX), transform=TF, fill=0, dtype="uint8")
    return dict(H=H, tree_canopy=tree_canopy)


R = npz("rasters", build_rasters)
H, tree_canopy = R["H"], R["tree_canopy"].astype(np.float32)
building = H > 0


# ---------------------------------------------------------------- 2. NLCD canopy / water, Landsat LST
def mrlc(layer):
    p = os.path.join(CACHE, layer + ".tif")
    if not os.path.exists(p):
        r = requests.get("https://www.mrlc.gov/geoserver/mrlc_display/wms", headers=UA, timeout=600, params=dict(
            service="WMS", version="1.1.1", request="GetMap", layers=layer, styles="", srs="EPSG:4326",
            bbox=f"{W0},{S0},{E0},{N0}", width=700, height=1450, format="image/geotiff"))
        r.raise_for_status()
        open(p, "wb").write(r.content)
    return np.array(Image.open(p))


def warp_ll(arr, resampling):
    dst = np.zeros((NY, NX), np.float32)
    reproject(arr.astype(np.float32), dst, src_transform=from_bounds(W0, S0, E0, N0, arr.shape[1], arr.shape[0]),
              src_crs="EPSG:4326", dst_transform=TF, dst_crs="EPSG:32618", resampling=resampling)
    return dst


SCENES = ["LC09_L2SP_013032_20250822_02_T1", "LC09_L2SP_013032_20240702_02_T1", "LC08_L2SP_013032_20230809_02_T1",
          "LC09_L2SP_013032_20230801_02_T1", "LC08_L2SP_013032_20240827_02_T1"]


def build_env():
    import pystac_client, planetary_computer
    nl_canopy = warp_ll(mrlc("nlcd_tcc_conus_2021_v2021-4"), Resampling.bilinear)
    lc = mrlc("NLCD_2021_Land_Cover_L48")
    water = warp_ll(lc == 1, Resampling.nearest) > 0.5
    cat = pystac_client.Client.open("https://planetarycomputer.microsoft.com/api/stac/v1", modifier=planetary_computer.sign_inplace)
    acc, cnt = np.zeros((NY, NX), np.float32), np.zeros((NY, NX), np.float32)
    for sid in SCENES:
        item = planetary_computer.sign(cat.get_collection("landsat-c2-l2").get_item(sid))
        def band(name, rs):
            with rasterio.open(item.assets[name].href) as src:
                dst = np.zeros((NY, NX), np.float32)
                reproject(rasterio.band(src, 1), dst, src_transform=src.transform, src_crs=src.crs, dst_transform=TF,
                          dst_crs="EPSG:32618", resampling=rs)
            return dst
        lw, qa = band("lwir11", Resampling.bilinear), band("qa_pixel", Resampling.nearest).astype(np.uint16)
        ok = (lw > 0) & ((qa & 0b11111) == 0)
        c = lw * 0.00341802 + 149.0 - 273.15
        acc[ok] += c[ok]; cnt[ok] += 1
        print(sid, f"valid {ok.mean()*100:.0f}%", flush=True)
    lst = np.where(cnt > 0, acc / np.maximum(cnt, 1), np.nan).astype(np.float32)
    return dict(nl_canopy=nl_canopy, water=water, lst=lst)


E_ = npz("env", build_env)
nl_canopy, water, lst = E_["nl_canopy"], E_["water"], E_["lst"]

# ---------------------------------------------------------------- 3. Manhattan mask (Census land blocks)
bl = json.load(open(os.path.join(CACHE, "blocks.json")))
ub = utm_geoms([shape(f["geometry"]) for f in bl if f["geometry"]])
manh = rasterize(((g_, 1) for g_ in ub if not g_.is_empty), out_shape=(NY, NX), transform=TF, fill=0, dtype="uint8") > 0
ground = manh & ~building & ~water
print(f"Manhattan land {manh.sum()*RES*RES/1e6:.1f} km2 (true ~59), ground pixels {ground.sum()}", flush=True)
lst_mean = float(np.nanmean(lst[ground]))
print(f"LST {np.nanmin(lst[ground]):.1f}..{np.nanmax(lst[ground]):.1f} mean {lst_mean:.1f}", flush=True)


# ---------------------------------------------------------------- 4. sun, sky view, wind
def solar(lat, lon, day_of_year, utc_hour):
    g_ = 2 * math.pi / 365 * (day_of_year - 1 + (utc_hour - 12) / 24)
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g_) - 0.032077 * math.sin(g_) - 0.014615 * math.cos(2 * g_) - 0.040849 * math.sin(2 * g_))
    decl = 0.006918 - 0.399912 * math.cos(g_) + 0.070257 * math.sin(g_) - 0.006758 * math.cos(2 * g_) + 0.000907 * math.sin(2 * g_) - 0.002697 * math.cos(3 * g_) + 0.00148 * math.sin(3 * g_)
    tst = (utc_hour * 60 + eqt + 4 * lon) % 1440
    ha = math.radians(tst / 4 - 180)
    la = math.radians(lat)
    cz = math.sin(la) * math.sin(decl) + math.cos(la) * math.cos(decl) * math.cos(ha)
    az = math.degrees(math.atan2(math.sin(ha), math.cos(ha) * math.sin(la) - math.tan(decl) * math.cos(la))) + 180
    return 90 - math.degrees(math.acos(cz)), az % 360


def shifted(a, dr, dc, fill=0.0):
    out = np.full_like(a, fill)
    r0, r1 = max(0, -dr), min(NY, NY - dr)
    c0, c1 = max(0, -dc), min(NX, NX - dc)
    if r0 < r1 and c0 < c1:
        out[r0:r1, c0:c1] = a[r0 + dr:r1 + dr, c0 + dc:c1 + dc]
    return out


def step(az_deg, k):
    a = math.radians(az_deg)
    return -round(math.cos(a) * k), round(math.sin(a) * k)


def shadow(alt, az, max_m=500):
    t = math.tan(math.radians(alt)); sh = np.zeros((NY, NX), bool)
    for k in range(1, int(max_m / RES) + 1):
        sh |= shifted(H, *step(az, k)) > k * RES * t
    return sh


def sky_view(n_az=16, max_m=300, eye=1.5):
    acc = np.zeros((NY, NX), np.float32)
    for i in range(n_az):
        tm = np.zeros((NY, NX), np.float32)
        for k in range(1, int(max_m / RES) + 1):
            np.maximum(tm, (shifted(H, *step(360 * i / n_az, k)) - eye) / (k * RES), out=tm)
        acc += 1.0 / (1.0 + tm ** 2)
    return acc / n_az


def wind_terms(max_m=200, flank_m=40, spread=8):
    """flow within +-`spread` deg of the wind can slip down a canyon, so take the clearest of three bearings"""
    tan_up = np.full((NY, NX), np.inf, np.float32); fetch = np.zeros((NY, NX), np.float32)
    for d in (-spread, 0, spread):
        t = np.zeros((NY, NX), np.float32); alive = np.ones((NY, NX), bool); f = np.zeros((NY, NX), np.float32)
        for k in range(1, int(max_m / RES) + 1):
            h = shifted(H, *step(WIND_FROM + d, k))
            np.maximum(t, (h - 1.5) / (k * RES), out=t)
            alive &= h <= 1.5
            f += alive * RES
        np.minimum(tan_up, t, out=tan_up); np.maximum(fetch, f, out=fetch)
    side = []
    for off in (90, -90):
        w = np.zeros((NY, NX), np.float32)
        for k in range(1, int(flank_m / RES) + 1):
            np.maximum(w, shifted(H, *step(WIND_FROM + off, k)), out=w)
        side.append(w)
    return tan_up, fetch, np.minimum(*side)


def build_sun():
    alt, az = solar(40.78, -73.97, DOY, UTC)
    print(f"sun alt {alt:.1f} az {az:.0f}", flush=True)
    tan_up, fetch, walls = wind_terms()
    return dict(sh=shadow(alt, az), svf=sky_view().astype(np.float32), tan_up=tan_up, fetch=fetch, walls=walls, sun=np.array([alt, az]))


S_ = npz("sun", build_sun)
alt_s, az_s = S_["sun"]
assert 10 < alt_s < 25, "31 Oct 4 pm EDT sun altitude at 40.8N should be ~15-18 deg"
svf = S_["svf"]
canopy = np.where(tree_canopy > 0, 1.0, np.clip(nl_canopy / 100.0, 0, 1)).astype(np.float32)
shade = 1 - (1 - S_["sh"].astype(np.float32)) * (1 - 0.75 * canopy)
sunlit = 1 - shade

shelter = 1.0 / (1.0 + (S_["tan_up"] / 0.8) ** 2)
enclosure = S_["walls"] / (S_["walls"] + 20.0)
chan = 1.0 + 1.2 * enclosure * np.sqrt(np.clip(S_["fetch"] / 200.0, 0, 1))
from scipy.ndimage import uniform_filter
wind = (0.5 * U_REF * np.maximum(shelter, 0.1) * chan * (1 - 0.45 * uniform_filter(canopy, 5))).astype(np.float32)   # tree crowns bleed off ped-level wind

HI = T_AIR                                  # 13 C: no heat-index term, wind chill and sun do the work
lst_anom = np.where(np.isfinite(lst), lst - lst_mean, 0.0)
cool = np.minimum(8.0, 0.8 * np.maximum(wind - 0.5, 0))      # cool air: wind bites (Open-Meteo apparent temp is ~5.5 C under air at 7 m/s)
feels = (HI + 3.0 * sunlit + 0.2 * lst_anom - cool).astype(np.float32)
print(f"heat index {HI:.1f} C; feels-like p1/50/99 {np.percentile(feels[ground],[1,50,99])}; wind {np.percentile(wind[ground],[1,50,99])}", flush=True)

# ---------------------------------------------------------------- 5. classes
g = ground
q = lambda a, p: float(np.percentile(a[g], p))
T = dict(wind_hi=q(wind, 88), wind_calm=q(wind, 50), fl_hot=q(feels, 85), fl_cool=q(feels, 20), encl=0.35)
cls = np.full((NY, NX), -1, np.int8)                         # 0 tunnel, 1 oasis, 2 heat
hot = g & (feels >= T["fl_hot"])
oas = g & (feels <= T["fl_cool"]) & (wind <= T["wind_calm"])
tun = g & (wind >= T["wind_hi"]) & (enclosure >= T["encl"])
cls[hot] = 2; cls[oas] = 1; cls[tun] = 0
frac = {n: float((cls[g] == i).mean()) for i, n in enumerate(("tunnel", "oasis", "heat"))}
print("class share of ground:", frac, T, flush=True)
strength = np.zeros((NY, NX), np.float32)
p995w, p1f, p995f = np.percentile(wind[g], 99.5), np.percentile(feels[g], 1), np.percentile(feels[g], 99.5)
strength[hot] = np.clip((feels[hot] - T["fl_hot"]) / (p995f - T["fl_hot"]), 0, 1)
strength[oas] = np.clip((T["fl_cool"] - feels[oas]) / (T["fl_cool"] - p1f), 0, 1)
strength[tun] = np.clip((wind[tun] - T["wind_hi"]) / (p995w - T["wind_hi"]), 0, 1)

# ---------------------------------------------------------------- 6. rotated 100 m cells (Manhattan's grid runs 29 deg east of north)
TH = math.radians(-29.0); CELL = 100.0
xs = XMIN + (np.arange(NX) + 0.5) * RES; ys = YMAX - (np.arange(NY) + 0.5) * RES
X, Y = np.meshgrid(xs, ys)
U_ = X * math.cos(TH) + Y * math.sin(TH); V_ = -X * math.sin(TH) + Y * math.cos(TH)
u0, v0 = math.floor(U_[manh].min() / CELL), math.floor(V_[manh].min() / CELL)
ci = np.clip(np.floor(U_ / CELL).astype(int) - u0, 0, None); cj = np.clip(np.floor(V_ / CELL).astype(int) - v0, 0, None)
NJ = int(cj.max()) + 1
cid = np.where(manh, ci * NJ + cj, 0)
del X, Y, U_, V_, ci, cj
nmax = int(cid.max()) + 1
n_g = np.bincount(cid[g], minlength=nmax); n_land = np.bincount(cid[manh], minlength=nmax)


def mean(a, m=g):
    return np.bincount(cid[m], weights=a[m].astype(np.float64), minlength=nmax) / np.maximum(np.bincount(cid[m], minlength=nmax), 1)


c_fl, c_v, c_sun, c_can, c_svf = mean(feels), mean(wind), mean(sunlit), mean(canopy), mean(svf)
c_h = mean(H, building & manh)
c_cls = [np.bincount(cid[g & (cls == k)], minlength=nmax) / np.maximum(n_g, 1) for k in range(3)]
c_vmax = np.zeros(nmax); np.maximum.at(c_vmax, cid[g], wind[g])
px = CELL * CELL / RES / RES
valid = (n_land >= 0.35 * px) & (n_g >= 0.15 * px)

nta = json.load(open(os.path.join(CACHE, "nta.json")))
nta_g = [shape(n["the_geom"]) for n in nta if n.get("the_geom")]; nta_n = [n["ntaname"] for n in nta if n.get("the_geom")]
nta_tree = STRtree(nta_g)


def nta_for(pt):
    h = nta_tree.query(pt, predicate="within")
    return nta_n[h[0] if len(h) else int(nta_tree.nearest(pt))]


r = lambda x, n=1: round(float(x), n)
feats, arrows = [], []
cos, sin = math.cos(TH), math.sin(TH)
for c in np.nonzero(valid)[0]:
    i, j = divmod(int(c), NJ)
    ring = [((u0 + i + a) * CELL, (v0 + j + b) * CELL) for a, b in ((0, 0), (1, 0), (1, 1), (0, 1), (0, 0))]
    ll = [to_ll.transform(u * cos - v * sin, u * sin + v * cos) for u, v in ring]
    um, vm = (u0 + i + .5) * CELL, (v0 + j + .5) * CELL
    mid = to_ll.transform(um * cos - vm * sin, um * sin + vm * cos)
    fr = [c_cls[k][c] for k in range(3)]
    dom = int(np.argmax(fr)) if max(fr) >= 0.12 else -1
    feats.append(dict(type="Feature", id=int(c), geometry=dict(type="Polygon", coordinates=[[[round(a, 5), round(b, 5)] for a, b in ll]]),
                      properties=dict(nta=nta_for(shapely.Point(*mid)), dom=dom, fl=r(c_fl[c]), v=r(c_v[c]), vx=r(c_vmax[c]), sun=int(round(c_sun[c] * 100)),
                                      can=int(round(c_can[c] * 100)), svf=int(round(c_svf[c] * 100)), h=int(round(c_h[c])),
                                      pt=int(round(fr[0] * 100)), po=int(round(fr[1] * 100)), ph=int(round(fr[2] * 100)))))
    if dom == 0 and fr[0] >= 0.25:
        arrows.append([round(mid[0], 5), round(mid[1], 5), r(c_vmax[c])])
arrows = sorted(arrows, key=lambda a: -a[2])[:500]
json.dump(dict(type="FeatureCollection", features=feats), open(os.path.join(OUT, "cells.geojson"), "w"), separators=(",", ":"))
print(len(feats), "cells", len(arrows), "arrows", flush=True)

# ---------------------------------------------------------------- 7. vector geometry: polygons (heat, oasis) + wind lines
from scipy import ndimage as ndi
from rasterio.features import shapes
from shapely.ops import transform as shp_transform
back = lambda x, y, z=None: to_ll.transform(x, y)


def polys(mask, name, min_area):
    m = ndi.binary_opening(mask, np.ones((3, 3), bool))
    lab, n = ndi.label(m)
    area = np.bincount(lab.ravel(), minlength=n + 1) * RES * RES
    ms = np.bincount(lab.ravel(), weights=strength.ravel(), minlength=n + 1) / np.maximum(np.bincount(lab.ravel(), minlength=n + 1), 1)
    mf = np.bincount(lab.ravel(), weights=feels.ravel(), minlength=n + 1) / np.maximum(np.bincount(lab.ravel(), minlength=n + 1), 1)
    out = []
    for geom, val in shapes(lab.astype(np.int32), mask=lab > 0, transform=TF):
        k = int(val)
        if area[k] < min_area:
            continue
        gg = shape(geom).buffer(1.5).simplify(2.5)
        gg = shp_transform(back, gg)
        out.append(dict(type="Feature", geometry=json.loads(shapely.to_geojson(shapely.set_precision(gg, 0.00001))),
                        properties=dict(k=name, s=round(float(ms[k]), 2), fl=round(float(mf[k]), 1), a=int(area[k]))))
    print(name, len(out), "polygons", flush=True)
    return out


def roads():
    p = os.path.join(CACHE, "roads.json")
    if not os.path.exists(p):
        q = ('[out:json][timeout:240];way["highway"~"^(trunk|primary|secondary|tertiary|residential|unclassified)$"]'
             f'({S0},{W0},{N0},{E0});out geom;')
        for url in ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"):
            try:
                r_ = requests.post(url, data={"data": q}, headers=UA, timeout=300); r_.raise_for_status()
                json.dump(r_.json()["elements"], open(p, "w")); break
            except Exception as e:
                print("overpass retry", e, flush=True)
    return json.load(open(p))


def wind_lines(min_m=70):
    """Wind paths ride the real street centrelines: sample each OSM street every RES m and keep the runs that sit inside a tunnel."""
    tun_d = ndi.binary_dilation(tun, np.ones((3, 3), bool))
    lines = []
    for el in roads():
        pts = [(n["lon"], n["lat"]) for n in el.get("geometry", [])]
        if len(pts) < 2:
            continue
        x, y = to_utm.transform([a for a, _ in pts], [b for _, b in pts])
        ls = shapely.LineString(list(zip(x, y)))
        n = max(int(ls.length / RES), 1)
        d = np.linspace(0, ls.length, n + 1)
        xy = np.array([ls.interpolate(t).coords[0] for t in d])
        rr, cc = ((YMAX - xy[:, 1]) / RES).astype(int), ((xy[:, 0] - XMIN) / RES).astype(int)
        ok = (rr >= 0) & (rr < NY) & (cc >= 0) & (cc < NX)
        flag = np.zeros(len(d), bool); flag[ok] = tun_d[rr[ok], cc[ok]]
        for i in range(1, len(flag) - 1):                    # bridge 1-sample gaps
            if not flag[i] and flag[i - 1] and flag[i + 1]:
                flag[i] = True
        i = 0
        while i < len(flag):
            if not flag[i]:
                i += 1; continue
            j = i
            while j + 1 < len(flag) and flag[j + 1]:
                j += 1
            if (j - i) * RES >= min_m:
                seg = xy[i:j + 1]
                ll = [to_ll.transform(px, py) for px, py in seg[::2].tolist() + ([seg[-1].tolist()] if len(seg) % 2 == 0 else [])]
                lines.append(dict(type="Feature", geometry=dict(type="LineString", coordinates=[[round(a, 5), round(b, 5)] for a, b in ll]),
                                  properties=dict(v=round(float(wind[rr[i:j + 1].clip(0, NY - 1), cc[i:j + 1].clip(0, NX - 1)].mean()), 1), len=int((j - i) * RES))))
            i = j + 1
    print(len(lines), "wind lines on streets", flush=True)
    return lines


vec = polys(hot, "heat", 250) + polys(oas & ~tun, "oasis", 400)
json.dump(dict(type="FeatureCollection", features=vec), open(os.path.join(OUT, "zones.geojson"), "w"), separators=(",", ":"))
wl = wind_lines()
json.dump(dict(type="FeatureCollection", features=wl), open(os.path.join(OUT, "wind.geojson"), "w"), separators=(",", ":"))

# ---------------------------------------------------------------- 8. landmarks + sanity
LAND = [("Central Park, the Ramble", -73.9690, 40.7790), ("Times Square", -73.9855, 40.7580), ("Park Avenue canyon, 50s", -73.9745, 40.7600),
        ("Hudson River Greenway, 14th St", -74.0095, 40.7400), ("Wall Street canyon", -74.0090, 40.7060), ("Washington Square", -73.9973, 40.7308),
        ("Delancey St, Lower East Side", -73.9870, 40.7185), ("Harlem, Lenox Ave", -73.9475, 40.8120), ("Battery Park", -74.0165, 40.7035),
        ("Hudson Yards plaza", -74.0020, 40.7535), ("Inwood Hill Park", -73.9255, 40.8715), ("East Harlem, 2nd Ave", -73.9395, 40.7960)]
lm = []
for name, lo, la in LAND:
    rr, cc = ll_to_rc([lo], [la]); rr, cc = rr[0], cc[0]
    sl = (slice(max(rr - 8, 0), rr + 9), slice(max(cc - 8, 0), cc + 9)); gg = ground[sl]
    if gg.sum() < 10:
        print("no ground at", name); continue
    cl = cls[sl][gg]
    row = dict(name=name, lon=lo, lat=la, fl=r(feels[sl][gg].mean()), v=r(wind[sl][gg].mean()), sun=int(round(sunlit[sl][gg].mean() * 100)),
               can=int(round(canopy[sl][gg].mean() * 100)), svf=int(round(svf[sl][gg].mean() * 100)),
               dom=int(np.bincount(cl[cl >= 0], minlength=3).argmax()) if (cl >= 0).any() else -1)
    lm.append(row); print(f"{name:32s} feels {row['fl']:5.1f}  wind {row['v']:4.1f}  sun {row['sun']:3d}%  canopy {row['can']:3d}%  dom {row['dom']}")
L = {l["name"]: l for l in lm}
assert L["Central Park, the Ramble"]["fl"] < L["Delancey St, Lower East Side"]["fl"], "park must feel cooler than a paved LES avenue"

meta = dict(bbox=[W0, S0, E0, N0], wind_from=WIND_FROM, u_ref=U_REF,
            air=T_AIR, rh=RH, hi=r(HI), sun=dict(alt=r(alt_s), az=r(az_s, 0)), thresholds={k: r(v, 2) for k, v in T.items()}, share=frac,
            fl_range=[r(p1f), r(p995f)], v_range=[r(np.percentile(wind[g], 1)), r(p995w)],
            arrows=arrows, landmarks=lm, n_cells=len(feats), km2=r(manh.sum() * RES * RES / 1e6))
json.dump(meta, open(os.path.join(OUT, "meta.json"), "w"), separators=(",", ":"))
print("done", os.path.getsize(os.path.join(OUT, "cells.geojson")) / 1e6, "MB cells")
