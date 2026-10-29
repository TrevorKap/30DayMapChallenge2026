"""Hex grid (pointy-top, R km) clipped to Queens land (NTAs minus Jamaica Bay water) -> data/grid.json
cells: [x_km, y_km, ntaIdx, [lon,lat,...] clipped polygon]; land: simplified outline for the shadow layer."""
import json, math
from shapely.geometry import shape, Polygon
from shapely.ops import unary_union
nta = [f for f in json.load(open("nta.geojson"))["features"] if not f["properties"]["NTAName"].startswith("Jamaica Bay")]
geoms = [shape(f["geometry"]) for f in nta]; names = [f["properties"]["NTAName"] for f in nta]
Q = unary_union(geoms); lon0, lat0 = -73.83, 40.68
kx, ky = 111.32*math.cos(math.radians(lat0)), 110.57
R = .24; w = math.sqrt(3)*R; GAP = .94
minx, miny, maxx, maxy = Q.bounds
cells = []
for r in range(int((miny-lat0)*ky/(1.5*R))-1, int((maxy-lat0)*ky/(1.5*R))+2):
    for c in range(int((minx-lon0)*kx/w)-1, int((maxx-lon0)*kx/w)+2):
        x = (c+.5*(r&1))*w; y = r*1.5*R
        hexp = Polygon([((x+R*GAP*math.sin(math.radians(60*k)))/kx+lon0, (y+R*GAP*math.cos(math.radians(60*k)))/ky+lat0) for k in range(6)])
        clip = hexp.intersection(Q)
        if clip.is_empty or clip.area < .3*hexp.area: continue
        if clip.geom_type != "Polygon": clip = max(clip.geoms, key=lambda g: g.area) if hasattr(clip, "geoms") else clip
        if clip.geom_type != "Polygon": continue
        best = max(range(len(geoms)), key=lambda i: clip.intersection(geoms[i]).area)
        ring = [round(v, 5) for p in clip.exterior.coords for v in p]
        cells.append([round(x, 3), round(y, 3), best, ring])
json.dump({"lon0": lon0, "lat0": lat0, "R": R, "cells": cells, "names": names, "land": Q.simplify(.0003).__geo_interface__}, open("data/grid.json", "w"), separators=(",", ":"))
print(len(cells), "cells")
