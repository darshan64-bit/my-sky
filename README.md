<h1 align="center">My Sky</h1>

<p align="center"><b>See the aircraft above your home, live and in 3D.<br>
With your own antenna and a Raspberry Pi.</b></p>

<p align="center">
<a href="docs/DETAILS.md#checking-the-download"><img src="https://github.com/darshan64-bit/my-sky/actions/workflows/package.yml/badge.svg?event=push" alt="Verified build"></a>
<a href="https://scorecard.dev/viewer/?uri=github.com/darshan64-bit/my-sky"><img src="https://api.scorecard.dev/projects/github.com/darshan64-bit/my-sky/badge" alt="OpenSSF Scorecard"></a>
<a href="https://www.bestpractices.dev/projects/18492"><img src="https://www.bestpractices.dev/projects/18492/badge" alt="OpenSSF Best Practices"></a>
</p>

<p align="center">Free and open source, under the MIT licence.<br>
<a href="#install">Install</a> · <a href="#use-it">Use it</a> · <a href="#update">Update</a> · <a href="#remove">Remove</a> · <a href="#help">Help</a></p>

![A flight over the Alps in 3D](docs/3d-alps.webp)

## What you get

- **Live map.** Aircraft move every second. Click one to see where it is going.
- **3D view.** Fly along above the real hills and valleys, or follow an aircraft close up.
- **History and replay.** Find a flight of the last 7 days and watch it again. Keep fewer
  days, or no history at all.
- **Your records.** Farthest, highest, fastest and the busiest day. One wrong signal never
  becomes a record.
- **Light.** One small package, no Docker needed. It runs on a Raspberry Pi with 512 MB of
  memory.
