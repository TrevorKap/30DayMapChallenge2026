"""Spilhaus (Adams WS2, oblique) ocean raster: land mask + distance-to-coast, via inverse projection."""
import json, sys, base64, numpy as np
from pyproj import Transformer
from PIL import Image, ImageDraw
from scipy.spatial import cKDTree
ROT = float(sys.argv[1]) if len(sys.argv) > 1 else 45   # final in-plane rotation, deg
N = int(sys.argv[2]) if len(sys.argv) > 2 else 1200
R_E = 6371.0088
W0 = Transformer.from_pipeline(f'+proj=pipeline +step +proj=adams_ws2 +R={R_E}')
def _v(lon, lat):
    lo_, la_ = np.radians(lon), np.radians(lat)
    return np.stack([np.cos(la_) * np.cos(lo_), np.cos(la_) * np.sin(lo_), np.sin(la_)])
_c = _v(float(sys.argv[4]) if len(sys.argv) > 4 else 49.56371678, float(sys.argv[5]) if len(sys.argv) > 5 else -66.94970198); _k = np.array([0, 0, 1.])
_z = _k - _k.dot(_c) * _c; _z /= np.linalg.norm(_z); _y = np.cross(_z, _c)
GAM = np.radians(float(sys.argv[3]) if len(sys.argv) > 3 else 0)  # roll of the oblique frame about the centre
M = np.stack([_c, np.cos(GAM) * _y + np.sin(GAM) * _z, -np.sin(GAM) * _y + np.cos(GAM) * _z])
_r = np.radians(ROT); RR = np.array([[np.cos(_r), -np.sin(_r)], [np.sin(_r), np.cos(_r)]])
def fwd(lon, lat):
    v = np.tensordot(M, _v(lon, lat), 1)
    x, y = W0.transform(np.degrees(np.arctan2(v[1], v[0])), np.degrees(np.arcsin(np.clip(v[2], -1, 1))), errcheck=False)
    return RR[0, 0] * x + RR[0, 1] * y, RR[1, 0] * x + RR[1, 1] * y
def inv(x, y):
    xx = RR[0, 0] * x + RR[1, 0] * y; yy = RR[0, 1] * x + RR[1, 1] * y
    lo_, la_ = W0.transform(xx, yy, direction='INVERSE', errcheck=False)
    v = np.tensordot(M.T, _v(lo_, la_), 1)
    return np.degrees(np.arctan2(v[1], v[0])), np.degrees(np.arcsin(np.clip(v[2], -1, 1)))
lo, la = np.meshgrid(np.linspace(-180, 180, 721), np.linspace(-90, 90, 361))
x, y = fwd(lo, la); ok = np.isfinite(x) & np.isfinite(y)
x0, x1, y0, y1 = x[ok].min(), x[ok].max(), y[ok].min(), y[ok].max()
c = ((x0 + x1) / 2, (y0 + y1) / 2); h = max(x1 - x0, y1 - y0) / 2
ext = (c[0] - h, c[0] + h, c[1] - h, c[1] + h)
print('extent', ext)
# land raster in equirect (rings unwrapped across the antimeridian and drawn at +-360 so nothing bands across the map)
topo = json.load(open('data/land.json'))
sc, tr = topo['transform']['scale'], topo['transform']['translate']
arcs = []
for a in topo['arcs']:
    px = py = 0; pts = []
    for dx, dy in a:
        px += dx; py += dy; pts.append((px * sc[0] + tr[0], py * sc[1] + tr[1]))
    arcs.append(pts)
def ring(r):
    out = []
    for i in r:
        s = arcs[i] if i >= 0 else arcs[~i][::-1]
        out += s if not out else s[1:]
    return out
geoms = topo['objects']['land']['geometries']
def raster(Wd, Hd, top, bot):
    img = Image.new('L', (Wd, Hd), 0); dr = ImageDraw.Draw(img)
    for g in geoms:
        for p in (g['arcs'] if g['type'] == 'MultiPolygon' else [g['arcs']]):
            for k, r in enumerate(p):
                a = np.array(ring(r)); lo_ = np.degrees(np.unwrap(np.radians(a[:, 0]))); la_ = a[:, 1]
                if k > 0 and np.all(np.abs(la_) > 89.9): continue   # degenerate polar "hole"
                if abs(lo_[-1] - lo_[0]) > 180:                       # ring circles a pole: close it along the pole
                    pl = -90 if la_.mean() < 0 else 90
                    lo_ = np.r_[lo_, lo_[-1], lo_[0]]; la_ = np.r_[la_, pl, pl]
                for sh in (-360, 0, 360):
                    dr.polygon(list(zip((lo_ + sh + 180) / 360 * Wd, (top - la_) / (top - bot) * Hd)), fill=255 if k == 0 else 0)
    return np.array(img) > 0
