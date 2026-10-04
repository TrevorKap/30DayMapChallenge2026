"""Build the Brooklyn block-by-block microclimate dataset.

Every one of Brooklyn's ~9,700 Census blocks gets a measured/modelled microclimate fingerprint:

  shade       real sun geometry (NOAA solar position, 21 Jun 08/10/12/14/16/18 h EDT and 21 Dec noon EST)
              ray-marched across the NYC building-footprint heights on a 10 m grid, plus canopy shade from the
              2015 Street Tree Census (trunk diameter -> crown radius) and NLCD 2021 tree canopy for parks
  sky view    pedestrian-height (1.5 m) sky view factor from 16 horizon azimuths out to 300 m
  surface heat  Landsat 8/9 Collection 2 thermal band (ST_B10), mean of five clear summer daytime scenes
  habits      311 noise complaints 2022-2025 by type and hour of day: street-life, nightlife, after-dark share

then every block is assigned one of eight named microclimate types by explicit, documented rules.
Outputs -> data/blocks.geojson, data/trees.geojson, data/shade_*.png, data/meta.json
Run fetch_data.py first (cache dir passed as argv[1], default %TEMP%/bk_cache).
"""
import glob, json, math, os, sys, tempfile
import numpy as np
import rasterio
os.environ["PROJ_LIB"] = os.path.join(os.path.dirname(rasterio.__file__), "proj_data")
import shapely
from shapely.geometry import shape, mapping, Point
from shapely.strtree import STRtree
import requests
from PIL import Image
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import from_origin
from rasterio.warp import reproject, Resampling
from rasterio.transform import from_bounds

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(tempfile.gettempdir(), "bk_cache")
OUT = os.path.join(HERE, "data")
os.makedirs(OUT, exist_ok=True)
Image.MAX_IMAGE_PIXELS = None
UA = {"User-Agent": "30DayMappingChallenge-brooklyn-microclimate/1.0"}

W0, S0, E0, N0 = -74.045, 40.565, -73.833, 40.742          # Brooklyn extent, lon/lat
RES = 10.0                                                  # metres per cell
to_utm = Transformer.from_crs(4326, 32618, always_xy=True)
to_ll = Transformer.from_crs(32618, 4326, always_xy=True)
cx = [to_utm.transform(x, y) for x in (W0, E0) for y in (S0, N0)]
XMIN, XMAX = math.floor(min(c[0] for c in cx) / RES) * RES, math.ceil(max(c[0] for c in cx) / RES) * RES
YMIN, YMAX = math.floor(min(c[1] for c in cx) / RES) * RES, math.ceil(max(c[1] for c in cx) / RES) * RES
NX, NY = int((XMAX - XMIN) / RES), int((YMAX - YMIN) / RES)
TF = from_origin(XMIN, YMAX, RES, RES)
print(f"grid {NX} x {NY} @ {RES} m")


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


# ---------------------------------------------------------------- 1. building heights, canopy, trees
def build_rasters():
    H = np.zeros((NY, NX), np.float32)
    geoms, hts = [], []
    for p in sorted(glob.glob(os.path.join(CACHE, "bldg_*.json")), key=lambda s: int(s.split("_")[-1][:-5])):
        for r in json.load(open(p)):
            if not r.get("g"):
                continue
            geoms.append(shape(r["g"]))
            hts.append(float(r["height_roof"]) * 0.3048 if r.get("height_roof") and float(r["height_roof"]) > 0 else 6.0)
    print(len(geoms), "buildings")
    hts = np.array(hts, np.float32)
    ug = utm_geoms(geoms)
    order = np.argsort(hts)                                   # tallest burned last, so overlaps keep the max
    H = rasterize(((ug[i], float(hts[i])) for i in order if not ug[i].is_empty), out_shape=(NY, NX), transform=TF,
                  fill=0, dtype="float32")

    trees = json.load(open(os.path.join(CACHE, "trees.json")))
    lon = np.array([float(t["longitude"]) for t in trees if t.get("longitude")])
    lat = np.array([float(t["latitude"]) for t in trees if t.get("latitude")])
    dbh = np.array([float(t["tree_dbh"]) for t, ok in zip(trees, [bool(t.get("longitude")) for t in trees]) if ok])
    tx, ty = to_utm.transform(lon, lat)
    radius = np.clip(2.0 + 0.16 * np.minimum(dbh, 40), 2.0, 8.0)   # crown radius, m: ~4 m for a 12 in street tree
    discs = shapely.buffer(shapely.points(tx, ty), radius, quad_segs=3)
    tree_canopy = rasterize(((d, 1) for d in discs), out_shape=(NY, NX), transform=TF, fill=0, dtype="uint8")
    return dict(H=H, tree_canopy=tree_canopy, lon=lon, lat=lat, dbh=dbh)


