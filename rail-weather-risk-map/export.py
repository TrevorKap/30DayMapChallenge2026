"""Render the 4:5 feed image from index.html.  Run: python export.py  (needs playwright)"""
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).parent
with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=2)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto((ROOT / "index.html").resolve().as_uri() + "?export")
    page.wait_for_load_state("networkidle")
    page.evaluate("document.fonts.ready")
    page.wait_for_timeout(800)
    page.screenshot(path=ROOT / "linkedin-4x5.png")
    browser.close()
    assert not errors, errors
