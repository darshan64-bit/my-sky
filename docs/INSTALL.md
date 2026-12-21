# Installation, step by step

You do not need any experience with Linux. Take the steps in order, and copy each
command exactly.

**Already feeding with readsb, PiAware (dump1090-fa), ultrafeeder or adsb.im?** Go
straight to [step 4](#step-4-optional-keys). My Sky finds your receiver by itself.

## What you need

- A [Raspberry Pi](#which-raspberry-pi) with Raspberry Pi OS, version Bookworm or newer, and
  internet
- A high endurance SD card and a good power supply
- An RTL-SDR receiver (a USB stick)
- A 1090 MHz antenna, as close to the open sky as possible

### Which Raspberry Pi

| Model | Memory | Processor | Does it fit? | Good to know |
|---|---|---|---|---|
| **Pi 3A+** | 512 MB | 4 cores, 1.4 GHz | ✅ **Tested**, in use every day | One USB port, no network socket (Wi-Fi only) |
| **Pi 5** | 1 to 16 GB | 4 cores, 2.4 GHz | 🟢 Should work, with plenty of room | Use its own 27 W power supply |
| **Pi 500, 500+** | 8 or 16 GB | 4 cores, 2.4 GHz | 🟢 Should work, with plenty of room | A Pi 5 in a keyboard |
| **Pi 4B** | 1 to 8 GB | 4 cores, 1.5 or 1.8 GHz | 🟢 Should work, with plenty of room | A good choice with several feeders |
| **Pi 400** | 4 GB | 4 cores, 1.8 GHz | 🟢 Should work, with plenty of room | A Pi 4 in a keyboard |
| **Pi 3B, 3B+** | 1 GB | 4 cores, 1.2 or 1.4 GHz | 🟢 Should work well | |
| **Pi 2B** | 1 GB | 4 cores, 0.9 GHz | 🟡 Should work, but slower | No Wi-Fi: use a network cable |
| **Pi Zero 2 W** | 512 MB | 4 cores, 1 GHz | 🟡 Should work, but slower | The receiver needs a micro USB adapter (OTG) |
| **Pi Zero, Zero W, Pi 1** | 256 or 512 MB | 1 core, 0.7 or 1 GHz | 🔴 Not recommended | Too slow for a decoder and a website together |
| **Pi Pico** | under 1 MB | | ❌ Does not work | It cannot run Raspberry Pi OS |

✅ tested by me · 🟢 🟡 not tested yet, judged by memory and speed

- **Memory:** keep about 100 MB free for My Sky. `free -m` shows it under "available". With
  several feeders on a 512 MB Pi it still runs, but pages can open more slowly.
- **System:** I use the 64-bit version of Raspberry Pi OS Bookworm. The package is the same
  for 32-bit, which I have not tested. The Lite version, without a desktop, is best for 512 MB.
- **Phones and computers** only need a browser. They draw the map and the 3D view, not the Pi.

Does it run on yours? Please
[tell me](https://github.com/darshan64-bit/my-sky/issues), and I will update the table.

## Step 1: Open a terminal on the Pi

The terminal is a window in which you type commands.

**With a screen on the Pi:** click the black terminal icon at the top of the desktop.

**From another computer:** open *Terminal* on a Mac, or *PowerShell* on Windows. Type
this, with your own user name and the name of your Pi, and press Enter:

```bash
ssh pi@raspberrypi.local
```

The first time, type `yes`. Then type your password. **Nothing appears while you type
a password. That is normal.** If it does not connect, SSH may be switched off. You can
switch it on in Raspberry Pi Imager when you prepare the card.

> **How to use the commands below:** point at a grey box, click the copy button on its
> right, paste it into the terminal and press Enter. To paste, use right-click in
> PowerShell, or Ctrl + Shift + V on the Pi. Wait until the command has finished before
> you take the next one.

## Step 2: Connect the receiver

1. Screw the antenna onto the USB stick.
2. Plug the stick into the Pi.

**Do you have an RTL-SDR Blog V4?** It needs an extra driver first. Please follow
[their instructions](https://www.rtl-sdr.com/V4/).

## Step 3: Install a decoder

A decoder is the program that turns the radio signals into aircraft. My Sky needs one,
but it does not matter which.

> **Do you already have PiAware, ultrafeeder, adsb.im or readsb?** Then skip this step
> and go to [step 4](#step-4-optional-keys). **Do not install readsb**: it
> replaces the decoder you have, and your feeding may stop working.

If you have none yet, install [readsb](https://github.com/wiedehopf/readsb). It is
made by someone else and is free:

```bash
sudo bash -c "$(wget -O - https://github.com/wiedehopf/adsb-scripts/raw/master/readsb-install.sh)"
```

This can take several minutes. Then restart the Pi:

```bash
sudo reboot
```

Wait two minutes and open the terminal again, as in step 1. Now check that it works:

```bash
ls -l /run/readsb/aircraft.json
```

**Good:** you see one line that ends with `/run/readsb/aircraft.json`.

**Not good:** you see "No such file or directory". Check that the stick is plugged in
firmly, restart the Pi and try again.

## Step 4: Optional keys

The map works without any key, using [OpenStreetMap](https://www.openstreetmap.org).
You can skip this step and add keys later.

**Would you like a cleaner map with a proper dark version?** Get a free CARTO key:

1. Open [carto.com/basemaps/apikey](https://www.carto.com/basemaps/apikey/).
2. Fill in the form. The key comes by email.
3. Keep the email open. You need the key in step 6.

**Would you also like clouds and rain on the map?** This is optional. Create a free
account at [OpenWeather](https://openweathermap.org/price) and copy the key from
[this page](https://home.openweathermap.org/api_keys). A new key can take a few hours
to work.

## Step 5: Find your location

1. Open [Google Maps](https://www.google.com/maps).
2. Find the place of your antenna.
3. On a computer, right-click on it. On a phone, press and hold.
4. You see two numbers, for example `51.5074, -0.1278`. Copy them.

The first number is the latitude, the second is the longitude. Please do not share your
exact numbers with others, because they show where you live.

## Step 6: Install My Sky

My Sky uses maps and data from other services. See
[what is ours and what comes from others](../README.md#what-is-ours-and-what-comes-from-others).

Copy this one command:

```bash
wget -O /tmp/my-sky.deb https://github.com/darshan64-bit/my-sky/releases/latest/download/my-sky.deb && wget -O /tmp/my-sky.deb.sha256 https://github.com/darshan64-bit/my-sky/releases/latest/download/my-sky.deb.sha256 && (cd /tmp && sha256sum -c my-sky.deb.sha256) && sudo apt update && sudo apt install -y --no-install-recommends /tmp/my-sky.deb && sudo my-sky-setup
```

It downloads and installs everything, and then asks a few questions. Type the answer and
press Enter. If there is something in [brackets], you can press Enter to accept it.

| It asks | You type |
|---|---|
| `Station name` | Any name, for example `London Sky` |
| `Latitude, longitude of the antenna` | The two numbers from step 5, with the comma |
| `Time zone` | Press Enter if it is right. If not, type yours, for example `Europe/London` |
| `CARTO key (Enter to skip)` | The CARTO key from step 4, or press Enter to use OpenStreetMap |
| `OpenWeather key` | Your weather key, or press Enter to skip it |
| `Receiver data` | Press Enter. My Sky finds readsb, PiAware, ultrafeeder and adsb.im by itself. If it says "No receiver found", type the folder or address of yours |
| `Days of history to keep` | Press Enter for 7, or a smaller number for a very busy sky or a small card |
| `Open from phones and computers at home?` | **`y` if your Pi has no screen**, or if you want it on your phone. Only `n` if you use the Pi's own screen and keyboard |

Then it looks for the towns near you, which can take a few minutes. If it says that
OpenStreetMap is busy, that is fine. The website tries again by itself.

## Step 7: Open your website

At the end you see something like this:

```text
Done.
Open this on your phone or computer at home: http://192.168.1.20:5000
On the Pi itself: http://localhost:5000
```

Type the first address into the browser of your phone or computer. It must use the
same Wi-Fi or network as your Pi. If it says "Phones and computers cannot open it",
you answered `n`: run `sudo my-sky-setup` again and answer `y`. Aircraft appear within a minute, if any are flying near you.

**That is all!** The website starts by itself whenever the Pi starts.

The range button needs some time. Until enough aircraft were heard, its button says
"Still collecting".

## Changing an answer later

```bash
sudo my-sky-setup
```

Your history is kept.

## If something does not work

| What you see | What to do |
|---|---|
| Your location is not set | Run `sudo my-sky-setup` and enter your location |
| "Temporary failure in name resolution" | The Pi has no internet. Check its Wi-Fi or cable |
| There is no data from the receiver | Check the receiver, then restart the Pi with `sudo reboot` |
| Your receiver is in Docker on another computer | Run `sudo my-sky-setup` and enter its address, for example `http://192.168.1.50:8080/data/` |
| The page looks broken | Run `sudo my-sky-update --again` to install the files again |
| The map opens in the wrong place | Latitude and longitude may be swapped. Run `sudo my-sky-setup` again |
| The range button says "Still collecting" | Nothing is wrong. The range appears once aircraft were heard in enough directions |
| No aircraft and no message | Wait a few minutes, then check the antenna and its cable |
| The page does not open | Run `sudo journalctl -u my-sky-web -n 20` to see the reason |

If you are still stuck, please [open an issue](https://github.com/darshan64-bit/my-sky/issues).
For a security problem, please read [SECURITY.md](../SECURITY.md) first.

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
