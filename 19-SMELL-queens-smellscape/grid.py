"""Hex grid (pointy-top, R=0.16 km) clipped to Queens NTAs -> data/grid.json {lon0,lat0,R,cells:[[x_km,y_km,ntaIdx]],names}"""
import json, math
from shapely.geometry import shape, Polygon
from shapely.ops import unary_union
from shapely.prepared import prep
nta = json.load(open("nta.geojson"))["features"]
geoms = [shape(f["geometry"]) for f in nta]; names = [f["properties"]["NTAName"] for f in nta]
Q = unary_union(geoms); lon0, lat0 = -73.83, 40.68
kx, ky = 111.32*math.cos(math.radians(lat0)), 110.57
R = .16; w = math.sqrt(3)*R
minx, miny, maxx, maxy = Q.bounds
cells = []
for r in range(int((miny-lat0)*ky/(1.5*R))-1, int((maxy-lat0)*ky/(1.5*R))+2):
    for c in range(int((minx-lon0)*kx/w)-1, int((maxx-lon0)*kx/w)+2):
        x = (c+.5*(r&1))*w; y = r*1.5*R
        hexp = Polygon([((x+R*math.sin(math.radians(60*k)))/kx+lon0, (y+R*math.cos(math.radians(60*k)))/ky+lat0) for k in range(6)])
        if not hexp.intersects(Q) or hexp.intersection(Q).area < .4*hexp.area: continue
        best = max(range(len(geoms)), key=lambda i: hexp.intersection(geoms[i]).area)
        cells.append([round(x, 3), round(y, 3), best])
json.dump({"lon0": lon0, "lat0": lat0, "R": R, "cells": cells, "names": names}, open("data/grid.json", "w"), separators=(",", ":"))
print(len(cells), "cells", len(names), "ntas")
