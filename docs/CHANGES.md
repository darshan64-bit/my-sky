# What's new in My Sky

The newest version is at the top. To update, run `sudo my-sky-update` on the Pi.
You can skip versions: an update always brings every change since your version, and
your settings and history stay.

## Next version

- Replays: the clock and the slider run on smoothly, on the map and in 3D. Before, they stood still when the next position came two or
  three seconds later, although the aircraft flew on.
- Replays: the slider can be dragged smoothly. The replay waits for your finger and goes on when you lift it.

## 0.10.0 (31 December 2026)

- My Sky is one small program now, written in Rust instead of Python. It looks and works as before, and your settings, records and
  flights stay. It needs 5 to 7 MB of memory instead of 39 MB.
- Flights are saved with a position every second instead of every 5 seconds. So replays, on the map and in 3D, show every turn as it was
  flown. Older flights stay as they are.
- It writes only about half as much to the card as before, although it saves five times as many positions. The history needs less than
  half the space.
- In a replay 1× is real time now. The other speeds are 2×, 5× and 10×.
- A replay shows only what was received. Where nothing was heard for more than 12 seconds, the line is dashed, and the replay goes
  straight on to the next position, on the map and in 3D. Before, you had to wait.
- Layers: choose your map. OpenStreetMap and satellite pictures need no key, CARTO needs your free key.
- Layers: choose your weather. Radar shows where it rains now, Forecast shows clouds and rain from Open-Meteo. With your own free key
  there is also OpenWeather. If you had entered such a key before version 0.9.35, please enter it again. The weather is off at each visit.
- Layers: "Paths" draws the way of every plane on the map, not only of the one you picked.
- A new Settings page with four groups: Station, Map & weather, Flights and System. Save stays in sight and says how many changes are
  not saved yet. A saved key can be replaced or removed, and each key has a short guide how to get one. My Sky tries a new key before
  it is saved.
