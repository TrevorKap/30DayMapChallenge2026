"""Relative elevation model: DEM minus an interpolated Nile water surface (IDW from the OSM centerline)."""
import json, math, os
import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(HERE, "data")
dem = np.load(os.path.join(D, "dem.npy"))
meta = json.load(open(os.path.join(D, "nile.json"), encoding="utf-8"))
W, S, E, N = meta["bbox"]; Z = meta["z"]

# fill Terrarium voids (a few -3344 m pixels) with the nearest valid value
bad = dem < 20
idx = ndimage.distance_transform_edt(bad, return_distances=False, return_indices=True)
dem = dem[tuple(idx)]


def px(lon, lat):
    n = 2 ** Z * 256
    f = lambda lo, la: ((lo + 180) / 360 * n, (1 - math.asinh(math.tan(math.radians(la))) / math.pi) / 2 * n)
    x0, y0 = f(W, N)
    x, y = f(lon, lat)
    return x - x0, y - y0


# densify centerline to ~1 px steps
pts = []
for line in meta["nile"]:
    xy = np.array([px(*p) for p in line])
    for a, b in zip(xy[:-1], xy[1:]):
        k = max(1, int(np.hypot(*(b - a))))
        pts.append(a + (b - a) * np.linspace(0, 1, k, endpoint=False)[:, None])
pts = np.vstack(pts)
h, w = dem.shape
pts = pts[(pts[:, 0] >= 0) & (pts[:, 0] < w - 1) & (pts[:, 1] >= 0) & (pts[:, 1] < h - 1)]
# snap to the water surface: SRTM flattens the Nile, so take the local minimum
lo = ndimage.minimum_filter(dem, size=7)
z = lo[pts[:, 1].astype(int), pts[:, 0].astype(int)]
# despike: median of each sample's 25 nearest river neighbors
_, nn = cKDTree(pts).query(pts, k=25)
z = np.median(z[nn], axis=1)
print("river samples", len(pts), "elev range", z.min(), z.max())

# IDW on a coarse grid (the water surface is smooth), then upsample
step = 6
gy, gx = np.mgrid[0:h:step, 0:w:step]
tree = cKDTree(pts)
d, i = tree.query(np.c_[gx.ravel(), gy.ravel()], k=64)
wts = 1 / np.maximum(d, 1) ** 2
surf = (z[i] * wts).sum(1) / wts.sum(1)
surf = ndimage.zoom(surf.reshape(gx.shape), (h / gx.shape[0], w / gx.shape[1]), order=1)[:h, :w]

rem = dem - surf
np.save(os.path.join(D, "rem.npy"), rem.astype(np.float32))
np.save(os.path.join(D, "dem_filled.npy"), dem)
print("rem pct", np.percentile(rem, [1, 5, 10, 20, 30, 50, 80, 99]).round(1))

# self-check: the surface should sit at the river within a few meters
assert abs(np.median(rem[pts[:, 1].astype(int), pts[:, 0].astype(int)])) < 3
