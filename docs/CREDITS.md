# Credits

My Sky depends on the work of many others. Please keep their credits visible.

## Made for My Sky

The code, the aircraft shapes on the map, the icon and the airline badges (letters and
colours only, not logos) were made for this project. They are covered by the
[MIT licence](../LICENSE). So are the short lists of airline names and aircraft types, which
were put together for My Sky. The 3D view is My Sky's own code, without a 3D library.

The screenshots are not covered by it as a whole. The maps, satellite pictures and hills in
them belong to the sources below and keep their own terms. If you use a screenshot somewhere
else, please keep those credits with it.

## From others

| What | From | How My Sky gets it | Terms in short |
|---|---|---|---|
| Map | © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) | The official OpenStreetMap tile server, only the part you look at | ODbL, credit on the map. [Tile usage policy](https://operations.osmfoundation.org/policies/tiles/): no bulk downloads |
| Satellite pictures in 3D ("Sat 2016") | [EOxCloudless https://cloudless.eox.at](https://cloudless.eox.at) by [EOX IT Services GmbH](https://eox.at) (Contains modified Copernicus Sentinel data 2016 & 2017), via [EOX::Maps](https://maps.eox.at) | EOX's public map service | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Credit whenever shown |
| Satellite pictures in 3D ("Sat 2025") | [EOxCloudless https://cloudless.eox.at](https://cloudless.eox.at) by [EOX IT Services GmbH](https://eox.at) (Contains modified Copernicus Sentinel data 2025), via [EOX::Maps](https://maps.eox.at) | EOX's public map service | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/): non-commercial use only. Credit whenever shown, also on screenshots |
| Hills in 3D | [Terrain Tiles](https://registry.opendata.aws/terrain-tiles/), with data from the U.S. Geological Survey (SRTM, GMTED2010, 3DEP), Copernicus EU-DEM and [others](https://github.com/tilezen/joerd/blob/master/docs/attribution.md) | Public files on Amazon's open data registry | Credit the data sources |
| Map program | [Leaflet](https://leafletjs.com) | Version 1.9.4, included with My Sky | BSD 2-Clause |
| Website program | [Flask](https://flask.palletsprojects.com) and [Requests](https://requests.readthedocs.io) | Installed from Debian, not included | BSD 3-Clause, Apache 2.0 |
| Font | [B612](https://fonts.google.com/specimen/B612) | Included with My Sky | SIL Open Font License |
| Aircraft details (optional) | [adsb.lol](https://www.adsb.lol) | Their official public API | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/), credit |
| Aircraft details (optional) | [adsb.fi](https://adsb.fi) | Their official open data API | Personal, non-commercial use only. Credit with a link |
| Aircraft details (optional) | [adsbdb.com](https://www.adsbdb.com), with data from PlaneBase | Their official public API | Credit |
| Routes (optional) | [adsb.lol standing data](https://github.com/adsblol/vrs-standing-data) | Files they publish on their own server | CC0, free to use |
| Routes the list above does not know (optional) | [overhead-routes](https://github.com/GumDropSoftware/overhead-routes), from adsb.lol flight history | Files they publish on GitHub | ODbL, credit |
| Town names (optional) | © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) | The official Overpass API, once during setup | ODbL, credit |
| Cleaner map (optional) | © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), © [CARTO](https://carto.com/attribution) | CARTO's map service, with your own free key | Credit on the map. Free key for non-commercial use |
| Weather (optional) | [Weather data provided by OpenWeather](https://openweathermap.org/) | Their map service, with your own key | Credit with the free plan |

You choose the optional ones during setup, and can change your mind later on the Settings page.
Aircraft details, routes and town names are part of the recommended settings. The cleaner map
and the weather need your own free key.

Airline names belong to the airlines. This project is not connected with any of them.

## How often My Sky asks

These services are free, and most are run by volunteers. My Sky is a very light program
and asks as little as it can. Nothing is scraped: it uses only official APIs and
published files.

The limits below are for aircraft details and routes, which the Pi asks for. Map,
satellite, hill and weather pictures are different: your browser loads them directly as
you look around, and they are not part of these limits.

- **Only what you allow.** Aircraft lookups, route lookups and town names can each be
  switched off on the Settings page.
- **Only while the website is open.** The collector, which runs all day, never asks
  them. It only reads your own receiver.
- **Aircraft on the map:** to show the right shape, My Sky collects new aircraft for up
  to 30 seconds and asks adsb.fi about all of them in one request, up to 50 at a time. Only aircraft that adsb.fi does not know
  are asked from adsb.lol, one by one. Each answer is kept for 6 hours.
- **When you open an aircraft's card:** its details and route are looked up, and kept
  for 6 hours. adsbdb, the smallest service, is asked only here, and only when the
  others do not know the aircraft.
- **Never more than one request a second to each service.** A busy sky only makes the
  queue longer, never faster.
- **At most 480 requests a day to each service, from each Pi**, a buffer of 20 below
  500. The map uses at most 380 of them, so 100 are always kept for the cards you open.
  After that, My Sky waits until the next day.
- **When a service says it is busy,** My Sky stops asking it for at least a minute, or
  as long as the service asks.
- **Checking for updates:** while the website is open, My Sky asks GitHub for the
  newest version number at most once a day. Only when there is a newer one, it also
  reads that version's list of changes. Nothing about you or your station is sent.
- **It says who it is.** Each request names My Sky and links to this page, so a service
  can [contact us](https://github.com/darshan64-bit/my-sky/issues) if something is wrong.
  Nothing about you or your Pi is sent with it.

Town names are asked once, right after setup, unless you switch them off. If no server
answers, My Sky tries again after 5 minutes, then waits twice as long each time, up to a day.
