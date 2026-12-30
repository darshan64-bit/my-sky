<h1 align="center">My Sky</h1>

<p align="center">A live map of the planes your own antenna receives, with a 3D view.<br>One small, lightweight program written in Rust, for a Raspberry Pi or a Linux PC.</p>

<p align="center"><b><a href="#install">Install</a></b> &nbsp;·&nbsp; <a href="#what-you-need">What you need</a> &nbsp;·&nbsp; <a href="docs/INSTALL.md">Step by step guide</a> &nbsp;·&nbsp; <a href="#docker">Docker</a></p>

<p align="center">
<a href="docs/DETAILS.md#checking-the-download"><img src="https://github.com/darshan64-bit/my-sky/actions/workflows/package.yml/badge.svg?event=push" alt="Verified build"></a>
<a href="https://scorecard.dev/viewer/?uri=github.com/darshan64-bit/my-sky"><img src="https://api.scorecard.dev/projects/github.com/darshan64-bit/my-sky/badge" alt="OpenSSF Scorecard"></a>
<a href="https://www.bestpractices.dev/projects/18492"><img src="https://www.bestpractices.dev/projects/18492/badge" alt="OpenSSF Best Practices"></a>
</p>

![All of My Sky in one minute: the live map, planes in 3D by day and night, the cockpit and window seat, Look up, filters, the heatmap, history and the receiver](docs/tour.webp)

<sub>Film and pictures from a demo. [Credits for the maps, satellite pictures, hills and city lights](#picture-credits)</sub>

## Fly along in 3D

Open any plane in 3D and follow it over real hills and towns, live or as a replay. You can zoom in close, or
look out from the cockpit or a window seat. Airliners have their own shapes, and colours inspired by their airline.

![Right beside an Airbus A380 in 3D, over the Alps](docs/3d-close.webp)

![Beside a plane on its way down the valley to Innsbruck](docs/3d-valley.webp)

## Look up

Look up shows the sky as you see it from your antenna: every plane in its direction and height, with the
sun, the moon and the stars where they are right now. Drag to look around.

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

More features are in [Easy to miss](docs/TIPS.md): a link to one plane, a kiosk mode for a screen on the wall, filters,
records and the health of your receiver.

## Small and private

My Sky is written in Rust and very light. I use it on a Raspberry Pi 3A+ with 512 MB of memory, and it needs only 5 to 7 MB of that. There is no account
and no tracking, and your history stays on your own computer. See [what others get to see](docs/DETAILS.md#privacy) and
[everything My Sky saves](docs/DETAILS.md#what-it-saves).

At first it shows only the live map. On the Settings page you turn on what you like: plane types and routes, a history with
replays and a heatmap, town names, and charts of your reception. Under Layers on the map you choose between a street map and
satellite pictures, and switch on the rain or the paths of all planes. None of this needs a key. With
[free keys](docs/INSTALL.md#step-4-optional-keys) you also get a cleaner map (CARTO), sharper ground in 3D (Esri) or one more
choice of weather (OpenWeather).

## What you need

- A Raspberry Pi with Raspberry Pi OS, or a PC with Debian, version 12 (Bookworm) or newer.
  [Which computers work?](docs/DEVICES.md) On other 64-bit Linux systems, use [Docker](#docker).
- A receiver that is already running with a decoder: [readsb](https://github.com/wiedehopf/readsb),
  dump1090-fa (PiAware), [ultrafeeder](https://github.com/sdr-enthusiasts/docker-adsb-ultrafeeder),
  [adsb.im](https://adsb.im) or [Glint](https://github.com/darshan64-bit/glint). My Sky only reads
  from it. It does not change it. If you have no decoder yet, you can use Glint, which I made too.
- The location of your antenna, like `51.5074, -0.1278`. Right-click your home in
  [Google Maps](https://www.google.com/maps) and copy the two numbers. The map shows your station
  exactly there, to everyone who can open your website. You can hide it on the Settings page.

If Linux is new to you, use the [step by step guide](docs/INSTALL.md).

## Install

Copy this into a terminal on your Pi or PC:

```bash
cd /tmp && F=my-sky-$(dpkg --print-architecture).deb && U=https://github.com/darshan64-bit/my-sky/releases/latest/download && wget -q --show-progress --connect-timeout=10 -O $F $U/$F && wget -q --connect-timeout=10 -O $F.sha256 $U/$F.sha256 && sha256sum -c $F.sha256 && sudo apt-get update -q && sudo apt install -y --no-install-recommends ./$F && sudo my-sky-setup
```

It downloads My Sky, checks the file and installs it. Then it asks you three things: your
location, a name for your station, and your decoder, which it finds by itself.

When it is done, it shows a link and a code, like this:

```text
    Link   http://192.168.1.20:5000
    Code   4827-1936
```

Open the link on a phone or computer at home and enter the code. Check the settings and save them.
For only the live map, press Cancel.

Planes should show up within a minute, if there are any near you. If something goes wrong,
[look here](docs/INSTALL.md#if-something-does-not-work).

To see exactly what gets installed and where, [read this](docs/DETAILS.md#what-it-installs).

### Docker

There is also a Docker image for 64-bit Linux, on a PC or a Raspberry Pi. It needs a decoder too, for
example ultrafeeder. See [My Sky in Docker](docs/DOCKER.md).

## Update and remove

Your settings and history stay. If you switch on "Update reminder" in Settings, the website tells you when there is a new
version. My Sky then asks GitHub once a week and sends nothing about your station:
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
- Some maps, satellite pictures and weather services are only for non-commercial use. The [credits](docs/CREDITS.md) list everything.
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
