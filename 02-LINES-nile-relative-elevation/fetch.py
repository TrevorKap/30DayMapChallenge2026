"""Fetch DEM (AWS Terrarium z12) and the Nile centerline (OSM) for the Qena Bend, Egypt."""
import io, json, math, os, time, urllib.request, urllib.parse
import numpy as np
from PIL import Image

W, S, E, N = 31.95, 25.33, 32.95, 26.45   # Qena Bend: Luxor -> Qena -> Nag Hammadi
Z = 12
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
os.makedirs(os.path.join(DATA, "tiles"), exist_ok=True)


def tile_xy(lon, lat, z):
    n = 2 ** z
    x = (lon + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def get(url, path=None, tries=4):
    if path and os.path.exists(path):
        return open(path, "rb").read()
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "rem-map/1.0"})
            b = urllib.request.urlopen(req, timeout=120).read()
            if path:
                open(path, "wb").write(b)
            return b
        except Exception as e:
            print("retry", i, url[:80], e)
            time.sleep(5 * (i + 1))
    raise RuntimeError(url)


# --- DEM mosaic, cropped to the bbox in Web Mercator pixel space
x0, y0 = tile_xy(W, N, Z)
x1, y1 = tile_xy(E, S, Z)
tx = range(int(x0), int(x1) + 1)
ty = range(int(y0), int(y1) + 1)
mos = np.zeros((len(ty) * 256, len(tx) * 256), np.float32)
for j, y in enumerate(ty):
    for i, x in enumerate(tx):
        b = get(f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{Z}/{x}/{y}.png",
                os.path.join(DATA, "tiles", f"{Z}_{x}_{y}.png"))
        a = np.asarray(Image.open(io.BytesIO(b)).convert("RGB"), np.float32)
        mos[j*256:(j+1)*256, i*256:(i+1)*256] = a[..., 0]*256 + a[..., 1] + a[..., 2]/256 - 32768
px0 = round((x0 - tx[0]) * 256); py0 = round((y0 - ty[0]) * 256)
px1 = round((x1 - tx[0]) * 256); py1 = round((y1 - ty[0]) * 256)
dem = mos[py0:py1, px0:px1]
np.save(os.path.join(DATA, "dem.npy"), dem)
print("dem", dem.shape, dem.min(), dem.max())

# --- Nile centerline from OSM (river ways only; canals excluded)
q = f"""[out:json][timeout:120];
way["waterway"="river"]({S},{W},{N},{E});out geom;"""
for host in ["https://overpass-api.de/api/interpreter",
             "https://overpass.kumi.systems/api/interpreter",
             "https://overpass.private.coffee/api/interpreter",
             "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
             "https://overpass-api.de/api/interpreter"]:
    try:
        req = urllib.request.Request(host, data=urllib.parse.urlencode({"data": q}).encode(),
                                     headers={"User-Agent": "rem-map/1.0"})
        ways = json.loads(urllib.request.urlopen(req, timeout=180).read().decode("utf-8"))["elements"]
        break
    except Exception as e:
        print("overpass fail", host, e)
names = {}
lines = []
for w in ways:
    t = w.get("tags", {})
    nm = t.get("name:en", "") + " " + t.get("name", "")
    names[nm] = names.get(nm, 0) + 1
    if "Nile" in nm or "النيل" in nm:
        lines.append([[p["lon"], p["lat"]] for p in w["geometry"]])
print("river names:", names)
print("nile ways", len(lines))
json.dump({"bbox": [W, S, E, N], "z": Z, "nile": lines},
          open(os.path.join(DATA, "nile.json"), "w", encoding="utf-8"))
