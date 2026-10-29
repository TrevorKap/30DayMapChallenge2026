"""Queens smellscape: fetch sources (OSM Overpass, NYC street trees, NTA polygons) -> data/sources.json.
Plume model + hex grid run client-side so the wind dial is live."""
import time, json, math, requests, collections
from shapely.geometry import shape, Point
from shapely.ops import unary_union
from shapely.prepared import prep

OP = "https://overpass-api.de/api/interpreter"
UA = {"User-Agent": "30DayMappingChallenge-queens-smell/1.0"}
import hashlib, os
def overpass(q):
    f = "cache_"+hashlib.md5(q.encode()).hexdigest()+".json"
    if os.path.exists(f): return json.load(open(f))
    print("overpass", q[:60], flush=True)
    for i in range(8):
        time.sleep(15 + 20*i)
        try:
            r = requests.post(OP, data={"data": q}, headers=UA, timeout=150); r.raise_for_status(); el = r.json()["elements"]; json.dump(el, open(f, "w")); return el
        except Exception as e: print("retry", i, e, flush=True)
    raise SystemExit("overpass failed")

# neighborhoods (NTA 2020) = zones + Queens mask
nta = json.load(open("nta.geojson"))["features"]  # NYC Planning ArcGIS NTA 2020, Queens (Socrata copy is empty)
polys = [(f["properties"]["NTAName"], shape(f["geometry"])) for f in nta]
queens = unary_union([p for _, p in polys]); pq = prep(queens)
QB = prep(queens.buffer(.004))
minx, miny, maxx, maxy = queens.bounds
bb = f"({miny-.02},{minx-.02},{maxy+.02},{maxx+.02})"
print("NTAs", len(polys), queens.bounds)

def pts(els, w=lambda e: 1):
    out = []
    for e in els:
        c = e.get("center") or e
        if "lat" in c and QB.contains(Point(c["lon"], c["lat"])): out.append([round(c["lon"], 5), round(c["lat"], 5), w(e)])
    return out

bread = pts(overpass(f'[out:json][timeout:80];(nwr["shop"="bakery"]{bb};nwr["craft"="bakery"]{bb};nwr["shop"="pastry"]{bb};);out center;'))
coffee = pts(overpass(f'[out:json][timeout:80];(nwr["craft"~"roast",i]{bb};nwr["shop"~"coffee"]["name"~"roast",i]{bb};nwr["amenity"="cafe"]["name"~"roast",i]{bb};);out center;'))
def area_w(e):
    b = e.get("bounds");
    if not b: return 1
    km2 = (b["maxlat"]-b["minlat"])*111*(b["maxlon"]-b["minlon"])*84
    return round(min(max(km2, .02), 4), 3)
ind = pts(overpass(f'[out:json][timeout:80];(way["landuse"="industrial"]{bb};nwr["power"="plant"]{bb};nwr["man_made"~"chimney|works"]{bb};nwr["amenity"="waste_transfer_station"]{bb};way["landuse"="landfill"]{bb};);out center bb;'), area_w)
# airports: weight by runway length proxy -> sample runways
rw = overpass(f'[out:json][timeout:80];way["aeroway"="runway"]{bb};out geom;')
air = []
for r in rw:
    g = r["geometry"]; n = 8
    for i in range(n+1):
        a, b = g[0], g[-1]; t = i/n
        air.append([round(a["lon"]+(b["lon"]-a["lon"])*t, 5), round(a["lat"]+(b["lat"]-a["lat"])*t, 5), 1.2])
ind += air
# ocean salt: sample shoreline; Atlantic-facing & Jamaica Bay count full, sheltered East River/Sound counts less
coast = overpass(f'[out:json][timeout:80];way["natural"="coastline"]{bb};out geom;')
salt = []
for w in coast:
    g = w["geometry"]
    for a, b in zip(g, g[1:]):
        d = math.hypot((b["lon"]-a["lon"])*84, (b["lat"]-a["lat"])*111)
        for i in range(max(1, int(d/.25))):
            t = i/max(1, int(d/.25)); lon = a["lon"]+(b["lon"]-a["lon"])*t; lat = a["lat"]+(b["lat"]-a["lat"])*t
            if not (minx-.03 < lon < maxx+.03 and miny-.03 < lat < maxy+.03): continue
            # south of 40.66 = Atlantic/Jamaica Bay (open, salty); north = East River/Sound/Flushing Bay (brackish)
            wgt = 1.0 if lat < 40.66 else .35
            salt.append([round(lon, 5), round(lat, 5), wgt])
print("coast pts", len(salt))

# street trees: flowering species, 2015 census (Queens)
FLOWER = ["cherry","Kwanzan cherry","Japanese flowering cherry","Callery pear","crab apple","magnolia","saucer magnolia","Southern magnolia","sweetgum_x","littleleaf linden","silver linden","American linden","Japanese tree lilac","golden raintree","dogwood","Kousa dogwood","redbud","hawthorn","Eastern redbud","serviceberry","Japanese pagoda tree","black locust","honeylocust","goldenrain tree","Amur maackia","Chinese fringetree","crepe myrtle","tulip-poplar","pin oak_x"]
FLOWER = [s for s in FLOWER if "_x" not in s]
where = "boroname='Queens' and status='Alive' and spc_common in(" + ",".join("'%s'" % s for s in FLOWER) + ")"
print("fetching trees", flush=True)
trees, off = [], 0
while True:
    for _t in range(8):
        r = requests.get("https://data.cityofnewyork.us/resource/uvpi-gqnh.json", params={"$select": "latitude,longitude", "$where": where, "$limit": 50000, "$offset": off, "$order": "tree_id"}, headers=UA).json()
        if isinstance(r, list): break
        print("trees retry", str(r)[:150], flush=True); time.sleep(10)
    if not r: break
    trees += [[float(x["longitude"]), float(x["latitude"])] for x in r if x.get("latitude")]
    off += 50000
print("trees", len(trees))
# aggregate trees to 150 m cells (weight = count)
agg = collections.Counter((round(lo/.0018), round(la/.00135)) for lo, la in trees)
blossom = [[round(i*.0018, 5), round(j*.00135, 5), c] for (i, j), c in agg.items()]

out = {"bread": bread, "coffee": coffee, "blossom": blossom, "exhaust": ind, "salt": salt,
       "bbox": [minx, miny, maxx, maxy], "ntas": [{"type": "Feature", "properties": {"name": n}, "geometry": shape(f["geometry"]).simplify(.0002).__geo_interface__} for (n, _), f in zip(polys, nta)]}
json.dump(out, open("data/sources.json", "w"), separators=(",", ":"))
print({k: len(v) for k, v in out.items() if isinstance(v, list)})
