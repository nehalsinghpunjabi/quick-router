"""Move the demo to your own area:  python move.py

Paste coordinates when asked (in Google Maps, right-click a spot to copy them).
The warehouses and shops keep their layout, shifted to surround that point.

Your exact point is not saved or sent. It is rounded to about 100 m, and that
rounded point goes to OpenStreetMap to download the roads.
"""
import json
import math
import re
import shutil
import sys

import router

DATA = router.HERE / "data.json"
BACKUP = router.HERE / "data.original.json"


def parse(text):
    found = re.fullmatch(r"\s*\(?\s*(-?\d+(?:\.\d+)?)\s*[,\s]\s*(-?\d+(?:\.\d+)?)\s*\)?\s*", text)
    if not found or abs(float(found[1])) > 85 or abs(float(found[2])) > 180:
        raise ValueError("Paste two numbers, like 12.9116, 77.6412")
    return float(found[1]), float(found[2])


def moved(data, lat, lon):
    """A copy of data centred on the rounded point, keeping distances in metres."""
    lat, lon = round(lat, 3), round(lon, 3)
    data, old = json.loads(json.dumps(data)), data["area"]
    stretch = math.cos(math.radians(old["lat"])) / math.cos(math.radians(lat))
    for p in data["warehouses"] + data["shops"]:
        p["lat"] = lat + p["lat"] - old["lat"]
        p["lon"] = lon + (p["lon"] - old["lon"]) * stretch
    data["area"] = {**old, "name": "Your area", "lat": lat, "lon": lon}
    return data


def put_on_roads(data, coords):
    for p in data["warehouses"] + data["shops"]:
        node, gap = router.snap(coords, (p["lat"], p["lon"]))
        if gap > 1000:
            raise ValueError(f"There are too few roads there: {p['name']} would be {gap:.0f} m from one.")
        p["lat"], p["lon"] = coords[node]


def main():
    try:
        lat, lon = parse(" ".join(sys.argv[1:]) or input("Coordinates (lat, lon): "))
        data = moved(json.loads(DATA.read_text(encoding="utf-8")), lat, lon)
        coords, _ = router.load_roads(data["area"])
        put_on_roads(data, coords)
    except (ValueError, RuntimeError, OSError) as e:
        sys.exit(f"Nothing changed. {e}")
    if not BACKUP.exists():
        shutil.copy(DATA, BACKUP)
    DATA.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print("Done. Restart server.py and refresh the page.")


if __name__ == "__main__":
    main()