R = npz("rasters", build_rasters)
H, tree_canopy = R["H"], R["tree_canopy"].astype(np.float32)
t_lon, t_lat, t_dbh = R["lon"], R["lat"], R["dbh"]
building = H > 0


# ---------------------------------------------------------------- 2. NLCD canopy / impervious / water, Landsat LST
def mrlc(layer):
    p = os.path.join(CACHE, layer + ".tif")
    if not os.path.exists(p):
        r = requests.get("https://www.mrlc.gov/geoserver/mrlc_display/wms", headers=UA, timeout=600, params=dict(
            service="WMS", version="1.1.1", request="GetMap", layers=layer, styles="", srs="EPSG:4326",
            bbox=f"{W0},{S0},{E0},{N0}", width=750, height=630, format="image/geotiff"))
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
    nl_imperv = warp_ll(mrlc("NLCD_2021_Impervious_L48"), Resampling.bilinear)
    lc = mrlc("NLCD_2021_Land_Cover_L48")
    print("land cover values:", np.unique(lc)[:20])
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
    return dict(nl_canopy=nl_canopy, nl_imperv=nl_imperv, water=water, lst=lst)


E_ = npz("env", build_env)
nl_canopy, nl_imperv, water, lst = E_["nl_canopy"], E_["nl_imperv"], E_["water"], E_["lst"]
print(f"LST {np.nanmin(lst):.1f}..{np.nanmax(lst):.1f} C mean {np.nanmean(lst):.1f}; water {water.mean()*100:.0f}%")


# ---------------------------------------------------------------- 3. sun geometry, shadows, sky view
def solar(lat, lon, day_of_year, utc_hour):
    """NOAA low-precision solar position -> (altitude, azimuth) in degrees, azimuth clockwise from north."""
    g = 2 * math.pi / 365 * (day_of_year - 1 + (utc_hour - 12) / 24)
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = 0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g)
    tst = (utc_hour * 60 + eqt + 4 * lon) % 1440
    ha = math.radians(tst / 4 - 180)
    la = math.radians(lat)
    cz = math.sin(la) * math.sin(decl) + math.cos(la) * math.cos(decl) * math.cos(ha)
    zen = math.acos(cz)
    az = math.degrees(math.atan2(math.sin(ha), math.cos(ha) * math.sin(la) - math.tan(decl) * math.cos(la))) + 180
    return 90 - math.degrees(zen), az % 360


def shifted(a, dr, dc, fill=0.0):
    """out[r, c] = a[r+dr, c+dc], `fill` outside the grid."""
    out = np.full_like(a, fill)
    r0, r1 = max(0, -dr), min(NY, NY - dr)
    c0, c1 = max(0, -dc), min(NX, NX - dc)
    if r0 < r1 and c0 < c1:
        out[r0:r1, c0:c1] = a[r0 + dr:r1 + dr, c0 + dc:c1 + dc]
    return out


