"""GEBCO_2020 (NOAA CoastWatch ERDDAP, keyless) -> ASCII Mariana Trench carousel (PDF, 1080x1350 slides)."""
import csv, os, html, urllib.request
import numpy as np
from playwright.sync_api import sync_playwright
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "ContentDrafts", "mariana-carousel")
os.makedirs(OUT, exist_ok=True)
ERDDAP = "https://coastwatch.pfeg.noaa.gov/erddap/griddap/GEBCO_2020.csv?elevation%5B({n}):{sy}:({s})%5D%5B({w}):{sx}:({e})%5D"


def grid(name, n, s, w, e, sy, sx):
    p = os.path.join(HERE, name)
    if not os.path.exists(p):
        urllib.request.urlretrieve(ERDDAP.format(n=n, s=s, w=w, e=e, sy=sy, sx=sx), p)
    a = np.array([[float(x) for x in r] for r in list(csv.reader(open(p)))[2:]])
    lats = np.unique(a[:, 0])[::-1]
    lons = np.unique(a[:, 1])
    Z = np.full((len(lats), len(lons)), np.nan)
    li = {v: i for i, v in enumerate(lats)}
    lj = {v: i for i, v in enumerate(lons)}
    for la, lo, z in a:
        Z[li[la], lj[lo]] = z
    return lats, lons, Z


def pool(lats, lons, Z, n, s, w, e, R, C):
    """per-cell mean/min/max over the sub-window"""
    r0, r1 = np.searchsorted(-lats, -n), np.searchsorted(-lats, -s)
    c0, c1 = np.searchsorted(lons, w), np.searchsorted(lons, e)
    ri = np.linspace(r0, r1, R + 1).astype(int)
    ci = np.linspace(c0, c1, C + 1).astype(int)

    def f(fn):
        return np.array([[fn(Z[ri[j]:max(ri[j + 1], ri[j] + 1), ci[i]:max(ci[i + 1], ci[i] + 1)])
                          for i in range(C)] for j in range(R)])
    return f(np.mean), f(np.min), f(np.max)


# dark ground, cool depth ramp, one amber accent for the hadal deep
BG, INK, DIM, LAND, AMBER = "#0a0f1a", "#dfe7f2", "#8493a8", "#e9e2cf", "#ffb03a"
SANS = "'Segoe UI','Helvetica Neue',Arial,sans-serif"


def spans(rows):
    out = []
    for r in rows:
        s, cur, buf = "", None, ""
        for ch, col in r:
            if col != cur:
                if buf:
                    s += f'<span style="color:{cur}">{html.escape(buf)}</span>'
                cur, buf = col, ""
            buf += ch
        s += f'<span style="color:{cur}">{html.escape(buf)}</span>'
        out.append(s)
    return "\n".join(out)


# ---- slide 2: whole trench ----
la, lo, Z = grid("gebco_full.csv", 25, 10, 140, 150, 10, 10)
N, S, W, E = 24.5, 10.5, 141.0, 149.5
R, C = 52, 64
M, Mn, Mx = pool(la, lo, Z, N, S, W, E, R, C)
CH = " .:+%@"
COL = ["#3b5069", "#4a7096", "#5f93b8", "#8fb9d6", "#c3dcec", "#f2f8fc"]
CON = {2: "2", 3: "4", 4: "6", 5: "8"}


