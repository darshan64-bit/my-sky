#!/usr/bin/env python3
"""Opens the website in Chrome, the way a visitor does, and fails on any script error.

GitHub runs this during the installation test. Do not run it on a Pi: Chrome needs too
much memory there. Pictures of each page go into the folder "pictures".

    python3 tests/browser.py http://127.0.0.1:5000 [settings code]
"""

import sys
from pathlib import Path

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

SITE = sys.argv[1]
CODE = sys.argv[2] if len(sys.argv) > 2 else ""
PICTURES = Path("pictures")
SIZES = {"phone": {"width": 393, "height": 852}, "computer": {"width": 1366, "height": 768}}   # the computer last: it switches things off

DEVICE_ZONE = "Pacific/Auckland"        # not the zone of the test station


def note(errors, text):
    """Print an error at once, so that it is seen even when the test stops later."""
    print("FAIL", text, flush=True)
    errors.append(text)


def open_group(page, name):
    """Open one of the four groups on the Settings page."""
    if page.get_attribute(f"#part-{name}", "aria-expanded") != "true":
        page.click(f"#part-{name}", timeout=5000)


def the_settings(page, size, errors):
    """Four groups, of which one is open. Save says what is new, and nothing is lost when another group is opened."""
    changed = lambda: page.inner_text("#set-changed")
    if not page.is_disabled("#set-save"):
        note(errors, f"{size}: Save can be pressed though nothing is new: {changed()!r}")
    open_group(page, "maps")
    open_ones = page.eval_on_selector_all(".set-panel", "panels => panels.filter(panel => !panel.hidden).map(panel => panel.id)")
    if open_ones != ["panel-maps"]:
        note(errors, f"{size}: these groups are open: {open_ones}")
    page.screenshot(path=PICTURES / f"{size}-settings-maps.png")
    for name in ("map_key", "esri_key", "openweather_key"):
        page.click(f'[data-how="{name}"]', timeout=5000)
        page.wait_for_timeout(300)
        box = page.locator("#key-how").bounding_box()
        if page.locator("#key-how-steps li").count() < 3 or box["x"] < 0 or box["y"] < 0 or box["y"] + box["height"] > page.viewport_size["height"]:
            note(errors, f"{size}: the steps for {name} are not all in sight: {box}")
        if name == "esri_key":
            page.screenshot(path=PICTURES / f"{size}-settings-key.png")
        page.click("#key-how-close")
    page.fill("#set-esri_key", "typed-and-kept")
    open_group(page, "flights")
    page.screenshot(path=PICTURES / f"{size}-settings-flights.png")
    page.click("#set-reset")
    if not changed().startswith("2 changes"):
        note(errors, f"{size}: two things are new, and it says {changed()!r}")
    save = page.locator("#set-save").bounding_box()
    if save["y"] < 0 or save["y"] + save["height"] > page.viewport_size["height"]:
        note(errors, f"{size}: Save is not in sight: {save}")
    open_group(page, "system")
    page.screenshot(path=PICTURES / f"{size}-settings-system.png")
    page.click("#part-flights")
    page.click("#set-reset")
    open_group(page, "maps")
    if page.input_value("#set-esri_key") != "typed-and-kept":
        note(errors, f"{size}: a typed key is lost when another group is opened")
    page.fill("#set-esri_key", "")
    # A saved key: only dots, and both buttons can be undone.
    page.evaluate("saved.map_key = true; setKey(document.querySelector('[data-name=map_key]'), ''); paintChanges();")
    row = page.locator('.set-row[data-name="map_key"]')
    seen = lambda: [row.locator("input").is_visible(), *(row.locator(f'[data-key="{name}"]').is_visible() for name in ("replace", "remove", ""))]
    states = [seen()]
    for name in ("replace", "", "remove", ""):
        row.locator(f'[data-key="{name}"]').click()
        states.append(seen())
        if name == "remove" and not changed().startswith("1 change"):
            note(errors, f"{size}: a key that goes is no change: {changed()!r}")
    dots, typing, going = [False, True, True, False], [True, False, False, True], [False, False, False, True]
    if states != [dots, typing, dots, going, dots]:
        note(errors, f"{size}: the buttons of a saved key are wrong: {states}")
    page.evaluate("saved.map_key = false; setKey(document.querySelector('[data-name=map_key]'), ''); paintChanges();")


def use_device_zone(page, size, errors):
    """The time zone button fills in the zone of this device, and opens nothing."""
    open_group(page, "station")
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


