"""Metro orientation roses: compass direction of every metro track, stacked by line.
Usage: python build.py [city ...]   (default: all in CITIES)
Data: OpenStreetMap via Overpass (cached in data/). Method after Geoff Boeing (orientation order)."""
import colorsys, json, math, re, sys, time, urllib.parse, urllib.request
from collections import defaultdict
from pathlib import Path

import matplotlib, matplotlib.colors
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.colors import to_hex
from matplotlib.patches import Circle, Wedge, Rectangle

HERE = Path(__file__).parent
(HERE / "data").mkdir(exist_ok=True); (HERE / "out").mkdir(exist_ok=True)

# bbox = south, west, north, east.  group: how relations become "lines".
CITIES = {
    "chicago":  dict(center=(41.8819, -87.6278), name="Chicago", bbox=(41.64, -87.95, 42.07, -87.52), group="name", system="the CTA 'L'", filt='["route"="subway"]["network"~"CTA|Chicago"]'),
    "newyork":  dict(center=(40.7527, -73.9772), name="New York", bbox=(40.50, -74.27, 40.92, -73.70), group="colour", system="the New York City Subway", filt='["route"="subway"]["network"="NYC Subway"]'),
    "london":   dict(center=(51.5074, -0.1278), name="London", bbox=(51.28, -0.56, 51.70, 0.30), group="name", system="the Underground", filt='["route"="subway"]["network"="London Underground"]'),
    "paris":    dict(center=(48.8566, 2.3522), name="Paris", bbox=(48.76, 2.20, 48.95, 2.50), group="ref", system="the Paris Métro", filt='["route"="subway"]["network"~"RATP|Métro"]'),
    "tokyo":    dict(center=(35.6812, 139.7671), name="Tokyo", bbox=(35.55, 139.55, 35.82, 139.92), group="name", jp=True, system="Tokyo Metro and Toei", filt='["route"="subway"]["operator"~"Tokyo Metro|Toei|東京地下鉄|東京都交通局"]'),
    "beijing":   dict(center=(39.9087, 116.3975), name="Beijing", cn=True, bbox=(39.40, 115.90, 40.35, 116.95), group="ref", system="the Beijing Subway", filt='["route"="subway"]'),
}
JP = {"銀座線": "Ginza", "丸ノ内線": "Marunouchi", "日比谷線": "Hibiya", "東西線": "Tozai", "千代田線": "Chiyoda", "有楽町線": "Yurakucho",
      "半蔵門線": "Hanzomon", "南北線": "Namboku", "副都心線": "Fukutoshin", "浅草線": "Asakusa", "三田線": "Mita", "新宿線": "Shinjuku", "大江戸線": "Oedo"}
CN = {"昌平线": "Changping", "房山线": "Fangshan", "燕房线": "Fangshan", "亦庄线": "Yizhuang",
      "首都机场线": "Airport", "大兴机场线": "Daxing Airport", "八通线": "1", "大兴线": "4"}
PALETTE = ["#c8102e", "#00a1de", "#62361b", "#009b3a", "#f9461c", "#e27ea6", "#522398", "#f9e300", "#555555", "#00a3a3", "#a0522d", "#888888"]
MAX_GROUPS = 40
NBINS = 36
SERVERS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]

fams = {f.name for f in font_manager.fontManager.ttflist}
FONT = next((f for f in ["Lato", "Segoe UI", "DejaVu Sans"] if f in fams), "DejaVu Sans")
plt.rcParams["font.family"] = FONT
BG, INK, MUTE = "#ece6da", "#1d1d1d", "#8a8579"


def fetch(key, cfg):
    f = HERE / "data" / f"{key}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf8"))
    s, w, n, e = cfg["bbox"]
    q = f'[out:json][timeout:240];rel{cfg["filt"]}({s},{w},{n},{e});out geom;'
    for url in SERVERS * 2:
        try:
            req = urllib.request.Request(url, urllib.parse.urlencode({"data": q}).encode(), {"User-Agent": "metro-orientation-roses/1.0"})
            d = json.load(urllib.request.urlopen(req, timeout=300))
            f.write_text(json.dumps(d), encoding="utf8")
            return d
        except Exception as ex:
            print("  retry:", url, ex); time.sleep(5)
    raise SystemExit(f"{key}: Overpass failed")


