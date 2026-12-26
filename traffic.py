"""Live traffic (TomTom) decides when a pin is in the middle of two warehouses.

Needs a free key in the TOMTOM_KEY environment variable. Without one, nothing is
sent anywhere and the closest warehouse by our own estimate is used. With one, the
start, shop and house points of the compared trips are sent to TomTom.
"""
import json
import math
import os
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import router

MIDDLE_SECONDS = 60     # drives this close to the shortest one count as "in the middle"
CACHE_SECONDS = 300
_cache = {}


def live_drive(points, key):
    """Seconds to drive through (lat, lon) points in current traffic."""
    where = ":".join(f"{lat:.6f},{lon:.6f}" for lat, lon in points)
    saved = _cache.get(where)
    if saved and time.monotonic() - saved[0] < CACHE_SECONDS:
        return saved[1]
    url = (f"https://api.tomtom.com/routing/1/calculateRoute/{where}/json?"
           + urllib.parse.urlencode({"traffic": "true", "key": key}))
    with urllib.request.urlopen(url, timeout=6) as r:
        secs = json.load(r)["routes"][0]["summary"]["travelTimeInSeconds"]
    _cache[where] = (time.monotonic(), secs)
    return secs


def choose(options, coords, key=None, drive=live_drive):
    """Return (closest, free, note), using live traffic if the pin is in the middle.

    Compared trips get their totals updated to live times. note is None when the
    pin clearly belongs to one warehouse.
    """
    key = key or os.environ.get("TOMTOM_KEY")
    closest, free = router.choices(options)
    if not closest:
        return closest, free, None
    middle = [o for o in options if o["total"] < math.inf
              and o["direct"] - closest["direct"] <= MIDDLE_SECONDS]
    if len(middle) < 2:
        return closest, free, None
    note = {"between": [o["warehouse"]["name"] for o in middle], "status": "off"}
    if not key:
        return closest, free, note
    # Include the no-fee trip, so "sooner" and "later" compare live with live.
    compare = middle + ([free] if free and not any(free is o for o in middle) else [])
    trips = [[coords[o["path"][0]], *((s["shop"]["lat"], s["shop"]["lon"]) for s in o["stops"]),
              coords[o["path"][-1]]] for o in compare]
    try:
        with ThreadPoolExecutor(len(trips)) as pool:
            times = list(pool.map(lambda t: drive(t, key), trips))
    except (OSError, ValueError, LookupError):      # offline, bad key, limit reached, odd reply
        return closest, free, {**note, "status": "failed"}
    for o, secs in zip(compare, times):
        o["total"] = round(o["total"] - o["drive"] + secs)
        o["live"] = True
    closest = min(middle, key=lambda o: o["total"])
    free = closest if not closest["stops"] else min(
        (o for o in options if o["total"] < math.inf and not o["stops"]), key=lambda o: o["total"], default=None)
    return closest, free, {**note, "status": "live"}
