"""Street-level surface for the click-to-see mode (central London, ~4 m cells on a Web Mercator grid).
  python build_street.py fetch   # 2 m EA LiDAR DSM tiles -> cache (~4 min)
  python build_street.py build   # -> data/street_ndsm.png (height above ground, 1.25 m steps), data/street_dtm.png, data/street.json
Needs build_viewshed.py's 20 m DTM tile cache (run its `fetch` first). Env: VS_CACHE as there.
"""
import json, math, os, sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np, requests, io
from PIL import Image
from pyproj import Transformer
from scipy.ndimage import map_coordinates
import build_viewshed as v

SE0, SE1, SN0, SN1, T = 524000, 540000, 174000, 188000, 2000  # BNG block covered by fetched tiles
CELL = 6.4                                                      # Web Mercator metres per cell (~3.98 m on the ground at 51.5N)
CENTER, HALF_KM = (-0.09, 51.505), (7.0, 5.5)                   # lon/lat centre, ground half-extent E-W / N-S in km
QH, DTM_STEP = 1.25, 10                                         # nDSM quantisation (m per grey level), coarse-DTM spacing in cells
# name, lat, lon, published height above its base (m), radius around the base ignored as "the landmark itself" (m).
# Positions start from OpenStreetMap / known coordinates and are snapped to the nearest LiDAR structure of matching height (0.6-1.3x).
LANDMARKS = [
    ("The Shard", 51.50443, -0.0865, 310, 45), ("St Paul's Cathedral", 51.51377, -0.09846, 111, 60),
    ("London Eye", 51.50339, -0.11967, 135, 80), ("Elizabeth Tower (Big Ben)", 51.50071, -0.12456, 96, 25),
    ("BT Tower", 51.52142, -0.13881, 189, 30), ("The Gherkin", 51.51448, -0.0804, 180, 40),
    ("22 Bishopsgate", 51.51541, -0.08132, 278, 40), ("Walkie Talkie", 51.51109, -0.08362, 160, 40),
    ("The Cheesegrater", 51.51305, -0.08086, 225, 40), ("One Canada Square", 51.50493, -0.01952, 235, 40),
    ("Battersea Power Station", 51.48174, -0.14439, 101, 60), ("Centre Point", 51.51606, -0.12962, 117, 30),
    ("Tower Bridge", 51.50554, -0.07529, 65, 40), ("Tower 42", 51.5152, -0.08391, 183, 35),
    ("Heron Tower", 51.51624, -0.08092, 230, 35), ("Lloyd's Building", 51.51295, -0.08242, 88, 35),
    ("One Blackfriars", 51.50772, -0.10489, 163, 35), ("Guy's Tower", 51.50357, -0.08736, 143, 30),
    ("Shakespeare Tower (Barbican)", 51.52032, -0.09472, 128, 30), ("Cromwell Tower (Barbican)", 51.52057, -0.09282, 123, 30),
    ("Lauderdale Tower (Barbican)", 51.51989, -0.09673, 123, 30), ("Millbank Tower", 51.49226, -0.12588, 118, 35),
    ("St George Wharf Tower", 51.48421, -0.12444, 181, 35), ("Westminster Abbey", 51.49938, -0.12737, 69, 40),
    ("Victoria Tower", 51.49835, -0.12536, 98, 30), ("Westminster Cathedral", 51.4962, -0.1395, 87, 35),
    ("The Monument", 51.51001, -0.08644, 62, 15), ("Tate Modern", 51.50786, -0.09938, 99, 45),
    ("Strata SE1", 51.49294, -0.09966, 148, 35), ("Euston Tower", 51.52507, -0.13629, 124, 35),
    ("The O2", 51.50293, 0.00319, 52, 110), ("Shell Centre", 51.50379, -0.1168, 107, 40),
    ("OXO Tower", 51.50837, -0.10829, 60, 25),
]


def fetch_tile(e, n):
    f = os.path.join(v.CACHE, f"raw2m_{e}_{n}.npy")
    if os.path.exists(f):
        return
    slug, cid = v.COV["dsm"]
    p = {"service": "WCS", "version": "2.0.1", "request": "GetCoverage", "coverageId": cid, "format": "image/tiff",
         "subset": [f"E({e},{e+T})", f"N({n},{n+T})"]}
    for attempt in range(6):
        try:
            r = requests.get(v.EA.format(slug), params=p, timeout=240)
            r.raise_for_status()
            a = np.array(Image.open(io.BytesIO(r.content)), dtype=np.float32)
            break
        except Exception:
            time.sleep(3 * (attempt + 1))
    else:
        raise RuntimeError(f"tile {e} {n} failed")
    a[~np.isfinite(a) | (a < -50)] = np.nan
    np.save(f, a)


def stage_fetch():
    os.makedirs(v.CACHE, exist_ok=True)
    jobs = [(e, n) for e in range(SE0, SE1, T) for n in range(SN0, SN1, T)]
    with ThreadPoolExecutor(6) as ex:
        for i, _ in enumerate(ex.map(lambda j: fetch_tile(*j), jobs), 1):
            if i % 10 == 0:
                print(f"{i}/{len(jobs)}", flush=True)
    print("street fetch done")


