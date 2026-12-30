# Installation, step by step

Take the steps in order, and copy each command exactly. The guide is written for a Raspberry Pi.
On a PC with Debian 12 or newer the steps are the same, if your user may use `sudo`.

**Already feeding with readsb, PiAware (dump1090-fa), ultrafeeder, adsb.im or Glint?** Go
straight to [step 4](#step-4-optional-keys). My Sky finds your receiver by itself.

## What you need

- A Raspberry Pi with Raspberry Pi OS, or a PC with Debian, version 12 (Bookworm) or newer, and
  internet. [Which computers work?](DEVICES.md)
- For a Pi: a high endurance SD card and a good power supply
- An RTL-SDR receiver (a USB stick)
- A 1090 MHz antenna, as close to the open sky as possible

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
> and go to [step 4](#step-4-optional-keys). **Do not install another decoder**: only one
> can use the stick, and your feeding may stop working.

If you have none yet, try [Glint](https://github.com/darshan64-bit/glint). It is my own
decoder, made for small computers and weak signals. It is new. It runs on a
Raspberry Pi 2 or newer, or on a 64-bit PC:

```bash
cd /tmp && F=glint-$(dpkg --print-architecture).deb && U=https://github.com/darshan64-bit/glint/releases/latest/download && wget -q --show-progress -O $F $U/$F && wget -q -O glint.sums $U/SHA256SUMS && grep " $F" glint.sums | sha256sum -c && sudo apt-get update -q && sudo apt install -y ./$F
```

Would you rather have one that has been in use for many years? Then take
[readsb](https://github.com/wiedehopf/readsb) instead. It is made by someone else and is free
too, and this can take several minutes:

```bash
sudo bash -c "$(wget -O - https://github.com/wiedehopf/adsb-scripts/raw/master/readsb-install.sh)"
```

Then restart the Pi:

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

Everything works without a key: a street map from [OpenStreetMap](https://www.openstreetmap.org), satellite pictures, 3D, and
rain and clouds. You can skip this step and add keys later.

**Would you like a cleaner map with a proper dark version?** Get a free CARTO key:

1. Open [carto.com/basemaps/apikey](https://www.carto.com/basemaps/apikey/).
2. Fill in the form. The key comes by email.
3. Keep the email open. You need the key in step 7.

**Would you also like sharper ground in 3D?** **3D works without any key.** An Esri key only adds finer
detail: about 60 cm a point in many places instead of 10 m.

1. Sign up at [location.arcgis.com/sign-up](https://location.arcgis.com/sign-up/). Leave pay-as-you-go off: 2 million small pictures
   a month are free.
2. Open [location.arcgis.com/credentials](https://location.arcgis.com/credentials/) and create an **API key**.
3. "Where will you use these credentials?" Choose **Public application**, never one of the private ones.
4. Choose the latest end date. After that day you need a new key.
5. Referrer: the address of your My Sky, such as `https://sky.example.com`. Only on your home network? Leave it empty.
6. Location services: tick only **Basemaps**. Skip the items, give it a name, and copy the key.
7. After the installation, paste it in My Sky under **Settings → Map & weather**. In 3D, the button at the top then says **Esri**.

Without a referrer the key works on any website, so do not share it. By using it you accept
[Esri's terms](https://www.esri.com/en-us/legal/requirements/arcgis-location-platform-agreement).

**Would you like one more choice of weather on the map?** Rain from a radar and a forecast need no key. A free key adds
OpenWeather:

1. Sign up at [openweathermap.org](https://home.openweathermap.org/users/sign_up). The free plan is enough.
2. Confirm the email that they send you.
3. Copy the key from [your API keys](https://home.openweathermap.org/api_keys). It needs up to two hours until it works.

## Step 5: Find your location

1. Open [Google Maps](https://www.google.com/maps).
2. Find the place of your antenna.
3. On a computer, right-click on it. On a phone, press and hold.
4. You see two numbers, for example `51.5074, -0.1278`. Copy them.

The first number is the latitude, the second is the longitude. The map shows your station
exactly there, to everyone who can open your website. You can hide it later, on the Settings
page. Please do not post your numbers on the internet, because they show where you live.

**Did you install Glint in step 3?** Then tell it the place too, so that it can work out
distances. Open its settings:

```bash
sudo nano /etc/default/glint
```

Enter your two numbers in the line `DECODER_OPTIONS`, so that it looks like this:
`DECODER_OPTIONS="--lat 51.5074 --lon -0.1278"`. Save with Ctrl + O and Enter, leave with
Ctrl + X, and start Glint again:

```bash
sudo systemctl restart glint
```

## Step 6: Install My Sky

My Sky uses maps and data from other services. See
[where the data comes from](CREDITS.md).

Copy this one command:

```bash
cd /tmp && F=my-sky-$(dpkg --print-architecture).deb && U=https://github.com/darshan64-bit/my-sky/releases/latest/download && wget -q --show-progress --connect-timeout=10 -O $F $U/$F && wget -q --connect-timeout=10 -O $F.sha256 $U/$F.sha256 && sha256sum -c $F.sha256 && sudo apt-get update -q && sudo apt install -y --no-install-recommends ./$F && sudo my-sky-setup
```

It downloads the package, checks it (you see `OK` behind its name) and installs it. If one of
the servers does not answer, it tries the next one after 10 seconds.

Then setup asks three short questions. Type the answer and press Enter. If there is something
in [brackets], you can press Enter to accept it.

| Question | You type |
|---|---|
| 1. Where is your antenna? | The two numbers from step 5, with the comma |
| 2. What is your station called? | Any name, for example `London Sky` |
| 3. Which decoder receives the aircraft? | Press Enter. My Sky finds Glint, readsb, PiAware, ultrafeeder and adsb.im by itself. If it finds none, type the folder or address of yours |

**You use Glint, and it says `/run/readsb`?** That is right. Glint puts its data into a folder with
this name, so that other programs work with it too.

## Step 7: Open your website

At the end you see something like this:

```text
Done. My Sky is running.

One last step: open this link on your phone or computer at home, and enter the code there.

    Link   http://192.168.1.20:5000
    Code   4827-1936
```

1. Type the link into the browser of your phone or computer. It must use the same Wi-Fi or
   network as your Pi.
2. Enter the code and press Open.
3. Now you see the settings in four groups. Types, routes, weather and town names are on already. The history and Trends
   are off: switch them on under **Flights** if you want past flights, replays, the heatmap or charts.
4. If you have keys from step 4, paste them under **Map & weather**. Then press **Save and start**.

Until you do this, My Sky shows only the live map. It keeps no history, and it looks up no types,
routes or town names. If that is all you want, press Cancel.

[Here is everything](DETAILS.md#what-it-saves) that My Sky saves on your Pi, and
[here is who gets asked](DETAILS.md#privacy) for types, routes and names.

Aircraft appear within a minute, if any are flying near you. The website starts by
itself whenever the Pi starts.

The range and the heatmap need some time. Until enough aircraft were heard, the range button in the
Layers menu says "Collecting".

To see the code again, run `sudo my-sky-setup code`. You can also choose your own code on the
Settings page.

## Changing an answer later

**On the website:** open **Settings** and enter your code. The settings are in four groups: Station, Map & weather, Flights and
System. Nothing changes until you press **Save**. A saved key is never shown again, but you can replace or remove it.

**In a terminal on the Pi:** `sudo my-sky-setup` shows all settings with a number. Type the number of the one you want to change.
`sudo my-sky-setup keys` asks only for the keys.

Three things can only be changed on the Pi, because a mistake could lock you out or stop the aircraft. They are in the same
list, and each has its own command too:

| Command | Changes |
|---|---|
| `sudo my-sky-setup location` | Place of the antenna |
| `sudo my-sky-setup network` | Phones and computers at home, or only this Pi |
| `sudo my-sky-setup receiver` | Where the aircraft data comes from |

Forgotten the code? `sudo my-sky-setup code` shows it again, and `sudo my-sky-setup code new`
makes a new one. Your history and settings are kept.

## If something does not work

| What you see | What to do |
|---|---|
| Your location is not set | Setup did not finish. Run `sudo my-sky-setup` |
| "Temporary failure in name resolution" | The Pi has no internet. Check its Wi-Fi or cable |
| There is no data from the receiver | Check the receiver, then restart the Pi with `sudo reboot` |
| Your receiver is in Docker on another computer | Run `sudo my-sky-setup receiver` and enter its address, for example `http://192.168.1.50:8080/data/` |
| The page stays on "Connecting", or looks broken | Reload it with Ctrl + F5. If that does not help, run `sudo my-sky-update --again` to install the files again |
| The map opens in the wrong place | Latitude and longitude may be swapped. Run `sudo my-sky-setup location` |
| The range button says "Collecting" | Nothing is wrong. The range appears once aircraft were heard in enough directions |
| No aircraft and no message | Wait a few minutes, then check the antenna and its cable |
| Phones and computers cannot open the website | Run `sudo my-sky-setup network` and answer `y` |
| There is no history and no heatmap, and aircraft have no type | Both are off at first. Open **Settings**, enter your code, and switch them on under **Flights** |
| The page does not open | Run `sudo journalctl -u my-sky -n 20` to see the reason |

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

To remove everything, including your settings, history and records. This cannot be undone:

```bash
sudo apt purge my-sky
```

Type `y` when it asks. Your receiver and feeders keep running as before.