def shadow(alt, az, max_m=400):
    """bool grid: ground in the shadow of a building, by marching toward the sun (rows run south)."""
    t = math.tan(math.radians(alt))
    ux, uy = math.sin(math.radians(az)), math.cos(math.radians(az))
    sh = np.zeros((NY, NX), bool)
    for k in range(1, int(max_m / RES) + 1):
        dr, dc = -round(uy * k), round(ux * k)
        sh |= shifted(H, dr, dc) > k * RES * math.hypot(ux, uy) * t
    return sh


def sky_view(n_az=16, max_m=300, eye=1.5):
    tan_max = np.zeros((n_az, NY, NX), np.float32)
    for i in range(n_az):
        a = 2 * math.pi * i / n_az
        ux, uy = math.sin(a), math.cos(a)
        for k in range(1, int(max_m / RES) + 1):
            dr, dc = -round(uy * k), round(ux * k)
            d = k * RES
            np.maximum(tan_max[i], (shifted(H, dr, dc) - eye) / d, out=tan_max[i])
    return (1.0 / (1.0 + tan_max ** 2)).mean(axis=0)           # cos^2(horizon angle), averaged over azimuths


TIMES = [("h08", "21 Jun 08:00", 172, 8 + 4, "sum"), ("h10", "21 Jun 10:00", 172, 10 + 4, "sum"), ("h12", "21 Jun 12:00", 172, 12 + 4, "sum"),
         ("h14", "21 Jun 14:00", 172, 14 + 4, "sum"), ("h16", "21 Jun 16:00", 172, 16 + 4, "sum"), ("h18", "21 Jun 18:00", 172, 18 + 4, "sum"),
         ("w12", "21 Dec 12:00", 355, 12 + 5, "win")]


def build_sun():
    d = {}
    for key, _, doy, utc, season in TIMES:
        alt, az = solar(40.65, -73.95, doy, utc)
        print(f"{key}: sun alt {alt:.1f} az {az:.0f}", flush=True)
        d[key] = shadow(alt, az)
        d[key + "_alt"] = np.array([alt, az])
    d["svf"] = sky_view().astype(np.float32)
    return d


S_ = npz("sun", build_sun)
svf = S_["svf"]
print("SVF mean (open ground)", float(svf[~building & ~water].mean()))
alt12, _ = S_["h12_alt"]
assert 72 < solar(40.65, -73.95, 172, 17)[0] < 74.5, "June solstice solar-noon altitude at 40.65N should be ~72.8 deg"
assert S_["w12_alt"][0] < 28, "December noon sun should be ~26 deg"

canopy = np.where(tree_canopy > 0, 1.0, np.clip(nl_canopy / 100.0, 0, 1)).astype(np.float32)
ground = ~building & ~water
shade = {}
for key, _, _, _, season in TIMES:
    b = S_[key].astype(np.float32)
    shade[key] = b if season == "win" else 1 - (1 - b) * (1 - 0.75 * canopy)    # leaf-on only in summer; canopy blocks ~75 %

# ---------------------------------------------------------------- 4. blocks, zonal stats
bl = json.load(open(os.path.join(CACHE, "blocks.json")))
nta = json.load(open(os.path.join(CACHE, "nta.json")))
nta_geoms = [shape(n["the_geom"]) for n in nta if n.get("the_geom")]
nta_names = [n["ntaname"] for n in nta if n.get("the_geom")]
nta_tree = STRtree(nta_geoms)

blocks = []
for f in bl:
    g = shape(f["geometry"])
    if g.is_empty:
        continue
    blocks.append(dict(geom=g, p=f["properties"]))
print(len(blocks), "blocks")
ug = utm_geoms([b["geom"] for b in blocks])
B = len(blocks)
idx = rasterize(((ug[i], i + 1) for i in range(B)), out_shape=(NY, NX), transform=TF, fill=0, dtype="int32")


def zonal(vals, mask):
    m = mask & (idx > 0) & np.isfinite(vals)
    s = np.bincount(idx[m], weights=vals[m].astype(np.float64), minlength=B + 1)
    n = np.bincount(idx[m], minlength=B + 1)
    return np.where(n > 0, s / np.maximum(n, 1), np.nan)[1:], n[1:]


