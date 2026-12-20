<p align="center"><img src="docs/banner.svg" alt="My Sky" width="100%"></p>

# My Sky

> [!CAUTION]
> ## Please read this before you install
>
> **Strictly no commercial use.** My Sky is for personal use at home, on your own
> local network. Please do not sell it, earn money with it, or publish it as your
> own.
>
> **Fair use.** The maps, pictures and flight data come from other services. Each
> has its own limits and terms, and these can change at any time. Please do not
> overload them.
>
> **Do not put it on the open internet.** Some features may stop working, because
> the terms of these services can be different for public websites.
>
> **Keep the credits.** The maps, pictures and data belong to others. Adding
> airline logos or other people's material can be copyright infringement.
>
> **Use a high endurance SD card.** My Sky writes to the card all day, every day.
> This can wear out a cheap or badly prepared card.

I actively maintain this project. I have tested it thoroughly, including the
stored data and the stability of the system. If you find a problem, please
[open an issue](https://github.com/darshan64-bit/my-sky/issues) and I will work
on a fix.

---

I built this website to see which aircraft are flying over my home. It runs on
a small Raspberry Pi with a simple antenna, and I am sharing it so that you can
use it at home too.

It shows the aircraft your antenna hears on a live map, remembers them for
7 days, and lets you watch any flight again in 3D, above the real hills and
valleys around you.

![A flight over the Alps in 3D](docs/3d-alps.webp)

The map and 3D pictures on this page show a demo in Innsbruck, with live data
from [adsb.fi](https://adsb.fi). Your website will show the aircraft that your
own antenna receives.

**About AI.** I used AI to build My Sky and to improve its features. This is not
AI slop. I decided what it should do, it grew out of the website I run for my
own station, and the problems I found there were fixed here too.

My Sky does not collect any data. It is installed only on your own Raspberry Pi,
and nothing is sent to me. See [Privacy](#privacy).

## Quick install

You need a Raspberry Pi with a working [readsb](https://github.com/wiedehopf/readsb),
and a free [CARTO key](https://www.carto.com/basemaps/apikey/) for the map. Then run
this one command:

```bash
wget -O /tmp/my-sky.deb https://github.com/darshan64-bit/my-sky/releases/latest/download/my-sky.deb && sudo apt update && sudo apt install -y --no-install-recommends /tmp/my-sky.deb && sudo my-sky-setup
```

It downloads My Sky, installs it and asks you a few questions. If you are new to
this, follow the [step by step guide](#installation).

## What you can do with it

**Live map.** Aircraft move every second. Click one to see its airline, type,
height, speed, and where it comes from and is going. You can also see how far
your antenna reaches.

![Live map with one flight open](docs/live-map.webp)

Map: © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors © [CARTO](https://carto.com/attribution)

**3D view.** Open any flight in 3D. The ground is a satellite picture with real
mountains, and the names of the towns near you are added during setup.

| | Computer | Phone |
|---|---|---|
| Turn | Drag, or swipe on the touchpad | One finger |
| Move | Shift and drag | Two fingers |
| Zoom | Scroll or pinch | Pinch |
| Reset | Double-click | Double-tap |

![A flight on its way into the mountains](docs/3d-dolomites.webp)

Satellite: [Sentinel-2 cloudless](https://cloudless.eox.at) by EOX IT Services GmbH (contains modified Copernicus Sentinel data 2016 & 2017), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Hills: [Terrain Tiles](https://registry.opendata.aws/terrain-tiles/)

**History.** Search the last 7 days by airline or date, and replay a flight on
the map or in 3D. The coloured badges are only letters and colours that I
chose. They are not airline logos.

![Choosing an airline](docs/airlines.png)

**Station page.** Check the signal, the noise, and the temperature of the Pi.
The charts help when you move the antenna or try something new.

![Receiver health](docs/station.png)

<p align="center"><img src="docs/trends.png" alt="Flights per hour, today and yesterday" width="60%"></p>

## What you need

- A Raspberry Pi with Raspberry Pi OS and internet
- A high endurance SD card and a good power supply
- An RTL-SDR receiver and a 1090 MHz antenna
- [readsb](https://github.com/wiedehopf/readsb), the program that reads the receiver
- The latitude and longitude of your antenna
- A free CARTO key for the map
- An OpenWeather key, only if you want clouds and rain on the map

## Installation

### 1. Set up the receiver

If readsb already works on your Pi, go to step 2.

Connect the receiver and the antenna, then follow the
[readsb installation guide](https://github.com/wiedehopf/adsb-scripts/wiki/Automatic-installation-for-readsb).

To check that it works, run:

```bash
ls -l /run/readsb/aircraft.json
```

You should see one line with the current time. If it says "No such file", readsb
is not running yet. Please solve that first.

### 2. Get your keys

**Map.** Ask for a free key at
[carto.com/basemaps/apikey](https://www.carto.com/basemaps/apikey/). They send it
by email.

**Weather (optional).** Create an account at
[OpenWeather](https://openweathermap.org/price) and copy the key from
[this page](https://home.openweathermap.org/api_keys). A new key can take a few
hours to work.

**Location.** In Google Maps, press and hold on the place of your antenna. You
will see two numbers, for example `51.5074, -0.1278`. The first is the latitude
and the second is the longitude.

### 3. Install My Sky

Run this one command:

```bash
wget -O /tmp/my-sky.deb https://github.com/darshan64-bit/my-sky/releases/latest/download/my-sky.deb && sudo apt update && sudo apt install -y --no-install-recommends /tmp/my-sky.deb && sudo my-sky-setup
```

It works on Raspberry Pi OS and Debian, version 12 (Bookworm) or newer. Python,
Flask and everything else it needs are installed for you. Python packages that you
already have are not changed. If you prefer git, see
[Installing with git](#installing-with-git-optional).

The setup first shows the rules above and asks if you agree. Then it asks for:

| Question | What to enter |
|---|---|
| Station name | Any name you like, for example `London Sky` |
| Latitude, longitude | The two numbers from step 2 |
| Time zone | Press Enter if the suggestion is right |
| CARTO key | Your map key |
| OpenWeather key | Your weather key, or press Enter to skip it |
| Admin key | A password you choose, 8 characters or more |
| Open from other devices at home? | `y` for yes, `n` for no |

It then looks up the towns near you and starts the website. The website also
starts by itself whenever the Pi restarts.

You can run `sudo my-sky-setup` again at any time to change an answer. Your
history is kept.

### 4. Open the website

On the Pi, open <http://localhost:5000>.

On another device at home, use the address that the setup shows at the end. This
works only if you answered `y`.

Aircraft should appear within a minute, if any are flying near you.

## If something does not work

| What you see | What to do |
|---|---|
| Your location is not set | Run `sudo my-sky-setup` and enter your location |
| The map key is missing | Run `sudo my-sky-setup` and enter your CARTO key |
| There is no data from readsb | Check the receiver, then run `sudo systemctl status readsb` |
| The page looks broken | Run `sudo my-sky-update --again` to install the files again |
| The map opens in the wrong place | Latitude and longitude may be swapped. Run `sudo my-sky-setup` again |
| The range button says "Still collecting" | Nothing is wrong. The range appears once aircraft were heard in enough directions |
| No aircraft and no message | Wait a few minutes, then check the antenna and its cable |
| The page does not open | Run `sudo journalctl -u my-sky-web -n 20` to see the reason |

If you are still stuck, please [open an issue](https://github.com/darshan64-bit/my-sky/issues).
If you installed with git, run `python3 setup.py` in the `my-sky` folder instead of
`sudo my-sky-setup`.

For a security problem, please read [SECURITY.md](SECURITY.md) first.

## Updating and removing

To update:

```bash
sudo my-sky-update
```

To remove the program but keep your settings and history:

```bash
sudo apt remove my-sky
```

To remove everything, including your settings and history:

```bash
sudo apt purge my-sky
```

## Installing with git (optional)

You can also run My Sky directly from a folder. It is the same program, and this is
the easier way if you want to change the code.

```bash
sudo apt install git python3-flask python3-requests
```

```bash
git clone https://github.com/darshan64-bit/my-sky.git ~/my-sky
```

```bash
cd ~/my-sky && python3 setup.py
```

To update:

```bash
cd ~/my-sky && git pull && python3 setup.py
```

To stop it and remove the services:

```bash
sudo systemctl disable --now my-sky-web my-sky-collector
```

```bash
sudo rm /etc/systemd/system/my-sky-web.service /etc/systemd/system/my-sky-collector.service
```

Your settings and history are in `~/my-sky/data`. Delete the `my-sky` folder if you
no longer need them.

### Changing from git to the package

First run the two commands above to stop the git version. Then install the package,
but copy your settings and history before the setup:

```bash
sudo cp ~/my-sky/data/* /var/lib/my-sky/ && sudo chown my-sky: /var/lib/my-sky/*
```

```bash
sudo my-sky-setup
```

## How much it uses

I use a Raspberry Pi 3A+, which has only 512 MB of memory, with a SanDisk 64 GB
card. These numbers come from tests on it:

| | 6 aircraft | 100 aircraft |
|---|---|---|
| Memory for a quiet sky | about 40 MB | not measured |
| Written to the card | about 0.2 GB a day | about 0.8 GB a day |
| History of 7 days (estimate) | 100 MB | 2 GB |
| Sent to your browser while you watch | about 4 MB an hour | about 30 MB an hour |

Positions are read every 5 seconds but saved together every 30 seconds, which
is much gentler on the card. If the power goes out, you may lose the last half
minute.

**How long will the card last?** Nobody can promise a number. It depends on the
quality of the card, what else runs on the Pi, how full the card is, and the
power supply. A weak power supply or sudden power cuts can damage a card long
before it wears out.

- Use a high endurance card from a known brand, bought from a trusted seller.
- Use a good power supply, and shut the Pi down properly.
- Keep a copy of anything important.

**Internet.** The Pi makes a few small requests for each new flight. Opening a 3D
view for the first time loads about 3 to 4 MB of pictures. The website stops
asking for data when you leave the page.

## Privacy

There is no account, no tracking, no advertising and no statistics. Your
history, keys and exact location stay on your Pi, in the folder `/var/lib/my-sky`
(with git: `~/my-sky/data`). Please do not upload that folder.

A few things to know:

- To show routes and maps, the Pi and your browser ask the services listed below.
  Like every website, they see your internet address.
- Anyone who can open your website can also read your map and weather keys, so
  please use free keys.
- The website shows your location rounded to about 1 km.
- It is made for your local network at home. Please do not open it to the internet.

## Thanks to

This project depends on the work of many others. Please keep their credits
visible.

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
| Routes the list above does not know | [overhead-routes](https://github.com/GumDropSoftware/overhead-routes), from adsb.lol flight history | ODbL, credit |
| Time zone | [Open-Meteo](https://open-meteo.com), asked once by setup | Non-commercial use |
| Map program and fonts | [Leaflet](https://leafletjs.com) from unpkg, B612 from [Google Fonts](https://fonts.google.com/specimen/B612) | Open licences |
| Town names | [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) | ODbL, credit |

Airline names belong to the airlines. This project is not connected with any of
them. Several of these services are free only for non-commercial use, so please
do not earn money with this website.

## Licence

My Sky is free for personal and other non-commercial use, under the
[PolyForm Noncommercial License 1.0.0](LICENSE). You may read the code, change it and
share it, as long as you keep the licence and the copyright notice with it.

**Commercial use is strictly not allowed.** You may not sell My Sky, offer it as a
paid service, or use it to earn money.

The maps, pictures and flight data are not mine, and each has its own terms. If you
change or share My Sky, please check those terms too.

An update replaces the program files, so please keep a copy of your own changes.

If you find a mistake or have an idea, please open an issue. I would be glad to
hear from you.

My Sky is a hobby project. Please do not use it for navigation or safety.