def band(z):
    return 0 if z > 0 else min(5, int(-z // 2000)) + 1


full, plain = [], []
for j in range(R):
    row = []
    for i in range(C):
        if Mx[j, i] > 0:
            row.append(("#", LAND))
            continue
        if Mn[j, i] < -10000:
            row.append(("X", AMBER))
            continue
        k = band(M[j, i])
        c, col = CH[k - 1], COL[k - 1]
        nb = [band(M[y, x]) for y, x in ((j, i - 1), (j, i + 1), (j - 1, i), (j + 1, i))
              if 0 <= y < R and 0 <= x < C and Mx[y, x] <= 0]
        if k in CON and any(1 <= q < k for q in nb):
            c, col = CON[k], INK
        row.append((c, col))
    full.append(row)
    plain.append("".join(c for c, _ in row))
open(os.path.join(HERE, "ascii.txt"), "w").write("\n".join(plain) + "\n")


def rc(latv, lonv):
    return (N - latv) / (N - S) * R, (lonv - W) / (E - W) * C


di = np.unravel_index(np.nanargmin(Z), Z.shape)
DLAT, DLON, DZ = la[di[0]], lo[di[1]], Z[di]
assert round(DZ) == -10903, DZ

# ---- slide 3: Challenger Deep zoom, 1000 m bands ----
zn, zs, zw, ze = 12.4, 10.6, 141.5, 143.7
la2, lo2, Z2 = grid("gebco_zoom.csv", zn, zs, zw, ze, 3, 3)
R2, C2 = 25, 60
M2, _, _ = pool(la2, lo2, Z2, zn, zs, zw, ze, R2, C2)
CH2 = " .:-=+*%@"
COL2 = ["#2a3d57", "#35577a", "#41719a", "#5189b3", "#6aa2c9", "#8fbad8", "#b4d1e6", "#d8e8f3", "#fbfdff"]
z_rows = []
for j in range(R2):
    row = []
    for i in range(C2):
        z = M2[j, i]
        if z < -10000:
            row.append(("X", AMBER))
            continue
        k = max(0, min(8, int(-z // 1000) - 2))
        row.append((CH2[k], COL2[k]))
    z_rows.append(row)

# ---- slide 4: N-S transect through the deepest point (min-pooled so the deepest column stays honest) ----
ci_ = int(np.argmin(abs(lo - DLON)))
r0, r1 = np.searchsorted(-la, -14.0), np.searchsorted(-la, -10.0)
prof = Z[r0:r1, ci_]
PC, PR, ZMAX, EVEREST = 96, 24, 11000, 8849
pm = np.array([prof[c].min() for c in np.array_split(np.arange(len(prof)), PC)])
grid_p = [[(" ", INK)] * PC for _ in range(PR)]
for i, z in enumerate(pm):
    d = int(round(-z / ZMAX * (PR - 1)))
    for r in range(PR):
        if r < 1:
            grid_p[r][i] = ("~", COL[3])
        elif r > d:
            grid_p[r][i] = (":", COL[1])
        elif r == d:
            grid_p[r][i] = ("#", COL[4])
dcol = int(np.argmin(pm))
ev_rows = int(round(EVEREST / ZMAX * (PR - 1)))
for r in range(1, ev_rows):
    grid_p[r][dcol] = ("|", AMBER)
grid_p[ev_rows][dcol] = ("v", AMBER)

# ---- html ----
CSS = f"""
*{{box-sizing:border-box;margin:0;padding:0}}
html,body{{background:{BG};color:{INK};font-family:Consolas,'DejaVu Sans Mono',monospace}}
.s{{width:1080px;height:1350px;position:relative;overflow:hidden;padding:64px 60px;background:{BG}}}
h1{{font:700 92px/1.02 {SANS};letter-spacing:-2px}}
h2{{font:700 50px/1.06 {SANS};letter-spacing:-1px}}
.dek{{font:400 26px/1.3 {SANS};color:{DIM};margin-top:10px;max-width:960px}}
.k{{color:{DIM};font-size:20px;letter-spacing:1.5px;text-transform:uppercase}}
pre{{font-family:inherit;white-space:pre;position:absolute}}
.call{{position:absolute;font-family:{SANS};font-size:25px;line-height:1.25;color:{INK};background:{BG};border:1px solid {DIM};padding:8px 12px;white-space:nowrap}}
.call b{{display:block;color:{AMBER};font-size:30px}}
.call i{{font:normal 19px Consolas,monospace;color:{DIM}}}
.foot{{position:absolute;left:60px;right:60px;bottom:40px;display:flex;justify-content:space-between;font-size:19px;color:{DIM}}}
.tk{{position:absolute;font-size:17px;color:{DIM};letter-spacing:1px}}
.abs{{position:absolute}}
"""


def pre(rows, fs, lh, left, top):
    return f'<pre style="font-size:{fs}px;line-height:{lh}px;left:{left}px;top:{top}px">{spans(rows)}</pre>'


def foot(n):
    return f'<div class="foot"><span>GEBCO_2020 via NOAA CoastWatch ERDDAP</span><span>{n} / 5</span></div>'


def key(items):
    return " &nbsp; ".join(f'<span style="color:{c}">{ch}</span> {t}' for ch, c, t in items)


# slide 2 geometry (Consolas advance is 0.55 em)
FS, LH = 15, 18
cw = FS * 0.55
MAPL, MAPT = 60, 190


def at(latv, lonv):
    r, c = rc(latv, lonv)
    return MAPL + c * cw, MAPT + r * LH


def callout(latv, lonv, boxy, body, boxx=690):
    x, y = at(latv, lonv)
    return (f'<svg class="abs" style="left:0;top:0" width="1080" height="1350"><line x1="{x:.0f}" y1="{y:.0f}" '
            f'x2="{boxx}" y2="{boxy + 30}" stroke="{DIM}" stroke-width="1.5"/>'
            f'<circle cx="{x:.0f}" cy="{y:.0f}" r="9" fill="none" stroke="{AMBER}" stroke-width="2.5"/></svg>'
            f'<div class="call" style="left:{boxx}px;top:{boxy}px">{body}</div>')


lat_ticks = "".join(f'<div class="tk" style="left:{MAPL - 52}px;top:{MAPT + rc(l, W)[0] * LH - 10:.0f}px">{l}N</div>'
                    for l in range(12, 25, 4))
lon_ticks = "".join(f'<div class="tk" style="top:{MAPT + R * LH + 8:.0f}px;left:{MAPL + rc(S, l)[1] * cw - 22:.0f}px">{l}E</div>'
                    for l in range(142, 150, 2))
legend = (f'<div class="abs" style="left:{MAPL}px;top:{MAPT + R * LH + 44:.0f}px;font-size:19px;line-height:1.5">'
          + key([("#", LAND, "land"), ("&nbsp;", COL[0], "0-2 km"), (".", COL[1], "2-4"), (":", COL[2], "4-6"),
                 ("+", COL[3], "6-8"), ("%", COL[4], "8-10"), ("X", AMBER, "below 10 km")])
          + f'<br><span style="color:{DIM}">digits 2 4 6 8 mark contour lines, in km</span></div>')

s1 = f"""<div class="s"><div class="k">Prompting only</div>
<h1 style="margin-top:40px">The deepest place on Earth, in <span style="color:{AMBER}">{R * C:,}</span> characters</h1>
<p class="dek" style="margin-top:30px;font-size:33px">No map software, no basemap, no image. Real seafloor elevations printed as plain text.</p>
{pre(z_rows[8:18], 29, 46, 60, 590)}
<div class="abs" style="left:60px;right:60px;bottom:96px"><div style="font:700 150px/0.9 {SANS};color:{AMBER}">{-DZ:,.0f} m</div>
<div class="dek" style="font-size:30px">below sea level: the deepest sample in the GEBCO grid</div></div>
{foot(1)}</div>"""

s2 = f"""<div class="s"><h2>The Mariana Trench, 1,500 km of it</h2>
<p class="dek" style="font-size:24px">Mean depth per cell. The trench bends around the island arc.</p>
{lat_ticks}{pre(full, FS, LH, MAPL, MAPT)}{lon_ticks}
{callout(19.5, 148.4, 330, '<b>Pacific plate</b>dives under the arc here')}
{callout(13.45, 144.78, 820, '<b>Guam</b>above the trench wall')}
{callout(DLAT, DLON, 1010, f'<b>Challenger Deep</b>{-DZ:,.0f} m<br><i>{DLAT:.2f}N {DLON:.2f}E</i>')}
{legend}{foot(2)}</div>"""

FS3, LH3 = 29.6, 33
cw3 = FS3 * 0.55
ZL, ZT = 60, 215
cx = ZL + (DLON - zw) / (ze - zw) * C2 * cw3
cy = ZT + (zn - DLAT) / (zn - zs) * R2 * LH3
zb = ZT + R2 * LH3
s3 = f"""<div class="s"><h2>Zoomed in: the Challenger Deep basin</h2>
<p class="dek" style="font-size:24px">Each character is about 4 km wide. Denser means deeper.</p>
{pre(z_rows, FS3, LH3, ZL, ZT)}
<svg class="abs" style="left:0;top:0" width="1080" height="1350"><circle cx="{cx:.0f}" cy="{cy:.0f}" r="16" fill="none" stroke="{AMBER}" stroke-width="3"/>
<line x1="{cx:.0f}" y1="{cy + 16:.0f}" x2="{cx:.0f}" y2="{zb + 90:.0f}" stroke="{DIM}" stroke-width="1.5"/></svg>
<div class="call" style="left:{max(60, cx - 290):.0f}px;top:{zb + 90:.0f}px"><b>{-DZ:,.0f} m</b>deepest sample, {DLAT:.2f}N {DLON:.2f}E<br><i>Each X cell averages deeper than 10 km.</i></div>
<div class="abs" style="left:60px;top:{zb + 20:.0f}px;font-size:19px;line-height:1.5">
{key([("&nbsp;", COL2[0], "&lt;3 km"), (".", COL2[1], "3"), (":", COL2[2], "4"), ("-", COL2[3], "5"), ("=", COL2[4], "6"), ("+", COL2[5], "7"), ("*", COL2[6], "8"), ("%", COL2[7], "9"), ("@", COL2[8], "10+")])}</div>
{foot(3)}</div>"""

FS4, LH4 = 15.6, 32
cw4 = FS4 * 0.55
PL, PT = 60, 290
dep_x = PL + dcol * cw4
s4 = f"""<div class="s"><h2>Everest wouldn't reach the bottom</h2>
<p class="dek" style="font-size:24px">North-south slice through the deepest point, 14N to 10N. Vertical scale is stretched.</p>
{pre(grid_p, FS4, LH4, PL, PT)}
<div class="call" style="left:{dep_x + 30:.0f}px;top:{PT + LH4 * 3:.0f}px"><b>Everest: {EVEREST:,} m</b>the amber ruler<br><i>summit would sit {-DZ - EVEREST:,.0f} m underwater</i></div>
<div class="call" style="left:{PL}px;top:{PT + PR * LH4 + 36:.0f}px"><b>{-DZ:,.0f} m</b>seabed at the deepest column<br><i>Everest uses the commonly cited 8,849 m</i></div>
<div class="tk" style="left:{PL}px;top:{PT - 30}px">14N</div><div class="tk" style="left:{PL + PC * cw4 - 30:.0f}px;top:{PT - 30}px">10N</div>
{foot(4)}</div>"""

p_ = lambda n, h, t: f'<p style="margin-top:28px"><b style="color:{AMBER}">{n} {h}</b> {t}</p>'
s5 = f"""<div class="s"><div class="k">How it was made</div>
<h2 style="margin-top:30px;font-size:64px">Text in, seafloor out</h2>
<div style="margin-top:44px;font-size:30px;line-height:1.45;font-family:{SANS}">
{p_("1.", "Data.", "GEBCO_2020 global bathymetry, pulled from NOAA CoastWatch ERDDAP at 15 arc-second resolution. About 87,000 points in the full window.")}
{p_("2.", "Binning.", "Each character is the mean depth of its cell, in 2 km bands. Land is any cell with a point above sea level. X is any cell with a point below 10 km.")}
{p_("3.", "Contours.", "A digit replaces the fill where a cell borders a shallower band.")}
{p_("4.", "Output.", "Colored monospace text from one Python script. The same grid is saved as a plain .txt you can paste anywhere.")}</div>
<div class="abs" style="left:60px;right:60px;bottom:100px;font:26px {SANS};color:{DIM}">Day 10, Prompting only. Data: GEBCO Compilation Group (2020), GEBCO 2020 Grid.</div>
{foot(5)}</div>"""

page = (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>Mariana Trench in ASCII</title>'
        f'<style>{CSS}</style><body>{s1}{s2}{s3}{s4}{s5}</body></html>')
hp = os.path.join(HERE, "carousel.html")
open(hp, "w", encoding="utf-8").write(page)

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=2)
    pg.goto("file:///" + hp.replace("\\", "/"))
    pg.wait_for_timeout(500)
    imgs = []
    for i, el in enumerate(pg.query_selector_all(".s"), 1):
        f = os.path.join(OUT, f"slide{i}.png")
        el.screenshot(path=f)
        imgs.append(Image.open(f).convert("RGB"))
    b.close()
imgs[0].save(os.path.join(OUT, "mariana-carousel.pdf"), save_all=True, append_images=imgs[1:], resolution=144)
print("deepest", DZ, DLAT, DLON, "profile min", pm.min(), "col", dcol)