m_shade = {k: zonal(shade[k], ground)[0] for k in shade}
m_svf = zonal(svf, ground)[0]
m_canopy = zonal(canopy, ground)[0]
m_lst = zonal(lst, ~water)[0]
m_imperv = zonal(nl_imperv, ~water)[0]
m_height, n_bpx = zonal(H, building)
m_cover = np.bincount(idx[building & (idx > 0)], minlength=B + 1)[1:] / np.maximum(np.bincount(idx[(idx > 0) & ~water], minlength=B + 1)[1:], 1)
land_px = np.bincount(idx[(idx > 0) & ~water], minlength=B + 1)[1:]
m_height = np.where(n_bpx > 0, m_height, 0.0)

# street trees per block
tr, tc = ll_to_rc(t_lon, t_lat)
ok = (tr >= 0) & (tr < NY) & (tc >= 0) & (tc < NX)
tb = idx[tr[ok], tc[ok]]
m_ntrees = np.bincount(tb[tb > 0], minlength=B + 1)[1:]
m_dbh = np.bincount(tb[tb > 0], weights=t_dbh[ok][tb > 0], minlength=B + 1)[1:] / np.maximum(m_ntrees, 1)

# 311 noise: street/park = people outdoors, commercial = nightlife, residential = behind doors
noise = json.load(open(os.path.join(CACHE, "noise.json")))
nlat = np.array([float(r["latitude"]) for r in noise]); nlon = np.array([float(r["longitude"]) for r in noise])
nhh = np.array([int(r["hh"]) for r in noise]); ntype = np.array([r["complaint_type"] for r in noise])
nr, nc = ll_to_rc(nlon, nlat)
nok = (nr >= 0) & (nr < NY) & (nc >= 0) & (nc < NX)
nb = np.zeros(len(noise), int); nb[nok] = idx[nr[nok], nc[nok]]
grp = np.full(len(noise), "other", object)
grp[np.isin(ntype, ["Noise - Street/Sidewalk", "Noise - Park"])] = "street"
grp[ntype == "Noise - Commercial"] = "night"
grp[ntype == "Noise - Residential"] = "home"
hrs = np.zeros((B + 1, 24), np.int32)
np.add.at(hrs, (nb[nb > 0], nhh[nb > 0]), 1)
cnt = {g: np.bincount(nb[(nb > 0) & (grp == g)], minlength=B + 1)[1:] for g in ("street", "night", "home", "other")}
total_noise = sum(cnt.values())
hrs = hrs[1:]
after_dark = hrs[:, [22, 23, 0, 1, 2, 3, 4]].sum(1)
city_ad = after_dark.sum() / max(hrs.sum(), 1)
m_afterdark = (after_dark + 8 * city_ad) / (total_noise + 8)              # shrunk toward the Brooklyn mean: tiny blocks stay honest
ha_land = land_px * RES * RES / 1e4
m_street = cnt["street"] / np.maximum(ha_land, 0.5) / 4                    # complaints / ha / yr
m_night = cnt["night"] / np.maximum(ha_land, 0.5) / 4
m_noise_ha = total_noise / np.maximum(ha_land, 0.5) / 4
city_hours = hrs.sum(0)

# ---------------------------------------------------------------- 5. classification
valid = land_px >= 12                                                       # at least ~1,200 m^2 of land
pop = np.array([b["p"].get("POP100") or 0 for b in blocks])
lst_anom = m_lst - np.nanmean(m_lst[valid])
q = lambda a, p: float(np.nanpercentile(a[valid], p))
T = dict(canopy_hi=q(m_canopy, 80), canopy_green=q(m_canopy, 93), lst_cool=q(lst_anom, 22), lst_hot=q(lst_anom, 78),
         svf_low=q(m_svf, 12), svf_high=q(m_svf, 70), imperv_hi=q(m_imperv, 75), street_hi=q(m_street, 90),
         night_hi=q(m_night, 93), height_hi=q(m_height, 93), ad_hi=q(m_afterdark, 85))
