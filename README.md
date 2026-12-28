<h1 align="center">My Sky</h1>

<p align="center">See the planes above your home, live and in 3D, with your own antenna and a Raspberry Pi.</p>

<p align="center">
<a href="docs/DETAILS.md#checking-the-download"><img src="https://github.com/darshan64-bit/my-sky/actions/workflows/package.yml/badge.svg?event=push" alt="Verified build"></a>
<a href="https://scorecard.dev/viewer/?uri=github.com/darshan64-bit/my-sky"><img src="https://api.scorecard.dev/projects/github.com/darshan64-bit/my-sky/badge" alt="OpenSSF Scorecard"></a>
<a href="https://www.bestpractices.dev/projects/18492"><img src="https://www.bestpractices.dev/projects/18492/badge" alt="OpenSSF Best Practices"></a>
</p>

![A flight over the Alps in 3D](docs/3d-alps.webp)

<sub>Pictures from a demo. [Credits for the maps, satellite pictures and hills](#picture-credits)</sub>

I have a small ADS-B station at home, and I wanted to see what flies over it. So I made this.

You get a live map of the planes your antenna picks up. Click one to see where it is going. If
you want to see it with your own eyes, press Look up: it shows in which direction and how high to
look. You can also open it in 3D and fly along over the real hills. If you missed a plane, you
can find it later and watch it again, up to 30 days back. A heatmap shows where most of them
fly. It also remembers your records, like the farthest and the fastest plane.

It is small. I use it on a Raspberry Pi 3A+ with 512 MB of memory, and it does not need Docker.

There is no account and no tracking, and your history stays on your Pi. I don't collect
anything, and you don't have to take my word for it: the code is all here. To
show plane types and routes it reads two free lists that I keep on GitHub, and you can turn that
off. [Here is what others get to see](docs/DETAILS.md#privacy), and
[here is everything My Sky saves](docs/DETAILS.md#what-it-saves) on your Pi.

![Live map with the list of planes](docs/live-map.webp)

![The heatmap shows where most planes flew in the last 7 days](docs/heatmap.webp)

![Look up, with the way to one plane in the sky](docs/look-up.webp)

## Extras you can turn on

My Sky works without any of these. Until you turn them on, it shows the live map and nothing
else. You choose when you open it for the first time, and you can change your mind at any time
on the Settings page. The ones I recommend are marked with a star.

- ⭐ History, replay and the heatmap. From 1 to 30 days, and I recommend 7.
- ⭐ Plane types and routes, so you see an A320 from Chennai to Delhi and not just a dot with a
  number.
- ⭐ Town and airport names in the 3D view.
- ⭐ Trends, which are charts of your reception and the temperature of your Pi.
- Clouds and rain on the map, with a free [OpenWeather](https://openweathermap.org/price) key.
- A cleaner map with a proper dark version, with a free
  [CARTO](https://www.carto.com/basemaps/apikey/) key.

## Easy to miss

- Press Layers on the map. The heatmap shows where most planes flew in the last 7 days, or how
  high they fly there. In the same menu you find how far your antenna really reaches in every
  direction, circles with the distance, and a button that hides the names when there are too many.
  There you also make the map darker or lighter, and start the kiosk mode for a screen on the wall.
- Share on the card of a plane gives you a link that opens this plane. People can use it when they can
  open your website.
- Look up shows the sky as you would see it from your antenna, with the sun, the moon and the
  stars where they are now. Drag it to look around. The small dial shows the same sky from above:
  tap it to turn that way.
- Press "Nearest first" above the list to sort it, or to see only some planes: by height, climbing
  or descending, airline, type or squawk. The map shows the same ones. "Military" goes by the type,
  the callsign and the American military codes, so it misses some and can be wrong now and then.
- The small flag on the card of a plane is the country where it is registered. Type a country into
  the filter, and you see only the planes from there.
- The shape on the map shows what kind of plane it is, from a small Cessna to an A380. My Sky knows
  the size and the engines of about 1,400 types.
- "Technical data" on the card of a plane shows everything else it sends, like the Mach number, the
  wind up there and how exact its position is. [What it all means](docs/DETAILS.md#technical-data)
- In 3D, drag with the mouse to go around the flight and scroll to zoom. On a phone, drag to move,
  pinch to zoom and twist to turn. Zoom in on the plane to go right up to it, or press Follow to
  fly close behind it. It starts with satellite pictures from 2025, and one button switches to
  2016.
- The 3D view is there to show how high a plane is above the hills around you. The free satellite
  pictures show mountains, rivers and cities, but no single buildings.
- Distances, altitudes and speeds are in NM, ft and kt, as in aviation. At the top of Settings you
  can switch to km, m and km/h. That is only for your own browser and needs no code.
- An aircraft that sends 7500 (hijack), 7600 (radio failure) or 7700 (emergency) turns red on the
  map and in the list, with the word next to it.
- Aircraft on the ground are grey. My Sky takes that from the decoder, so it works at every
  airport, however high it is.
- The Station page shows how your receiver and your Pi are doing. Press Trends there to see
  your flights by the hour, your reception and the temperature of the Pi.
- In History you can pick one airline or one day, search for a flight number or an ICAO code, or sort by the farthest or the lowest flight.
- Press "Yesterday in 60 seconds" in History to watch all flights of a day in one minute, on a faint map.
  Choose a date first to see another day.
- Click a record at the top, like Farthest, to see which flight it was.
- It has a light and a dark look, and it changes by itself in the evening, by the clock of your phone
  or laptop.

**Very busy stations:** with 500 or more planes in the sky at the same time, the map can still
pause for a moment on slower phones, and in "Day in 60 seconds" very weak planes show more gaps in
their trails. All planes are still there.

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

If you are starting from zero, or Linux is new to you, use the
[step by step guide](docs/INSTALL.md) instead. You run ultrafeeder in Docker? Then
[My Sky in Docker](docs/DOCKER.md) is for you.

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

## Change something later

Most things are on the Settings page of the website. A few can only be changed on the Pi,
because you could lock yourself out:

```bash
sudo my-sky-setup location
```

```bash
sudo my-sky-setup network
```

```bash
sudo my-sky-setup receiver
```

If you forgot your settings code, this shows it again:

```bash
sudo my-sky-setup code
```

To add a map or weather key, paste it on the Settings page.
[This is how you get one](docs/INSTALL.md#step-4-optional-keys).

## Update

The website tells you when there is a new version. Your settings and history stay.

```bash
sudo my-sky-update
```

[See what changed](docs/CHANGES.md).

## Remove

This removes everything, also your history and records. You can't get them back.

```bash
sudo apt purge my-sky
```

If you may come back later, this removes the program but keeps your history and settings:

```bash
sudo apt remove my-sky
```

Your receiver and feeders keep running either way.

## More pictures

| Find a flight by airline | Check your receiver |
|---|---|
| ![Choosing an airline](docs/airlines.webp) | ![Receiver health](docs/station.webp) |
| **Sort and filter the list** | **All the technical data of a plane** |
| ![Sorting and filtering the planes](docs/filter.webp) | ![The technical data on the card of a plane](docs/technical-data.webp) |

![Right behind a plane in 3D, down the valley to Innsbruck](docs/3d-valley.webp)

### Picture credits

<sub>Screenshots of My Sky, from a demo in Innsbruck. All flights are made up. Map: ©
[OpenStreetMap](https://www.openstreetmap.org/copyright) contributors. Satellite: [EOxCloudless
https://cloudless.eox.at](https://cloudless.eox.at) by [EOX IT Services GmbH](https://eox.at)
(Contains modified Copernicus Sentinel data 2016 & 2017), [CC BY
4.0](https://creativecommons.org/licenses/by/4.0/). Hills: [Terrain
Tiles](https://registry.opendata.aws/terrain-tiles/), with data from the USGS, Copernicus EU-DEM
and [others](https://github.com/tilezen/joerd/blob/master/docs/attribution.md).</sub>

## Where the data comes from

The code, the plane shapes, the icon and the airline badges are made for My Sky. The badges are
just letters and colours, not real logos.

Plane types and routes come from two lists that I made for My Sky:
[my-sky-aircraft](https://github.com/darshan64-bit/my-sky-aircraft) and
[my-sky-routes](https://github.com/darshan64-bit/my-sky-routes). They are built from open data, renew
themselves, and you can use them too. My Sky only takes the few lines it needs and does not
save them.

The maps, satellite pictures, hills, town names and weather come from other people. Most of them
do this for free, so My Sky is careful with them, and it never scrapes websites.

They have their own rules. Some of them, like CARTO and the 2025 satellite pictures, are only
for non-commercial use. The [credits](docs/CREDITS.md) list them all.

Please don't use My Sky for navigation or safety. Positions, routes and times can be wrong.

## Questions and ideas

If you find a problem or have an idea, [open an issue](https://github.com/darshan64-bit/my-sky/issues).
I would be glad to hear from you. For a security problem, please read
[SECURITY.md](SECURITY.md) first.

If you want to change the code, you can also [install it with git](docs/GIT.md). Memory, SD
card and internet use are in the [details](docs/DETAILS.md).

## About me

I'm a developer, and planes are my hobby. I built the first version and came up with the ideas,
and then developed it further with the help of AI. I run it on my own receiver.

## Licence

[MIT](LICENSE). Use it, change it and share it, but keep the copyright notice. The maps and
flight data have their own terms, also in the screenshots. The [credits](docs/CREDITS.md) name
them all.

The 3D aircraft are my own drawings, made independently. Their colours only hint at the
airlines. No airline has made, checked or endorsed them.
