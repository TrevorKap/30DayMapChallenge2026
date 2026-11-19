"""Fetch raw inputs for the NYC 10-minute park map into data/raw (cached; rerun skips existing files)."""
import json, os, time, requests

RAW = os.path.join(os.path.dirname(__file__), "data", "raw")
os.makedirs(RAW, exist_ok=True)
UA = {"User-Agent": "30DayMapChallenge-nyc-ten-minute-parks"}
NYC_AREA = 3600000000 + 175905  # OSM relation: City of New York
BBOX = (40.49, -74.27, 40.92, -73.69)  # S, W, N, E


def cached(name, fn):
    p = os.path.join(RAW, name)
    if not os.path.exists(p):
        print("fetching", name)
        json.dump(fn(), open(p, "w"))
    return p


def arcgis(url, **extra):
    feats, off = [], 0
    while True:
        p = {"where": "1=1", "outFields": "*", "outSR": 4326, "f": "geojson", "resultOffset": off, **extra}
        fs = requests.get(url + "/query", params=p, headers=UA, timeout=180).json()["features"]
        if not fs:
            return {"type": "FeatureCollection", "features": feats}
        feats += fs; off += len(fs)


MIRRORS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
           "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]


def overpass(q):
    for attempt in range(6):
        url = MIRRORS[attempt % len(MIRRORS)]
        try:
            r = requests.post(url, data={"data": q}, headers=UA, timeout=900)
            if r.status_code == 200 and r.text.lstrip().startswith("{"):
                time.sleep(15)
                return r.json()
            print("  overpass", url, r.status_code, "retrying")
        except requests.RequestException as ex:
            print("  overpass", url, type(ex).__name__, "retrying")
        time.sleep(30)
    raise RuntimeError("overpass failed")


DCP = "https://services5.arcgis.com/GfwWNkhOj9bNBqoJ/arcgis/rest/services"
cached("hvi_nta.json", lambda: requests.get(
    "https://raw.githubusercontent.com/nychealth/EHDP-data/production/indicators/data/2411.json", headers=UA).json())
cached("nta.geojson", lambda: arcgis(f"{DCP}/NYC_Neighborhood_Tabulation_Areas_2020/FeatureServer/0"))
cached("boroughs.geojson", lambda: arcgis(f"{DCP}/NYC_Borough_Boundary/FeatureServer/0"))
cached("parks_nycparks.geojson", lambda: requests.get(
    "https://data.cityofnewyork.us/resource/enfh-gkve.geojson", params={"$limit": 50000}, headers=UA, timeout=300).json())
s, w, n, e = BBOX
cached("water.geojson", lambda: arcgis(
    "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Hydro/MapServer/1",
    geometry=f"{w-0.08},{s-0.05},{e+0.08},{n+0.05}", geometryType="esriGeometryEnvelope", inSR=4326,
    spatialRel="esriSpatialRelIntersects", outFields="NAME,MTFCC"))
cached("parks_osm.json", lambda: overpass(f"""[out:json][timeout:300];
area({NYC_AREA})->.a;
(way["leisure"~"^(park|nature_reserve)$"](area.a); relation["leisure"~"^(park|nature_reserve)$"](area.a););
out geom;"""))

# Walk network: NYC DoITT street centerline (CSCL). Overpass kept 502/504-ing on city-scale street queries.
def centerline():
    rows, off = [], 0
    while True:
        page = requests.get("https://data.cityofnewyork.us/resource/inkn-q76z.json", headers=UA, timeout=300, params={
            "$select": "the_geom,rw_type,nonped,from_level_code,to_level_code", "$where": "status='2'",
            "$order": "objectid", "$limit": 50000, "$offset": off}).json()
        if not page:
            return rows
        rows += page; off += len(page)


cached("centerline.json", centerline)
print("done")