CLASSES = [  # (key, name, family, one-line character)
    ("green", "Green refuge", "cool", "Canopy closes overhead; ground runs cooler than the borough"),
    ("tunnel", "Shaded rows", "cool", "Rowhouse walls and street trees: above-median shade, ground a touch cooler"),
    ("breeze", "Waterfront breeze", "cool", "Open to the sky and cooler: wind has room to move"),
    ("canyon", "Tower canyon", "neutral", "Tall walls, little sky: shade by geometry, not by trees"),
    ("flats", "Asphalt flat", "hot", "Low roofs, paved yards, open sky: nothing between sun and ground"),
    ("grid", "Sun-baked grid", "hot", "Dense low-rise, thin canopy: heat held between the walls"),
    ("night", "Night block", "culture", "Commercial after-dark noise: the block that stays awake"),
    ("stoop", "Stoop weather", "culture", "Street-life complaints per hectare: the block lives outdoors"),
]
ckey = [c[0] for c in CLASSES]
cls = np.full(B, -1, int)
for i in range(B):
    if not valid[i]:
        continue
    if m_night[i] >= T["night_hi"] and m_noise_ha[i] > 0 and m_afterdark[i] >= T["ad_hi"]:
        c = "night"
    elif m_canopy[i] >= T["canopy_green"] and lst_anom[i] <= T["lst_cool"]:
        c = "green"
    elif m_height[i] >= T["height_hi"] and m_svf[i] <= T["svf_high"]:
        c = "canyon"
    elif m_canopy[i] >= T["canopy_hi"] and lst_anom[i] <= 0:
        c = "tunnel"
    elif m_svf[i] >= T["svf_high"] and lst_anom[i] <= T["lst_cool"] and m_imperv[i] < T["imperv_hi"]:
        c = "breeze"
    elif m_street[i] >= T["street_hi"]:
        c = "stoop"
    elif m_svf[i] >= T["svf_high"] and lst_anom[i] >= T["lst_hot"]:
        c = "flats"
    elif lst_anom[i] >= 0 and m_canopy[i] < T["canopy_hi"]:
        c = "grid"
    else:
        c = "tunnel" if m_canopy[i] >= np.nanmedian(m_canopy[valid]) else "grid"
    cls[i] = ckey.index(c)
print({CLASSES[k][1]: int((cls == k).sum()) for k in range(len(CLASSES))}, "unclassified", int((cls < 0).sum()))

# ---------------------------------------------------------------- 6. quantile breaks for the choropleth metrics
def qb(a, k=5):
    return [round(float(x), 3) for x in np.nanpercentile(a[valid], np.linspace(0, 100, k + 1)[1:-1])]


METRICS = {
    "lst": ("Surface heat", "°C", m_lst), "shade14": ("Summer 2 pm shade", "%", m_shade["h14"] * 100),
    "shadew": ("Winter noon shade", "%", m_shade["w12"] * 100), "svf": ("Sky view", "%", m_svf * 100),
    "canopy": ("Tree canopy", "%", m_canopy * 100), "street": ("Street-life noise", "/ha/yr", m_street),
    "night": ("Nightlife noise", "/ha/yr", m_night), "afterdark": ("After-dark share", "%", m_afterdark * 100),
}
breaks = {k: qb(v[2]) for k, v in METRICS.items()}

# ---------------------------------------------------------------- 7. outputs
def r(x, n=1):
    return None if x is None or not np.isfinite(x) else round(float(x), n)


def nta_for(g):
    p = g.representative_point()
    hit = nta_tree.query(p, predicate="within")
    if len(hit):
        return nta_names[hit[0]]
    near = nta_tree.nearest(p)
    return nta_names[int(near)]


