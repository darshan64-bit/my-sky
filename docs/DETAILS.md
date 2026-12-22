# Details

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

## Checking the download

Every release is built and tested by GitHub, from the code you see here, never on my own
computer. Each one comes with two things you can check before installing:

**The checksum** catches a damaged or incomplete download. The install command in the
README does this check by itself. To do it by hand, first download the package without
installing it:

```bash
wget -q --show-progress --connect-timeout=10 -O /tmp/my-sky.deb https://github.com/darshan64-bit/my-sky/releases/latest/download/my-sky.deb
```

Then check it:

```bash
wget -q --connect-timeout=10 -O /tmp/my-sky.deb.sha256 https://github.com/darshan64-bit/my-sky/releases/latest/download/my-sky.deb.sha256 && (cd /tmp && sha256sum -c my-sky.deb.sha256)
```

It should say `my-sky.deb: OK`. `sudo my-sky-update` does this check by itself, and
installs nothing if the file does not match.

**The build certificate** proves that GitHub built this exact file from this repository.
It needs a GitHub account and the [GitHub command line tool](https://cli.github.com), version
2.49 or newer. The one in Raspberry Pi OS is older, so install it from that page, or run
the check on another computer:

```bash
gh attestation verify /tmp/my-sky.deb --repo darshan64-bit/my-sky
```

You can also see every certificate on the
[attestations page](https://github.com/darshan64-bit/my-sky/attestations). From 0.9.22 on,
each release also carries it as a file, `my-sky.deb.intoto.jsonl`, and releases are
locked once published, so their files cannot be swapped later.

The **Verified build** badge in the README comes from GitHub itself. It says *passing*
when the newest build, its tests and these checks all worked. Every run is public on the
[Actions page](https://github.com/darshan64-bit/my-sky/actions/workflows/package.yml).

## What it installs

| What | Where |
|---|---|
| The program | `/usr/share/my-sky` |
| Commands | `/usr/bin/my-sky-setup`, `/usr/bin/my-sky-update` |
| Services | `my-sky-web` (the website) and `my-sky-collector` (the history), in `/usr/lib/systemd/system` |
| User | `my-sky`, a system user without a login. It is added to the `video` group, only to read the Pi's power warnings |
| Your data | `/var/lib/my-sky`: settings, the flight history (`flights.db`) and a few small files that save requests |
| Network | The website on port 5000, or the next free port up to 5049. It listens only on the Pi itself, unless you answer `y` to "Open from phones and computers at home?" |
| Other programs | Nothing is changed. My Sky only reads the data that your decoder already writes |

The services run with extra protection from systemd: they cannot gain new rights and
cannot change system files or home folders.

`sudo apt remove my-sky` removes the program but keeps `/var/lib/my-sky`.
`sudo apt purge my-sky` also removes that folder and the `my-sky` user.

## Privacy

There is no account, no tracking, no advertising and no statistics. Your
history and exact location stay on your Pi, in the folder `/var/lib/my-sky`
(with git: `~/my-sky/data`). Please do not upload that folder.

To show maps, routes and aircraft details, the Pi and your browser ask other services.
This is what they get:

| What | Who gets it |
|---|---|
| The codes of aircraft you receive | adsb.fi, adsb.lol and adsbdb |
| Flight numbers, to find the route | adsb.lol, on its own server |
| The airline's three letters, when adsb.lol has no fitting route | GitHub, where My Sky reads that airline's whole route list |
| The map area you are looking at | The map, satellite, hill and weather services, from your browser |
| Your location, rounded to about 10 km | OpenStreetMap servers (for town names), until one of them answers |
| That a My Sky is running, once a day while the website is open | GitHub, to see if there is a newer version |
| Your map and weather keys, if you use them | CARTO and OpenWeather, who gave them to you |
| Your internet address | All of them, as with every website |

On the Settings page you can switch off the aircraft lookups, the route lookups and the town
names, or all three at once during setup. Then only the map, satellite and hill pictures come
from outside, the weather if you use it, and the daily look for a newer version. Your station
and location are not part of that look. The page's fonts and map code come from your Pi, and
the time zone is found on the Pi too, without asking anyone.

Town names are asked for once. If no server answers, My Sky tries again after 5 minutes, then
waits twice as long each time, up to a day.

The [credits](CREDITS.md) say who they are and how often My Sky asks them.

A few more things to know:

- Anyone who can open your website can also read your map and weather keys, so
  please use free keys.
- The website shows your location rounded to about 1 km.
- The Settings page needs your settings code. On your home network it is sent without
  encryption, like the rest of the page, so please do not use the code for anything else.
- With the history switched off, past flights are not saved. The path of an aircraft is kept
  while it is in range and deleted about 15 minutes after its last signal. Three things
  stay in the database in `/var/lib/my-sky`: your records with the flight number and time, until
  you reset them; how many flights there were in each hour, for today and yesterday; and the
  farthest distance in each direction, also for today and yesterday.
