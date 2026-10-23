"""Paris's 80 official quartiers (City of Paris open data) -> data/quartiers.geojson, name + geometry only."""
import json, requests
URL = "https://opendata.paris.fr/api/explore/v2.1/catalog/datasets/quartier_paris/exports/geojson"
r = requests.get(URL, timeout=90); r.raise_for_status()
rnd = lambda c: [round(c[0], 5), round(c[1], 5)]
feats = [{"type": "Feature", "properties": {"name": f["properties"]["l_qu"]},
          "geometry": {"type": "Polygon", "coordinates": [[rnd(p) for p in ring] for ring in f["geometry"]["coordinates"]]}}
         for f in r.json()["features"]]
json.dump({"type": "FeatureCollection", "features": feats}, open("data/quartiers.geojson", "w"), separators=(",", ":"))
print(len(feats), "quartiers")