feats = []
profile = {k: [] for k in shade if k != "w12"}
for i, b in enumerate(blocks):
    if not valid[i]:
        continue
    g = b["geom"].simplify(0.000012, preserve_topology=True)
    props = dict(id=int(i), geoid=b["p"]["GEOID"][-7:], nta=nta_for(b["geom"]), pop=int(pop[i]), ha=r(ha_land[i], 2), cls=int(cls[i]),
                 lst=r(m_lst[i]), lstd=r(lst_anom[i], 1), sh=[int(round(m_shade[k][i] * 100)) for k in ("h08", "h10", "h12", "h14", "h16", "h18")],
                 shw=int(round(m_shade["w12"][i] * 100)), svf=int(round(m_svf[i] * 100)), can=int(round(m_canopy[i] * 100)),
                 imp=r(m_imperv[i], 0), hgt=r(m_height[i], 0), cov=int(round(m_cover[i] * 100)), trees=int(m_ntrees[i]), dbh=r(m_dbh[i], 0),
                 nstreet=int(cnt["street"][i]), nnight=int(cnt["night"][i]), nhome=int(cnt["home"][i]), noth=int(cnt["other"][i]),
                 street=r(m_street[i]), night=r(m_night[i]), ad=int(round(m_afterdark[i] * 100)),
                 hr="".join(chr(48 + min(h, 74)) for h in hrs[i]))
    props["m_lst"] = props["lst"]; props["m_sh14"] = props["sh"][3]
    feats.append(dict(type="Feature", id=int(i), properties=props,
                      geometry=json.loads(shapely.to_geojson(shapely.set_precision(g, 0.00001)))))
json.dump(dict(type="FeatureCollection", features=feats), open(os.path.join(OUT, "blocks.geojson"), "w"), separators=(",", ":"))
print("blocks.geojson", os.path.getsize(os.path.join(OUT, "blocks.geojson")) / 1e6, "MB", len(feats), "features")

# trees (dbh bucketed to inches): the point layer that clusters at low zoom
tf = [dict(type="Feature", geometry=dict(type="Point", coordinates=[round(float(a), 5), round(float(b_), 5)]), properties=dict(d=int(round(d))))
      for a, b_, d in zip(t_lon, t_lat, t_dbh)]
json.dump(dict(type="FeatureCollection", features=tf), open(os.path.join(OUT, "trees.geojson"), "w"), separators=(",", ":"))

# shade overlays: warp the UTM shade grid to a Web-Mercator-aligned grid so Mapbox's image source lines up
mx0, my0 = Transformer.from_crs(4326, 3857, always_xy=True).transform(W0, S0)
mx1, my1 = Transformer.from_crs(4326, 3857, always_xy=True).transform(E0, N0)
PW = 1600; PH = int(round(PW * (my1 - my0) / (mx1 - mx0)))
TF3857 = from_bounds(mx0, my0, mx1, my1, PW, PH)
ink = np.array([21, 28, 38], np.uint8)
for key, label, *_ in TIMES:
    a = np.where(ground, shade[key], 0).astype(np.float32)
    w = np.zeros((PH, PW), np.float32)
    reproject(a, w, src_transform=TF, src_crs="EPSG:32618", dst_transform=TF3857, dst_crs="EPSG:3857", resampling=Resampling.average)
    alpha = np.clip(w * 215, 0, 215).astype(np.uint8)
    img = np.dstack([np.broadcast_to(ink, (PH, PW, 3)), alpha])
    Image.fromarray(img, "RGBA").quantize(64, method=Image.FASTOCTREE).save(os.path.join(OUT, f"shade_{key}.png"), optimize=True)