def parse_color(c, i):
    try:
        return to_hex(c) if c else PALETTE[i % len(PALETTE)]
    except ValueError:
        return PALETTE[i % len(PALETTE)]


def build_groups(data, cfg):
    g = defaultdict(lambda: dict(ways={}, colours=defaultdict(int), refs=set()))
    for r in data["elements"]:
        t = r.get("tags", {})
        if cfg.get("cn"):  # Beijing refs are inconsistent, so read the line from the Chinese name
            head = re.split(r"[:：]|\s(?=\S+\s*(?:→|->))", re.sub(r"^(北京)?地铁\s*", "", t.get("name", "")))[0]
            m = re.match(r"(\d+)号线", head)
            key = m.group(1) if m else CN.get(head.strip())
            if not key: continue
        elif cfg.get("jp"):
            m = re.match(r"(?:東京メトロ|都営)(.+?線)", t.get("name", ""))
            if not m or "直通" in t["name"] or m.group(1) not in JP: continue
            key = JP[m.group(1)]
        elif cfg["group"] == "colour":
            if not t.get("colour"): continue
            key = t["colour"].lower()
        elif cfg["group"] == "ref":
            key = t.get("ref") or t.get("name", "").split(":")[0]
        else:
            key = re.sub(r"(?i)\s*\(.*\)|^CTA |\s+line$|^(Tokyo Metro|Toei Subway|Toei|Tokyo Subway) ", "", (t.get("name:en") or t.get("name", "")).split(":")[0]).strip().title().removesuffix(" Line")
        if not key: continue
        grp = g[key]
        grp["colours"][t.get("colour", "")] += 1
        if t.get("ref"): grp["refs"].add(t["ref"])
        for m in r.get("members", []):
            if m["type"] == "way" and "geometry" in m and not m.get("role", "").startswith(("platform", "stop")):
                grp["ways"][m["ref"]] = [(p["lon"], p["lat"]) for p in m["geometry"]]
    out = []
    for key, grp in g.items():
        out.append(dict(key=key, ways=list(grp["ways"].values()), colour=max(grp["colours"], key=lambda c: (bool(c), grp["colours"][c])),
                        refs=sorted(grp["refs"], key=lambda x: (len(x), x))))
    return out