def route(start, end, certain):
    """The answer about a flight. certain: 0 not confirmed, 2 the aircraft flies that way."""
    def airport(name):
        return {"iata": name, "city": name.title(), "latitude": 48.1, "longitude": 16.6}
    return {"origin": airport(start), "destination": airport(end), "route_certain": certain}


# How many of the numbers at the top can be seen, and nothing covers them.
NUMBERS = """() => [...document.querySelectorAll('#live-count, .stats dd')].filter(el => {
    const box = el.getBoundingClientRect(), top = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
    return box.width && box.left >= 0 && box.right <= innerWidth && Boolean(top?.closest('.top'));
}).length"""


# Where the sections of the menu are. They must not move when you go to another page.
MENU = "() => [...document.querySelectorAll('.tabs a')].map(a => a.getBoundingClientRect()).map(b => [b.x, b.y, b.width].map(Math.round))"


# The map paints its aircraft on one canvas, only an opened one is an element. Where is this one on the screen?
SPOT = """name => {
    const plane = [...planes.values()].find(plane => flightOf(plane.a) === name), box = map.getContainer().getBoundingClientRect();
    const at = map.latLngToContainerPoint([plane.a.lat, plane.a.lon]);
    return [box.x + at.x, box.y + at.y];
}"""
# Can it be seen there? For the canvas, its own colours decide.
DRAWN = """name => {
    const element = document.querySelector(`.plane[aria-label='Aircraft ${name}']`);
    if (element) return element.checkVisibility();
    const plane = [...planes.values()].find(plane => flightOf(plane.a) === name);
    if (!plane) return false;
    const at = map.latLngToLayerPoint([plane.a.lat, plane.a.lon]).subtract(crowd.corner).multiplyBy(crowd.dots).round();
    return crowd.sheet.getContext('2d').getImageData(at.x - 2, at.y - 2, 5, 5).data.some((value, i) => i % 4 === 3 && value > 100);
}"""


def cards(browser, errors):
    """The card of an aircraft, with made-up aircraft and routes in the browser."""
    page = browser.new_page(viewport=SIZES["computer"])
    planes = {"AAA1": plane("AAA1", 1, 51.45, -0.6), "BBB2": plane("BBB2", 2, 51.35, 0.5), "CCC3": plane("CCC3", 3, 52.1, 0.0)}
    answer = route("VIE", "ZRH", 0)
    page.on("pageerror", lambda error: note(errors, f"cards: {error.stack or error}"))
    page.route("**/api/live*", lambda request: request.fulfill(json=list(planes.values())))
    page.route("**/api/aircraft-details*", lambda request: request.fulfill(json=answer))
    page.goto(SITE)
    page.wait_for_timeout(5000)
    for name in ("AAA1", "BBB2", "AAA1", "BBB2"):
        page.mouse.click(*page.evaluate(SPOT, name))
        page.wait_for_timeout(1500)
        if not page.is_visible("#sheet") or name not in page.inner_text("#sheet"):
            note(errors, f"cards: the card of {name} did not stay open")
    if page.evaluate(NUMBERS) != 6:
        note(errors, f"cards: only {page.evaluate(NUMBERS)} of the 6 numbers can be seen next to a card")
    page.screenshot(path=PICTURES / "card.png")
    page.keyboard.press("Escape")
    if page.is_visible("#sheet") or not page.is_visible(".row >> nth=0"):
        note(errors, "cards: Esc does not go back to the list")

    # Type and registration come a moment later than the aircraft: its card and its shape follow by themselves.
    page.locator(".row", has_text="BBB2").click(timeout=5000)
    page.wait_for_timeout(1000)
    before = page.locator(".plane[aria-label='Aircraft BBB2'] .shape").get_attribute("style")
    planes["BBB2"].update(t="A388", r="G-TEST")
    page.wait_for_timeout(6000)
    if "G-TEST" not in page.inner_text("#sheet") or "Airbus A380" not in page.inner_text("#sheet"):
        note(errors, "cards: type and registration do not appear once they are known")
    if page.locator(".plane[aria-label='Aircraft BBB2'] .shape").get_attribute("style") == before:
        note(errors, "cards: the shape on the map does not follow the type")
    page.keyboard.press("Escape")

    # The route is only written down, and later the flight shows that it is another one.
    page.locator(".row", has_text="CCC3").click(timeout=5000)
    page.wait_for_timeout(2500)
    if "ZRH" not in page.inner_text("#sheet") or "Not confirmed yet" not in page.inner_text("#sheet"):
        note(errors, "cards: a route that is not confirmed does not say so")
    answer.update(route("VIE", "LHR", 2))
    page.wait_for_timeout(18000)
    if "LHR" not in page.inner_text("#sheet") or "Not confirmed" in page.inner_text("#sheet"):
        note(errors, "cards: a wrong route is not corrected")
    del planes["CCC3"]
    page.wait_for_selector("#sheet .lost-bar", timeout=60000)
    page.screenshot(path=PICTURES / "card-lost.png")
    page.click("#sheet-back")

    # The 3D view. The satellite server is not ours, so missing pictures are no error.
    page.locator(".row", has_text="AAA1").click(timeout=5000)
    page.click("[data-go3d]", timeout=5000)
    page.wait_for_timeout(15000)
    if page.evaluate("!land"):
        print("3D: no WebGL in this browser, it says:", page.inner_text("#three-note"), flush=True)
    else:
        print("3D:", page.evaluate("land.list.length"), "pieces of ground,", page.evaluate("land.pictures"), "pictures on their way", flush=True)
        if not page.evaluate("land.list.length") or page.evaluate("drawThree(), land.gl.getError()"):
            note(errors, "3D: nothing is drawn")
    # Drawing without a graphics chip is slow, so it pauses for the picture.
    page.evaluate("() => { redrawThree = () => {}; clearTimeout(three.later); cancelAnimationFrame(three.frame); three.frame = 0; }")
    page.screenshot(path=PICTURES / "3d.png")
    page.click("#three-close")
    try:
        page.wait_for_function("() => !$('three').open && !land", timeout=8000)
    except Exception:
        note(errors, "3D: it does not close")
    page.close()


