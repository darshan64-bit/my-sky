<p align="center"><img src="docs/banner.svg" alt="My Sky: your own aircraft radar website" width="100%"></p>

# My Sky: your own aircraft radar website

**Aircraft fly over your house all day. My Sky shows you who they are, where
they go, and lets you replay them in 3D over the real hills around you.**

A small antenna and a Raspberry Pi are enough. My Sky turns the signals they
receive into a live website that runs at home: no account, no subscription,
no cloud.

![Runs on Raspberry Pi](https://img.shields.io/badge/runs%20on-Raspberry%20Pi-c51a4a)
![Python](https://img.shields.io/badge/Python-Flask-3776ab)
![Memory](https://img.shields.io/badge/memory-about%2040%20MB-25703a)
![Licence](https://img.shields.io/badge/licence-use%2C%20do%20not%20change-a3480b)

![A flight over the Alps in 3D, with its path above the mountains](docs/3d-alps.webp)

<sub>A real flight crossing the Alps. Map and 3D pictures show a demo set in Innsbruck,
with live data from [adsb.fi](https://adsb.fi). Yours shows what your own antenna receives.</sub>

[What it does](#what-it-does) · [Install](#what-you-need) · [If something is wrong](#if-something-is-wrong) · [How it works](#how-it-works) · [What it costs your Pi](#what-it-costs-your-pi) · [Privacy](#your-privacy) · [Licence](#licence-use-it-but-do-not-change-it)

> **Free to use. Open to read. Not to be changed.**
>
> **Nothing is collected.** My Sky is installed only on your own Pi. No account,
> no tracking, no ads, and nothing is sent to the author.
> [Details](#your-privacy)
>
> Install it and use it at home for free, and read all of the code. You may
> **not** change the code, copy it into another project, or sell it.
> [Why, and what exactly is allowed](#licence-use-it-but-do-not-change-it).

## What it does

### Live map

- Aircraft move on the map **every second** while you watch.
- Shapes for airliners, four-engine jets, propeller planes, private jets and
  helicopters, turned the way they fly and sized by type.
- Click or tap one to see its type, airline, height, speed, signal strength and
  **where it comes from and where it goes**, with its path coloured by height.
- **Coloured airline badges:** 134 airlines in the colours of their tail fin.
  They are only colours and letters, drawn by My Sky. There are no airline logos.
- Your **real range** drawn on the map, measured from what your antenna received.
- Optional clouds and rain, light and dark colours, full-screen mode.

![Live map with a list of aircraft and one flight opened](docs/live-map.webp)

<sub>Map: © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors © [CARTO](https://carto.com/attribution)</sub>

### 3D view

- Any flight, live or from history, over **satellite ground and real hills**.
- Watch how a plane climbs out of a valley or comes down past a mountain.
- A 3D airliner with the real direction and climb, in the colours of its airline.
- Names of the towns and airports around **you**, found automatically at setup.
- Runs in the browser, without a 3D library.
- Laptop: drag or swipe to turn, Shift + drag to move, scroll or pinch to zoom.
  Phone: one finger to turn, two to move and zoom.

![A flight from the plains into the mountains in 3D](docs/3d-dolomites.webp)

<sub>Satellite: [Sentinel-2 cloudless](https://cloudless.eox.at) by EOX IT Services GmbH (contains modified Copernicus Sentinel data 2016 & 2017), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Hills: [Terrain Tiles](https://registry.opendata.aws/terrain-tiles/)</sub>

### History and replay

- Every flight of the **last 7 days**, with search by airline and date.
- Replay it on the map or in 3D, with play, speed and a slider.
- Older flights are removed automatically, so the SD card does not fill up.

![Choosing an airline, with coloured badges](docs/airlines.png)

### Station page

- Signal, noise, gain, messages per second and lost samples.
- Temperature, memory and power warnings of the Pi.
- Charts of flights, noise, temperature and range by direction: useful when you
  move the antenna or try a filter.
- An admin console behind your own key: what uses the Pi and who is connected.

![Receiver health: messages, range, temperature, signal and noise](docs/station.png)

<p align="center"><img src="docs/trends.png" alt="Charts of flights per hour, today and yesterday" width="60%"></p>

### It tells you what is wrong

No location, no map key, no receiver? The website says so in plain words
instead of showing an empty map.

## What you need

| | |
|---|---|
| A Raspberry Pi | With Raspberry Pi OS and an internet connection |
| A receiver | An RTL-SDR stick and a 1090 MHz antenna |
| [readsb](https://github.com/wiedehopf/readsb) | The program that reads the stick |
| Your location | Latitude and longitude of the antenna |
| A CARTO key | Free, for the map background |
| An OpenWeather key | Optional, only for the weather layers |

## Step 1: Get your receiver working

Skip this step if readsb already runs on your Pi.

Plug in the stick and the antenna, then follow
[the readsb installation guide](https://github.com/wiedehopf/adsb-scripts/wiki/Automatic-installation-for-readsb).

Check that it works:

```bash
ls -l /run/readsb/aircraft.json
```

You should see one line with the current time. "No such file" means readsb is
not running yet. Fix that first: without it the website has nothing to show.

## Step 2: Get your keys

**Map (needed).** Ask for a key at
[carto.com/basemaps/apikey](https://www.carto.com/basemaps/apikey/). It arrives
by email. Read their terms: the free key has limits.

**Weather (optional).** Make an account at [OpenWeather](https://openweathermap.org/price)
and copy the key from [your key page](https://home.openweathermap.org/api_keys).
A new key can take a while before it works.

**Location.** In Google Maps, press and hold on the place of your antenna. You
get two numbers, for example `51.5074, -0.1278`. The first is the latitude, the
second the longitude. South and west have a minus sign.

## Step 3: Install the website

```bash
sudo apt install git python3-flask python3-requests
```

```bash
git clone https://github.com/darshan64-bit/my-sky.git ~/my-sky
```

```bash
cd ~/my-sky && python3 setup.py
```

Setup asks these questions, one at a time:

| Question | Example | Needed? |
|---|---|---|
| Station name | `London Sky` | Yes |
| Latitude, longitude | `51.5074, -0.1278` | Yes |
| Time zone | suggested for you, press Enter | Yes |
| CARTO key | from step 2 | For the map |
| OpenWeather key | from step 2 | No, press Enter to skip |
| Admin key | 8 characters or more, you choose | Yes |
| Open from other devices at home? | `y` or `n` | Yes |

It then finds the towns and airports near you for the 3D view and starts the
website. Linux may ask for your own password for that. If the town server is
busy, the website tries again by itself.

The website also starts after every restart of the Pi.

To change an answer later, run `python3 setup.py` again. Your history is kept.

## Step 4: Open it

On the Pi itself: <http://localhost:5000>

If another program already uses 5000, setup takes the next free number and
shows you the address at the end. Use that number below too.

From a phone or computer on the same Wi-Fi, if you answered `y`:
`http://` + the address of your Pi + `:5000`. This shows the address:

```bash
hostname -I
```

The first aircraft appear within a minute, if any are flying near you.

## If something is wrong

The website tells you what is missing:

| Message | What to do |
|---|---|
| **Bro, your location is not set** | Run `python3 setup.py` and enter latitude and longitude |
| **Bro, the map key is missing** | Run `python3 setup.py` and enter the CARTO key |
| **Bro, there is no data from readsb** | Check the stick, then `sudo systemctl status readsb` |
| No message, but no aircraft | Wait a few minutes. Then check the antenna and its cable |
| The map opens in the wrong place | Latitude and longitude are probably swapped. Run `python3 setup.py` again |
| **Bro, the code was changed** | A file is not the original. See [Licence](#licence-use-it-but-do-not-change-it) |
| The page does not open | `sudo journalctl -u my-sky-web -n 20` shows the reason |

## Update or remove

Get the newest version. Settings and history are kept:

```bash
cd ~/my-sky && git pull && python3 setup.py
```

Remove the website and everything it stored:

```bash
sudo systemctl disable --now my-sky-web my-sky-collector
```

```bash
sudo rm /etc/systemd/system/my-sky-web.service /etc/systemd/system/my-sky-collector.service
```

```bash
rm -rf ~/my-sky
```

## How it works

```mermaid
flowchart LR
    A[Aircraft] -- 1090 MHz --> B[Antenna and RTL-SDR]
    B --> C[readsb<br>decodes]
    C --> D[My Sky website]
    C --> E[My Sky collector<br>every 5 seconds]
    E --> F[(SQLite<br>7 days)]
    F --> D
    D --> G[Your browser]
```

Aircraft broadcast their position openly over ADS-B. readsb decodes it. My Sky
does the rest with two small programs:

| Program | Job | Memory, measured |
|---|---|---|
| `my-sky-web` | Website, aircraft types and routes | about 35 MB |
| `my-sky-collector` | Saves positions, removes old ones | about 5 MB |

It was built on a Raspberry Pi 3A+ with only 512 MB of memory, so it is made to
be light:

- The map asks for news only while you look at it. A hidden page asks nothing.
- Types and routes are remembered in memory instead of written to the SD card.
- The 3D view is drawn by your phone or computer, not by the Pi.

It only receives. It never transmits.

## What it costs your Pi

Measured on a Raspberry Pi 3A+ with a **SanDisk 64 GB** microSD card. The busy
column comes from a test with 100 made-up aircraft.

| | Quiet sky (1 to 6 aircraft) | Busy sky (100 aircraft) |
|---|---|---|
| Memory | about 40 MB | more, not measured |
| Space for 7 days of history | about 25 MB | about 2 GB (calculated) |
| Written to the card | about 0.9 GB a day | 2.2 GB a day or more |
| Website to your browser, while you watch | up to about 10 MB an hour | up to about 180 MB an hour |

**Will it wear out the SD card?** Every card wears out slowly, and makers rarely
say how much writing one can take. A careful estimate for a 64 GB card:

| Sky | Written in a year | Expected life of the card |
|---|---|---|
| Quiet | about 0.35 TB | around 9 years |
| Busy | about 1 TB | around 3 years |

This assumes that the card survives being filled 500 times, and that it writes
ten times more inside than it is asked to, because the writes are small. Yours
can last much longer or shorter. With a busy sky, use a "High Endurance" card,
and keep a backup of anything you care about.

**Internet use** is small. The Pi looks up each new flight with a few small
requests. Your browser loads the map pictures, and one 3D view is roughly 3 to
4 MB the first time. The traffic between the Pi and your browser stays on your
home network, and it stops when the page is hidden.

## Your privacy

**Nothing is collected.** My Sky runs only on your own Pi. It has no account, no
tracking, no advertisements and no statistics, and it sends nothing to the
author. What leaves your home is only what the map and flight services need to
answer, as listed here:

- Your keys, exact location and history stay in the `data` folder on your Pi.
  Git ignores that folder. **Never upload it.**
- The map and weather keys are used by the browser, so everybody who can open
  your website can read them. Use free keys without a payment card.
- The page shows your location rounded to about 1 km. With enough range data
  somebody could still work out roughly where you are.
- The website is meant for your home network. **Do not open port 5000 to the
  internet.**
- To find routes and aircraft details, the Pi asks the services below about the
  aircraft it hears. Your browser loads the map, satellite pictures, hills,
  weather and fonts from theirs.

## Where the data comes from

Please keep these credits visible. The services ask for them.

| What | Source | Terms in short |
|---|---|---|
| Map | [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) and [CARTO](https://carto.com/attribution) | Credit on the map. Free key for non-commercial use |
| Satellite pictures | [Sentinel-2 cloudless](https://cloudless.eox.at) by EOX IT Services GmbH (contains modified Copernicus Sentinel data 2016 & 2017) | The 2016 pictures: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Hills | [Terrain Tiles](https://registry.opendata.aws/terrain-tiles/) on AWS | Credit |
| Weather | [Weather data provided by OpenWeather](https://openweathermap.org/) | Credit with the free plan |
| Aircraft | [adsb.lol](https://www.adsb.lol) | Open data |
| Aircraft | [adsb.fi](https://adsb.fi) | Personal, non-commercial use only. Credit with a link |
| Aircraft | [adsbdb.com](https://www.adsbdb.com), with data from PlaneBase | Credit |
| Routes | [adsb.lol standing data](https://github.com/adsblol/vrs-standing-data) | CC0, free to use |
| Time zone | [Open-Meteo](https://open-meteo.com), asked once by setup | Non-commercial use |
| Town names | [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) | ODbL, credit |

Airline names belong to the airlines. This project has no connection with any
airline and contains no airline logos: the coloured badges are only letters and
colours.

**Do not earn money with this website**, for example with advertisements or
payments. Several of the services above are free only for non-commercial use.
Terms can change, so read them yourself now and then.

## Licence: use it, but do not change it

It is made for personal use, and it uses maps, pictures and flight data that
belong to others. Each has its own rules: show the credit, do not ask too
often, do not earn money with it. A changed version can easily break those
rules and the copyright of their owners.

The code is public so that you can see what runs on your Pi. That does not make
it "open source" in the usual sense, where everybody may change the code and
share it. Here you may:

- install it and use it at home, free of charge
- enter your own settings with `python3 setup.py`
- share the link to this page

You may not, without written permission:

- change the code, or share a changed version
- copy parts of it into another project
- sell it, or remove the name of the author or the credits above

The full text is in [LICENSE](LICENSE).

The website checks its own files when it starts. If one was changed, it stops
and says: **Bro, the code was changed. Please download the original again.**
Your settings and history are not part of this check. To repair it:

```bash
cd ~/my-sky && git checkout . && git pull && python3 setup.py
```

Found a mistake, or have an idea? Open an issue on this page instead.

For fun only. Never use it for navigation or safety.
