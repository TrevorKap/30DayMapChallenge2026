"""Render the Nile REM as two 4:5 posters: light/blue and dark/inferno."""
import os
import numpy as np
from scipy import ndimage
from matplotlib import colormaps
from matplotlib.colors import LinearSegmentedColormap
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(HERE, "data")
dem = np.load(os.path.join(D, "dem_filled.npy"))
rem = np.load(os.path.join(D, "rem.npy"))
h, w = dem.shape
w45 = round(h * 0.8)                       # crop to 4:5
x0 = (w - w45) // 2
dem, rem = dem[:, x0:x0 + w45], rem[:, x0:x0 + w45]

# hillshade (NW sun, 3x vertical exaggeration for desert texture)
cell = 34.4
gy, gx = np.gradient(dem * 3, cell)
slope = np.arctan(np.hypot(gx, gy))
aspect = np.arctan2(-gx, gy)
az, alt = np.radians(315), np.radians(45)
hs = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect - np.pi / 2)
hs = np.clip((hs - hs.min()) / (np.percentile(hs, 99.8) - hs.min()), 0, 1)[..., None]

CAP = 30.0                                   # meters above the river where color fades out
rem = ndimage.median_filter(rem, size=3)     # tame SRTM speckle on the floodplain
t = np.clip(rem / CAP, 0, 1)
alpha = (1 - t)[..., None]

FONT = "C:/Windows/Fonts/bahnschrift.ttf"


def font(size, style):
    f = ImageFont.truetype(FONT, size)
    f.set_variation_by_name(style)
    return f


def tracked(d, xy, text, f, fill, track):
    x, y = xy
    for ch in text:
        d.text((x, y), ch, font=f, fill=fill)
        x += d.textlength(ch, font=f) + track


def poster(name, base_lo, base_hi, cmap, ink, mute):
    base = np.array(base_lo) + (np.array(base_hi) - np.array(base_lo)) * hs
    col = cmap(1 - t)[..., :3] * 255
    col = col * (0.72 + 0.28 * hs)          # keep relief texture inside the color
    img = base * (1 - alpha) + col * alpha
    im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im)
    L, B = 130, h - 150
    tracked(d, (L, B - 470), "NILE RIVER", font(225, "Bold"), ink, 12)
    tracked(d, (L + 6, B - 210), "RELATIVE ELEVATION MODEL", font(66, "SemiBold"), ink, 10)
    d.multiline_text((L + 6, B - 110), "The Qena Bend, Egypt: Luxor to Nag Hammadi,\nheight above the river surface.",
                     font=font(40, "Regular"), fill=mute, spacing=10)
    d.text((L + 6, B + 10), "Elevation: SRTM via AWS Terrain Tiles. River: OpenStreetMap.",
           font=font(30, "Regular"), fill=mute)
    im.save(os.path.join(HERE, f"{name}.png"), optimize=True)
    im.resize((im.width // 3, im.height // 3), Image.LANCZOS).save(os.path.join(D, f"{name}-preview.png"))


blues = LinearSegmentedColormap.from_list("b", ["#dfe8f1", "#6fa3cf", "#2468a8", "#0d3d7a", "#061f4a"])
poster("nile-rem-light", (196, 201, 207), (246, 248, 250), blues, "#0b2c5a", "#3d4a5a")
poster("nile-rem-dark", (12, 12, 14), (60, 60, 64), colormaps["inferno"], "#fcf0a8", "#b9b2a0")