def sort_and_filter(browser, errors):
    """The list sorted and filtered, the technical data, and an open card that leaves the other aircraft as they are."""
    page = browser.new_page(viewport=SIZES["computer"])
    planes = [{**plane("AAA1", 1, 51.45, -0.6), "baro_rate": 1500, "mach": 0.784}, {**plane("BBB2", 2, 51.35, 0.9), "alt_baro": 38000}, {**plane("CCC3", 3, 52.1, 0.0), "alt_baro": 5000}]
    page.on("pageerror", lambda error: note(errors, f"sort and filter: {error.stack or error}"))
    page.route("**/api/live*", lambda request: request.fulfill(json=planes))
    page.route("**/api/aircraft-details*", lambda request: request.fulfill(json={}))
    page.goto(SITE)
    page.wait_for_timeout(4000)

    def expect(names, when):
        """These aircraft, in this order in the list, and the same ones on the map."""
        page.wait_for_timeout(500)
        text = page.inner_text("#aircraft-list")
        listed = sorted((name for name in ("AAA1", "BBB2", "CCC3") if name in text), key=text.index)
        mapped = [name for name in ("AAA1", "BBB2", "CCC3") if page.evaluate(DRAWN, name)]
        if listed != names or mapped != sorted(names):
            note(errors, f"sort and filter, {when}: {listed} in the list and {mapped} on the map, not {names}")

    page.click("#sift-open", timeout=5000)
    page.select_option("#sift-order", "high")
    expect(["BBB2", "AAA1", "CCC3"], "the highest first")
    page.click("#sift button:text('Climbing')")
    expect(["AAA1"], "only climbing ones")
    page.screenshot(path=PICTURES / "filter.png")
    page.click("#sift-clear")
    page.fill("#sift-text", "ccc")
    expect(["CCC3"], "a part of the callsign")
    page.click("#sift-clear")
    page.click("#sift-close")
    expect(["BBB2", "AAA1", "CCC3"], "all again")

    page.locator(".row", has_text="AAA1").click(timeout=5000)
    page.wait_for_timeout(1000)
    if page.evaluate("[...planes.values()].some(plane => plane.seen < 1) || [...document.querySelectorAll('.plane')].some(el => getComputedStyle(el).opacity < 1)"):
        note(errors, "sort and filter: the other aircraft fade when a card is open")
    page.click("#nerd-more")
    page.wait_for_timeout(700)
    if "0.784" not in page.inner_text("#nerd"):
        note(errors, "sort and filter: the technical data does not show the Mach number")
    page.evaluate("document.querySelector('#sheet').scrollTop = 9999")
    page.wait_for_timeout(300)
    name = page.locator("#sheet-head b").bounding_box()
    if page.evaluate("([x, y]) => document.elementFromPoint(x, y)?.closest('#sheet-head') == null", [name["x"] + 5, name["y"] + 8]):
        note(errors, "sort and filter: the name of the aircraft is covered when its card is scrolled")
    page.screenshot(path=PICTURES / "technical-data.png")
    page.close()


