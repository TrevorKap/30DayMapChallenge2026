"""Fetch BNSF-owned track (NTAD North American Rail Network Lines, keyless) into data/rail.json.

    python build_rail.py
"""
import json
import urllib.parse
import urllib.request
from pathlib import Path

URL = "https://services.arcgis.com/xOi1kZaI0eWDREZv/ArcGIS/rest/services/NTAD_North_American_Rail_Network_Lines/FeatureServer/0/query?"
OUT = Path(__file__).parent / "data" / "rail.json"


def get(**params):
    with urllib.request.urlopen(URL + urllib.parse.urlencode(params), timeout=120) as r:
        return json.load(r)


main, branch, offset = [], [], 0
while True:
    r = get(f="json", outSR=4326, outFields="NET", where="RROWNER1='BNSF' AND NET NOT IN ('Y','X')",
            geometryPrecision=3, maxAllowableOffset=0.01, resultOffset=offset, resultRecordCount=2000, orderByFields="OBJECTID")
    assert "features" in r, r
    for ft in r["features"]:
        for path in ft["geometry"]["paths"]:
            if len(set(map(tuple, path))) > 1:
                (main if ft["attributes"]["NET"] == "M" else branch).append(path)
    offset += len(r["features"])
    if not r.get("exceededTransferLimit"):
        break
OUT.write_text(json.dumps({"main": main, "branch": branch}, separators=(",", ":")))
print(len(main), len(branch), "lines;", round(OUT.stat().st_size / 1e6, 2), "MB")
