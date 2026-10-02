"""Fetch a year (2017) of weekly Mediterranean surface temperature + currents and pack them for the page.

Source (public, no auth): NOAA CoastWatch ERDDAP mirror of NRL HYCOM GOFS 3.1 (GLBu0.08, expt 91.2), surface layer.
Output: data/frames.bin  (per frame: temp, u, v as uint8 grids; 0 in temp = land)  +  data/meta.json
"""
import io, json, os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import numpy as np
import requests
from scipy.ndimage import distance_transform_edt

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "data", "cache")
os.makedirs(CACHE, exist_ok=True)
ERDDAP = "https://coastwatch.pfeg.noaa.gov/erddap/griddap/nrlHycomGLBu008e912D.csvp?"
YEAR, STEP = 2017, 7
LAT_IDX = "1356:3:1580"                       # 28.48..46.40 N, stride 3 => 0.24 deg
LON_WEST, LON_EAST = "4425:3:4499", "0:3:462"  # 354..359.76 E (=-6..-0.24) then 0..36.96 E, same 0.24 stride across the seam
T_RANGE = (-2, 36)                              # temp quantisation, degC (leaves 0 free as land flag)
UV_MAX = 0.8                                    # m/s, clamp


def get(url):
    for _ in range(4):
        try:
            r = requests.get(url, timeout=180)
            r.raise_for_status()
            return r.text
        except requests.RequestException:
            pass
    raise RuntimeError(url)


def times():
    txt = get(f"{ERDDAP}time[(%d-01-01T00:00:00Z):1:(%d-12-31T00:00:00Z)]" % (YEAR, YEAR))
    ts = [datetime.strptime(l.strip(), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) for l in txt.splitlines()[1:]]
    out, d = [], datetime(YEAR, 1, 1, tzinfo=timezone.utc)
    while d.year == YEAR:
        out.append(min(ts, key=lambda t: abs(t - d)))
        d += timedelta(days=STEP)
    return out


def half(t, lon):
    key = os.path.join(CACHE, f"{t:%Y%m%d}_{lon.split(':')[0]}.csv")
    if not os.path.exists(key):
        v = ",".join(f"{n}[({t:%Y-%m-%dT%H:%M:%SZ})][(0.0)][{LAT_IDX}][{lon}]" for n in ("water_temp", "water_u", "water_v"))
        open(key, "w").write(get(ERDDAP + v))
    rows = np.genfromtxt(key, delimiter=",", skip_header=1, usecols=(2, 3, 4, 5, 6))
    lats = np.unique(rows[:, 0]); lons = np.unique(rows[:, 1])
    return lats, lons, rows[:, 2:].reshape(len(lats), len(lons), 3)


def frame(t):
    la, lo_w, w = half(t, LON_WEST)
    _, lo_e, e = half(t, LON_EAST)
    return la, np.concatenate([lo_w - 360, lo_e]), np.concatenate([w, e], axis=1)


def fill_land(a):
    """Nearest-sea fill so particles/interpolation stay sane right up to the coast; the page paints land black on top."""
    land = np.isnan(a)
    if land.all():
        return a
    idx = distance_transform_edt(land, return_distances=False, return_indices=True)
    return a[tuple(idx)]


if __name__ == "__main__":
    ts = times()
    with ThreadPoolExecutor(4) as ex:
        frames = list(ex.map(frame, ts))
    lats, lons, _ = frames[0]
    assert all(np.array_equal(f[0], lats) and np.array_equal(f[1], lons) for f in frames)
    dlat, dlon = np.diff(lats), np.diff(lons)
    print("grid", len(lats), "x", len(lons), "dlat", dlat.min(), dlat.max(), "dlon", dlon.min(), dlon.max())
    assert dlat.max() - dlat.min() < 0.01 and dlon.max() - dlon.min() < 0.01, "grid not uniform"

    sea = np.zeros(frames[0][2].shape[:2], bool)
    for f in frames:
        sea |= ~np.isnan(f[2][..., 0])
    out = bytearray()
    tmin, tmax = 99, -99
    for _, _, g in frames:
        temp = g[..., 0]
        tmin, tmax = min(tmin, np.nanmin(temp[sea])), max(tmax, np.nanmax(temp[sea]))
        q = [fill_land(g[..., k]) for k in range(3)]
        tq = np.clip((q[0] - T_RANGE[0]) / (T_RANGE[1] - T_RANGE[0]) * 254 + 1, 1, 255)
        uq, vq = (np.clip((np.nan_to_num(c) / UV_MAX * 0.5 + 0.5) * 255, 0, 255) for c in q[1:])
        for a in (tq, uq, vq):
            out += np.round(a).astype(np.uint8).tobytes()
    open(os.path.join(HERE, "data", "frames.bin"), "wb").write(out)
    meta = dict(
        lon0=float(lons[0]), lat0=float(lats[0]), dlon=float(dlon.mean()), dlat=float(dlat.mean()),
        nx=len(lons), ny=len(lats), t_range=T_RANGE, uv_max=UV_MAX,
        dates=[t.strftime("%Y-%m-%d") for t in ts],
        sea_temp_min=round(float(tmin), 1), sea_temp_max=round(float(tmax), 1),
    )
    json.dump(meta, open(os.path.join(HERE, "data", "meta.json"), "w"))
    print(meta["dates"][0], meta["dates"][-1], len(ts), "frames,", len(out) / 1e6, "MB; temp", tmin, tmax)