def on_a_phone(browser, errors):
    """The list that is pulled up and down, the card, and "Look up"."""
    page = browser.new_page(viewport=SIZES["phone"], has_touch=True)
    planes = [plane("AAA1", 1, 51.45, -0.6), plane("BBB2", 2, 51.35, 0.5), plane("CCC3", 3, 52.1, 0.0)]
    page.on("pageerror", lambda error: note(errors, f"on a phone: {error.stack or error}"))
    page.route("**/api/live*", lambda request: request.fulfill(json=planes))
    page.goto(SITE)
    page.wait_for_timeout(4000)

    def pull(start, end, stop):
        page.mouse.move(190, start)
        page.mouse.down()
        page.mouse.move(190, end, steps=8)
        page.mouse.up()
        page.wait_for_timeout(700)
        if page.evaluate("document.body.dataset.stop") != stop:
            note(errors, f"on a phone: the list is {page.evaluate('document.body.dataset.stop')} after the pull, not {stop}")
        return page.locator(".traffic").bounding_box()["y"] + 12

    top = pull(page.locator(".traffic").bounding_box()["y"] + 12, 120, "full")
    pull(top, 800, "peek")
    page.evaluate("setStop('mid')")
    page.wait_for_timeout(700)
    page.locator(".row", has_text="AAA1").tap(timeout=5000)
    page.wait_for_timeout(1500)
    if not page.is_visible("#sheet") or page.evaluate(NUMBERS) != 6:
        note(errors, f"on a phone: card open {page.is_visible('#sheet')}, {page.evaluate(NUMBERS)} of the 6 numbers can be seen")
    page.screenshot(path=PICTURES / "phone-card.png")
    page.tap("#sheet-close")

    page.tap("#sky-toggle")
    page.wait_for_timeout(2000)
    found = page.evaluate("[...new Set(skyView.hits.map(hit => hit.hex))].length")
    if found != 3:
        note(errors, f"on a phone: {found} of the 3 aircraft can be found in the sky")
    page.screenshot(path=PICTURES / "phone-sky.png")
    page.tap("#sky-toggle")
    page.wait_for_timeout(1200)
    if not page.is_visible("#map"):
        note(errors, "on a phone: the map does not come back")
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
    expect("Updating…", "no answer yet", 1500)
    if not page.locator("#catching.on").count():
        note(errors, "coming back: the sign that the page is catching up is missing")
    page.screenshot(path=PICTURES / "phone-coming-back.png")
    page.evaluate(HIDE, True)
    answers["on"] = True
    page.evaluate(HIDE, False)
    expect("Live airspace monitoring", "the Pi answers", 2500)
    if page.locator("#catching.on").count():
        note(errors, "coming back: the sign stays although the data is there")
    page.evaluate(HIDE, True)
    answers["on"] = False
    page.reload()                             # the phone had dropped the page
    expect("Updating…", "loaded again", 3000)
    expect("No answer from the Pi yet", "after a long wait", 34000)
    page.close()


