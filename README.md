<h1 align="center">My Sky</h1>

<p align="center">Fly along with the planes above your home in 3D, or find them in the sky. With your own antenna and a Raspberry Pi.</p>

<p align="center"><b><a href="#install">Install</a></b> &nbsp;·&nbsp; <a href="#what-you-need">What you need</a> &nbsp;·&nbsp; <a href="docs/INSTALL.md">Step by step guide</a> &nbsp;·&nbsp; <a href="#docker">Docker</a></p>

<p align="center">
<a href="docs/DETAILS.md#checking-the-download"><img src="https://github.com/darshan64-bit/my-sky/actions/workflows/package.yml/badge.svg?event=push" alt="Verified build"></a>
<a href="https://scorecard.dev/viewer/?uri=github.com/darshan64-bit/my-sky"><img src="https://api.scorecard.dev/projects/github.com/darshan64-bit/my-sky/badge" alt="OpenSSF Scorecard"></a>
<a href="https://www.bestpractices.dev/projects/18492"><img src="https://www.bestpractices.dev/projects/18492/badge" alt="OpenSSF Best Practices"></a>
</p>

![All of My Sky in one minute: the live map, planes in 3D by day and night, the cockpit and window seat, Look up, filters, the heatmap, history and the receiver](docs/tour.webp)

