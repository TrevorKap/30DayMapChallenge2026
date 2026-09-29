"""
Builds data/underground.json for the subterranean infrastructure map.

Layers:
  subway  - REAL geometry: NYC subway centerlines (DoITT/MTA ArcGIS FeatureServer),
            filtered to ROW_TYPE=1 (underground only, drops bridges/elevated).
  water   - SCHEMATIC: NYC does not publish exact water-main geometry (utility
            security). Water mains run under nearly every street, so this layer
            follows real OSM street centerlines as an illustrative proxy.
  storm   - SCHEMATIC: same reasoning as water, different street subset + depth.
  fiber   - SCHEMATIC: straight backbone links between real, publicly documented
            carrier-hotel buildings (60 Hudson St, 32 Ave of the Americas,
            375 Pearl St). Actual fiber routes are not public.

Bbox: Lower Manhattan south of Canal St.
"""
import json
import urllib.request
import urllib.parse

BBOX = (-74.020, 40.700, -73.997, 40.719)  # minlon, minlat, maxlon, maxlat
OUT = "data/underground.json"

LINE_STYLE = {
    "8TH AVE LINE": ("A C E", "#0039A6"),
    "BROADWAY LINE": ("N Q R W", "#FCCC0A"),
    "BROADWAY/7TH AVE LINE": ("1 2 3", "#EE352E"),
    "LEXINGTON AVE": ("4 5 6", "#00933C"),
    "CLARK ST LINE": ("2 3", "#EE352E"),
    "NASSAU ST LINE": ("J Z", "#996633"),
    "MANHATTAN BRIDGE LINE": ("B D N Q", "#A7A9AC"),
}

CARRIER_HOTELS = [
    # name, address, approx coords (verified via OSM Nominatim below)
    {"name": "60 Hudson Street", "addr": "60 Hudson St, New York, NY"},
    {"name": "32 Avenue of the Americas", "addr": "32 Avenue of the Americas, New York, NY"},
    {"name": "375 Pearl Street", "addr": "375 Pearl St, New York, NY"},
]


def fetch_json(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_subway():
    minlon, minlat, maxlon, maxlat = BBOX
    q = urllib.parse.urlencode({
        "where": "1=1",
        "outFields": "*",
        "geometry": f"{minlon},{minlat},{maxlon},{maxlat}",
        "geometryType": "esriGeometryEnvelope",
        "inSR": "4326",
        "spatialRel": "esriSpatialRelIntersects",
        "outSR": "4326",
        "f": "geojson",
    })
    url = f"https://services6.arcgis.com/yG5s3afENB5iO9fj/arcgis/rest/services/Subway_view/FeatureServer/0/query?{q}"
    fc = fetch_json(url)
    feats = []
    for f in fc["features"]:
        p = f["properties"]
        if p.get("ROW_TYPE") != "1":
            continue  # keep underground segments only
        label, color = LINE_STYLE.get(p.get("LINE", ""), (p.get("LINE", "SUBWAY"), "#A7A9AC"))
        feats.append({
            "type": "Feature",
            "geometry": f["geometry"],
            "properties": {"line": p.get("LINE"), "routes": label, "color": color, "depth": -18},
        })
    return {"type": "FeatureCollection", "features": feats}


def fetch_streets():
    minlon, minlat, maxlon, maxlat = BBOX
    query = (
        "[out:json][timeout:25];"
        f'way["highway"~"^(primary|secondary|tertiary)$"]({minlat},{minlon},{maxlat},{maxlon});'
        "out geom;"
    )
    body = urllib.parse.urlencode({"data": query}).encode()
    mirrors = [
        "https://overpass-api.de/api/interpreter",
        "https://overpass.kumi.systems/api/interpreter",
    ]
    d = None
    for url in mirrors:
        try:
            d = fetch_json(url, data=body, headers={"User-Agent": "30DayMappingChallenge/1.0 (research)"})
            break
        except Exception as e:
            print(f"  {url} failed: {e}")
    if d is None:
        raise RuntimeError("all Overpass mirrors failed")
    ways = []
    for el in d["elements"]:
        if el.get("type") != "way" or "geometry" not in el:
            continue
        coords = [[pt["lon"], pt["lat"]] for pt in el["geometry"]]
        if len(coords) < 2:
            continue
        ways.append({
            "coords": coords,
            "name": el.get("tags", {}).get("name", ""),
            "highway": el.get("tags", {}).get("highway", ""),
        })
    return ways


def schematic_layer(ways, depth, color, only_primary_secondary=False):
    feats = []
    for w in ways:
        if only_primary_secondary and w["highway"] not in ("primary", "secondary"):
            continue
        feats.append({
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": w["coords"]},
            "properties": {"name": w["name"], "color": color, "depth": depth},
        })
    return {"type": "FeatureCollection", "features": feats}


def geocode(addr):
    q = urllib.parse.urlencode({"q": addr, "format": "json", "limit": 1})
    d = fetch_json(
        f"https://nominatim.openstreetmap.org/search?{q}",
        headers={"User-Agent": "30DayMappingChallenge/1.0 (research)"},
    )
    if not d:
        return None
    return [float(d[0]["lon"]), float(d[0]["lat"])]


def fiber_layer():
    nodes = []
    for hotel in CARRIER_HOTELS:
        coord = geocode(hotel["addr"])
        if coord:
            nodes.append({"name": hotel["name"], "coord": coord})
    lines = []
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            lines.append({
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": [nodes[i]["coord"], nodes[j]["coord"]]},
                "properties": {"color": "#3DD9EB", "depth": -4},
            })
    pts = [{
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": n["coord"]},
        "properties": {"name": n["name"], "depth": -4},
    } for n in nodes]
    return {
        "type": "FeatureCollection", "features": lines,
    }, {
        "type": "FeatureCollection", "features": pts,
    }


def main():
    print("Fetching subway (real, ArcGIS)...")
    subway = fetch_subway()
    print(f"  {len(subway['features'])} underground segments")

    print("Fetching streets (OSM Overpass)...")
    ways = fetch_streets()
    print(f"  {len(ways)} street segments")

    water = schematic_layer(ways, depth=-10, color="#4FA8D8")
    storm = schematic_layer(ways, depth=-6, color="#6B7F8C", only_primary_secondary=True)

    print("Geocoding carrier hotels (Nominatim)...")
    fiber_lines, fiber_nodes = fiber_layer()
    print(f"  {len(fiber_nodes['features'])} nodes")

    out = {
        "bbox": list(BBOX),
        "subway": subway,
        "water": water,
        "storm": storm,
        "fiber": fiber_lines,
        "fiber_nodes": fiber_nodes,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
