"""Grindelwald voxel canopy: Meta/WRI 1 m canopy height + ESA WorldCover + Terrarium DEM -> 60 m columns (UTM 32N)."""
import os as _o, rasterio as _r; _o.environ["PROJ_DATA"]=_o.path.join(_o.path.dirname(_r.__file__),"proj_data"); _o.environ["PROJ_LIB"]=_o.environ["PROJ_DATA"]
import io, json, math, os
import numpy as np, requests, rasterio
from rasterio.vrt import WarpedVRT
from rasterio.enums import Resampling
from rasterio.warp import transform
from rasterio.transform import from_origin
from PIL import Image
from scipy.ndimage import map_coordinates, gaussian_filter

os.environ.update(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif")
CHM = "/vsicurl/https://dataforgood-fb-data.s3.amazonaws.com/forests/v1/alsgedi_global_v6_float/chm/120221211.tif"
WC = "/vsicurl/https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_N45E006_Map.tif"
LON0, LON1, LAT0, LAT1 = 7.94, 8.14, 46.545, 46.685
CELL, SUB = 60, 3  # target cell (m), CHM sub-sampling per axis
UTM = "EPSG:32632"

xs, ys = transform("EPSG:4326", UTM, [LON0, LON1, LON0, LON1], [LAT0, LAT0, LAT1, LAT1])
x0, x1 = math.floor(min(xs) / CELL) * CELL, math.ceil(max(xs) / CELL) * CELL
y0, y1 = math.floor(min(ys) / CELL) * CELL, math.ceil(max(ys) / CELL) * CELL
nc, nr = (x1 - x0) // CELL, (y1 - y0) // CELL
print("grid", nc, nr)

def warp(path, res, rs, dtype, nodata=None):
    t = from_origin(x0, y1, res, res)
    with rasterio.open(path) as src, WarpedVRT(src, crs=UTM, transform=t, width=(x1 - x0) // res,
                                               height=(y1 - y0) // res, resampling=rs, nodata=nodata) as v:
        return v.read(1, out_dtype=dtype)

h = warp(CHM, CELL // SUB, Resampling.average, "float32", nodata=-9999)
h = np.nan_to_num(h); h[h < 0] = 0
lc = warp(WC, CELL, Resampling.mode, "uint8")
print("chm", h.shape, h.max(), "lc", np.unique(lc))
b = h.reshape(nr, SUB, nc, SUB).swapaxes(1, 2).reshape(nr, nc, SUB * SUB)
tree = b >= 2
cover = tree.mean(-1)
canopy = np.where(cover > 0, (b * tree).sum(-1) / np.maximum(tree.sum(-1), 1), 0)  # mean height of tree sub-pixels
canopy = np.where(cover >= 1 / 3, canopy, 0)  # drop stray single sub-pixels

# DEM from Terrarium z12
Z = 12
cx = x0 + (np.arange(nc) + .5) * CELL; cy = y1 - (np.arange(nr) + .5) * CELL
X, Y = np.meshgrid(cx, cy)
lon, lat = transform(UTM, "EPSG:4326", X.ravel().tolist(), Y.ravel().tolist())
lon = np.array(lon).reshape(nr, nc); lat = np.array(lat).reshape(nr, nc)
n = 2 ** Z
px = (lon + 180) / 360 * n
py = (1 - np.arcsinh(np.tan(np.radians(lat))) / np.pi) / 2 * n
tx0, tx1, ty0, ty1 = int(px.min()), int(px.max()), int(py.min()), int(py.max())
dem = np.zeros(((ty1 - ty0 + 1) * 256, (tx1 - tx0 + 1) * 256), "float32")
for tx in range(tx0, tx1 + 1):
    for ty in range(ty0, ty1 + 1):
        r = requests.get(f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{Z}/{tx}/{ty}.png"); r.raise_for_status()
        a = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"), "float32")
        dem[(ty - ty0) * 256:(ty - ty0 + 1) * 256, (tx - tx0) * 256:(tx - tx0 + 1) * 256] = a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768
elev = map_coordinates(dem, [(py - ty0) * 256 - .5, (px - tx0) * 256 - .5], order=1, mode="nearest")

# hillshade (sun from NW), 0..1
sm = gaussian_filter(elev, 0.8)
gy, gx = np.gradient(sm, CELL)
slope = np.arctan(np.hypot(gx, gy)); aspect = np.arctan2(-gx, gy)  # gy: rows go south, flip
az, al = math.radians(315), math.radians(40)
shade = np.clip(np.sin(al) * np.cos(slope) + np.cos(al) * np.sin(slope) * np.cos(az - aspect), 0, 1)
slope_deg = np.degrees(slope)

out = dict(cell=CELL, n=[int(nc), int(nr)],
           lon=np.round(lon.ravel(), 5).tolist(), lat=np.round(lat.ravel(), 5).tolist(),
           elev=np.round(elev.ravel()).astype(int).tolist(), canopy=np.round(canopy.ravel(), 1).tolist(),
           cover=np.round(cover.ravel() * 100).astype(int).tolist(), cls=lc.ravel().tolist(),
           shade=np.round(shade.ravel(), 2).tolist(), slope=np.round(slope_deg.ravel()).astype(int).tolist())
json.dump(out, open("data.json", "w"), separators=(",", ":"))
print("elev", elev.min(), elev.max(), "canopy max", canopy.max(), "tree cells", (canopy > 0).sum())
