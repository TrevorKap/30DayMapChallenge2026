"""Walk-network park access for NYC streets, summarised for the most heat-vulnerable neighborhoods.

Reads data/raw (see fetch.py), writes data/map.json for index.html and prints the headline shares.
Method: OSM walk graph (no motorways/trunks), sources = graph nodes within ACCESS_M of a park,
multi-source Dijkstra to WALK_M. A street segment is "within 10 minutes" if its midpoint is.
"""
import json, math, os, re
import networkx as nx
import numpy as np
import shapely
from shapely.geometry import shape, LineString, Polygon
from shapely.ops import unary_union, polygonize

HERE = os.path.dirname(__file__)
RAW = os.path.join(HERE, "data", "raw")
WALK_M = 805       # half a mile, ~10 minutes at 3 mph (Trust for Public Land standard)
ACCESS_M = 30      # node counts as a park entrance if within this distance of the park edge
BIG_ACRES = 10
LAT0, LON0 = 40.70, -73.98
KX, KY = 111320 * math.cos(math.radians(LAT0)), 110540
# CSCL rw_type: 2 highway, 4 tunnel, 9 ramp, 12 non-physical, 13 U-turn, 14 ferry route. 1 = street.
NO_WALK = {"2", "4", "9", "12", "13", "14"}
PARK_TYPES = {"Flagship Park", "Community Park", "Neighborhood Park", "Nature Area", "Playground",
              "Jointly Operated Playground", "Recreational Field/Courts", "Waterfront Facility",
              "Historic House Park", "Mall", "Triangle/Plaza"}


def proj(lon, lat):
    return ((lon - LON0) * KX, (lat - LAT0) * KY)


def proj_geom(g):
    return shapely.transform(g, lambda c: np.column_stack(((c[:, 0] - LON0) * KX, (c[:, 1] - LAT0) * KY)))


def load(name):
    return json.load(open(os.path.join(RAW, name)))


# ---------- walk graph (NYC street centerline) ----------
# Segments join where endpoints coincide on the same grade level, so overpasses don't touch streets below.
nodes, segs_raw = {}, []  # node key -> (x, y); (u, v, coords, is_street)
for r in load("centerline.json"):
    if r.get("rw_type") in NO_WALK or r.get("nonped") == "V" or not r.get("the_geom"):
        continue
    for line in r["the_geom"]["coordinates"]:
        c = [proj(*p) for p in line]
        u = (round(c[0][0] * 2), round(c[0][1] * 2), r.get("from_level_code"))
        v = (round(c[-1][0] * 2), round(c[-1][1] * 2), r.get("to_level_code"))
        nodes[u], nodes[v] = c[0], c[-1]
        segs_raw.append((u, v, c, r["rw_type"] == "1"))
G = nx.Graph()
for u, v, c, _ in segs_raw:
    L = LineString(c).length
    if u != v and (not G.has_edge(u, v) or G[u][v]["w"] > L):
        G.add_edge(u, v, w=L)
for comp in [c for c in nx.connected_components(G) if len(c) < 50]:
    G.remove_nodes_from(comp)
print(f"graph: {G.number_of_nodes():,} nodes, {G.number_of_edges():,} edges")

# ---------- parks (clipped to land: open-water refuges are not walkable park) ----------
land = unary_union([proj_geom(shape(f["geometry"])) for f in load("boroughs.geojson")["features"]]).buffer(0)
city_parks = []  # (geom, acres)
for f in load("parks_nycparks.geojson")["features"]:
    p = f["properties"]
    if p.get("typecategory") in PARK_TYPES and f["geometry"] and p.get("retired") != "true":
        city_parks.append((proj_geom(shape(f["geometry"])).buffer(0), float(p.get("acres") or 0)))
city_union = unary_union([g for g, _ in city_parks])

NOT_PARK = re.compile(r"Parkway|Drive|Bluebelt|Estuarine|Tidal Wetland")  # same exclusions as the NYC Parks types
# OSM fills the gap: state, federal and trust parks (Riverbank, Gateway, Hudson River Park, Governors Island)
extra = []
for e in load("parks_osm.json")["elements"]:
    if e["type"] == "way" and len(e.get("geometry", [])) >= 4:
        g = Polygon([proj(p["lon"], p["lat"]) for p in e["geometry"]])
    elif e["type"] == "relation":
        lines = [LineString([proj(p["lon"], p["lat"]) for p in m["geometry"]])
                 for m in e.get("members", []) if m.get("geometry") and len(m["geometry"]) > 1]
        polys = list(polygonize(unary_union(lines)))
        if not polys: continue
        g = unary_union(polys)  # ponytail: inner rings become holes only via polygonize overlap; fine for parks
    else:
        continue
    g = g.buffer(0)
    name = e.get("tags", {}).get("name") or ""
    if g.area < 500 or NOT_PARK.search(name) or g.intersection(city_union).area > 0.3 * g.area:
        continue
    extra.append((g, g.area / 4046.86, e.get("tags", {}).get("name")))
