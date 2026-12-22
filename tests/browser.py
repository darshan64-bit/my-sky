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

DEVICE_ZONE = "Pacific/Auckland"        # not the zone of the test station


def note(errors, text):
    """Print an error at once, so that it is seen even when the test stops later."""
    print("FAIL", text, flush=True)
    errors.append(text)


def use_device_zone(page, size, errors):
    """The time zone button fills in the zone of this device, and opens nothing."""
    page.click("#set-zone", timeout=5000)
    zone = page.input_value("#set-form input[name=time_zone]")
    if zone != DEVICE_ZONE:
        note(errors, f"{size}: the time zone button filled in {zone!r}")
    if page.locator("dialog[open]").count():
        note(errors, f"{size}: the time zone button opened a popup")
        page.keyboard.press("Escape")


def plane(name, number, lat, lon):
    return {"hex": f"40010{number}", "flight": name, "lat": lat, "lon": lon, "alt_baro": 30000, "gs": 440.0,
            "track": 0.0, "rssi": -20.0, "seen": 0.1, "seen_pos": 0.1}


# Whether a click on the close button of the card would reach it.
CAN_CLOSE = """() => {
    const button = document.querySelector('.leaflet-popup-close-button'), box = button?.getBoundingClientRect();
    return Boolean(box) && button.contains(document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2));
}"""


def cards(browser, errors):
    """The card of an aircraft on a computer, with made-up aircraft in the browser."""
    page = browser.new_page(viewport=SIZES["computer"])
    planes = {"AAA1": plane("AAA1", 1, 51.45, -0.6), "BBB2": plane("BBB2", 2, 51.35, 0.5), "CCC3": plane("CCC3", 3, 52.1, 0.0)}
    page.on("pageerror", lambda error: note(errors, f"cards: {error.stack or error}"))
    page.route("**/api/live*", lambda route: route.fulfill(json=list(planes.values())))
    page.goto(SITE)
    page.wait_for_timeout(5000)
    for name in ("AAA1", "BBB2", "AAA1", "BBB2"):
        page.locator(f".plane[aria-label='Aircraft {name}'] .shape").click(timeout=5000, force=True)
        page.wait_for_timeout(1500)
        card = page.locator(".leaflet-popup")
        if card.count() != 1 or name not in card.inner_text():
            note(errors, f"cards: the card of {name} did not stay open")
    page.screenshot(path=PICTURES / "card.png")
    page.keyboard.press("Escape")

    page.locator(".row", has_text="CCC3").click(timeout=5000)
    page.wait_for_timeout(2500)
    if not page.evaluate(CAN_CLOSE):
        note(errors, "cards: the close button cannot be reached after opening")
    for _ in range(12):                       # flies on towards the top of the map
        planes["CCC3"] = plane("CCC3", 3, planes["CCC3"]["lat"] + 0.04, 0.0)
        page.wait_for_timeout(1000)
    page.wait_for_timeout(1500)
    if not page.evaluate(CAN_CLOSE):
        note(errors, "cards: the close button left the map with the aircraft")
    del planes["CCC3"]
    page.wait_for_selector(".leaflet-popup .lost-bar", timeout=60000)
    page.wait_for_timeout(1500)
    if not page.evaluate(CAN_CLOSE):
        note(errors, "cards: the close button is hidden after the signal was lost")
    page.screenshot(path=PICTURES / "card-lost.png")
    page.keyboard.press("Escape")

    # The satellite server is not ours, so these pictures are only for looking at.
    page.locator(".row", has_text="AAA1").click(timeout=5000)
    page.click("[data-go3d]", timeout=5000)
    for seconds in (3, 5, 12):
        page.wait_for_timeout(seconds * 1000)
        ready = page.evaluate("[...document.querySelectorAll('#three-ground img')].filter(i => i.complete && i.naturalWidth).length")
        print("3D after", seconds, "more seconds:", ready, "of", page.locator("#three-ground img").count(), "pictures", flush=True)
        page.screenshot(path=PICTURES / f"3d-{seconds}.png")
    page.close()


HIDE = """hidden => {
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden });
    document.dispatchEvent(new Event('visibilitychange'));
}"""


def coming_back(browser, errors):
    """A page that was in the background shows the old aircraft calmly, and asks again at once."""
    page = browser.new_page(viewport=SIZES["phone"])
    page.on("pageerror", lambda error: note(errors, f"coming back: {error.stack or error}"))
    answers = {"on": True}

    def live(route):
        if answers["on"]:                     # otherwise the request hangs, like one that is frozen
            route.fulfill(json=[plane("AAA1", 1, 51.45, -0.6), plane("BBB2", 2, 51.35, 0.5)])

    def expect(feed, when, wait=0):
        page.wait_for_timeout(wait)
        found, shown = page.inner_text("#feed"), page.locator("#aircraft-list .row").count()
        print("coming back,", when + ":", found, shown, "aircraft", flush=True)
        if found != feed or shown != 2:
            note(errors, f"coming back, {when}: it says {found!r} with {shown} aircraft, not {feed!r} with 2")

    page.route("**/api/live*", live)
    page.goto(SITE)
    expect("Live airspace monitoring", "at first", 4000)
    answers["on"] = False
    page.wait_for_timeout(2000)               # a request hangs now
    page.evaluate(HIDE, True)
    page.wait_for_timeout(22000)
    page.evaluate(HIDE, False)
    expect("Updating…", "no answer yet", 1000)
    page.screenshot(path=PICTURES / "phone-coming-back.png")
    page.evaluate(HIDE, True)
    answers["on"] = True
    page.evaluate(HIDE, False)
    expect("Live airspace monitoring", "the Pi answers", 2000)
    page.evaluate(HIDE, True)
    answers["on"] = False
    page.reload()                             # the phone had dropped the page
    expect("Updating…", "loaded again", 3000)
    expect("No answer from the Pi yet", "after a long wait", 34000)
    page.close()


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
    if "Turn on in Settings" not in page.locator(".leaflet-popup").inner_text():
        note(errors, "the card does not say that the lookups are switched off")
    page.screenshot(path=PICTURES / "computer-all-off.png")


def main():
    PICTURES.mkdir(exist_ok=True)
    errors = []
    with sync_playwright() as play:
        browser = play.chromium.launch(channel="chrome")
        cards(browser, errors)
        coming_back(browser, errors)
        for size, viewport in SIZES.items():
            page = browser.new_page(viewport=viewport, timezone_id=DEVICE_ZONE)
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
                    use_device_zone(page, size, errors)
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
