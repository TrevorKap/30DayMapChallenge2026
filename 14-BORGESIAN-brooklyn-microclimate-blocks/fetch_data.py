"""Download every raw input for the Brooklyn microclimate map into a cache dir (all keyless, public).

  blocks.json     Census 2020 tabulation blocks, Kings County (TIGERweb) - the "block" in block-by-block
  nta.json        NYC 2020 Neighborhood Tabulation Areas (NYC Open Data) - just to name each block
  trees.json      2015 NYC Street Tree Census, Brooklyn: position + trunk diameter
  bldg_*.json     NYC building footprints (simplified ~2 m) + roof height
  noise.json      311 noise complaints, Brooklyn, 2022-2025: the "habit" signal
"""
import json, os, sys, time
import requests

CACHE = sys.argv[1]
os.makedirs(CACHE, exist_ok=True)
UA = {"User-Agent": "30DayMappingChallenge-brooklyn-microclimate/1.0"}
SODA = "https://data.cityofnewyork.us/resource/"


def get(url, **params):
    for attempt in range(5):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=300)
            r.raise_for_status()
            return r
        except Exception as e:
            print("  retry", attempt, e, flush=True)
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(url)


def cached(name, fn):
    p = os.path.join(CACHE, name)
    if os.path.exists(p):
        print("have", name, flush=True)
        return
    t = time.time()
    data = fn()
    json.dump(data, open(p, "w"), separators=(",", ":"))
    print(f"wrote {name} ({os.path.getsize(p)/1e6:.1f} MB, {time.time()-t:.0f}s)", flush=True)


def soda_pages(dataset, select, where, order, page=25000, **extra):
    out, off = [], 0
    while True:
        rows = get(SODA + dataset + ".json", **{"$select": select, "$where": where, "$order": order,
                                                "$limit": page, "$offset": off}, **extra).json()
        out += rows
        print(f"  {dataset} +{len(rows)} = {len(out)}", flush=True)
        if len(rows) < page:
            return out
        off += page


def blocks():
    feats, off = [], 0
    while True:
        j = get("https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Tracts_Blocks/MapServer/2/query",
                where="STATE='36' AND COUNTY='047' AND AREALAND>0", outFields="GEOID,POP100,HU100,AREALAND",
                outSR=4326, f="geojson", resultOffset=off, resultRecordCount=1000, orderByFields="OBJECTID").json()
        feats += j["features"]
        print(f"  blocks {len(feats)}", flush=True)
        if len(j["features"]) < 1000 and not j.get("exceededTransferLimit"):
            return feats
        off += len(j["features"])


cached("blocks.json", blocks)
cached("nta.json", lambda: soda_pages("9nt8-h7nd", "ntaname,the_geom", "boroname='Brooklyn'", "ntaname"))
cached("trees.json", lambda: soda_pages("uvpi-gqnh", "latitude,longitude,tree_dbh", "borocode=3 AND status='Alive'", "tree_id", page=50000))
cached("noise.json", lambda: soda_pages(
    "erm2-nwe9", "latitude,longitude,complaint_type,descriptor,date_extract_hh(created_date) as hh",
    "borough='BROOKLYN' AND created_date>='2022-01-01T00:00:00' AND created_date<'2026-01-01T00:00:00' "
    "AND complaint_type like 'Noise%' AND latitude IS NOT NULL", "unique_key", page=50000))
for i in range(0, 40):   # buildings: Brooklyn BINs start with 3; the simplify keeps payload ~1/5 of raw
    name = f"bldg_{i}.json"
    if os.path.exists(os.path.join(CACHE, name)):
        continue
    rows = get(SODA + "5zhs-2jue.json", **{"$select": "simplify_preserve_topology(the_geom,0.00002) as g,height_roof",
                                          "$where": "bin>=3000000 AND bin<4000000", "$order": "objectid", "$limit": 10000,
                                          "$offset": i * 10000}).json()
    json.dump(rows, open(os.path.join(CACHE, name), "w"), separators=(",", ":"))
    print(f"wrote {name} ({len(rows)})", flush=True)
    if len(rows) < 10000:
        break
print("done", flush=True)