def seg_bins(ways, lat0, center):
    """Returns (outbound, both-ways) bearing histograms in km.
    Outbound counts each segment once, in the direction that leads away from the city center."""
    kx = math.cos(math.radians(lat0)); cx0, cy0 = center[1], center[0]
    out, sym = [0.0] * NBINS, [0.0] * NBINS
    for w in ways:
        for (x1, y1), (x2, y2) in zip(w, w[1:]):
            dx, dy = (x2 - x1) * kx, y2 - y1
            L = math.hypot(dx, dy) * 111.2  # km
            if L == 0: continue
            b = math.degrees(math.atan2(dx, dy)) % 360
            away = dx * ((x1 + x2) / 2 - cx0) * kx + dy * ((y1 + y2) / 2 - cy0) >= 0
            out[int((((b if away else b + 180) + 5) % 360) // (360 / NBINS))] += L
            for bb in (b, (b + 180) % 360):
                sym[int(((bb + 5) % 360) // (360 / NBINS))] += L / 2
    return out, sym


def orientation_order(tot):
    p = [x / sum(tot) for x in tot if x > 0]
    H = -sum(x * math.log(x) for x in p)
    Hg, Hm = math.log(4), math.log(NBINS)
    return 1 - ((H - Hg) / (Hm - Hg)) ** 2


BG, INK, MUTE, RING = "#101418", "#e9e6df", "#7d858c", "#222a31"
fams = {f.name for f in font_manager.fontManager.ttflist}
SERIF = next((f for f in ["Georgia", "Cambria", "DejaVu Serif"] if f in fams), "DejaVu Serif")
SANS = next((f for f in ["Segoe UI", "DejaVu Sans"] if f in fams), "DejaVu Sans")


def lift(c):
    """Dark line colors vanish on a dark ground; raise lightness (same hue) to a luminance floor."""
    h, l, s = colorsys.rgb_to_hls(*matplotlib.colors.to_rgb(c))
    while True:
        r, g, b = colorsys.hls_to_rgb(h, l, s)
        if 0.2126 * r + 0.7152 * g + 0.0722 * b >= 0.46 or l >= 0.95:
            return (r, g, b)
        l += 0.02


def spokes(ax, cx, cy, R, bins, color, scale_to=None, span=3.4, r_in=0.05):
    mx = scale_to or max(bins)
    for b, v in enumerate(bins):
        if v <= 0: continue
        c = 90 - b * 360 / NBINS  # math angle on a flipped y axis
        r1 = R * (r_in + (1 - r_in) * math.sqrt(v / mx))
        ax.add_patch(Wedge((cx, cy), r1, -(c + span / 2), -(c - span / 2), width=r1 - R * r_in, fc=color, ec="none", zorder=3))


def load(key, cfg):
    groups = build_groups(fetch(key, cfg), cfg)
    lat0 = (cfg["bbox"][0] + cfg["bbox"][2]) / 2
    for g in groups:
        g["bins"], g["sym"] = seg_bins(g["ways"], lat0, cfg["center"]); g["len"] = sum(g["bins"])
    groups = sorted([g for g in groups if g["len"] > 0], key=lambda g: -g["len"])[:MAX_GROUPS]
    groups.sort(key=lambda g: (len(g["key"]) if cfg["group"] == "ref" else 0, g["key"]))
    for i, g in enumerate(groups):
        g["colour"] = lift(parse_color(g["colour"], i))
        g["label"] = g["key"] if cfg["group"] != "colour" else " ".join(r for r in g["refs"] if "<" not in r)[:14] or g["key"]
        if cfg["group"] == "ref" and g["key"].isdigit(): g["label"] = g["key"]
    tot = [sum(g["bins"][b] for g in groups) for b in range(NBINS)]
    oo = orientation_order([sum(g["sym"][b] for g in groups) for b in range(NBINS)])
    return groups, lat0, tot, oo


def draw_network(ax, groups, lat0, right, top, w, h, lw=0.9):
    xs = [p[0] for g in groups for way in g["ways"] for p in way]; ys = [p[1] for g in groups for way in g["ways"] for p in way]
    kx = math.cos(math.radians(lat0)); x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    sc = min(w / ((x1 - x0) * kx), h / (y1 - y0)); ox = right - (x1 - x0) * kx * sc
    for g in groups:
        for way in g["ways"]:
            ax.plot([ox + (x - x0) * kx * sc for x, _ in way], [top + (y1 - y) * sc for _, y in way], color=g["colour"], lw=lw, solid_capstyle="round", zorder=2)


def draw_rose(ax, cx, cy, R, groups, tot, half=1.7, compass="NSWE", pad=16):
    for f in (.25, .5, .75, 1):
        ax.add_patch(Circle((cx, cy), R * (0.05 + 0.95 * math.sqrt(f)), fc="none", ec=RING, lw=0.8, zorder=1))
    for a in range(0, 180, 45):
        d = math.radians(a); ax.plot([cx - R * math.cos(d), cx + R * math.cos(d)], [cy - R * math.sin(d), cy + R * math.sin(d)], color=RING, lw=0.6, zorder=1)
    mx = max(tot)
    for b in range(NBINS):  # stacked by line, area proportional to share
        cum, c = 0, 90 - b * 360 / NBINS
        for g in groups:
            v = g["bins"][b]
            if v <= 0: continue
            r0, r1 = (0.05 + 0.95 * math.sqrt(x / mx) for x in (cum, cum + v)); cum += v
            ax.add_patch(Wedge((cx, cy), R * r1, -(c + half), -(c - half), width=R * (r1 - r0), fc=g["colour"], ec="none", zorder=3))
    for t, x, y in (("N", cx, cy - R - pad), ("S", cx, cy + R + pad), ("W", cx - R - pad, cy), ("E", cx + R + pad, cy)):
        if t not in compass: continue
        ax.text(x, y, t, family=SANS, fontsize=9, color=MUTE, ha="center", va="center")


def render(key, cfg):
    groups, lat0, tot, oo = load(key, cfg)
    km = sum(g["len"] for g in groups)
    print(f'{cfg["name"]}: {len(groups)} lines, {km:.0f} km, order {oo:.2f}')
    verdict = ("Most track runs due north-south or east-west." if oo >= .5 else
               "Part grid, part diagonal: a few bearings clearly dominate." if oo >= .15 else
               "No bearing dominates. The lines bend and fan out in every direction.")

    fig = plt.figure(figsize=(8, 10), dpi=200, facecolor=BG)
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, 800); ax.set_ylim(1000, 0); ax.axis("off")
    ax.text(40, 78, cfg["name"], family=SERIF, fontsize=50, color=INK, va="center")
    ax.text(42, 135, verdict, family=SANS, fontsize=11.5, color=INK, va="center")
    ax.text(42, 158, f"Orientation order {oo:.2f}  (0 = no preferred direction, 1 = perfect grid)", family=SANS, fontsize=8.5, color=MUTE, va="center")

    draw_network(ax, groups, lat0, 760, 30, 200, 130)

    draw_rose(ax, 400, 410, 185, groups, tot)

    # one small rose per line, each scaled to itself
    n = len(groups); cols = 7 if n > 15 else 5 if n > 8 else 4; rows = math.ceil(n / cols)
    top, rh, cw = 645, min(105, 285 / rows), 720 / cols
    rr = rh * 0.36
    for i, g in enumerate(groups):
        x, y = 40 + cw * (i % cols) + cw / 2, top + rh * (i // cols) + rr
        ax.add_patch(Circle((x, y), rr, fc="none", ec=RING, lw=0.8, zorder=1))
        spokes(ax, x, y, rr, g["bins"], g["colour"], span=4.2, r_in=0.08)
        ax.text(x, y + rr + 13, g["label"], family=SANS, fontsize=8, color=g["colour"], ha="center", va="center")

    ax.text(40, 958, "Spoke length shows track leading away from the city center in that direction; each small rose is scaled to its own line.", family=SANS, fontsize=7, color=MUTE, va="center")
    ax.text(40, 976, "Orientation order uses both ways along the track. Shared track counts for each line. Data © OpenStreetMap contributors. Method after Geoff Boeing.", family=SANS, fontsize=7, color=MUTE, va="center")
    fig.savefig(HERE / "out" / f"{key}.png", facecolor=BG)
    plt.close(fig)


def combined():
    """All cities on one 4:5 sheet, most grid-like first."""
    cities = sorted(((cfg, *load(k, cfg)) for k, cfg in CITIES.items()), key=lambda c: -c[4])
    fig = plt.figure(figsize=(8, 10), dpi=300, facecolor=BG)
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, 800); ax.set_ylim(1000, 0); ax.axis("off")
    ax.text(24, 40, "Which way out of downtown?", family=SERIF, fontsize=31, color=INK, va="center")
    for i, (cfg, groups, lat0, tot, oo) in enumerate(cities):
        left, top = 12 + (i % 2) * 396, 74 + (i // 2) * 308
        ax.plot([left + 4, left + 380], [top, top], color=RING, lw=1)
        ax.text(left + 4, top + 20, cfg["name"], family=SERIF, fontsize=16, color=INK, va="center")
        ax.text(left + 4, top + 39, f"Order {oo:.2f}", family=SANS, fontsize=7.5, color=MUTE, va="center")
        draw_network(ax, groups, lat0, left + 380, top + 10, 60, 50, lw=0.6)
        draw_rose(ax, left + 190, top + 161, 143, groups, tot, half=2.6, compass="N", pad=7)
    fig.savefig(HERE / "out" / "combined.png", facecolor=BG)
    plt.close(fig)


if __name__ == "__main__":
    for k in (sys.argv[1:] or CITIES):
        combined() if k == "combined" else render(k, CITIES[k])
    if not sys.argv[1:]:
        combined()
