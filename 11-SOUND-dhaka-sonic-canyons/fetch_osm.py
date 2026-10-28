"""Fetch Dhaka OSM layers from Overpass into _raw/*.json (cached)."""
import json, os, sys, time, requests

BB = "23.62,90.22,23.95,90.60"  # S,W,N,E (Greater Dhaka)
IN = "23.695,90.335,23.875,90.455"  # inner core: minor streets only here
EPS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
Q = {
 "roads": f'way["highway"~"^(motorway|trunk|primary|secondary|tertiary|motorway_link|trunk_link|primary_link|secondary_link)$"]({BB});out geom qt;',
 "roads_minor": f'way["highway"~"^(residential|unclassified)$"]({IN});out geom qt;',
 "rail": f'way["railway"~"^(rail|subway|light_rail|construction|monorail)$"]({BB});out geom qt;',
 "air": f'(way["aeroway"~"^(runway|taxiway|apron|terminal)$"]({BB});way["landuse"="military"]["name"~"Airport|Air"]({BB}););out geom qt;',
 "construction": f'(way["landuse"="construction"]({BB});way["building"="construction"]({BB});way["highway"="construction"]({BB});way["construction"]({BB});node["construction"]({BB});way["railway"="construction"]({BB}););out geom tags qt;',
 "activity": f'(way["landuse"="industrial"]({BB});way["amenity"="marketplace"]({BB});node["amenity"="marketplace"]({BB});way["amenity"="bus_station"]({BB});node["amenity"="bus_station"]({BB});way["landuse"="railway"]({BB});way["shop"="mall"]({BB}););out geom tags qt;',
 "green": f'(way["leisure"~"^(park|garden|nature_reserve)$"]({BB});relation["leisure"~"^(park|garden|nature_reserve)$"]({BB});way["landuse"~"^(cemetery|recreation_ground)$"]({BB});way["natural"="water"]({BB});relation["natural"="water"]({BB});way["amenity"="university"]({BB});relation["amenity"="university"]({BB}););out geom qt;',
 "libraries": f'(node["amenity"="library"]({BB});way["amenity"="library"]({BB}););out center tags qt;',
 "busy": f'node["shop"]({BB});out skel qt;',
}
for k, q in Q.items():
    f = f"_raw/{k}.json"
    if os.path.exists(f): continue
    for ep in EPS * 2:
        try:
            r = requests.post(ep, data={"data": f"[out:json][timeout:240];{q}"}, headers={"User-Agent": "30DayMap-dhaka-noise/1.0"}, timeout=300)
            r.raise_for_status()
            d = r.json(); json.dump(d, open(f, "w")); print(k, len(d["elements"]), round(len(r.content)/1e6, 1), "MB"); break
        except Exception as e:
            print(k, ep, "fail", str(e)[:80]); time.sleep(5)
