# Easy to miss

Small things in My Sky that are good to know.

- Press Layers on the map. At the top you choose the map: OpenStreetMap, satellite pictures, or CARTO with a free key. Below that
  is the weather: the rain that a radar sees now, or a forecast with clouds. It is off again at your next visit.
- "Paths" in Layers draws the way of every plane on the map, in the colour of its altitude.
- The heatmap in Layers shows where most planes flew in the last 7 days, or how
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
  wind up there and how exact its position is. [What it all means](DETAILS.md#technical-data)
- In 3D, drag with the mouse to go around the flight and scroll to zoom. On a phone, drag to move,
  pinch to zoom and twist to turn. Zoom in on the plane to go right up to it, or press Follow to
  fly close behind it. It starts with satellite pictures from 2025, and one button switches to
  2016.
- Press Inside in 3D to sit in the cockpit or at a window on the left or right. Drag to look around, and tap the
  compass to look straight again. The free satellite pictures get blurry close to the ground, so it looks best above
  5,000 feet.
- The camera button in 3D makes a postcard of the flight at this moment, to keep or to share. The credit for the
  satellite pictures is on it, so please leave it there.
- The cloud button in 3D shows the weather around the flight. The line under the name says how high the clouds are, above the
  sea like the altitude of the plane. Switch it off to see the ground and the path clearly.
- A replay shows only what your antenna heard. Where it heard nothing, the line is dashed and the replay goes straight on to the
  next position.
- The 3D view is there to show how high a plane is above the hills around you. Near the ground
  there are buildings too. Their outlines are real, but most heights are estimated.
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

## Change something later

Most things are on the Settings page of the website. If you would rather use a terminal, this shows all settings with a number:

```bash
sudo my-sky-setup
```

Three can only be changed on the Pi, because you could lock yourself out. They are in that list, and each has its own command:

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

To add a key for the map, for sharper ground in 3D or for weather, paste it on the Settings page under Map & weather.
[This is how you get one](INSTALL.md#step-4-optional-keys).

## Update

Switch on "Update reminder" in Settings, and the website tells you when there is a new version. Your
settings and history stay.

```bash
sudo my-sky-update
```

[See what changed](CHANGES.md).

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

## Pictures

| Find a flight by airline | Check your receiver |
|---|---|
| ![Choosing an airline](airlines.webp) | ![Receiver health](station.webp) |
| **Sort and filter the list** | **All the technical data of a plane** |
| ![Sorting and filtering the planes](filter.webp) | ![The technical data on the card of a plane](technical-data.webp) |

The pictures are from a demo, and all flights are made up. Map: © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors.
