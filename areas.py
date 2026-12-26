"""Make the demo work wherever a pin lands, from Mumbai to a desert village.

If no saved area covers the pin, roads around it are downloaded and made-up
warehouses and shops are placed on them. Areas are saved in areas/, so they load
quickly next time and always look the same. Only a rounded point (about 100 m)
is sent to OpenStreetMap.
"""
import json
import random
import threading
from collections import OrderedDict

import router

FOLDER = router.HERE / "areas"
# kind: (road radius in m, furthest a pin may be from a road, include tracks)
KINDS = {"city": (3000, 1500, False), "rural": (10000, 1500, True), "remote": (25000, 4000, True)}
SHOPS = 6
MIN_NODES = 60          # fewer connected road points than this: look wider
KEEP = 6                # road networks held in memory
_loaded = OrderedDict()
_lock = threading.Lock()


def covers(area, pin):
    return router.metres((area["lat"], area["lon"]), pin) <= area.get("serve_m", area["radius_m"])


def first_kind(lat, lon):
    """Choose how wide to look from how many roads there are."""
    kinds = "|".join([*router.SPEED, *router.TRACK_SPEED])
    count = lambda r: f'way["highway"~"^({kinds})(_link)?$"](around:{r},{lat},{lon});out count;'
    reply = router.overpass(f"[out:json][timeout:30];{count(3000)}{count(10000)}{count(25000)}")
    near, wide, widest = (int(e["tags"]["ways"]) for e in reply["elements"])
    if not widest:
        raise ValueError("There are no roads within 25 km of that pin.")
    return "city" if near >= 300 else "rural" if wide >= 40 else "remote"


def spread(rng, nodes, coords, count, taken):
    """Pick road points well apart from each other and from those in taken."""
    picked = []
    for _ in range(count):
        tries = rng.sample(nodes, min(40, len(nodes)))
        node = max(tries, key=lambda n: min((router.metres(coords[n], coords[t]) for t in taken + picked),
                                            default=0))
        picked.append(node)
    return picked


def make(pin, base):
    """Download the roads around a pin and place the demo warehouses and shops."""
    lat, lon = round(pin[0], 3), round(pin[1], 3)
    kinds = list(KINDS)
    for kind in kinds[kinds.index(first_kind(lat, lon)):]:
        radius, max_snap, tracks = KINDS[kind]
        area = {"name": f"{kind.title()} area", "kind": kind, "lat": lat, "lon": lon, "radius_m": radius,
                "serve_m": radius * 0.6, "max_snap_m": max_snap, "tracks": tracks, "folder": "areas"}
        try:
            coords, graph = router.load_roads(area)
        except router.NoRoads:
            continue
        if len(coords) >= MIN_NODES:
            break
    else:
        raise ValueError("There are too few connected roads around that pin.")
    rng, centre = random.Random(f"{lat},{lon}"), (lat, lon)
    # Road points are denser where people live, so random ones favour towns and villages.
    ordered = sorted(coords, key=lambda n: router.metres(coords[n], centre))
    inside = [n for n in ordered if router.metres(coords[n], centre) <= radius * 0.6]
    nodes = inside if len(inside) >= 30 else ordered[:MIN_NODES]
    warehouses = spread(rng, nodes, coords, len(base["warehouses"]), [])
    shops = spread(rng, nodes, coords, SHOPS, warehouses)
    place = lambda name, node, stock: {"name": name, "lat": coords[node][0], "lon": coords[node][1], "stock": stock}
    data = {**base, "area": area,
            "warehouses": [place(w["name"], n, w["stock"]) for w, n in zip(base["warehouses"], warehouses)],
            "shops": [place(f"Shop {i}", n, base["shops"][0]["stock"]) for i, n in enumerate(shops, 1)]}
    router.save(FOLDER / f"area_{lat}_{lon}.json", json.dumps(data, indent=1))
    return data, coords, graph


def find(pin):
    """(data, coords, graph) for the area that covers a pin, creating it if needed."""
    if not (abs(pin[0]) <= 85 and abs(pin[1]) <= 180):
        raise ValueError("That is not a valid location.")
    base = json.loads((router.HERE / "data.json").read_text(encoding="utf-8"))
    with _lock:                                     # one download at a time
        data = base if covers(base["area"], pin) else None
        if not data:
            saved = [json.loads(f.read_text(encoding="utf-8")) for f in FOLDER.glob("area_*.json")]
            data = min((d for d in saved if covers(d["area"], pin)), default=None,
                       key=lambda d: router.metres((d["area"]["lat"], d["area"]["lon"]), pin))
        if data:
            key = area_id(data["area"])
            coords, graph = _loaded.pop(key, None) or router.load_roads(data["area"])
        else:
            data, coords, graph = make(pin, base)
            key = area_id(data["area"])
        _loaded[key] = coords, graph
        while len(_loaded) > KEEP:
            _loaded.popitem(last=False)
    return data, coords, graph


def area_id(area):
    return f"{area['lat']}_{area['lon']}_{area['radius_m']}"