def stage_build():
    to_3857 = Transformer.from_crs(4326, 3857, always_xy=True)
    from_3857 = Transformer.from_crs(3857, 27700, always_xy=True)
    to_ll = Transformer.from_crs(3857, 4326, always_xy=True)
    cx, cy = to_3857.transform(*CENTER)
    k = 1 / math.cos(math.radians(CENTER[1]))
    x0, y1 = math.floor((cx - HALF_KM[0] * 1000 * k) / CELL) * CELL, math.ceil((cy + HALF_KM[1] * 1000 * k) / CELL) * CELL
    w, h = int(2 * HALF_KM[0] * 1000 * k / CELL), int(2 * HALF_KM[1] * 1000 * k / CELL)
    # every output cell must fall inside the fetched BNG block
    rect = np.array([(x0, y1), (x0 + w * CELL, y1), (x0 + w * CELL, y1 - h * CELL), (x0, y1 - h * CELL)])
    be, bn = from_3857.transform(rect[:, 0], rect[:, 1])
    assert min(be) > SE0 and max(be) < SE1 and min(bn) > SN0 and max(bn) < SN1, (be, bn)

    mos = np.full(((SN1 - SN0) // 2, (SE1 - SE0) // 2), -999, np.float32)  # 2 m px mosaic, north-up
    for e in range(SE0, SE1, T):
        for n in range(SN0, SN1, T):
            a = np.nan_to_num(np.load(os.path.join(v.CACHE, f"raw2m_{e}_{n}.npy")), nan=-999)
            r0, c0 = (SN1 - n - T) // 2, (e - SE0) // 2
            mos[r0:r0 + T // 2, c0:c0 + T // 2] = a
    dtm20 = v.load_grid("dtm")

    def bng_of(cols, rows):  # cell-centre (col,row) -> BNG easting/northing
        mx, my = x0 + (cols + .5) * CELL, y1 - (rows + .5) * CELL
        return from_3857.transform(mx, my)

    q = np.zeros((h, w), np.uint8)
    cols = np.arange(w)
    for r0 in range(0, h, 250):
        rows = np.arange(r0, min(r0 + 250, h))
        C, R = np.meshgrid(cols, rows)
        E, N = bng_of(C, R)
        dtm = map_coordinates(dtm20, [(v.N1 - N) / v.CELL - .5, (E - v.E0) / v.CELL - .5], order=1, mode="nearest")
        c2, r2 = (E - SE0) / 2, (SN1 - N) / 2
        s = np.stack([mos[np.floor(r2 + dy).astype(int), np.floor(c2 + dx).astype(int)] for dy in (-.5, .5) for dx in (-.5, .5)])
        med = np.median(s, axis=0)  # 2x2 block of 2 m px ~ one 4 m cell
        nd = np.where(med < -100, 0, np.maximum(med - dtm, 0))
        q[r0:r0 + len(rows)] = np.clip(np.rint(nd / QH), 0, 255)
    Image.fromarray(q, "L").save(os.path.join(v.OUT, "street_ndsm.png"), optimize=True)

    dw, dh = w // DTM_STEP, h // DTM_STEP
    C, R = np.meshgrid(np.arange(dw) * DTM_STEP + DTM_STEP / 2 - .5, np.arange(dh) * DTM_STEP + DTM_STEP / 2 - .5)
    E, N = bng_of(C, R)
    d = map_coordinates(dtm20, [(v.N1 - N) / v.CELL - .5, (E - v.E0) / v.CELL - .5], order=1, mode="nearest")
    u = np.clip(np.rint((d + 20) * 200), 0, 65535).astype(np.uint16)
    rgb = np.dstack([u & 255, u >> 8, np.zeros_like(u)]).astype(np.uint8)
    Image.fromarray(rgb, "RGB").save(os.path.join(v.OUT, "street_dtm.png"), optimize=True)

    corners = [to_ll.transform(*p) for p in rect]
    json.dump({"w": w, "h": h, "x0": x0, "y1": y1, "cell": CELL, "ground_cell_m": round(CELL / k, 4), "q": QH,
               "dtm": {"w": dw, "h": dh, "step": DTM_STEP, "scale": 200, "offset": 20},
               "corners": [[round(a, 5), round(b, 5)] for a, b in corners],
               "landmarks": [{"name": n, "lat": la, "lon": lo, "h": hh, "r": rr} for n, la, lo, hh, rr in LANDMARKS],
               "built_at": time.strftime("%Y-%m-%d")}, open(os.path.join(v.OUT, "street.json"), "w"), indent=1)
    print("street build done", w, h, "cells;", round(w * h / 1e6, 1), "M")


if __name__ == "__main__":
    {"fetch": stage_fetch, "build": stage_build}[sys.argv[1]]()
