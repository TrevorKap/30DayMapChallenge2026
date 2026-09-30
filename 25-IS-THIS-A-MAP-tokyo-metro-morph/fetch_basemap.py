"""Stitch a dark CARTO raster basemap (keyless) cropped to the metro network's
bbox, in the same equirectangular projection as build_data.py. Saves
data/basemap.png + data/basemap.json (corner coords in that projection, so
index.html can place it with the exact same px() transform as the stations).
"""
import io
import json
import math
import urllib.request
from pathlib import Path

from PIL import Image, ImageEnhance

DATA_DIR = Path(__file__).parent / "data"
TILE = 256
PAD = 0.08  # fraction of span to pad the bbox by, so the basemap bleeds past the outermost stations


def lonlat_to_px(lon, lat, zoom):
    n = 2 ** zoom
    x = (lon + 180.0) / 360.0 * n * TILE
    siny = math.sin(math.radians(lat))
    y = (0.5 - math.log((1 + siny) / (1 - siny)) / (4 * math.pi)) * n * TILE
    return x, y


def pick_zoom(west, east, south, north, target_w=1600):
    for z in range(6, 18):
        x0, _ = lonlat_to_px(west, north, z)
        x1, _ = lonlat_to_px(east, north, z)
        if x1 - x0 >= target_w:
            return z
    return 17


def fetch_tile(z, x, y):
    # Esri "Dark Gray Canvas" — free, keyless XYZ tiles (note z/y/x order).
    url = f"https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}"
    req = urllib.request.Request(url, headers={"User-Agent": "30DayMapChallenge/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return Image.open(io.BytesIO(r.read())).convert("RGB")


def build():
    d = json.loads((DATA_DIR / "lines.json").read_text(encoding="utf-8"))
    bbox = d["bbox"]
    proj = d["proj"]

    dlat = (bbox["north"] - bbox["south"]) * PAD
    dlon = (bbox["east"] - bbox["west"]) * PAD
    south, north = bbox["south"] - dlat, bbox["north"] + dlat
    west, east = bbox["west"] - dlon, bbox["east"] + dlon

    zoom = pick_zoom(west, east, south, north)
    print(f"zoom={zoom}")

    px0, py0 = lonlat_to_px(west, north, zoom)
    px1, py1 = lonlat_to_px(east, south, zoom)

    tx0, ty0 = int(px0 // TILE), int(py0 // TILE)
    tx1, ty1 = int(px1 // TILE), int(py1 // TILE)

    canvas = Image.new("RGB", ((tx1 - tx0 + 1) * TILE, (ty1 - ty0 + 1) * TILE), "#0a0c16")
    for ty in range(ty0, ty1 + 1):
        for tx in range(tx0, tx1 + 1):
            try:
                tile = fetch_tile(zoom, tx, ty)
            except Exception as e:
                print(f"  tile {zoom}/{tx}/{ty} failed: {e}")
                continue
            canvas.paste(tile, ((tx - tx0) * TILE, (ty - ty0) * TILE))

    crop = canvas.crop((int(px0 - tx0 * TILE), int(py0 - ty0 * TILE),
                         int(px1 - tx0 * TILE), int(py1 - ty0 * TILE)))

    # darken + tint navy so it reads as a muted backdrop behind the transit lines
    crop = ImageEnhance.Brightness(crop).enhance(0.38)
    navy = Image.new("RGB", crop.size, "#0a0c16")
    crop = Image.blend(crop, navy, 0.35)
    crop.save(DATA_DIR / "basemap.png")

    # corners in the SAME equirectangular projection as stations (gx/gy), so the
    # client can place this image with the identical fit-transform as the network.
    lat0, lon0, klat, klon = proj["lat0"], proj["lon0"], proj["klat"], proj["klon"]
    gx0 = (west - lon0) * klon
    gx1 = (east - lon0) * klon
    gy0 = -(north - lat0) * klat
    gy1 = -(south - lat0) * klat
    (DATA_DIR / "basemap.json").write_text(json.dumps({"gx0": gx0, "gy0": gy0, "gx1": gx1, "gy1": gy1}), encoding="utf-8")
    print(f"wrote basemap.png {crop.size}, basemap.json")


if __name__ == "__main__":
    build()
