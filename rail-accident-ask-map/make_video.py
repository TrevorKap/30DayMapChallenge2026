"""Record a screen tour of the page as video/ask-the-accident-reports.mp4 (1920x1080, 60 fps).

    python make_video.py        # needs playwright (with Chrome) and ffmpeg; takes a few minutes

Frames are rendered one at a time rather than screen-recorded: the script owns the clock,
so the camera, the pointer and the page's CSS animations move evenly, and no frame is
taken before the map tiles under it have loaded.
"""
import math
import random
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent
OUT = HERE / "video" / "ask-the-accident-reports.mp4"
PORT, FPS, W, H = 8782, 60, 1440, 810

SETUP = """
// the page asks for a camera move; remember the target and let the recorder fly there
maplibregl.Map.prototype.flyTo = function (o) {
  window.cam = this;
  const m = maplibregl.MercatorCoordinate.fromLngLat(o.center), off = o.offset || [0, 0];
  const world = 512 * 2 ** o.zoom, here = maplibregl.MercatorCoordinate.fromLngLat(this.getCenter());
  window.flight = path([here.x * 512, here.y * 512, innerWidth / 2 ** this.getZoom()],
                       [(m.x - off[0] / world) * 512, (m.y - off[1] / world) * 512, innerWidth / 2 ** o.zoom]);
  return this;
};
// van Wijk zoom-and-pan (as in d3.interpolateZoom): pulls out, travels, settles
function path([x0, y0, w0], [x1, y1, w1]) {
  const rho = Math.SQRT2, dx = x1 - x0, dy = y1 - y0, d2 = dx * dx + dy * dy, d = Math.sqrt(d2);
  if (d < 1e-6) {
    const S = Math.log(w1 / w0) / rho;
    return { length: Math.abs(S), at: t => [x0, y0, w0 * Math.exp(rho * t * S)] };
  }
  const r = (w, sign) => { const b = (w1 * w1 - w0 * w0 + sign * 4 * d2) / (4 * w * d); return Math.log(Math.sqrt(b * b + 1) - b); };
  const r0 = r(w0, 1), S = (r(w1, -1) - r0) / rho;
  return { length: Math.abs(S), at: t => {
    const k = rho * t * S + r0, u = w0 / (2 * d) * (Math.cosh(r0) * Math.tanh(k) - Math.sinh(r0));
    return [x0 + u * dx, y0 + u * dy, w0 * Math.cosh(r0) / Math.cosh(k)];
  } };
}
window.fly = async t => {
  const [x, y, w] = window.flight.at(t);
  window.cam.jumpTo({ center: new maplibregl.MercatorCoordinate(x / 512, y / 512).toLngLat(), zoom: Math.log2(innerWidth / w) });
  const frame = () => new Promise(requestAnimationFrame), until = performance.now() + 4000;
  do await frame(); while (!window.cam.areTilesLoaded() && performance.now() < until);
};
// CSS animations advance by video time, not wall time
const born = new WeakMap();
window.tick = ms => {
  for (const a of document.getAnimations()) {
    if (!born.has(a)) born.set(a, ms);
    a.pause();
    a.currentTime = ms - born.get(a);
  }
};
// headless Chrome draws no pointer, so the page gets one
const c = document.createElement("div");
const svg = (w, h, d) => `<svg width="${w}" height="${h}" viewBox="0 0 ${w / 2} ${h / 2}"><path d="${d}" fill="#111" stroke="#fff"/></svg>`;
const ARROW = svg(26, 32, "M1 1v12l3-3 2 5 3-1-2-5h5z"), BEAM = svg(18, 32, "M2 1h5v2H5.5v10H7v2H2v-2h1.500V3H2z");
c.style.cssText = "position:fixed;left:0;top:0;z-index:999;pointer-events:none;filter:drop-shadow(0 1px 1px rgba(0,0,0,.3))";
document.body.append(c);
window.pointer = (x, y, pressed) => {
  const beam = document.elementFromPoint(x, y)?.tagName === "INPUT";
  if (c.dataset.beam !== String(beam)) { c.dataset.beam = beam; c.innerHTML = beam ? BEAM : ARROW; }
  const [dx, dy] = beam ? [9, 16] : [2, 2];
  c.style.transformOrigin = `${dx}px ${dy}px`;
  c.style.transform = `translate(${x - dx}px,${y - dy}px) scale(${pressed ? .86 : 1})`;
};
"""


def ease(t):
    """Minimum-jerk: how a hand starts, travels and settles."""
    return t * t * t * (t * (t * 6 - 15) + 10)


