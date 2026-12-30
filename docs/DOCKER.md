# My Sky in Docker

The image is for 64-bit Linux, on a PC or a Raspberry Pi. I have not tested it on Windows or a Mac.

My Sky needs a decoder that receives the aircraft. This page uses
[ultrafeeder](https://github.com/sdr-enthusiasts/docker-adsb-ultrafeeder). It can run on the same computer or on
another one at home. My Sky only reads from it and changes nothing there.

On Debian and Raspberry Pi OS you can also [install My Sky without Docker](INSTALL.md).

## Start it

1. Open the `compose.yml` of your ultrafeeder and add this under `services:`

   ```yaml
     my-sky:
       image: ghcr.io/darshan64-bit/my-sky:latest
       container_name: my-sky
       restart: unless-stopped
       ports:
         - "5000:5000"
       environment:
         - TZ=${FEEDER_TZ:-}
         - FEEDER_LAT=${FEEDER_LAT}
         - FEEDER_LONG=${FEEDER_LONG}
         - MY_SKY_SOURCE=http://ultrafeeder/data/
       volumes:
         - my-sky:/var/lib/my-sky
   ```

2. Add this at the end of the file. If there is a `volumes:` line without spaces before it already, add only the second line.

   ```yaml
   volumes:
     my-sky:
   ```

3. Start it:

   ```bash
   docker compose up -d
   ```

4. Show the code for the Settings page:

   ```bash
   docker exec my-sky my-sky-setup code
   ```

5. Open `http://` and the address of that computer, then `:5000`. Enter the code there. Types, routes, weather and town names
   are on already. If you want a history with replays and a heatmap, switch it on under **Flights**. Then press
   **Save and start**. Until then My Sky shows only the live map.

## What you can set

| Name | What it is |
|---|---|
| `FEEDER_LAT`, `FEEDER_LONG` | The place of your antenna. Most ultrafeeders have both in their `.env` file already. The map shows your station exactly there |
| `TZ` | Your time zone, like `Europe/London`. Empty: My Sky takes the one that fits the place |
| `MY_SKY_SOURCE` | Where the aircraft data is. For an ultrafeeder on another computer, its address and `/data/`, for example `http://192.168.1.50:8080/data/` |
| `MY_SKY_NAME` | The name of your station, for the first start. Later you change it on the Settings page |

What is set here counts at every start. Everything else is on the Settings page. You can change it in a terminal too:

```bash
docker exec -it my-sky my-sky-setup
```

Is port 5000 used by another program? Change the first number, for example `"5001:5000"`.

## Update

```bash
docker compose pull my-sky && docker compose up -d my-sky
```

Your history and settings are in the volume `my-sky` and stay.

## Remove

```bash
docker compose rm -sf my-sky
```

Then delete its lines in `compose.yml`. The history and the settings are still in the volume. `docker volume ls` shows its name.