<sub>Film and pictures from a demo. [Credits for the maps, satellite pictures, hills and city lights](#picture-credits)</sub>

I have a small ADS-B station at home, and I wanted to see what flies over it. So I made this.

## Fly along in 3D

Open any plane in 3D and follow it over the real hills, live or as a replay. Zoom in until you are right
beside it. Airliners have their own shapes, and colours inspired by their airline.

![Right beside an Airbus A380 in 3D, over the Alps](docs/3d-close.webp)

![Beside a plane on its way down the valley to Innsbruck](docs/3d-valley.webp)

## Look up

Which plane is that up there? Look up shows the sky as you see it from your antenna: every plane in its
direction and height, with the sun, the moon and the stars where they are right now. Drag to look around.

![Look up in the evening, with the way to one plane in the sky](docs/look-up.webp)

## The live map

All planes your antenna picks up, with airline, type and route.

![Live map with the card of one plane](docs/live-map.webp)

## A day in 60 seconds

Watch all flights of a day in one minute, or replay a single flight. You choose how long flights are kept,
from 1 to 30 days.

![Four hours of flights in ten seconds, each with a glowing trail](docs/day.webp)

The heatmap shows where most planes flew in the last 7 days, even if you keep more.

![The heatmap, with the busiest place around Munich airport](docs/heatmap.webp)

There is more in [Easy to miss](docs/TIPS.md): a link to one plane, a kiosk mode for a screen on the wall, filters,
records and the health of your receiver.

## Small and private

I use it on a Raspberry Pi 3A+ with 512 MB of memory. There is no account and no tracking, and your
history stays on your Pi. See [what others get to see](docs/DETAILS.md#privacy) and
[everything My Sky saves](docs/DETAILS.md#what-it-saves).

At first it shows only the live map. On the Settings page you turn on what you like: history and heatmap, plane types and
routes, town names, and charts of your reception. With a free key you also get clouds and rain
([OpenWeather](https://openweathermap.org/price)) or another map ([CARTO](https://www.carto.com/basemaps/apikey/)).

## What you need

- A Raspberry Pi with Raspberry Pi OS Bookworm or newer. [Will mine work?](docs/DEVICES.md)
- A receiver that is already running with a decoder: [readsb](https://github.com/wiedehopf/readsb),
  dump1090-fa (PiAware), [ultrafeeder](https://github.com/sdr-enthusiasts/docker-adsb-ultrafeeder),
  [adsb.im](https://adsb.im) or [Glint](https://github.com/darshan64-bit/glint). My Sky only reads
  from it. It does not change it. **You have no decoder yet?** Try Glint. I made it too, for small
  computers and weak signals.
- The location of your antenna, like `51.5074, -0.1278`. Right-click your home in
  [Google Maps](https://www.google.com/maps) and copy the two numbers. The map shows your station
  exactly there, to everyone who can open your website. You can hide it on the Settings page.

Starting from zero, or is Linux new to you? Use the [step by step guide](docs/INSTALL.md).

## Install

Copy this into a terminal on your Pi:

```bash
wget -q --show-progress --connect-timeout=10 -O /tmp/my-sky.deb https://github.com/darshan64-bit/my-sky/releases/latest/download/my-sky.deb && wget -q --connect-timeout=10 -O /tmp/my-sky.deb.sha256 https://github.com/darshan64-bit/my-sky/releases/latest/download/my-sky.deb.sha256 && (cd /tmp && sha256sum -c my-sky.deb.sha256) && sudo apt-get update -q && sudo apt install -y --no-install-recommends /tmp/my-sky.deb && sudo my-sky-setup
```

It downloads My Sky, checks the file and installs it. Then it asks you three things: your
location, a name for your station, and your decoder, which it finds by itself.

When it is done, it shows a link and a code, like this:

```text
    Link   http://192.168.1.20:5000
    Code   4827-1936
```

Open the link on a phone or computer at home and enter the code. There you choose the rest.
What I recommend is on already, so you can also just save it. If you would rather have only the
live map, press Cancel.

Planes should show up within a minute, if there are any near you. If something goes wrong,
[look here](docs/INSTALL.md#if-something-does-not-work).

To see exactly what gets installed and where, [read this](docs/DETAILS.md#what-it-installs).

### Docker

This is optional. If you run ultrafeeder in Docker already, you can add [My Sky in Docker](docs/DOCKER.md). For everyone else, the
installation above is smaller and simpler.

## Update and remove

Your settings and history stay. If you switch on "Update reminder" in Settings, the website tells you when there is a new
version. Your Pi then asks GitHub once a week and sends nothing about your station:
[exactly what is sent](docs/DETAILS.md#the-look-for-a-new-version).

```bash
sudo my-sky-update
```

[See what changed](docs/CHANGES.md). This removes My Sky, also your history and records:

```bash
sudo apt purge my-sky
```

To keep your history and settings, use `remove` instead of `purge`. Your receiver and feeders keep running either way.
How to change your location or see your code again: [Change something later](docs/TIPS.md#change-something-later).

## Good to know

- Plane types and routes come from two free lists that I keep on GitHub:
  [my-sky-aircraft](https://github.com/darshan64-bit/my-sky-aircraft) and
  [my-sky-routes](https://github.com/darshan64-bit/my-sky-routes).
- Some maps and satellite pictures are only for non-commercial use. The [credits](docs/CREDITS.md) list everything.
- The 3D aircraft are my own drawings, made independently. No airline has made, checked or endorsed them.
- Please don't use My Sky for navigation or safety. Positions, routes and times can be wrong.

If you find a problem or have an idea, [open an issue](https://github.com/darshan64-bit/my-sky/issues). For a security
problem, please read [SECURITY.md](SECURITY.md) first. You can also [install it with git](docs/GIT.md).

I'm a developer, and planes are my hobby. I built the first version and came up with the ideas,
and then developed it further with the help of AI. I run it on my own receiver.

## Picture credits

<sub>Film and screenshots of My Sky, from a demo in Innsbruck. All flights are made up. Map: ©
[OpenStreetMap](https://www.openstreetmap.org/copyright) contributors. Satellite: [EOxCloudless
https://cloudless.eox.at](https://cloudless.eox.at) by [EOX IT Services GmbH](https://eox.at)
(Contains modified Copernicus Sentinel data 2016 & 2017), [CC BY
4.0](https://creativecommons.org/licenses/by/4.0/). Hills: [Terrain
Tiles](https://registry.opendata.aws/terrain-tiles/), with data from the USGS, Copernicus EU-DEM
and [others](https://github.com/tilezen/joerd/blob/master/docs/attribution.md).
City lights at night: [NASA GIBS](https://nasa-gibs.github.io/gibs-api-docs/), Black Marble 2016.</sub>

## Licence

[MIT](LICENSE). Use it, change it and share it, but keep the copyright notice. The maps and flight data
have their own terms, also in the screenshots.
