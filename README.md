<h1 align="center">My Sky</h1>

<p align="center"><b>See the aircraft above your home, live and in 3D.<br>
With your own antenna and a Raspberry Pi.</b></p>

<p align="center">Free for personal, non-commercial use.
<a href="#before-you-install">Please read this before you install.</a></p>

![A flight over the Alps in 3D](docs/3d-alps.webp)

- **Live map.** Aircraft move every second. Click one to see where it is going.
- **3D view.** Fly along above the real hills and valleys.
- **Up to 7 days of history.** Find any flight and watch it again. You choose 1 to 7 days.
- **Made for small computers.** It runs on a Raspberry Pi with 512 MB of memory.
- **Private.** Everything stays on your Pi. Nothing is sent to me.

## Install

You need a Raspberry Pi with a working receiver, using
[readsb](https://github.com/wiedehopf/readsb), dump1090-fa (PiAware),
[ultrafeeder](https://github.com/sdr-enthusiasts/docker-adsb-ultrafeeder) or
[adsb.im](https://adsb.im). No keys are needed: a free
[CARTO map key](https://www.carto.com/basemaps/apikey/) is optional, for a cleaner map.
Then copy this one command:

```bash
wget -O /tmp/my-sky.deb https://github.com/darshan64-bit/my-sky/releases/latest/download/my-sky.deb && sudo apt update && sudo apt install -y --no-install-recommends /tmp/my-sky.deb && sudo my-sky-setup
```

To update later: `sudo my-sky-update`. See [what's new](docs/CHANGES.md) in each version.

**New to this? Follow the [step by step guide](docs/INSTALL.md).** It starts from zero and
explains every question.

## What is ours, and what comes from others

**Made for My Sky:** the code, the aircraft shapes, the icon, the coloured airline badges
(letters and colours only, not logos) and the screenshots on this page.

**From others:** the map, the satellite pictures, the hills, the aircraft details, the
routes, the town names and the weather. My Sky uses their official APIs and published
files, never scraping, and asks only for what it needs: never more than one request a
second, and at most 480 a day, to each service. See the [credits](docs/CREDITS.md) for who they are, their terms, and how
often My Sky asks them.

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

## Before you install

**Strictly no commercial use.** My Sky is for personal use at home, on your own
local network. Please do not sell it, earn money with it, or publish it as your
own.

**Fair use.** The maps, pictures and flight data come from other services. Each
has its own limits and terms, and these can change at any time. Please do not
overload them.

**Do not put it on the open internet.** Some features may stop working, because
the terms of these services can be different for public websites.

**Keep the credits.** The maps, pictures and data belong to others. Adding
airline logos or other people's material can be copyright infringement.

**Use a high endurance SD card.** My Sky writes to the card all day, every day.
This can wear out a cheap or badly prepared card.

**Not for navigation or safety.** My Sky is a hobby project.

## About

I built My Sky to see which aircraft are flying over my own home. I used AI to build it and
to improve its features. This is not AI slop. I decided what it should do, it grew out of
the website I run for my own station, and the problems I found there were fixed here too.

## Licence

Free for personal and other non-commercial use, under the
[PolyForm Noncommercial License 1.0.0](LICENSE). You may change the code and share it, as
long as you keep the licence and the copyright notice. **Commercial use is strictly not
allowed.** The maps and data have their own terms, so please check the
[credits](docs/CREDITS.md) too.
