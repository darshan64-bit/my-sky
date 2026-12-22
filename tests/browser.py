#!/usr/bin/env python3
"""Opens the website in Chrome, the way a visitor does, and fails on any script error.

GitHub runs this during the installation test. Do not run it on a Pi: Chrome needs too
much memory there. Pictures of each page go into the folder "pictures".

    python3 tests/browser.py http://127.0.0.1:5000 [settings code]
"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

SITE = sys.argv[1]
CODE = sys.argv[2] if len(sys.argv) > 2 else ""
PICTURES = Path("pictures")
SIZES = {"computer": {"width": 1366, "height": 768}, "phone": {"width": 393, "height": 852}}


def main():
    PICTURES.mkdir(exist_ok=True)
    errors = []
    with sync_playwright() as play:
        browser = play.chromium.launch(channel="chrome")
        for size, viewport in SIZES.items():
            page = browser.new_page(viewport=viewport)
            page.on("pageerror", lambda error, size=size: errors.append(f"{size}: {error.stack or error}"))
            page.goto(SITE)
            page.wait_for_timeout(8000)
            feed = page.inner_text("#feed")
            print(size, "says:", feed, flush=True)
            if feed != "Live airspace monitoring":
                errors.append(f"{size}: the page did not start, it says {feed!r}")
            page.screenshot(path=PICTURES / f"{size}-live.png")
            for view in ("history", "station", "about", "settings"):
                tab = page.locator(f".tabs a[data-view={view}]")
                if not tab.is_visible():
                    print(size, "has no tab", view)
                    continue
                tab.click(timeout=5000)
                page.wait_for_timeout(1500)
                if view == "settings" and CODE:
                    page.fill("#set-code", CODE)
                    page.press("#set-code", "Enter")
                    page.wait_for_selector("#set-form", state="visible", timeout=5000)
                page.screenshot(path=PICTURES / f"{size}-{view}.png", full_page=True)
            page.close()
        browser.close()
    for error in errors:
        print("FAIL", error, flush=True)
    raise SystemExit(1 if errors else 0)


if __name__ == "__main__":
    main()
