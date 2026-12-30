# Details

## How much it uses

I use a Raspberry Pi 3A+, which has only 512 MB of memory, with a SanDisk 64 GB
card. These numbers come from tests with made-up aircraft:

| | 6 aircraft | 100 aircraft |
|---|---|---|
| Memory, for everything together | 5 to 7 MB | 5 to 7 MB |
| Written to the card | about 0.1 GB a day | about 0.4 GB a day |
| Sent to your browser while you watch | about 4 MB an hour | about 25 MB an hour |

With 300 aircraft at once and a very full week in the history it needed 11 MB of memory.

**How much space does the history need?** A flight that you hear for 6 minutes has about 300 positions and
takes about 3 KB. With a very good antenna it can be more. The worst case is a flight that you receive for half an
hour without a gap, about 10 KB. I measured this with made-up flights.

| 1,500 flights a day | Usually | Worst case |
|---|---|---|
| 7 days, recommended | 35 MB | 115 MB |
| 14 days | 70 MB | 225 MB |
| 30 days | 150 MB | 480 MB |

Flights that were saved before version 0.10.0 take more space until they are deleted. The Settings page shows
these numbers too, and after a day also what your own station needs. The more days you keep, the more of the card
is used, and the slower the history gets.

Every aircraft is saved with a position every second. My Sky collects them in memory and writes them
together every 30 seconds, which is much gentler on the card. If the power goes out, you may lose the last
half minute. When a flight is over, its path is packed into one small piece.

**How long will the card last?** Nobody can promise a number. It depends on the
quality of the card, what else runs on the Pi, how full the card is, and the
power supply. A weak power supply or sudden power cuts can damage a card long
before it wears out.

- Use a high endurance card from a known brand, bought from a trusted seller.
- Use a good power supply, and shut the Pi down properly.
- Keep a copy of anything important.

**Internet.** For new aircraft on the map the Pi reads small files from GitHub, a few KB each. When
you open a flight, it reads the routes of that airline: mostly less than 50 KB, and 350 KB for the
largest airline. Opening a 3D view for the first time loads about 4 to 7 MB of pictures. The website
stops asking for data when you leave the page.

## Technical data

Open an aircraft and press "Technical data" to see what else it sends. On a phone, press "All
details" first. Your browser remembers whether you left it open. A dash means that this aircraft
does not send it, or not right now.

| What | What it means |
|---|---|
| GPS altitude | Height above the sea by satellite. The altitude at the top of the card comes from the air pressure, so the two are often a few hundred feet apart |
| Selected alt. | The altitude the pilots have set in the autopilot, rounded to 100 ft. It shows where a climb or descent will end |
| True airspeed, Indicated, Mach | Speed through the air, speed as the pilots see it, and speed compared with sound. The speed at the top of the card is over the ground, with the wind |
| Heading, Bank, Turn rate | Where the nose points, how far the aircraft leans, and how fast it turns |
| Outside air, Wind | The weather up there, worked out from the speeds and directions |
| Pressure | The air pressure set in the altimeter |
| Messages, Per second, Last position | How well you receive this aircraft |
| Accuracy, Integrity | How exact its position is (NACp), and the farthest it can really be away from it (Rc) |
| Source | ADS-B: the aircraft sends its own position. MLAT: several stations worked it out together. TIS-B and ADS-R: a ground station sends it |
| Cat. | The kind of aircraft, from A1 (light) to A5 (heavy). A7 is a helicopter |
| NIC, NACp, NACv, SIL, GVA, SDA | How much its position (NIC, NACp), speed (NACv), and height (GVA) can be trusted, and how reliable its equipment is (SIL, SDA). More is better |
| Registered in | The country, worked out from the code that every aircraft has. The small flag beside the registration shows the same. Windows cannot draw flags |
| Switched on | What the autopilot is doing |

## Checking the download

Every release is built and tested by GitHub, from the code you see here, never on my own
computer. Each one comes with two things you can check before installing:

**The checksum** catches a damaged or incomplete download. The install command in the
README does this check by itself. To do it by hand, first download the package without
installing it:

```bash
cd /tmp && F=my-sky-$(dpkg --print-architecture).deb && wget -q --show-progress https://github.com/darshan64-bit/my-sky/releases/latest/download/$F https://github.com/darshan64-bit/my-sky/releases/latest/download/$F.sha256
```

Then check it:

```bash
cd /tmp && sha256sum -c my-sky-$(dpkg --print-architecture).deb.sha256
```

It should say `OK` behind the name. `sudo my-sky-update` does this check by itself, and
installs nothing if the file does not match.

