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


def note(errors, text):
    """Print an error at once, so that it is seen even when the test stops later."""
    print("FAIL", text, flush=True)
    errors.append(text)


def switch_off(page, errors):
    """Switch the history and the lookups off, and save, like an owner does."""
    page.on("dialog", lambda dialog: dialog.accept())
    page.goto(SITE + "/#settings")
    page.reload()
    page.wait_for_selector("#set-form", state="visible", timeout=8000)
    for name in ("history", "aircraft_lookups", "route_lookups", "place_names"):
        page.locator(f"#set-form input[name={name}]").uncheck()
    page.click("#set-save")
    page.wait_for_timeout(5000)
    print("after saving:", page.inner_text("#set-note"), flush=True)
    if page.locator(".tabs a[data-view=history]").is_visible():
        note(errors, "the History tab is still there")
    page.screenshot(path=PICTURES / "computer-saved.png", full_page=True)
    page.goto(SITE + "/#live")
    page.wait_for_timeout(4000)
    page.locator(".row").first.click(timeout=5000)
    page.wait_for_timeout(2000)
    page.screenshot(path=PICTURES / "computer-all-off.png")


def main():
    PICTURES.mkdir(exist_ok=True)
    errors = []
    with sync_playwright() as play:
        browser = play.chromium.launch(channel="chrome")
        for size, viewport in SIZES.items():
            page = browser.new_page(viewport=viewport)
            page.on("pageerror", lambda error, size=size: note(errors, f"{size}: {error.stack or error}"))
            page.on("console", lambda line, size=size: line.type == "error" and print(size, "console:", line.text, line.location, flush=True))
            page.goto(SITE)
            page.wait_for_timeout(8000)
            feed = page.inner_text("#feed")
            print(size, "says:", feed, flush=True)
            if feed != "Live airspace monitoring":
                note(errors, f"{size}: the page did not start, it says {feed!r}")
                break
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
            page.goto(SITE + "/#live")
            page.locator('.record[data-record="distance"]').click(timeout=5000)
            page.wait_for_timeout(500)
            page.screenshot(path=PICTURES / f"{size}-records.png")
            page.click("#records-close")
            page.goto(SITE + "/#station")
            page.wait_for_timeout(1500)
            page.click("#trends-open")
            page.wait_for_timeout(2500)
            page.screenshot(path=PICTURES / f"{size}-trends.png")
            if CODE and size == "computer":
                switch_off(page, errors)
            page.close()
        browser.close()
    raise SystemExit(1 if errors else 0)


if __name__ == "__main__":
    main()
