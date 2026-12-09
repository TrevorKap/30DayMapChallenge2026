"""Download every NTAD rail arc BNSF owns or has trackage rights on. Keyless."""
import json, os, urllib.parse, urllib.request

URL = ("https://services.arcgis.com/xOi1kZaI0eWDREZv/arcgis/rest/services/"
       "NTAD_North_American_Rail_Network_Lines/FeatureServer/0/query")
COLS = [f"RROWNER{i}" for i in (1, 2, 3)] + [f"TRKRGHTS{i}" for i in range(1, 10)]

feats, offset = [], 0
while True:
    q = dict(where=" OR ".join(f"{c}='BNSF'" for c in COLS), f="geojson", outSR=4326,
             outFields="FRAARCID,FRFRANODE,TOFRANODE,STATEAB,RROWNER1,SUBDIV,YARDNAME,NET,MILES",
             orderByFields="OBJECTID", resultOffset=offset, resultRecordCount=2000,
             maxAllowableOffset=0.003, geometryPrecision=4)
    with urllib.request.urlopen(URL + "?" + urllib.parse.urlencode(q), timeout=120) as r:
        page = json.load(r)["features"]
    feats += page
    offset += len(page)
    if len(page) < 2000:
        break

os.makedirs("data", exist_ok=True)
with open("data/arcs.geojson", "w") as f:
    json.dump({"type": "FeatureCollection", "features": feats}, f)
print(len(feats), "arcs")