# landmarks: curated contrasts, resolved to the actual block under each point
LAND = [("Prospect Park, Long Meadow", -73.9715, 40.6615), ("7th Ave, Park Slope", -73.9795, 40.6720),
        ("Downtown Brooklyn towers", -73.9855, 40.6925), ("Domino Park waterfront", -73.9675, 40.7150),
        ("Bedford Ave, Williamsburg", -73.9570, 40.7170), ("Jefferson St, Bushwick", -73.9230, 40.7060),
        ("Red Hook industrial", -74.0095, 40.6745), ("5th Ave, Sunset Park", -74.0070, 40.6445),
        ("Coney Island boardwalk", -73.9780, 40.5740), ("Brownsville", -73.9120, 40.6620),
        ("Brooklyn Heights Promenade", -73.9965, 40.6975), ("Eastern Pkwy, Crown Heights", -73.9420, 40.6700)]
by_id = {f["properties"]["id"]: f for f in feats}
lm = []
for name, lo, la in LAND:
    rr, cc = ll_to_rc([lo], [la]); bid = int(idx[rr[0], cc[0]]) - 1
    if bid in by_id:
        p = by_id[bid]["properties"]
        lm.append(dict(name=name, lon=lo, lat=la, id=bid, cls=p["cls"], lst=p["lst"], sh14=p["sh"][3], can=p["can"], svf=p["svf"]))
        print(f"{name:28s} {CLASSES[p['cls']][1]:18s} LST {p['lst']} shade14 {p['sh'][3]} canopy {p['can']} svf {p['svf']}")

# borough-wide headline: what a canopy point buys, pavement held fixed
vm = valid & np.isfinite(m_lst) & np.isfinite(m_imperv)
X = np.column_stack([np.ones(vm.sum()), m_canopy[vm] * 100, m_imperv[vm]])
beta = np.linalg.lstsq(X, m_lst[vm], rcond=None)[0]
print(f"+10 pp canopy -> {beta[1]*10:+.2f} C, +10 pp impervious -> {beta[2]*10:+.2f} C")
# the scale of a block-to-block swing: the 5th vs 95th percentile 2 pm shade
p5, p95 = np.nanpercentile(m_shade["h14"][valid], [5, 95])

meta = dict(bbox=[W0, S0, E0, N0], image=dict(coordinates=[[W0, N0], [E0, N0], [E0, S0], [W0, S0]]),
            times=[dict(key=k, label=l, alt=r(S_[k + "_alt"][0]), az=r(S_[k + "_alt"][1], 0)) for k, l, *_ in TIMES],
            classes=[dict(key=k, name=n, family=f, blurb=d, n=int((cls == i).sum())) for i, (k, n, f, d) in enumerate(CLASSES)],
            thresholds={k: round(v, 3) for k, v in T.items()}, breaks=breaks,
            metrics={k: dict(label=v[0], unit=v[1], lo=r(np.nanmin(v[2][valid]), 2), hi=r(np.nanmax(v[2][valid]), 2)) for k, v in METRICS.items()},
            city=dict(lst=r(np.nanmean(m_lst[valid])), noise_hours=[int(x) for x in city_hours], n_blocks=len(feats), n_trees=int(len(t_lon)),
                      n_buildings=int((H > 0).sum()), n_noise=int(len(noise)), canopy_c_per_10pp=r(beta[1] * 10, 2), imperv_c_per_10pp=r(beta[2] * 10, 2),
                      shade14_p5=r(p5 * 100, 0), shade14_p95=r(p95 * 100, 0)),
            landmarks=lm, scenes=SCENES)
json.dump(meta, open(os.path.join(OUT, "meta.json"), "w"), separators=(",", ":"))

# ---- sanity: known Brooklyn geography must show up in the numbers
assert beta[1] < 0 and beta[2] > 0, "canopy should cool and pavement should heat"
L = {l["name"]: l for l in lm}
assert L["Downtown Brooklyn towers"]["svf"] < L["Coney Island boardwalk"]["svf"], "towers must see less sky than the beach"
assert L["Prospect Park, Long Meadow"]["can"] > L["Red Hook industrial"]["can"], "park canopy must beat the industrial waterfront"
assert L["Downtown Brooklyn towers"]["sh14"] > L["Coney Island boardwalk"]["sh14"], "downtown must be shadier at 2 pm than the beach"
print("sanity checks passed")