W, H = 7200, 3600
land = raster(W, H, 90, -90)
# grid in square: forward-splat every land-raster cell (PROJ's adams_ws2 inverse is unreliable)
from scipy.ndimage import binary_closing, binary_opening, distance_transform_edt
lon = np.zeros((N, N), 'float32'); lat = np.zeros((N, N), 'float32'); isl = np.zeros((N, N), bool); hit = np.zeros((N, N), bool)
def splat(land_, Wd, Hd, top, bot):
    loc = (np.arange(Wd) + .5) / Wd * 360 - 180
    for r0 in range(0, Hd, 250):
        r = np.arange(r0, min(r0 + 250, Hd)); la1 = top - (r + .5) / Hd * (top - bot)
        LO, LA = np.meshgrid(loc, la1)
        x, y = fwd(LO, LA)
        ix = np.round((x - ext[0]) / (ext[1] - ext[0]) * (N - 1)); iy = np.round((ext[3] - y) / (ext[3] - ext[2]) * (N - 1))
        ok = np.isfinite(ix) & np.isfinite(iy) & (ix >= 0) & (ix < N) & (iy >= 0) & (iy < N)
        ix = ix[ok].astype(int); iy = iy[ok].astype(int)
        lon[iy, ix] = LO[ok]; lat[iy, ix] = LA[ok]; isl[iy, ix] = land_[r0:r0 + 250][ok]; hit[iy, ix] = True
splat(land, W, H, 90, -90)
# fine pass: the Arctic corner is hugely magnified, so oversample it (0.01 deg) to avoid streaks
WH, HH = 36000, 3000
landh = raster(WH, HH, 90, 60)
splat(landh, WH, HH, 90, 60)
inside = binary_opening(binary_closing(hit, iterations=8), iterations=8)
holes = inside & ~hit
print('holes', int(holes.sum()), 'of', int(inside.sum()))
hy, hx = np.nonzero(holes)
if len(hy):   # fill holes by PROJ inverse where it round-trips, else nearest
    gx_ = ext[0] + hx / (N - 1) * (ext[1] - ext[0]); gy_ = ext[3] - hy / (N - 1) * (ext[3] - ext[2])
    lo_, la_ = inv(gx_, gy_); xb_, yb_ = fwd(lo_, la_)
    good = np.isfinite(lo_) & np.isfinite(la_) & (np.hypot(xb_ - gx_, yb_ - gy_) < 0.3 * (ext[1] - ext[0]) / N)
    print('inverse ok', int(good.sum()))
    hy, hx, lo_, la_ = hy[good], hx[good], lo_[good], la_[good]
    lon[hy, hx] = lo_; lat[hy, hx] = la_; hit[hy, hx] = True
    Hh = np.where(la_ >= 60, landh[np.clip(((90 - la_) / 30 * HH).astype(int), 0, HH - 1), np.clip(((lo_ + 180) / 360 * WH).astype(int), 0, WH - 1)],
                  land[np.clip(((90 - la_) / 180 * H).astype(int), 0, H - 1), np.clip(((lo_ + 180) / 360 * W).astype(int), 0, W - 1)])
    isl[hy, hx] = Hh
_, (ri, ci) = distance_transform_edt(~hit, return_indices=True)
lon, lat, island = lon[ri, ci], lat[ri, ci], isl[ri, ci] & inside
# coast pixels -> 3D km
from scipy.ndimage import binary_erosion
coast = land & ~binary_erosion(np.pad(land, ((0, 0), (1, 1)), 'wrap'), border_value=1)[:, 1:-1]
cy, cx = np.nonzero(coast)
def xyz(lon, lat):
    lo_, la_ = np.radians(lon), np.radians(lat)
    return 6371.0088 * np.stack([np.cos(la_) * np.cos(lo_), np.cos(la_) * np.sin(lo_), np.sin(la_)], -1)
tree = cKDTree(xyz(cx / W * 360 - 180 + 180 / W, 90 - cy / H * 180 - 90 / H))
dist = np.zeros((N, N), 'float32')
m = inside & ~island
dd, _ = tree.query(xyz(lon[m], lat[m]), workers=-1)
dist[m] = 2 * 6371.0088 * np.arcsin(np.minimum(dd / (2 * 6371.0088), 1))
edge = distance_transform_edt(inside) < 6
print('EDGE', round(float((m & edge).sum() / m.sum()) * 1000, 2))
print('max dist km', dist.max(), 'at', np.unravel_index(dist.argmax(), dist.shape))
k = np.unravel_index(dist.argmax(), dist.shape); print('lonlat', lon[k], lat[k])
# preview / ocean raster: encode distance in R,G (16 bit, 0.5 km units capped), B: 0 ocean,1 land,2 outside
code = np.clip(dist * 8, 0, 65535).astype(np.uint16)
rgb = np.zeros((N, N, 3), np.uint8); rgb[..., 0] = code >> 8; rgb[..., 1] = code & 255
rgb[..., 2] = np.where(~inside, 2, np.where(island, 1, 0))
Image.fromarray(rgb).save('data/grid.png')
prev = np.zeros((N, N, 3), np.uint8)
prev[m] = np.clip(np.stack([dist[m]*0+20, 60+dist[m]/2900*190, 120+dist[m]/2900*130], -1),0,255)
prev[island] = (90, 90, 90)
Image.fromarray(np.clip(prev,0,255).astype(np.uint8)).save("data/preview.png")
# lon/lat lookup grid (coarse) for tooltips
S = 240; si = np.linspace(0, N - 1, S).astype(int)
json.dump({'ext': ext, 'N': N, 'maxd': float(dist.max()), 'pn': [float(lon[k]), float(lat[k]), float(dist.max())],
           'lon': np.round(lon[np.ix_(si, si)], 2).tolist(), 'lat': np.round(lat[np.ix_(si, si)], 2).tolist(), 'S': S,
           'oceanfrac': float(m.sum() / inside.sum())}, open('data/meta.json', 'w'))

