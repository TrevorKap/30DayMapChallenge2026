"""Main-line arcs -> junction-to-junction segments -> data/graph.json for the page."""
import json
import networkx as nx

# lon, lat of each terminal; snapped to the nearest junction-graph node
PLACES = {
    "Chicago": (-87.70, 41.83), "Los Angeles": (-118.20, 34.00), "Seattle": (-122.34, 47.58),
    "Portland": (-122.68, 45.54), "Fort Worth": (-97.33, 32.75), "Houston": (-95.34, 29.77),
    "Kansas City": (-94.60, 39.10), "Denver": (-105.00, 39.77), "Minneapolis": (-93.27, 44.98),
    "Gillette (Powder River coal)": (-105.50, 44.29), "Memphis": (-90.07, 35.10),
}

feats = [f for f in json.load(open("data/arcs.geojson"))["features"] if f["properties"]["NET"] == "M"]
G = nx.MultiGraph()
for f in feats:
    p, g = f["properties"], f["geometry"]
    line = g["coordinates"] if g["type"] == "LineString" else sum(g["coordinates"], [])
    G.add_edge(p["FRFRANODE"], p["TOFRANODE"], p=p, line=line)
G = G.subgraph(max(nx.connected_components(G), key=len))

at = {}  # node -> lon/lat, from arc ends
for u, v, d in G.edges(data=True):
    a, b = d["p"]["FRFRANODE"], d["p"]["TOFRANODE"]
    at[a], at[b] = d["line"][0], d["line"][-1]

def dist2(n, xy):
    return ((at[n][0] - xy[0]) * 0.77) ** 2 + (at[n][1] - xy[1]) ** 2

places = {name: min(G.nodes, key=lambda n: dist2(n, xy)) for name, xy in PLACES.items()}
for name, n in places.items():
    assert dist2(n, PLACES[name]) < 0.15 ** 2, f"{name} is not near a BNSF main line"

# contract every degree-2 run into one clickable segment
stops = {n for n in G if G.degree(n) != 2} | set(places.values())
seen, segs = set(), []
for start in stops:
    for _, nxt, key in G.edges(start, keys=True):
        node, prev, miles, line, owned, subs = start, None, 0.0, [], 0.0, {}
        step = (start, nxt, key)
        while step:
            u, v, k = step
            eid = (frozenset((u, v)), k)
            if eid in seen:
                break
            seen.add(eid)
            d = G[u][v][k]
            p = d["p"]
            part = d["line"] if p["FRFRANODE"] == u else d["line"][::-1]
            line += part if not line else part[1:]
            miles += p["MILES"]
            owned += p["MILES"] if p["RROWNER1"] == "BNSF" else 0
            sub = f'{(p["SUBDIV"] or "Unnamed").title()} Sub, {p["STATEAB"]}'
            subs[sub] = subs.get(sub, 0) + p["MILES"]
            node = v
            step = None
            if v not in stops:
                step = next(((v, w, kk) for _, w, kk in G.edges(v, keys=True)
                             if (frozenset((v, w)), kk) not in seen), None)
        if line:
            segs.append([start, node, round(miles, 2), max(subs, key=subs.get),
                         int(owned > miles / 2), line])

ids = {n: i for i, n in enumerate(sorted({s[0] for s in segs} | {s[1] for s in segs}))}
for s in segs:
    s[0], s[1] = ids[s[0]], ids[s[1]]
places = {k: ids[v] for k, v in places.items()}

total = sum(s[2] for s in segs)
assert abs(total - sum(d["p"]["MILES"] for *_, d in G.edges(data=True))) < 50, "lost track miles"
H = nx.Graph()
for a, b, m, *_ in segs:
    if not H.has_edge(a, b) or m < H[a][b]["m"]:
        H.add_edge(a, b, m=m)
for a, b in [("Chicago", "Los Angeles"), ("Chicago", "Seattle"), ("Gillette (Powder River coal)", "Houston")]:
    print(a, "->", b, round(nx.shortest_path_length(H, places[a], places[b], "m")), "mi")

json.dump({"places": places, "segs": segs}, open("data/graph.json", "w"), separators=(",", ":"))
print(len(segs), "segments,", round(total), "miles")
