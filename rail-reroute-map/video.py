"""Record city pairs and closures -> rail-reroute.mp4. Needs the page served on :8781, Chrome, ffmpeg."""
import pathlib, subprocess, tempfile
from playwright.sync_api import sync_playwright

SCENES = [
    ("Chicago", "Seattle"),
    ("Los Angeles", "Portland"),
    ("Chicago", "Los Angeles"),
    ("Gillette (Powder River coal)", "Houston"),
    ("Chicago", "Fort Worth"),  # contrast: a network with plenty of other ways
]
FPS, DRAW = 30, 24  # DRAW = frames the detour takes to appear

tmp = pathlib.Path(tempfile.mkdtemp())
shots = []  # (file, seconds)

def shot(page, seconds):
    f = tmp / f"{len(shots):05}.png"
    page.screenshot(path=f)
    shots.append((f, seconds))

with sync_playwright() as p:
    page = p.chromium.launch(channel="chrome").new_page(
        viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
    page.goto("http://localhost:8781/", wait_until="networkidle")
    page.wait_for_function("base !== null")
    page.evaluate("document.fonts.ready")
    for a, b in SCENES:
        page.select_option("#from", a)
        page.select_option("#to", b)
        shot(page, 1.2)
        page.click("#worst")
        # detour ids run destination -> origin, so reveal them backwards, paced by miles
        page.evaluate("""() => {
          const els = [...document.querySelectorAll('path.detour')].reverse();
          const total = d3.sum(els, e => segs[e.__data__][2]);
          let run = 0;
          const at = els.map(e => (run += segs[e.__data__][2]) / total);
          window.reveal = t => els.forEach((e, i) => e.style.display = at[i] <= t ? '' : 'none');
          reveal(0);
        }""")
        shot(page, 0.4)
        for i in range(1, DRAW + 1):
            page.evaluate("t => reveal(t)", i / DRAW + 1e-9)
            shot(page, 1 / FPS)
        shot(page, 1.2)

listing = tmp / "frames.txt"
listing.write_text("".join(f"file '{f.as_posix()}'\nduration {s:.5f}\n" for f, s in shots)
                   + f"file '{shots[-1][0].as_posix()}'\n")
out = pathlib.Path(__file__).with_name("rail-reroute.mp4")
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", listing,
                "-vf", f"fps={FPS},format=yuv420p", "-c:v", "libx264", "-crf", "18",
                "-movflags", "+faststart", out], check=True)
print(out, round(sum(s for _, s in shots), 1), "s")