- `sudo my-sky-setup` shows all settings in the terminal, to look at and to change. `sudo my-sky-setup keys` asks only for the keys.
- New installations start without a history. You switch it on in Settings, under Flights. Nothing changes for you if you update.
- One service, `my-sky`, does everything. Before there were two. To see its messages: `sudo journalctl -u my-sky`.
- There is a package for each kind of computer: 64-bit, 32-bit and PC. `sudo my-sky-update` finds the right one.
- With the history off, the path of an aircraft is only in memory and never on the card.
- Fixed: with weather in 3D, single pieces of the ground flickered for a moment, most of all with the sharp pictures from Esri.
- Python and Flask are not needed any more. If nothing else uses them, `sudo apt autoremove` removes them.
- If you ran My Sky from a folder with git, please [change to the package](GIT.md#changing-from-git-to-the-package).

## 0.9.36 (30 December 2026)

- Everything runs more smoothly: moving and zooming the map, the list and the card, the filter, the heatmap, History with many flights,
  replays, the film of a day, Look up and 3D.
- "Load more" in History adds the next flights without a hitch, and the flights from before stay until the new ones are there.
- In a replay on the map the aircraft flies from one position to the next instead of jumping.
- Weather in 3D uses much less of the free daily amount: about 70 places for the first aircraft, and fewer than 10 for the next one nearby.
  Before, every aircraft needed about 100.
- After a power cut, flights are saved only when the clock of the Pi is right again. Before, the first ones could get a wrong time.
- Fixed: thin lines between the pictures of the map on some screens, and names on the map in the wrong letters right after opening the page.
- Fixed: with weather in 3D, clouds, haze and shadows flickered while the aircraft flew close to the clouds, most of all in a replay.
- Fixed: now and then a picture of the ground in 3D never finished loading, and that place stayed blurred. It is now asked for again.

## 0.9.35 (30 December 2026)

- 3D: the button with the cloud shows clouds, rain, snow, haze and fog at their height above the sea. In a replay it is the
  weather at the time of the flight. It is a forecast, so it does not match every cloud. It starts off, and slow devices show less.
- 3D: runways have markings and numbers, and lights at night. No free list says which approach lights an airport has, so a usual set is
  drawn. Many small airfields are missing, and a runway made longer lately can still have its old length.
- 3D: towns and villages have buildings, with lit windows at night. The outlines are real, most heights are estimated. You see them near
  planes lower than about 10,000 feet above the ground.
- 3D, optional: with your own free key from Esri the ground is much sharper, about 60 cm a point in many places instead of 10 m. By day
  its pictures show the real buildings, so none are drawn. 3D works without a key as before. The installation guide says how to
  get one, in step 4.
- 3D: the drawn trees and grass are gone. They also stood in green ponds and lakes.
- 3D runs more evenly, also in replays, and new pieces of ground no longer jump when they appear.
- 3D: the credits are one small line that opens the full list. A postcard says "Shot in My Sky".
- Weather on the map needs no key any more. It comes from Open-Meteo. Your OpenWeather key is not used any longer, and is deleted with
  the next change of your settings.
- Open-Meteo is free for 10,000 places a day, for all devices of a home together. A view of the map needs about 60, an aircraft in 3D
  with weather about 100. If they are used up, My Sky says so.
- A new "Weather" switch on the Settings page removes both weather buttons. After an update it is on.
- Large screens and TVs: the map is lighter to draw, and a click may be a little beside the plane.
- Weather, runways and buildings are loaded by your browser. Nothing of them is saved on the computer that runs
  My Sky.

## 0.9.34 (29 December 2026)

- 3D follows the real sun. In the evening the sun goes down, and at night the ground is dark, with stars and moonlight. In a
  replay the time of the flight counts: a flight at 2 in the morning is dark, also when you watch it at noon.
- At night the towns light up. Where they are and how bright they are comes from a night picture by NASA from 2016. The single
  small lights are drawn. The pictures are loaded only at night, about half a megabyte.
- Planes have lights at night: red on the left, green on the right, white flashes, lit windows, and landing lights below 10,000 feet.
- 3D from inside the plane: the new button Inside puts you in the cockpit or at a window behind the wing. The view climbs and
  banks with the plane. In the cockpit, speed, heading, height and climb are on the glass. Helicopters, small planes and
  fighters have only the cockpit.
- 3D: the camera button makes a postcard of this moment, with the flight, its type and route, height, speed and date. Your
  browser draws it and sends it nowhere. It does not show your station, the distance to it or town names.
- The button for the 3D view is larger, in colour and moves, so that it is easy to find.
- The notice about new versions is off now, until you switch on "Update reminder" in Settings. Then your Pi asks GitHub once a
  week, before it was once a day. While it is off, nothing is asked: please look for new versions yourself.
- 3D: high mountains at the edge of the view no longer have holes.

## 0.9.33 (28 December 2026)

- 3D: the ground is clearer from every height. Roads, fields and rivers stand out more, also from 40,000 feet. Close to the
  ground there are trees where the satellite picture is dark green. The trees are drawn, they are not real ones.
- 3D: the first time, the view waits until the ground is there, with a spinner, for 6 seconds at most. After that the pictures
  are in your browser and it opens at once. A replay waits too, so you miss nothing.
- 3D: the ground on every side is loaded early, so you rarely see empty patches when you look around or go over the aircraft.
- The time to go is more realistic. It now allows for the descent, the approach and a way that is not quite straight.
  It is still an estimate: wind and waiting before the landing are not in it.
- The page stays calm when your browser translates it. Words are translated once and stay, and numbers, units and callsigns
  are left as they are. Before, they changed back to English every second and the 3D view jumped up and down. The rows of the
  aircraft list stay in English. Long words no longer overlap in the menu.

## 0.9.32 (28 December 2026)

- Many more aircraft at the same time: the map paints them all in one picture now. Moving and zooming stay
  much smoother with hundreds of them, and the long list is lighter too.
- The rotors of helicopters turn on the map in a busy sky too. Before, they stood still with more than 30 helicopters.
- Names on the map keep clear of all planes, and a missing value is always shown as a dash.
- 3D: the aircraft flies one smooth curve and the line shows exactly where it has been, so the line no longer sways, and turns
  are round. The line is also thicker.
- 3D: a legend explains the colours of the line. Without signal it is now white dashes on a dark band.
- 3D: small, unsteady leans are ignored, so the wings stay level on the way to a runway.
- 3D: at the end of its path the aircraft stays level. When the signal is lost it glides to a stop straight ahead and no
  longer jumps back. After a pause, for example with the phone locked, the picture goes on by itself.
- A replay always starts at 1x.
- 3D: the ground looks clearer when you are close. The free satellite pictures end at 10 m a point, so nearer than that My Sky
  adds a fine grain of grass and earth. The grain is drawn, it is not a real picture of that place.
- New in Layers: **Map brightness**. Make the map darker or lighter, for the day and for the night on their
  own. It works with every map, also without a key.
- **Share** on the card of an aircraft gives you a link to it. The link opens your website with that aircraft,
  or waits until it is heard again. The address of the page names the opened aircraft too.
- New in Layers: **Kiosk mode** for a screen on the wall. It shows only the map and the numbers of your
  station. Its address ends in `#kiosk`, so a screen can start with it.
- New filters: **Military**, and how an aircraft is received: ADS-B, MLAT, TIS-B or other.
- My Sky runs in Docker too, beside ultrafeeder. See [My Sky in Docker](DOCKER.md).
- New in History: **Day in 60 seconds**. All flights of a day fly past in one minute, each with a glowing
  trail, and at the end you see the whole day at once. Drag the slider to any time, or go to another day
  with the arrows. The Pi makes it from the history and saves nothing for it.
- New in History: sort by **Lowest first**, to see how low aircraft came. Flights that are already saved
  are filled in little by little after the update.
- The airline search in History also finds a flight number or an ICAO code, and then shows that flight on
  all saved days. The start is enough, and "LH 400" works as well as "DLH400".
- History shows the lowest and the highest altitude of a flight together, in the order it flew them:
  300–12,000 ft after a start, 12,000–300 ft before a landing.
- The record for the fastest aircraft is checked now. Some aircraft send a wrong speed for a minute or
  longer, so a speed only counts when it fits how far the aircraft really flew. History still shows every
  speed as it was sent. To clear an old record, use Reset records in Settings.
- The record for the farthest aircraft needs only 3 positions that fit together now, not 10. Aircraft at the
  edge of the range are often heard only for a moment.
- "Day in 60 seconds" plays the date you have chosen in History. The calendar only offers days that are saved.
- The automatic light and dark look follows the clock of your phone or laptop now. Before, it followed
  the time zone of the station, which was wrong for visitors from far away.
- "Day in 60 seconds" shows a faint map under the flights, so you see where the coast and the towns are. Its
  button in History says which day it plays. Two new buttons: "Map" turns the map off, and "Labels" shows
  flight numbers beside the aircraft. With a hidden station there is no map, as its middle would show where you are.
- Positions are saved with the time at which the aircraft was there, not with the time they were read. They
  were up to 5 seconds late before, so replays are more exact now.
- When the memory card is full, the recorder does not stop any more. It deletes what is too old, tries again
  every minute, and the page says that the card is full.
- Each position is written once now, not twice. The second place, a list of aircraft, was not read by anything.
- Too many wrong settings codes lock out only the device that tried them, not everyone.
- Fixed: very old saved positions could keep the heatmap empty.
- The install line for Glint checks the download, as the one for My Sky does.
- "Day in 60 seconds" of yesterday is ready before anybody opens it, and days that were opened stay ready
  for a while, in memory only.
- Stations with very many aircraft: the replay and the heatmap read only as many positions as they need.
  No aircraft is left out, and at other stations nothing changes.
- **Emergency codes:** an aircraft that sends 7500 (hijack), 7600 (radio failure) or 7700 (emergency) is red
  on the map and in the list, and the word stands next to it. The code has to stay for 5 seconds, because
  pilots can pass one of these codes for a moment while they set another.
- **Units:** choose NM, ft and kt or km, m and km/h at the top of Settings, for your own browser.
- **On the ground:** My Sky takes this only from the decoder now. Before, it also used a fixed altitude and
  speed, which was wrong at high airports and for slow helicopters.
- History shows "Ground" for flights that landed or started within your range, also when the aircraft said
  so without a new position. Before, such a flight kept the last altitude from the air.
- The Station page opens much faster. It waited more than half a second each time to measure the load of the
  processor. While a page is open, that is known already.
- The rotors of helicopters turn on the map, and in 3D the rotors and propellers turn. They stand still when the
  aircraft is parked, and for people whose device is set to less movement.
- **Airliners look almost real in 3D.** Every type has its own shape: an A320 has other wing tips than a 737,
  a 747 has its hump and an A380 its two decks, in all 183 airliner types. They have doors, windows and a cockpit,
  and colours inspired by the airline, for more than 170 airlines around the world.
- **The aircraft has its true size in 3D.** Zoom in on it, in the overview too, and you come right up to it, with the
  ground at its true distance below. It grows and shrinks together with the ground. Only from far away is it drawn
  larger, so that you can still see it. "Follow" flies along close behind it.
- Fixed: when the signal was lost, an aircraft in 3D slid back a few hundred metres. Now it stops where it is.
- **Replays in 3D run evenly.** Recorded times are only right to a second or three, so the aircraft seemed to speed up
  and brake, and its line had kinks. The 3D view now evens this out. What is saved does not change.
- **3D stays sharp.** After a short hitch it used to draw fewer points until you loaded the page again. Now only a device
  that is slow all the time does, and it gets sharp again as soon as it can.
- **3D has many more models.** Fighters, balloons, airships, paragliders, gliders, drones, helicopters with two
  rotors, tiltrotors, planes with four propellers and others look like what they are. Before, a balloon was
  shown as an airliner.

## 0.9.31 (27 December 2026)

- New button on the map: **Layers**. One menu for everything that lies over the map, so there are fewer
  buttons on a phone. In it are the range, the labels, the weather, and two new ones:
  - The **heatmap** shows where most flights passed in the last 7 days. "Altitude" shows how high they
    fly there, and you can show or hide each altitude. The Pi draws it from the history and saves
    nothing for it.
  - **Circles** show the distance from your station.
- Look up has a small dial. It shows the sky from above, with your station in the middle and the part
  that you are looking at. Tap it to turn that way.
- The card of an aircraft shows the flag of the country where it is registered. You can also type a
  country into the filter.
- Distances are in nautical miles now, as in aviation. One is 1.85 km.
- The history can be 1 to 30 days long. 7 days are still recommended. The Settings page shows how much
  of the card your choice needs.
- A new switch on the Settings page hides the station on the map. You can choose your own settings
  code there too. "Forget code" is now called "Close": it goes back to the map and locks the page.
- The setup is much shorter. It asks for the place, the name and the decoder, then it shows a link and a
  code. The rest is on the Settings page, which opens by itself at the first visits. Nothing is kept or
  looked up before you have saved it there. If My Sky is already on your Pi, nothing changes.
- Fixed: coming back to the page after a while could show old numbers at the top, mostly in Chrome on
  a phone. The browser had kept them from your last visit. Now it always asks your Pi.
- Fixed: in Safari the buttons on the map jumped a little whenever a number at the top changed.
- It needs less memory: about 39 MB for the website and the history together. Before it was more than 40.
- My Sky works with [Glint](https://github.com/darshan64-bit/glint), my own decoder for small
  computers and weak signals, and the Station page calls it by its name. The guide suggests it if you
  have no decoder yet. If you already have one, there is nothing to do.

## 0.9.30 (25 December 2026)

- A new 3D view. The ground is sharp from right in front of you to the horizon, and it needs much
  less graphics memory than before.
- Moving around in 3D is easier. With a mouse, drag to go around the flight, scroll to zoom, and hold
  Shift or the right button to move the ground. With your fingers it works like on a map: drag to
  move, pinch to zoom, twist to turn, two fingers up or down to tilt, double tap to come closer. In
  Follow, drag to look around the aircraft.
- The 3D view starts with the satellite pictures from 2025 now. They show more detail close to the
  ground, and they are for non-commercial use only. The button at the top still switches to 2016.
- The shapes on the map fit the type of aircraft now. My Sky knows the size and the engines of about
  1,400 types: a Boeing 757 is long and slim, a 747 has four engines, a Cessna is small with straight
  wings. There are also shapes for helicopters, gliders, balloons, drones and cars at the airport.
  Before, many types looked like a usual airliner. The page draws the shapes itself, so there are no
  pictures to load.
- New: sort and filter. Press "Nearest first" above the list. You can start with the farthest, highest
  or fastest aircraft, and show only some of them on the map and in the list: by altitude, climbing or
  descending, airline, type, callsign or squawk.
- New on the card of an aircraft: Technical data. It shows what else the aircraft sends, like its true
  airspeed and Mach number, the altitude set in the autopilot, the wind, the outside air and how exact
  its position is. It stays closed until you press it.
- New button on the map: Labels. It hides the flight numbers beside the aircraft when there are too
  many of them. The aircraft you opened keeps its own. Your browser remembers your choice.
- When you come back to My Sky after a while, a small aircraft flies round a ring on the map until the
  newest data is there. Before, only a small word at the top said that the page is updating.
- The map shows your station exactly where you entered it. Before, the place was rounded, so it could
  be more than half a kilometre off. Everyone who can open your website can see it. If you do not want
  that, run `sudo my-sky-setup location` and enter a place nearby.
- Types, registrations and routes of aircraft come from My Sky's own two lists on GitHub now,
  `my-sky-aircraft` and `my-sky-routes`. They renew themselves. My Sky no longer asks adsb.fi,
  adsb.lol and adsbdb.com, so there is no daily limit any more, and the shapes on the map appear
  within seconds. A few more flights have a route, because the list remembers what was flown in the
  last 10 weeks, and not only in the last 7 days.
- Less leaves your Pi. GitHub only sees the first three characters of an aircraft code and the letters
  of the airline. Before, whole aircraft codes and flight numbers were sent.
- The files of these lists are never kept, neither on the SD card nor in memory. My Sky only remembers
  a few lines, about the aircraft on your map and the flights you opened last. Two old files, about
  700 KB, are deleted from your SD card.
- The card of an aircraft shows the full name of about 700 types, for example "Piper Super Cub".
- On a computer, the menu and the numbers of your station are in one bar at the top now, on every
  page and always at the same place. Before, the menu jumped from the side to the top when you left
  the map. The list of aircraft is below the bar.
- When the card of an aircraft is longer than the screen, its upper part stays in place and the rest
  scrolls below it. So you always see which flight you are reading about.
- When you open an aircraft, the others no longer fade. So you can still tell the flying ones from the
  grey ones, whose signal is lost.
- On a Mac, the wheel of a mouse zooms the map and the 3D view now. Before, it moved them.
- The website needs about 15 MB less memory, and it no longer grows from hour to hour.
- Five empty tables from older versions are removed from your database. Your flights stay.
- A warning, for example that the radio stick sends no data, no longer covers the list of aircraft.
- My Sky now also notices when a laptop was asleep, and asks for new data at once.
- Fixed: the 3D view could stay on old data when you came back to it. Now it catches up with the
  flight. If the flight is gone, My Sky takes you back to the map and says so.
- Fixed: after a while in the background, the 3D view could stay empty on a phone.
- Fixed: on a computer, Look up turns with two fingers on the trackpad, with the wheel of the mouse,
  and also by dragging when some text on the page is selected. It stays where you turned it, and no
  longer jumps back to the opened aircraft.
- Fixed: on a tablet, a very long airline name in the history could still push the Play button out of
  the screen. Now the name is cut instead.

## 0.9.29 (23 December 2026)

- A new look. The map has more room. The list of aircraft and the details of one aircraft share
  the same place at the side, so the numbers at the top are never covered. On a phone you pull
  the list up over the map.
- New button: Look up. It shows the aircraft in the sky, as you would see them from your antenna,
  with the direction and how high to look. Drag to look around.
- Better routes. Many flight numbers are used for more than one flight a day. My Sky now compares
  the possible routes with where the aircraft really comes from, where it is heading and whether
  it climbs or descends. While it is not sure, the card says "Not confirmed yet", and it checks
  again until it is.
- Trends are optional now. Setup asks for them, and there is a switch on the Settings page. When
  they are off, nothing is saved for them.
- The About page lists everything that your Pi saves and for how long. The details on GitHub
  name every file.
- Coming back to the website after a while is calm now. It keeps showing the aircraft from before,
  slightly faded, and asks your Pi again at once. A warning comes only when your Pi does not answer
  for half a minute while you are looking.
- The Station page no longer turns red for a very short gap in the radio signal.
- Fixed: with the history switched off, the Station page showed the range of the last minutes only.
  Now it is the range of today and yesterday.
- Fixed: on a tablet held upright, the Play button in the history was outside the screen.

## 0.9.28 (22 December 2026)

- An aircraft keeps its callsign for the whole flight. The receiver drops a callsign that it has
  not heard for a while, so a page that was just opened could show aircraft without one.
- Fewer wrong routes. A route must now fit where the aircraft is and where it is heading, much more
  closely than before. When the first source has an old route, the next one is asked, and no route
  is shown when none fits.

## 0.9.27 (22 December 2026)

- With the history switched off, past flights are really not saved any more. Before, the last
  24 hours stayed on the Pi and showed up when you switched it on again. Now the path of an
  aircraft goes about 15 minutes after its last signal, and only the numbers and your records stay.
- Fixed: on a computer, the card of an aircraft could close by itself right after opening.
- Fixed: the close button of a card could disappear behind the top of the map.
- The satellite ground in 3D shows a rough picture first and then gets sharp, instead of
  staying empty for a long time.
- What you switched off has a small lock in the card, with a link to the Settings page.
- The time zone button on the Settings page no longer opens an empty window, and "Lock on this
  device" is now called "Forget code".

## 0.9.26 (22 December 2026)

- Fixed: in 0.9.24 and 0.9.25 the website stayed on "Connecting". Every version is now opened
  in a real browser before it is published.
- Setup has five short steps with room between them. It no longer asks for the time zone, and
  it no longer waits for the town names: the website finds them by itself.
- Aircraft, routes and town names are one question in setup. The Settings page still has a
  switch for each.
- The time zone is on the Settings page, with a button to use the one of your device.
- The install command no longer hangs when one of GitHub's servers does not answer.

## 0.9.25 (22 December 2026)

- An aircraft that loses its GPS can send a position thousands of kilometres away. Such
  positions are now ignored, so they no longer spoil the range, the farthest flights or
  the replay.
- A jump that no aircraft can fly is left out too, until the next position confirms it.

## 0.9.24 (22 December 2026)

- New Settings page: change the name, the history, the online lookups and your keys in the
  browser. It needs your settings code. Setup shows it, and so does `sudo my-sky-setup code`.
- The history is now optional. Without it, only the last 24 hours stay on the Pi.
- Aircraft lookups, route lookups, town names and the check for updates can each be
  switched off.
- Farthest, highest, fastest and the busiest day are now records that stay when old flights
  are deleted. A single wrong signal cannot become a record. Click one to see its flight.
- Shorter setup: one Enter accepts the recommended settings. New commands change one thing
  only, like `sudo my-sky-setup location`.
- The fonts and the map code now come from your Pi, no longer from Google and unpkg. The
  time zone is found on the Pi too.
- Old flights are deleted in steps with rests between them, so that choosing fewer days does
  not stop the recording.

## 0.9.23 (21 December 2026)

- Sturdier when an aircraft or route service sends an unusual reply. Found by new fuzz
  tests, which feed these parts thousands of strange inputs on every change.

## 0.9.22 (21 December 2026)

- Each release also carries its build certificate as a file, and releases are locked
  once published.

## 0.9.21 (21 December 2026)

- Each release now comes with a checksum and a build certificate, so you can check the
  download. `sudo my-sky-update` checks the checksum by itself.
- The README and the [details](DETAILS.md#what-it-installs) list exactly what My Sky
  installs and how to remove it.

## 0.9.20 (21 December 2026)

- My Sky is now open source, under the MIT licence. Setup no longer asks you to agree
  to rules; it shows two short tips instead.
- The "What's new" button looks the same on every screen, and the list of changes has
  bullet points.
- 3D view: a new Follow button flies close behind the aircraft. Zoomed in, the ground
  and hills around the aircraft are sharper.
- 3D view: choose between two satellite pictures, Sat 2016 and Sat 2025.
- An aircraft keeps its callsign when the receiver briefly loses it.
- Routes for callsigns with letters, like IGO174K, appear much faster. A missing route
  is asked for again after 15 seconds.

## 0.9.19 (21 December 2026)

- History: the aircraft card shows the type and registration again for flights that
  have ended. It asks the aircraft database first, and once more if the answer is slow.
- Live map: a card no longer closes right after you open it.

## 0.9.18 (21 December 2026)

- The 3D view draws the right kind of aircraft: narrow-body, wide-body, four-engine,
  turboprop (such as the ATR and Q400), business jet or helicopter.

## 0.9.17 (21 December 2026)

- The bottom of every page shows your version of My Sky.
- The check for updates happens at most once a day, also after a restart, and only
  while the website is open. After you update, the notice goes away.
- Setup says when to just press Enter for the time zone, and no longer guesses the
  space needed when no aircraft are in view.

## 0.9.16 (21 December 2026)

- A small note at the bottom of every page tells you when an update is out.
  Click it to see what changed since your version.

## 0.9.15 (21 December 2026)

- The map works without any key. It uses OpenStreetMap, made dark at night.
- The CARTO key is now optional, for a cleaner map with a proper dark version.
- The About page shows your version.

## 0.9.14 (21 December 2026)

- The About page shows the days of history you chose and your own decoder.
- New airlines appear in the History airline list within a minute.
- Setup explains how many days to keep, with the free space on your card.

## 0.9.13 (21 December 2026)

- Setup explains the "phones and computers" question, and suggests yes on a Pi
  without a screen.
- The install guide says to skip readsb when you already feed with another decoder.

## 0.9.12 (21 December 2026)

- dump1090-fa: the Station page shows the aircraft, running time, noise and decoder.

## 0.9.11 (21 December 2026)

- Works with dump1090-fa (PiAware), ultrafeeder and adsb.im, not only readsb.
- Choose to keep 1 to 7 days of history.

## 0.9.10 (21 December 2026)

- Helicopters have their own shape on the map, with more helicopter models.

## 0.9.9 (21 December 2026)

- Aircraft shapes appear within seconds, and the card you open is looked up first.

## 0.9.8 (21 December 2026)

- Aircraft are looked up in groups, at most one request a second to each service.

## 0.9.7 (21 December 2026)

- A daily limit for lookups, and clearer credits.

## 0.9.0 to 0.9.6 (20 December 2026)

- The first versions: the Debian package, one command to install, a step-by-step
  install guide and the range shape.
