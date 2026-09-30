"""Fetch real Tokyo Metro line geometry from OSM (Overpass), build geographic +
schematic (octilinear-snapped) station coordinates. Caches to data/lines.json.
"""
import json
import math
import time
import urllib.parse
import urllib.request
from pathlib import Path

ENDPOINT = "https://overpass-api.de/api/interpreter"
DATA_DIR = Path(__file__).parent / "data"

# One directional relation per line (local/full stop sequence), from OSM.
LINES = [
    ("G", "Ginza",       "#FF9500", [8026074]),
    ("M", "Marunouchi",  "#F62E36", [443282, 8015930]),  # main + Honancho branch
    ("H", "Hibiya",      "#B5B5AC", [443272]),
    ("T", "Tozai",       "#009BBF", [5371620]),
    ("C", "Chiyoda",     "#00BB85", [443284]),
    ("Y", "Yurakucho",   "#C1A470", [443269]),
    ("Z", "Hanzomon",    "#8F76D6", [8026159]),
    ("N", "Namboku",     "#00AC9B", [7730199]),
    ("F", "Fukutoshin",  "#9C5E31", [5375678]),
]


def overpass(query, retries=5):
    data = urllib.parse.urlencode({"data": query}).encode()
    for attempt in range(retries):
        try:
            req = urllib.request.Request(ENDPOINT, data=data, headers={"User-Agent": "30DayMapChallenge/1.0"})
            with urllib.request.urlopen(req, timeout=150) as r:
                return json.load(r)
        except Exception as e:
            wait = 20 * (attempt + 1)
            print(f"  retry {attempt+1}/{retries} after {e} (waiting {wait}s)")
            time.sleep(wait)
    raise RuntimeError("overpass failed")


def fetch_relations(ids):
    ids_str = ",".join(str(i) for i in ids)
    q = f"[out:json][timeout:120];relation(id:{ids_str});out body geom;"
    res = overpass(q)
    return {el["id"]: el for el in res["elements"]}


def fetch_node_names(node_ids):
    ids_str = ",".join(str(i) for i in sorted(node_ids))
    q = f"[out:json][timeout:120];node(id:{ids_str});out tags;"
    res = overpass(q)
    out = {}
    for el in res["elements"]:
        t = el.get("tags", {})
        name_en = t.get("name:en") or t.get("name")
        out[el["id"]] = name_en
    return out


def stop_sequence(rel):
    """Ordered, deduped list of (node_id, lat, lon) for a route relation."""
    seq = []
    last = None
    for m in rel["members"]:
        if m["type"] == "node" and m.get("role", "").startswith("stop"):
            pt = (m["ref"], m["lat"], m["lon"])
            if last is None or math.hypot(pt[1] - last[1], pt[2] - last[2]) > 1e-5:
                seq.append(pt)
                last = pt
    return seq


def build():
    all_ids = [rid for _, _, _, rids in LINES for rid in rids]
    print(f"fetching {len(all_ids)} relations...")
    rels = fetch_relations(all_ids)

    line_seqs = []  # (code, name, color, [ (node_id, lat, lon), ... ])
    node_ids = set()
    for code, name, color, rids in LINES:
        for rid in rids:
            seq = stop_sequence(rels[rid])
            line_seqs.append((code, name, color, seq))
            node_ids.update(n[0] for n in seq)

    print(f"fetching names for {len(node_ids)} stations...")
    names = fetch_node_names(node_ids)

    # station registry keyed by English name (merges the same real station
    # across lines, since each line has its own platform node in OSM).
    stations = {}  # name -> {name, lat, lon (avg), id}
    for _, _, _, seq in line_seqs:
        for node_id, lat, lon in seq:
            nm = names.get(node_id) or f"node{node_id}"
            s = stations.setdefault(nm, {"name": nm, "lat": 0.0, "lon": 0.0, "n": 0})
            s["lat"] += lat
            s["lon"] += lon
            s["n"] += 1
    for s in stations.values():
        s["lat"] /= s["n"]
        s["lon"] /= s["n"]

    # geographic projection: equirectangular centered on Tokyo Station, scaled to ~700x900 canvas
    lat0 = 35.681
    lon0 = 139.767
    klat, klon = 6300.0, 6300.0 * math.cos(math.radians(lat0))
    for s in stations.values():
        s["gx"] = (s["lon"] - lon0) * klon
        s["gy"] = -(s["lat"] - lat0) * klat

    # --- schematic layout: BFS octilinear snap over the shared station graph ---
    adj = {nm: [] for nm in stations}  # name -> [(neighbor_name, bearing_deg, dist)]
    for _, _, _, seq in line_seqs:
        seq_names = [names.get(n[0]) or f"node{n[0]}" for n in seq]
        for a, b in zip(seq_names, seq_names[1:]):
            if a == b:
                continue
            sa, sb = stations[a], stations[b]
            dlat = sb["lat"] - sa["lat"]
            dlon = (sb["lon"] - sa["lon"]) * math.cos(math.radians(lat0))
            brg = math.degrees(math.atan2(dlon, dlat)) % 360  # 0=N,90=E
            dist = math.hypot(dlat * klat, dlon * klon)
            adj[a].append((b, brg, dist))
            adj[b].append((a, (brg + 180) % 360, dist))

    UNIT = 26.0
    degree = {nm: len(v) for nm, v in adj.items()}
    hub = max(degree, key=lambda k: degree[k])  # busiest interchange = layout anchor

    pos = {hub: (0.0, 0.0)}
    occupied = {(0.0, 0.0)}
    order = [hub]
    i = 0
    while i < len(order):
        cur = order[i]
        i += 1
        cx, cy = pos[cur]
        for nb, brg, _dist in adj[cur]:
            if nb in pos:
                continue
            k0 = round(brg / 45.0) % 8
            # prefer the snapped direction; if that cell is taken, try the
            # next-nearest directions so stations don't stack on each other.
            for offset in (0, 1, -1, 2, -2, 3, -3, 4):
                k = (k0 + offset) % 8
                ang = math.radians(k * 45.0)
                cand = (round(cx + math.sin(ang) * UNIT, 3), round(cy - math.cos(ang) * UNIT, 3))
                if cand not in occupied:
                    break
            pos[nb] = cand
            occupied.add(cand)
            order.append(nb)

    for nm, s in stations.items():
        sx, sy = pos.get(nm, (s["gx"], s["gy"]))  # disconnected fallback (shouldn't happen)
        s["sx"], s["sy"] = sx, sy

    lats = [s["lat"] for s in stations.values()]
    lons = [s["lon"] for s in stations.values()]
    out = {
        "proj": {"lat0": lat0, "lon0": lon0, "klat": klat, "klon": klon},
        "bbox": {"south": min(lats), "north": max(lats), "west": min(lons), "east": max(lons)},
        "stations": {
            nm: {"name": nm, "gx": s["gx"], "gy": s["gy"], "sx": s["sx"], "sy": s["sy"]}
            for nm, s in stations.items()
        },
        "lines": [
            {
                "code": code,
                "name": name,
                "color": color,
                "stations": [names.get(n[0]) or f"node{n[0]}" for n in seq],
            }
            for code, name, color, seq in line_seqs
        ],
    }
    DATA_DIR.mkdir(exist_ok=True)
    (DATA_DIR / "lines.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {len(stations)} stations, {len(line_seqs)} line segments -> data/lines.json")


if __name__ == "__main__":
    build()