**The build certificate** proves that GitHub built this exact file from this repository.
It needs a GitHub account and the [GitHub command line tool](https://cli.github.com), version
2.49 or newer. The one in Raspberry Pi OS is older, so install it from that page, or run
the check on another computer:

```bash
gh attestation verify /tmp/my-sky-$(dpkg --print-architecture).deb --repo darshan64-bit/my-sky
```

You can also see every certificate on the
[attestations page](https://github.com/darshan64-bit/my-sky/attestations). From 0.9.22 on,
each release also carries it as a file, now `my-sky.intoto.jsonl`, and releases are
locked once published, so their files cannot be swapped later.

The **Verified build** badge in the README comes from GitHub itself. It says *passing*
when the newest build, its tests and these checks all worked. Every run is public on the
[Actions page](https://github.com/darshan64-bit/my-sky/actions/workflows/package.yml).

## What it installs

| What | Where |
|---|---|
| The program | `/usr/bin/my-sky`, one file. The page, the lists and the pictures are inside |
| Commands | `/usr/bin/my-sky-setup` and `/usr/bin/my-sky-update`. Both are links to the program |
| Service | `my-sky`, in `/usr/lib/systemd/system`. It records the flights and shows the website |
| Licences | `/usr/share/doc/my-sky/copyright`, of My Sky and of everything inside the program |
| User | `my-sky`, a system user without a login. It is added to the `video` group, only to read the Pi's power warnings |
| Your data | `/var/lib/my-sky`. [Everything that is saved there](#what-it-saves) |
| Network | The website on port 5000, or the next free port up to 5049. Everyone on your home network can open it. To allow only the Pi itself, run `sudo my-sky-setup network` |
| Other programs | Nothing is changed. My Sky only reads the data that your decoder already writes |

The service runs with extra protection from systemd: it cannot gain new rights and
cannot change system files or home folders.

`sudo apt remove my-sky` removes the program but keeps `/var/lib/my-sky`.
`sudo apt purge my-sky` also removes that folder and the `my-sky` user.

## What it saves

This is everything My Sky writes to the disk of your Pi while it runs. It is all in the folder
`/var/lib/my-sky`. These files stay on your Pi. What is asked at other
services is under [Privacy](#privacy). The About page of your website shows the same list, as you
have set it.

| What | File | How long it stays |
|---|---|---|
| Every position of each aircraft, every second: time, aircraft code, flight number, place, altitude, speed, direction, signal and squawk | `flights.db` | As many days as your history has, 1 to 30. Nothing with the history off |
| One line for each flight: when and where it was first and last heard, and its farthest, highest, lowest (or that it was on the ground) and fastest | `flights.db` | The same |
| Your records: farthest, highest and fastest with flight number and time, and the busiest day | `flights.db` | Until you reset them |
| The farthest distance in each of 72 directions, without saying which aircraft it was | `flights.db` | Today and yesterday |
| How many flights there were in each hour, only the number. Saved when flights are deleted before the next day is over: with the history off, or with 1 day | `flights.db` | Today and yesterday |
| Trends: one reading every 5 minutes, with the noise, the number of messages, the temperature of the Pi and whether it slowed down because of heat | `readings.json` | 7 days. Nothing when Trends are off |
| Your settings: name, exact location, time zone, keys, settings code and your choices | `settings.json` | Until you change them |
| Names of the towns and airports around you, for the 3D view | `places.json` | Until you change the location |
| The newest version of My Sky and what changed in it, only with the update reminder | `update-check.json` | Until the next look, a week later, or until you switch the reminder off |

Errors and a line for each start go to the system log of the Pi. Such a line can contain an
aircraft code or a flight number, when something about that flight could not be looked up.
How long the log stays depends on your Pi.

**Not saved:** the heatmap and the films of the days ("Day in 60 seconds"). The Pi makes them from the history and
keeps them in memory, at most 2 MB of films. Yesterday's is ready before anybody asks. Also not saved
are aircraft types and routes. My Sky reads them from its own lists on GitHub and only
remembers a few lines, about the aircraft on the map and the flights you opened last. They are gone
after a restart. My Sky does not save who opens your website either.

A replay shows only positions that were received. A silence of more than 12 seconds is skipped.

**With the history off**, the range on the map and the direction chart in Trends come from the
farthest distances above, and "Flights today" and the busiest day from the number of flights. The path
of an aircraft in range is then only in memory, until about 15 minutes after its last signal.

**In your browser:** the light or dark look, the units, the order of the list, whether Technical data is open,
what you chose in the Layers menu, also the brightness of the map, the Map and Labels buttons of "Day in 60 seconds", the ground you chose in 3D, whether you closed the settings at
your first visit, the last aircraft on the map until you close the tab, and your settings code if
you entered it. "Close" on the Settings page deletes the code from the browser.

You can switch off the history and Trends on the Settings page. What was saved for them is then
deleted. `flights.db` does not get smaller by that, but its free space is used again. It keeps two
helper files next to it, `flights.db-wal` and `flights.db-shm`. A new installation keeps neither the
history nor Trends until you have saved the settings once.

## Privacy

There is no account, no tracking, no advertising and no statistics. Your
history and your settings stay on your Pi, in the folder `/var/lib/my-sky`
. Please do not upload that folder. [What it saves](#what-it-saves)
lists every file.

To show maps, routes and aircraft details, the Pi and your browser ask other services.
This is what they get:

| What | Who gets it |
|---|---|
| The first three characters of the codes of aircraft on your map, and of past flights that you look at | GitHub, where My Sky reads its [list of aircraft](https://github.com/darshan64-bit/my-sky-aircraft) |
| The three letters of the airline when you open a flight, or the first letter when only its name is missing | GitHub, where My Sky reads its [list of routes](https://github.com/darshan64-bit/my-sky-routes) |
| The map area you are looking at, also in "Day in 60 seconds" | The map, satellite and hill services, from your browser: OpenStreetMap or CARTO, and EOX for satellite pictures. With an Esri key also Esri (`ibasemaps-api.arcgis.com`) |
| Only with Radar chosen in Layers: the map area you are looking at | RainViewer (`api.rainviewer.com`, `tilecache.rainviewer.com`), from your browser |
| Only with OpenWeather chosen in Layers: the map area you are looking at, and your key | OpenWeather (`tile.openweathermap.org`), from your browser |
| Only with Forecast chosen in Layers: a grid of places over the map you are looking at. Your browser keeps the answers for three hours | Open-Meteo (`api.open-meteo.com`), for clouds and rain, from your browser |
| In 3D, only where it is night: roughly the area you are looking at, in pieces of about 100 km and more | NASA (`gibs.earthdata.nasa.gov`), for the lights of the towns, from your browser |
| In 3D, only near the ground: the area you are looking at, in pieces of about 2 km | OpenFreeMap (`tiles.openfreemap.org`) and Source Cooperative (`data.source.coop`), for the buildings, from your browser |
| In 3D: the area you are looking at, in squares of 2 degrees (up to about 220 km) | GitHub (`raw.githubusercontent.com`), for the runways, from your browser |
| In 3D, only with the weather button on: places around the flight and along its path, and the six hours that the flight is in. The places are the corners of a fixed grid, so the next aircraft nearby needs only a few new ones. Your browser keeps the answers, and asks again for hours to come after three hours | Open-Meteo (`api.open-meteo.com`), for clouds, rain and haze, from your browser |
| Your location, rounded to about 10 km | OpenStreetMap servers (for town names), until one of them answers |
| That a My Sky is running, at most once a week, only with the update reminder | GitHub, to see if there is a newer version. [Exactly what is sent](#the-look-for-a-new-version) |
| Your keys for the map, sharper pictures and weather, if you use them | CARTO, Esri and OpenWeather, who gave them to you |
| Your internet address | All of them, as with every website |

On the Settings page you can switch off the aircraft lookups, the route lookups, the town
names and the weather. A new installation does none of them until you have saved the settings once. Without them,
only the map, satellite, hill and night pictures and the buildings come
from outside, the weather if you use it (on the map or in 3D), and the weekly look for a newer version if you switched that on. The page's fonts and map code come from your Pi, and
the time zone is found on the Pi too, without asking anyone.

Town names are asked for once. If no server answers, My Sky tries again after 5 minutes, then
waits twice as long each time, up to a day.

The [credits](CREDITS.md) say who they are and how often My Sky asks them.

### The look for a new version

It is off until you switch on "Update reminder" on the Settings page. While it is off, nothing is asked. There is no server
of mine behind it.

- **When:** only when somebody opens the website, and at most once a week. If GitHub does not answer, it asks again after a
  day at the earliest. The answer is kept in `update-check.json`, so a restart does not ask again. Switching the reminder off
  deletes that file.
- **What:** your Pi, not your browser, asks for the headers of
  `https://github.com/darshan64-bit/my-sky/releases/latest`. GitHub answers with the address of the newest version.
  This is the normal website of GitHub, not its API, and it needs no account or key.
- **If there is a newer version:** your Pi also reads the list of changes of that version, `docs/CHANGES.md`, from
  `raw.githubusercontent.com`.
- **What GitHub gets:** your internet address, as with every website, and the name `My-Sky-ADS-B/1.0`. That name is the
  same for everyone and does not tell which version you have. No location, no station name, no aircraft, no settings
  and no number that identifies you are sent.
- **What happens then:** you only see a notice. Nothing is downloaded or installed until you run the update yourself.

Without the reminder you look for updates yourself, on the
[release page](https://github.com/darshan64-bit/my-sky/releases) or with `sudo my-sky-update`.

A few more things to know:

- Anyone who can open your website can also read your CARTO, Esri and OpenWeather keys, so
  please use free keys. An Esri key can be limited to the address of your website.
- The map shows your station exactly where you entered it, to everyone who can
  open your website. On the Settings page you can hide it. The dot, the circles
  and the name in 3D are then gone, and the map no longer opens right above it.
  That is no lock: distances stay exact, so somebody who knows how can still
  work out the place. If that is not enough, run `sudo my-sky-setup location`
  and enter a place nearby. Distances and the Look up view are then a little
  off, because they are measured from there.
- The Settings page needs your settings code. You can choose your own there. On
  your home network it is sent without encryption, like the rest of the page, so
  please do not use the code for anything else.