# ---- vector export: land outline, distance isolines, markers, labels
from contourpy import contour_generator
from scipy.ndimage import gaussian_filter
def paths(field, level, off=0):
    g = contour_generator(np.arange(field.shape[1], dtype=float) - off, np.arange(field.shape[0], dtype=float) - off, field)
    out = []
    for ln in g.lines(level):
        out.append('M' + 'L'.join(f'{a:.1f} {b:.1f}' for a, b in ln[::2 if len(ln) > 40 else 1]) + ('Z' if np.allclose(ln[0], ln[-1]) else ''))
    return ''.join(out)
landf = gaussian_filter((island | ~inside).astype('float32'), 1.0, mode='nearest')  # outside the projection counts as land so the frame disappears
land_d = paths(np.pad(landf, 3, constant_values=1.0), 0.5, off=3)
dist_s = gaussian_filter(np.where(m, dist, 0), 2)
iso = {str(l): paths(dist_s, l) for l in (250, 500, 1000, 1500, 2000, 2500)}
def px(lon, lat):
    x, y = fwd(np.array([lon]), np.array([lat]))
    return [float((x[0] - ext[0]) / (ext[1] - ext[0]) * (N - 1)), float((ext[3] - y[0]) / (ext[3] - ext[2]) * (N - 1))]
def dat(lon, lat):
    p = px(lon, lat); return round(float(dist[int(np.clip(p[1], 0, N - 1)), int(np.clip(p[0], 0, N - 1))]))
mk = [
 dict(id='gibraltar', name='Strait of Gibraltar', sub='Atlantic to Mediterranean', lon=-5.6, lat=35.95, connects='Atlantic / Mediterranean', depth='~300 m',
      note='A 14 km gap is the only natural door between the Mediterranean and the open ocean.'),
 dict(id='malacca', name='Strait of Malacca', sub='Indian to Pacific', lon=101.2, lat=2.8, connects='Indian / Pacific', depth='~25 m',
      note='Squeezes to 2.8 km at its narrowest, between Sumatra and the Malay Peninsula.'),
 dict(id='babelmandeb', name='Bab-el-Mandeb', sub='Red Sea gate', lon=43.4, lat=12.65, connects='Red Sea / Indian', depth='~150 m',
      note='The 29 km gate between Africa and Arabia, split in two by Perim Island.'),
 dict(id='hormuz', name='Strait of Hormuz', sub='Persian Gulf gate', lon=56.45, lat=26.55, connects='Persian Gulf / Indian', depth='~60 m',
      note='The 39 km mouth of the Persian Gulf, with shipping lanes only 3 km wide.'),
 dict(id='dover', name='Strait of Dover', sub='North Sea to Channel', lon=1.45, lat=51.0, connects='North Sea / Channel', depth='~35 m',
      note='33 km between England and France, one of the busiest stretches of water anywhere.'),
]
for q in mk: q['xy'] = px(q['lon'], q['lat']); q['dist'] = dat(q['lon'], q['lat'])
lab = [('PACIFIC', -150, 5, 'o'), ('ATLANTIC', -28, 4, 'o'), ('INDIAN', 78, -24, 'o'), ('SOUTHERN', -100, -68, 'o'), ('ARCTIC', -150, 82, 'o'),
       ('AFRICA', 20, 6, 'l'), ('EURASIA', 85, 52, 'l'), ('N. AMERICA', -102, 46, 'l'), ('S. AMERICA', -60, -14, 'l'), ('AUSTRALIA', 134, -25, 'l'), ('ANTARCTICA', 40, -82, 'l')]
json.dump(dict(N=N, land=land_d, iso=iso, markers=mk, labels=[dict(t=t, xy=px(a, b), k=c) for t, a, b, c in lab],
               oceanPct=round(100 * float(m.sum() / (inside.sum())), 1)), open('data/map.json', 'w'))
