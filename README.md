<h1 align="center">My Sky</h1>

<p align="center"><b>See the aircraft above your home, live and in 3D.<br>
With your own antenna and a Raspberry Pi.</b></p>

<p align="center">Free and open source, under the MIT licence.
<a href="#good-to-know">Good to know before you install.</a></p>

![A flight over the Alps in 3D](docs/3d-alps.webp)

- **Live map.** Aircraft move every second. Click one to see where it is going.
- **3D view.** Fly along above the real hills and valleys, or follow an aircraft close up.
- **Up to 7 days of history.** Find any flight and watch it again. You choose 1 to 7 days, or no history at all.
- **Made for small computers.** It runs on a Raspberry Pi with 512 MB of memory.
- **Private.** No account and no tracking. Your history and exact location stay on your Pi,
  and I collect nothing. Don't take my word for it: the code is open.
  You can switch off every aircraft and route lookup. [What My Sky asks other services](docs/DETAILS.md#privacy).

## Install

You need a Raspberry Pi with a working receiver, using
[readsb](https://github.com/wiedehopf/readsb), dump1090-fa (PiAware),
[ultrafeeder](https://github.com/sdr-enthusiasts/docker-adsb-ultrafeeder) or
[adsb.im](https://adsb.im). No keys are needed: a free
[CARTO map key](https://www.carto.com/basemaps/apikey/) is optional, for a cleaner map.
Then copy this one command:

[![Verified build](https://github.com/darshan64-bit/my-sky/actions/workflows/package.yml/badge.svg?event=push)](docs/DETAILS.md#checking-the-download)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/darshan64-bit/my-sky/badge)](https://scorecard.dev/viewer/?uri=github.com/darshan64-bit/my-sky)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/18492/badge)](https://www.bestpractices.dev/projects/18492)

```bash
wget -q --show-progress --connect-timeout=10 -O /tmp/my-sky.deb https://github.com/darshan64-bit/my-sky/releases/latest/download/my-sky.deb && wget -q --connect-timeout=10 -O /tmp/my-sky.deb.sha256 https://github.com/darshan64-bit/my-sky/releases/latest/download/my-sky.deb.sha256 && (cd /tmp && sha256sum -c my-sky.deb.sha256) && sudo apt-get update -q && sudo apt install -y --no-install-recommends /tmp/my-sky.deb && sudo my-sky-setup
```

To update later: `sudo my-sky-update`. See [what's new](docs/CHANGES.md) in each version.

**What it installs.** One program, `my-sky`, as a normal Debian package:

- The program in `/usr/share/my-sky`, and two commands: `my-sky-setup` and `my-sky-update`.
- Two services, `my-sky-web` and `my-sky-collector`. Both run as their own user, `my-sky`, not as root.
- Your settings and history in `/var/lib/my-sky`, and nowhere else.
- The website on port 5000 (or the next free one), for this Pi only or for your home network, as you choose.
- It only reads your receiver's data. Your decoder, tar1090 and feeders are not changed.

To remove it: `sudo apt remove my-sky` keeps your settings and history,
`sudo apt purge my-sky` removes everything.

**Checking the download.** The install command compares the file with its published
checksum and stops if the download is damaged. To also prove that GitHub built it from
this code, [check its build certificate](docs/DETAILS.md#checking-the-download).

**New to this? Follow the [step by step guide](docs/INSTALL.md).** It starts from zero and
explains every question.

**Which Raspberry Pi?** See the [list of supported models](docs/DEVICES.md).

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

## More

| | |
|---|---|
| [Installation guide](docs/INSTALL.md) | Every step, help with problems, updating and removing |
| [Details](docs/DETAILS.md) | Memory, SD card, internet use and privacy |
| [Installing with git](docs/GIT.md) | Optional, for people who want to change the code |
| [Security](SECURITY.md) | How to report a security problem |
| [Credits](docs/CREDITS.md) | The maps, pictures and data that make this possible |

Found a problem, or have an idea? Please
[open an issue](https://github.com/darshan64-bit/my-sky/issues). I actively maintain this
project and I would be glad to hear from you.

## Good to know

**The maps and flight data have their own terms.** They come from other services,
named in the [credits](docs/CREDITS.md). The MIT licence covers My Sky's own code,
not their data: some of them, like the 2025 satellite pictures and CARTO's map, allow
only non-commercial use. Please keep their credits
and use them fairly.

**Not for navigation or safety.** Positions, routes and times are approximate.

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