print("OSM-only 10+ acre:", sorted(f"{n} {a:.0f}" for _, a, n in extra if a >= BIG_ACRES))
extra = [(g, a) for g, a, _ in extra]
parks = [(g.intersection(land), a) for g, a in city_parks + extra]
parks = [(g, a) for g, a in parks if not g.is_empty]
big = [g for g, a in parks if a >= BIG_ACRES]
print(f"parks: {len(city_parks)} NYC Parks + {len(extra)} OSM-only, {len(big)} of {BIG_ACRES}+ acres")

ids = list(G.nodes)
pts = shapely.points(np.array([nodes[i] for i in ids]))


def reach(polys):
    tree = shapely.STRtree([p.buffer(ACCESS_M) for p in polys])
    src = {ids[i] for i in np.unique(tree.query(pts, predicate="intersects")[0])}
    return nx.multi_source_dijkstra_path_length(G, src, cutoff=WALK_M, weight="w")


d_any, d_big = reach([g for g, _ in parks]), reach(big)

# ---------- heat vulnerability ----------
hvi = load("hvi_nta.json")
score = dict(zip(hvi["GeoID"], hvi["Value"]))  # GeoID = county FIPS + NTA suffix, e.g. 610101 = MN0101
ntas = load("nta.geojson")["features"]
nta_id = lambda p: int(p["CountyFIPS"] + p["NTA2020"][2:])
hot = [proj_geom(shape(f["geometry"])) for f in ntas if score.get(nta_id(f["properties"])) == 5]
hot_union = unary_union(hot).buffer(0)
print(f"HVI 5 neighborhoods: {len(hot)} of {len(score)} scored")

# ---------- classify street segments ----------
# A segment is within reach if its midpoint is: nearest-end network distance plus half its length.
inf = float("inf")
segs = []  # (coords, length, near_any, near_big)
for u, v, c, is_street in segs_raw:
    if not is_street or u not in G or v not in G: continue
    L = LineString(c).length
    da = min(d_any.get(u, inf), d_any.get(v, inf)) + L / 2
    db = min(d_big.get(u, inf), d_big.get(v, inf)) + L / 2
    segs.append((c, L, da <= WALK_M, db <= WALK_M))
mx = np.array([LineString(s[0]).interpolate(0.5, normalized=True).coords[0] for s in segs])
in_hot = shapely.contains_xy(hot_union, mx[:, 0], mx[:, 1])
L = np.array([s[1] for s in segs])
near_any, near_big = np.array([s[2] for s in segs]), np.array([s[3] for s in segs])

def share(mask, sel):
    return round(100 * L[mask & sel].sum() / L[sel].sum(), 1)


everywhere = np.ones(len(L), bool)
stats = {
    "hot_any": share(near_any, in_hot), "hot_big": share(near_big, in_hot),
    "city_any": share(near_any, everywhere), "city_big": share(near_big, everywhere),
    "hot_km": round(L[in_hot].sum() / 1000), "city_km": round(L.sum() / 1000),
    "hot_ntas": len(hot), "big_parks": len(big),
}
print(json.dumps(stats))
# sanity: a share is a share, and big-park reach can never exceed any-park reach
assert 0 < stats["hot_big"] <= stats["hot_any"] <= 100 and stats["city_big"] <= stats["city_any"]

# ---------- export for the browser (integer metres, delta-encoded) ----------
Q = 2  # metres per unit


def enc(coords):
    q = np.round(np.asarray(coords) / Q).astype(int)
    d = np.vstack([q[:1], np.diff(q, axis=0)])
    return d.ravel().tolist()


def polys_out(geom, tol):
    out = []
    for p in getattr(shapely.simplify(geom, tol), "geoms", [shapely.simplify(geom, tol)]):
        if p.geom_type != "Polygon" or p.area < (tol * 6) ** 2: continue
        out.append([enc(p.exterior.coords)] + [enc(r.coords) for r in p.interiors if Polygon(r).area > (tol * 6) ** 2])
    return out


lines = {"near": [], "far": []}
for c, _, _, nb in segs:
    lines["near" if nb else "far"].append(enc(LineString(c).simplify(3).coords))

water = unary_union([proj_geom(shape(f["geometry"])) for f in load("water.geojson")["features"] if f["geometry"]]).buffer(0)
out = {
    "q": Q, "stats": stats,
    "bounds": [round(v / Q) for v in land.bounds],
    "water": polys_out(water.difference(land), 15),
    "parks": polys_out(unary_union(big), 6),
    "hot": polys_out(hot_union, 8),
    "near": lines["near"], "far": lines["far"],
}
json.dump(out, open(os.path.join(HERE, "data", "map.json"), "w"), separators=(",", ":"))
print("map.json", round(os.path.getsize(os.path.join(HERE, "data", "map.json")) / 1e6, 1), "MB")