- **Private.** No account and no tracking. Your history and exact location stay on your Pi,
  and I collect nothing. You can switch off every aircraft and route lookup.
  Don't take my word for it: the code is open.
  [What My Sky asks other services](docs/DETAILS.md#privacy).

## Before you install

You need:

1. A Raspberry Pi with Raspberry Pi OS Bookworm or newer. [Which models fit?](docs/DEVICES.md)
2. A receiver that already works with [readsb](https://github.com/wiedehopf/readsb),
   dump1090-fa (PiAware), [ultrafeeder](https://github.com/sdr-enthusiasts/docker-adsb-ultrafeeder)
   or [adsb.im](https://adsb.im). My Sky finds it by itself and changes nothing on it.
3. The latitude and longitude of your antenna, like `51.5074, -0.1278`. In
   [Google Maps](https://www.google.com/maps), right-click the place to see and copy them.

**No receiver yet, or new to Linux?** Follow the [step by step guide](docs/INSTALL.md). It
starts from zero.

## Install

**1. Copy this into a terminal on the Pi and press Enter:**

```bash
wget -q --show-progress --connect-timeout=10 -O /tmp/my-sky.deb https://github.com/darshan64-bit/my-sky/releases/latest/download/my-sky.deb && wget -q --connect-timeout=10 -O /tmp/my-sky.deb.sha256 https://github.com/darshan64-bit/my-sky/releases/latest/download/my-sky.deb.sha256 && (cd /tmp && sha256sum -c my-sky.deb.sha256) && sudo apt-get update -q && sudo apt install -y --no-install-recommends /tmp/my-sky.deb && sudo my-sky-setup
```

It downloads the package, checks it (you see `my-sky.deb: OK`), installs it and starts the
setup.

**2. Answer five short questions.** Press Enter to accept an answer in [brackets].

| Step | Your answer |
|---|---|
| 1. Place of your antenna | Your latitude and longitude, with the comma |
| 2. Name | Any name you like |
| 3. Where will you open the website? | `y` for your phone and computers at home, `n` for this Pi only |
| 4. Receiver | Press Enter |
| 5. Recommended settings | Press Enter, or `n` to choose |

**3. Open the address that setup shows at the end,** for example `http://192.168.1.20:5000`,
on a phone or computer in the same home network. Aircraft appear within a minute, if any are
flying near you.

Setup also shows your **settings code**, like `4827-1936`. You need it to change settings on
the website.

<details>
<summary><b>What does it install?</b></summary>

- The program in `/usr/share/my-sky`, and two commands: `my-sky-setup` and `my-sky-update`.
- Two services, `my-sky-web` and `my-sky-collector`. Both run as their own user, `my-sky`, not
  as root, and start by themselves with the Pi.
- Your settings and history in `/var/lib/my-sky`, and nowhere else.
- `python3-flask` and `python3-requests` from Raspberry Pi OS, if you do not have them yet.
- The website on port 5000, or the next free one.

Your decoder, tar1090 and feeders are not changed. To prove that GitHub built the package
from this code, [check its build certificate](docs/DETAILS.md#checking-the-download).

</details>

## Use it

- **Change something:** open **Settings** on the website and enter your settings code. There
  you find the name, the time zone, the history, the online lookups and your keys.
- **Forgot the code?** Run `sudo my-sky-setup code` on the Pi.
- **Moved the antenna?** Run `sudo my-sky-setup location`.
- **Open it from your phone, or no longer?** Run `sudo my-sky-setup network`.
- **A cleaner map:** it works without any key. A free
  [CARTO key](https://www.carto.com/basemaps/apikey/) gives a cleaner map with a proper dark
  version. Paste it on the Settings page.

## Update

The website tells you when there is a newer version. Then run:

```bash
sudo my-sky-update
```

Your settings and history stay. See [what's new](docs/CHANGES.md) in each version.

## Remove

**Remove everything,** with your settings, history and records. This cannot be undone:

```bash
sudo apt purge my-sky
```

**Or remove only the program,** and keep your settings and history for later:

```bash
sudo apt remove my-sky
```

Type `y` when it asks. Your receiver and feeders keep running as before.

## Help

- **The page does not open, or there are no aircraft?** See
  [if something does not work](docs/INSTALL.md#if-something-does-not-work).
- **Found a problem, or have an idea?** Please
  [open an issue](https://github.com/darshan64-bit/my-sky/issues). I actively maintain this
  project and I would be glad to hear from you.
- **A security problem?** Please read [SECURITY.md](SECURITY.md) first.

## Have a look

![Live map with one flight open](docs/live-map.webp)

| Find a flight by airline | Check your receiver |
|---|---|
| ![Choosing an airline](docs/airlines.png) | ![Receiver health](docs/station.png) |

![A flight on its way into the mountains](docs/3d-dolomites.webp)

<sub>Screenshots of My Sky, from a demo in Innsbruck. Map: © [OpenStreetMap](https://www.openstreetmap.org/copyright)
contributors © [CARTO](https://carto.com/attribution). Satellite:
[EOxCloudless](https://cloudless.eox.at) 2016 by EOX IT Services GmbH (contains modified
Copernicus Sentinel data 2016 & 2017),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Hills:
[Terrain Tiles](https://registry.opendata.aws/terrain-tiles/), with data from the USGS,
Copernicus EU-DEM and [others](https://github.com/tilezen/joerd/blob/master/docs/attribution.md).</sub>

## What is ours, and what comes from others

**Made for My Sky:** the code, the aircraft shapes, the icon, the coloured airline badges
(letters and colours only, not logos) and the screenshots on this page.

**From others:** the map, the satellite pictures, the hills, the aircraft details, the
routes, the town names and the weather. My Sky uses their official APIs and published
files, never scraping.

For aircraft details and routes, My Sky asks at most once a second, and at most 480 times
a day, to each service. Map, satellite, hill and weather pictures are loaded by your
browser as you look around, and are not part of that limit. See the
[credits](docs/CREDITS.md) for who they are, their terms, and how often My Sky asks them.

## Good to know

**The maps and flight data have their own terms.** They come from other services,
named in the [credits](docs/CREDITS.md). The MIT licence covers My Sky's own code,
not their data: some of them, like the 2025 satellite pictures and CARTO's map, allow
only non-commercial use. Please keep their credits
and use them fairly.

**Not for navigation or safety.** Positions, routes and times are approximate.

## More to read

| | |
|---|---|
| [Step by step guide](docs/INSTALL.md) | From an empty desk to a working website, with help for problems |
| [Supported models](docs/DEVICES.md) | Which Raspberry Pi fits |
| [Details](docs/DETAILS.md) | Memory, SD card, internet use and privacy |
| [Installing with git](docs/GIT.md) | Optional, for people who want to change the code |
| [Credits](docs/CREDITS.md) | The maps, pictures and data that make this possible |

## About

I'm a developer with a hobby ADS-B station at home, and I built My Sky to see which aircraft
fly over it. It runs on my own receiver every day: new features and fixes are tried there
first, then released here.

I built the first skeleton and came up with the ideas, and developed it further with the
help of AI.

## Licence

My Sky is free and open source, under the [MIT licence](LICENSE). You may use, change
and share it for any purpose, as long as you keep the copyright notice. The maps and
flight data have their own terms, so please check the [credits](docs/CREDITS.md) too.
