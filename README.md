# Quick Router

A quick-commerce delivery demo, inspired by apps like Blinkit. Drop a pin anywhere in India, tick some
items, and it plans the delivery on real roads.

If the closest warehouse is missing something, the rider picks it up from a shop on the way instead of
the order failing.

![The map page: Warehouse A packs bread and milk, the rider picks up butter at Shop 1, and the route is drawn to the pin](docs/map.jpg)

## Run it

You need Python 3.12 or newer and an internet connection for the map. There is nothing to install.

```
python server.py
```

Open http://localhost:8765, then choose a place from the menu or click the map.

Or use the command line:

```
python router.py 12.9160 77.6400 milk bread:2 butter
```

## How it works

1. **Dijkstra with a binary heap** runs once, backwards from the house. This gives the drive time from
   every warehouse and shop.
2. For each warehouse, a second search runs over **(place, items collected so far)**. Reaching a shop can
   add the missing items for the cost of a short stop. The times from step 1 guide this search (A*), and
   the result is still the fastest trip from that warehouse.
3. The **closest warehouse by drive time** is used.
4. If it needs a shop stop, the customer pays Rs 5 (one item) or Rs 10 (two or more) for the whole order,
   and all of it goes to the shop. A warehouse that has everything is offered as a no-fee choice.
5. If two warehouses are within a minute of each other, **live traffic** can decide between them.

Roads are downloaded the first time a pin lands in a new area. The area is 3 km wide in every direction in
cities, 10 km in villages and 25 km in the remotest places.

## Live traffic (optional)

Set a free [TomTom](https://docs.tomtom.com/pricing/) key in the `TOMTOM_KEY` environment variable before
starting the server. Without one, the app uses estimated times. This has been checked with a real key in
HSR Layout, Bengaluru; a switch of warehouse because of traffic has only been tested with simulated replies.

## Tests

```
python -m unittest
```

They check the route search against brute force on 500 random maps.

## Limits

- The warehouses, shops and stock are **made up**. Only the roads are real.
- Times are estimates from assumed speeds. On one Saturday evening they were close to live traffic in Pune
  (9m 59s against 10m 02s) but too fast in Mumbai (19m 03s against 26m 05s).
- The closest warehouse is not always the quickest, because of the shop stop. The page shows when the free
  option is sooner.
- There are no riders, prices or order queues, and packing time is fixed.

## Privacy

A new pin sends a point rounded to about 100 m to OpenStreetMap's Overpass service to download the roads.
With a TomTom key set, compared trips are sent to TomTom. Areas saved from your own pins are ignored by git.
`move.py` changes `data.json`, so don't commit that file after centring it on your home.

## Credits

Road data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, available under the
Open Database License. The map uses [Leaflet](https://leafletjs.com).

Not affiliated with Blinkit.