class Film:
    def __init__(self, page, ffmpeg):
        self.page, self.ffmpeg = page, ffmpeg
        self.frames, self.at, self.last = 0, (980.0, 620.0), b""
        self.rng = random.Random(4)  # same tour every run

    def write(self, count=1):
        for _ in range(count):
            self.ffmpeg.stdin.write(self.last)
        self.frames += count

    def shoot(self, pressed=False):
        self.page.evaluate("([x, y, p, ms]) => { pointer(x, y, p); tick(ms) }", [*self.at, pressed, self.frames * 1000 / FPS])
        self.last = self.page.screenshot(type="jpeg", quality=94, caret="initial", animations="allow")
        self.write()

    def run(self, seconds):
        """Frame by frame, for anything that is moving."""
        for _ in range(max(1, round(seconds * FPS))):
            self.shoot()

    def hold(self, seconds):
        self.shoot()
        self.write(round(seconds * FPS) - 1)

    def move(self, x, y):
        """Curved, eased path; longer trips take a little longer."""
        (x0, y0), dist = self.at, math.dist(self.at, (x, y))
        steps = round(FPS * min(0.95, 0.35 + 0.12 * math.log2(1 + dist / 40)))
        bend = self.rng.uniform(0.07, 0.14) * (1 if x < x0 else -1)
        cx, cy = (x0 + x) / 2 - (y - y0) * bend, (y0 + y) / 2 + (x - x0) * bend
        for i in range(1, steps + 1):
            t = ease(i / steps)
            self.at = ((1 - t) ** 2 * x0 + 2 * (1 - t) * t * cx + t * t * x,
                       (1 - t) ** 2 * y0 + 2 * (1 - t) * t * cy + t * t * y)
            self.page.mouse.move(*self.at)
            self.shoot()

    def click(self, selector, across=0.5, then=None):
        box = self.page.locator(selector).bounding_box()
        self.move(box["x"] + box["width"] * across + self.rng.uniform(-6, 6),
                  box["y"] + box["height"] * 0.5 + self.rng.uniform(-4, 4))
        self.run(0.08)
        self.page.mouse.down()
        for _ in range(6):
            self.shoot(pressed=True)
        self.page.mouse.up()
        if then:
            then()

    def fly(self):
        """Run the camera move the page just asked for."""
        seconds = min(2.6, max(1.3, self.page.evaluate("flight.length") * 0.55))
        steps = round(seconds * FPS)
        popup = "o => document.querySelectorAll('.maplibregl-popup').forEach(p => p.style.opacity = o)"
        self.page.evaluate(popup, 0)  # the popup waits for the camera to arrive
        for i in range(1, steps + 1):
            self.page.evaluate("t => fly(t)", ease(i / steps))
            self.shoot()
        for i in range(1, 19):
            self.page.evaluate(popup, ease(i / 18))
            self.shoot()
        self.run(0.1)  # labels finish fading in

    def ask(self, question):
        self.click("#q", across=0.62)
        self.page.keyboard.press("Control+a")
        self.run(0.1)
        for ch in question:
            self.page.keyboard.type(ch)
            self.shoot()
            self.write(round(self.rng.uniform(2, 6)) + (5 if ch == " " else 0))
        self.run(0.12)
        self.page.evaluate("document.querySelector('#status').textContent = ''")
        self.page.keyboard.press("Enter")
        self.page.wait_for_function("document.querySelector('#status').textContent.startsWith('Top ten')")
        self.run(0.08)
        self.move(self.rng.uniform(700, 820), self.rng.uniform(560, 640))  # step aside to look
        self.fly()


def tour(film):
    film.hold(1.0)
    film.click("#results li:nth-child(2) button", across=0.85, then=film.fly)
    film.hold(1.3)
    film.ask("hot box bearing failure")
    film.hold(0.6)
    film.click("#results li:nth-child(1) button", across=0.85, then=film.fly)
    film.hold(1.3)
    film.ask("Snow and ice derailed a train")
    film.hold(0.9)
    assert film.page.locator("#results li").count() == 10
    film.click("#toggle", then=lambda: film.run(0.2))
    film.move(520, 520)
    film.hold(3)


def main():
    server = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "-d", str(HERE)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        with sync_playwright() as p:
            time.sleep(1)
            browser = p.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=4 / 3)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"http://localhost:{PORT}/index.html")
            page.wait_for_selector("#results li", timeout=120000)
            page.wait_for_timeout(7000)  # basemap tiles
            page.add_script_tag(content=SETUP)
            OUT.parent.mkdir(exist_ok=True)
            ffmpeg = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-i", "-",
                                       "-vf", "scale=1920:1080:flags=lanczos,format=yuv420p",
                                       "-c:v", "libx264", "-crf", "19", "-movflags", "+faststart", str(OUT)],
                                      stdin=subprocess.PIPE)
            page.evaluate("tick(-1e6)")  # the opening shot starts with the list already in place
            film = Film(page, ffmpeg)
            tour(film)
            ffmpeg.stdin.close()
            assert ffmpeg.wait() == 0, "ffmpeg failed"
            browser.close()
            assert not errors, errors
            print(f"{film.frames / FPS:.1f} s -> {OUT}")
    finally:
        server.terminate()


if __name__ == "__main__":
    main()