def on_the_map(browser, errors):
    """The labels can be switched off, Look up can be turned, and 3D does not keep a flight that is gone."""
    page = browser.new_page(viewport=SIZES["computer"])
    page.on("pageerror", lambda error: note(errors, f"on the map: {error.stack or error}"))
    page.add_init_script("{ const now = Date.now.bind(Date); let more = 0; Date.now = () => now() + more; window.jump = ms => { more += ms; }; }")
    heard = [plane("AAA1", 1, 51.45, -0.6), plane("BBB2", 2, 51.35, 0.5)]
    under_way = None            # a list: the next requests wait in it for their answer

    def live(route):
        if under_way is None:
            route.fulfill(json=heard)
        else:
            under_way.append(route)

    page.route("**/api/live*", live)

    def labels(expected, when):
        page.wait_for_timeout(1500)
        found = page.evaluate("""() => [...planes.values()].filter(plane => ownElement(plane)
            ? !plane.marker.getElement()?.classList.contains('no-tag') : plane.side >= 0).length""")
        print("labels,", when + ":", found, flush=True)
        if found != expected:
            note(errors, f"labels, {when}: {found} instead of {expected}")

    page.goto(SITE)
    page.wait_for_selector("#aircraft-list .row")
    labels(2, "at first")
    page.click("#layers-open")
    page.click("#labels-toggle")
    page.click("#layers-close")
    labels(0, "switched off")
    page.reload()
    page.wait_for_selector("#aircraft-list .row")
    labels(0, "after loading again")
    page.locator(".row").first.click()
    labels(1, "with an opened aircraft")
    page.click("#layers-open")
    page.click("#labels-toggle")
    page.click("#layers-close")
    labels(2, "switched on again")

    page.click("#sky-toggle")
    page.wait_for_timeout(1000)
    for what, turn in {"two fingers": lambda: page.mouse.wheel(60, 0), "the wheel": lambda: page.mouse.wheel(0, 100)}.items():
        page.mouse.move(900, 300)
        before = page.evaluate("skyView.yaw")
        turn()
        page.wait_for_timeout(1500)
        if abs(page.evaluate("skyView.yaw") - before) < 1:
            note(errors, f"Look up: {what} did not turn the sky")
    page.click("#sky-toggle")

    page.click("[data-go3d]")
    page.wait_for_timeout(3000)
    if not page.evaluate("$('three').open"):
        note(errors, "3D did not open")
    # The computer sleeps for 25 minutes while an answer is under way. That old answer still has the aircraft.
    # Without a graphics chip, each picture of a 3D view that is still loading takes seconds: be patient.
    under_way = []
    for _ in range(400):
        page.wait_for_timeout(100)
        if under_way:
            break
    old, under_way = under_way[0], None
    before = list(heard)
    heard.clear()       # first: the page asks anew as soon as it wakes up, and must not get the aircraft then
    page.evaluate("jump(1500000)")
    old.fulfill(json=before)
    try:
        page.wait_for_selector(".word", timeout=90000)
        page.wait_for_timeout(700)
        said = page.locator(".word").inner_text(timeout=2000)
    except PlaywrightTimeout:
        said = ""
    print("after the flight is gone:", said, flush=True)
    if page.evaluate("$('three').open") or "is no longer received" not in said:
        note(errors, f"3D keeps a flight that is gone. The page says {said!r}")
    page.screenshot(path=PICTURES / "computer-gone.png")
    page.close()


def switch_off(page, errors):
    """Switch the history, Trends and the lookups off, and save, like an owner does."""
    page.on("dialog", lambda dialog: dialog.accept())
    page.goto(SITE + "/#settings")
    page.reload()
    page.wait_for_selector("#set-form", state="visible", timeout=8000)
    open_group(page, "flights")
    for name in ("history", "trends", "aircraft_lookups", "route_lookups"):
        page.locator(f"#set-form input[name={name}]").uncheck()
    open_group(page, "maps")
    page.uncheck("#set-place_names")
    page.click("#set-save")
    page.wait_for_timeout(5000)
    print("after saving:", page.inner_text("#set-note"), flush=True)
    if page.locator(".tabs a[data-view=history]").is_visible():
        note(errors, "the History tab is still there")
    page.click(".tabs a[data-view=station]")
    page.wait_for_timeout(1000)
    if page.is_visible("#trends-open"):
        note(errors, "the Trends button is still there")
    page.click(".tabs a[data-view=live]")
    page.screenshot(path=PICTURES / "computer-saved.png", full_page=True)
    page.goto(SITE + "/#live")
    page.wait_for_timeout(4000)
    page.locator(".row").first.click(timeout=5000)
    page.wait_for_timeout(2000)
    if "Turn on in Settings" not in page.inner_text("#sheet"):
        note(errors, "the card does not say that the lookups are switched off")
    page.screenshot(path=PICTURES / "computer-all-off.png")


def main():
    PICTURES.mkdir(exist_ok=True)
    errors = []
    with sync_playwright() as play:
        browser = play.chromium.launch(channel="chrome")
        cards(browser, errors)
        sort_and_filter(browser, errors)
        on_a_phone(browser, errors)
        coming_back(browser, errors)
        on_the_map(browser, errors)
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
            menu = page.evaluate(MENU)
            for view in ("history", "station", "about", "settings"):
                tab = page.locator(f".tabs a[data-view={view}]")
                if not tab.is_visible():
                    print(size, "has no tab", view)
                    continue
                tab.click(timeout=5000)
                page.wait_for_timeout(1500)
                if page.evaluate(MENU) != menu:
                    note(errors, f"{size}: the menu moved on the page {view}")
                if view == "settings" and CODE:
                    page.fill("#set-code", CODE)
                    page.press("#set-code", "Enter")
                    page.wait_for_selector("#set-form", state="visible", timeout=5000)
                    the_settings(page, size, errors)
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
