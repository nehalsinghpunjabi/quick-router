"""Deliver a COMPLETE order to a latitude/longitude from the closest warehouse.

    python router.py 12.9100 77.6445 milk bread butter
    python router.py 12.9100 77.6445 milk:2 bread

1. Dijkstra (binary heap) runs once, backwards from the house, which gives the
   travel time from every warehouse and shop to the house.
2. For each warehouse, a second search runs over (place, items collected so far).
   Passing a shop can add missing items at the cost of a short stop. The first
   time we reach the house with everything, that is the fastest possible trip.
3. The warehouse with the shortest drive to the house is used. If it needs a shop
   stop (Rs 5-10), a warehouse that has everything is offered as a no-fee choice.
"""
import argparse
import heapq
import json
import math
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter")
MAX_SNAP_M = 400        # a pin further than this from any road is not serviceable
WALK_MPS = 1.4          # last few metres from the road to the pin
# Assumed average scooter speeds in km/h, including traffic. These are guesses.
SPEED = {"motorway": 45, "trunk": 35, "primary": 28, "secondary": 25,
         "tertiary": 22, "unclassified": 18, "residential": 18, "living_street": 12}
TRACK_SPEED = {"service": 12, "track": 10}      # only used outside cities
# City traffic: checked against live times on 26 Dec 2026, when Pune drives took about
# 1.5x the speeds above and Mumbai over 2x. Mumbai therefore still comes out too fast.
CITY_SPEED = 2 / 3


def metres(a, b):
    """Straight-line distance between two (lat, lon) points."""
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12_742_000 * math.asin(math.sqrt(h))


# ---------- road network ----------

class NoRoads(RuntimeError):
    pass


def overpass(query):
    """Ask OpenStreetMap's Overpass service, trying a second server if the first is busy."""
    body = urllib.parse.urlencode({"data": query}).encode()
    began = time.monotonic()
    for attempt, server in enumerate(OVERPASS * 2):
        if attempt == len(OVERPASS):
            if time.monotonic() - began > 20:
                break                   # slow, not just briefly busy
            time.sleep(5)
        try:
            req = urllib.request.Request(server, body, {"User-Agent": "quick-router-demo/1.0"})
            with urllib.request.urlopen(req, timeout=35) as r:
                data = json.load(r)
            if "error" not in data.get("remark", ""):     # a timeout still arrives as a normal reply
                return data
        except (OSError, ValueError):
            pass
    raise RuntimeError("OpenStreetMap didn't send the roads. Check your internet, or try again in a minute.")


def save(file, text):
    """Write in one step, so stopping halfway can't leave a broken file."""
    file.parent.mkdir(exist_ok=True)
    part = file.with_suffix(".part")
    part.write_text(text, encoding="utf-8")
    part.replace(file)


def load_osm(area):
    """Road data for an area, downloaded once and then read from disk."""
    cache = HERE / area.get("folder", "") / f"roads_{area['lat']}_{area['lon']}_{area['radius_m']}.json"
    if not cache.exists():
        print("Downloading roads from OpenStreetMap (first time in this area)...", flush=True)
        kinds = "|".join([*SPEED, *(TRACK_SPEED if area.get("tracks") else [])])
        data = overpass(f'[out:json][timeout:30];way["highway"~"^({kinds})(_link)?$"]'
                        f'(around:{area["radius_m"]},{area["lat"]},{area["lon"]});out body;>;out skel qt;')
        if not data["elements"]:
            raise NoRoads("There are no roads there.")
        save(cache, json.dumps(data))
    return json.loads(cache.read_text(encoding="utf-8"))["elements"]


def load_roads(area):
    """(coords, graph) for an area, with slower driving in cities."""
    city = area.get("kind", "city") == "city"
    return build_graph(load_osm(area), CITY_SPEED if city else 1)


def build_graph(elements, speed=1):
    """Return (coords, graph); graph[u] = [(v, seconds), ...], respecting one-ways.

    speed multiplies every road's speed.
    """
    coords = {e["id"]: (e["lat"], e["lon"]) for e in elements if e["type"] == "node"}
    graph = defaultdict(list)
    for way in (e for e in elements if e["type"] == "way"):
        tags = way["tags"]
        mps = {**SPEED, **TRACK_SPEED}[tags["highway"].removesuffix("_link")] * speed / 3.6
        oneway = tags.get("oneway", "")
        if not oneway and (tags.get("junction") == "roundabout" or tags["highway"].startswith("motorway")):
            oneway = "yes"
        for u, v in zip(way["nodes"], way["nodes"][1:]):
            secs = metres(coords[u], coords[v]) / mps
            if oneway != "-1":
                graph[u].append((v, secs))
            if oneway not in ("yes", "1", "true"):
                graph[v].append((u, secs))
    # Keep only roads that can all reach each other, so no pin lands on an island.
    back, left, best = reverse(graph), set(graph), set()
    while len(left) > len(best):
        start = next(iter(left))
        part = dijkstra(graph, start).keys() & dijkstra(back, start).keys()
        best = max(best, part, key=len)
        left -= part
    return ({n: coords[n] for n in best},
            {u: [(v, s) for v, s in graph[u] if v in best] for u in best})


def reverse(graph):
    back = defaultdict(list)
    for u, edges in graph.items():
        for v, secs in edges:
            back[v].append((u, secs))
    return back


def snap(coords, point):
    """Nearest road node to a pin, and how many metres away it is."""
    lat, lon = point
    kx = math.cos(math.radians(lat)) ** 2       # flat-map distance: quick, and exact enough to compare
    node = min(coords, key=lambda n: (coords[n][0] - lat) ** 2 + kx * (coords[n][1] - lon) ** 2)
    return node, metres(coords[node], point)


# ---------- the algorithm ----------

def dijkstra(graph, source):
    """Seconds from source to every reachable node, using a binary heap."""
    dist, heap = {source: 0.0}, [(0.0, source)]
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist[u]:
            continue                      # an outdated heap entry
        for v, secs in graph.get(u, ()):
            if d + secs < dist.get(v, math.inf):
                dist[v] = d + secs
                heapq.heappush(heap, (dist[v], v))
    return dist


def items_mask(stock, order):
    """Bitmask of the ordered items this place can fully supply."""
    return sum(1 << i for i, (item, qty) in enumerate(order.items()) if stock.get(item, 0) >= qty)


def fastest_trip(graph, to_house, start, mask, shops_at, full, stop_seconds):
    """Fastest start -> house trip that ends with every item.

    Dijkstra over (node, mask). to_house is the exact time home with no stops, so
    adding it to the priority never overestimates: the answer stays optimal, and
    the search heads for the house instead of spreading in every direction.
    Returns (seconds, path, [(shop index, mask picked up)]) or None.
    """
    if start not in to_house:
        return None
    first = (start, mask)
    dist, prev, done = {first: 0.0}, {}, set()
    heap = [(to_house[start], first)]
    while heap:
        _, state = heapq.heappop(heap)
        if state in done:
            continue
        done.add(state)
        node, have = state
        if have == full and to_house[node] == 0:
            path, stops = [node], []
            while state in prev:
                state, shop, picked = prev[state]
                if shop is None:
                    path.append(state[0])
                else:
                    stops.append((shop, picked))
            return dist[(node, have)], path[::-1], stops[::-1]
        moves = [((v, have), secs, None, 0) for v, secs in graph.get(node, ()) if v in to_house]
        moves += [((node, have | m), stop_seconds, i, m & ~have)
                  for i, m in shops_at.get(node, ()) if m & ~have]
        for nxt, secs, shop, picked in moves:
            d = dist[state] + secs
            if d < dist.get(nxt, math.inf):
                dist[nxt] = d
                prev[nxt] = (state, shop, picked)
                heapq.heappush(heap, (d + to_house[nxt[0]], nxt))
    return None


def split_fee(stops):
    """Rupees each shop gets. The customer pays the sum, at most 10 for the whole order.

    One picked-up item costs 5, more cost 10. Shops share all of it equally (any
    odd rupee goes to the first shops); the platform keeps 0.
    """
    if not stops:
        return []
    fee = 5 if sum(m.bit_count() for _, m in stops) == 1 else 10
    each, extra = divmod(fee, len(stops))
    return [each + (i < extra) for i in range(len(stops))]


def choices(options):
    """(closest, free): the closest warehouse's trip, and the quickest with no fee.

    Closest means the shortest drive to the house. A warehouse that can't complete
    the order is skipped. Both are the same trip when the closest has everything.
    """
    possible = [o for o in options if o["total"] < math.inf]
    closest = min(possible, key=lambda o: o["direct"], default=None)
    if closest and not closest["stops"]:
        return closest, closest
    return closest, min((o for o in possible if not o["stops"]), key=lambda o: o["total"], default=None)


def plan(graph, coords, data, pin, order):
    """Every warehouse's best complete trip, closest warehouse first."""
    house, gap = snap(coords, pin)
    if gap > data.get("area", {}).get("max_snap_m", MAX_SNAP_M):
        raise ValueError(f"Not serviceable: the pin is {gap:.0f} m from the nearest road we cover.")
    names, full = list(order), (1 << len(order)) - 1
    label = lambda m: [n for i, n in enumerate(names) if m >> i & 1]
    to_house = dijkstra(reverse(graph), house)
    shops_at = defaultdict(list)
    for i, shop in enumerate(data["shops"]):
        if m := items_mask(shop["stock"], order):
            shops_at[snap(coords, (shop["lat"], shop["lon"]))[0]].append((i, m))
    options = []
    for w in data["warehouses"]:
        start = snap(coords, (w["lat"], w["lon"]))[0]
        mask = items_mask(w["stock"], order)
        option = {"warehouse": w, "has": label(mask), "missing": label(full & ~mask),
                  "direct": to_house.get(start, math.inf), "total": math.inf, "path": [], "stops": [], "fee": 0,
                  "drive": 0, "live": False}
        # A warehouse with none of the items has nothing to send.
        trip = mask and fastest_trip(graph, to_house, start, mask, shops_at, full, data["shop_stop_seconds"])
        if trip:
            secs, option["path"], stops = trip
            option["drive"] = secs - len(stops) * data["shop_stop_seconds"]
            option["total"] = round(data["packing_seconds"] + secs + gap / WALK_MPS)
            option["stops"] = [{"shop": data["shops"][i], "items": label(m),
                                "bonus": bonus} for (i, m), bonus in zip(stops, split_fee(stops))]
            option["fee"] = sum(s["bonus"] for s in option["stops"])
        options.append(option)
    return sorted(options, key=lambda o: (o["total"] == math.inf, o["direct"]))


# ---------- output ----------

def clock(secs):
    return f"{int(secs // 60)}m {int(secs % 60):02d}s"


def write_map(file, graph, coords, data, pin, best):
    lats, lons = zip(*coords.values())
    kx = math.cos(math.radians(pin[0]))
    scale = 1000 / max((max(lons) - min(lons)) * kx, max(lats) - min(lats))
    xy = lambda p: f"{(p[1] - min(lons)) * kx * scale:.1f},{(max(lats) - p[0]) * scale:.1f}"
    roads = "".join(f"M{xy(coords[u])}L{xy(coords[v])}" for u in graph for v, _ in graph[u])
    route = " ".join(xy(coords[n]) for n in best["path"])
    used = [best["warehouse"]["name"]] + [s["shop"]["name"] for s in best["stops"]]

    def dot(p, text, colour):
        x, y = xy(p).split(",")
        faded = "" if text in used or text == "House" else ' opacity=".45"'
        return (f'<g{faded}><circle cx="{x}" cy="{y}" r="9" fill="{colour}" stroke="#fff" stroke-width="2"/>'
                f'<text x="{float(x) + 13}" y="{float(y) + 5}">{text}</text></g>')

    dots = [dot((w["lat"], w["lon"]), w["name"], "#1d6fd1") for w in data["warehouses"]]
    dots += [dot((s["lat"], s["lon"]), s["name"], "#d97706") for s in data["shops"]]
    dots.append(dot(pin, "House", "#c81e1e"))
    Path(file).write_text(
        '<!doctype html><meta charset="utf-8"><title>Fastest delivery route</title>'
        '<body style="margin:16px;font-family:system-ui;background:#fff;color:#222">'
        f'<h2>{" &rarr; ".join(used + ["House"])}: {clock(best["total"])}</h2>'
        '<svg viewBox="-20 -20 1080 1040" style="max-height:85vh;width:100%" font-size="17" font-weight="600" '
        'paint-order="stroke" stroke-linejoin="round">'
        f'<path d="{roads}" stroke="#cfd4da" stroke-width="1.5" fill="none"/>'
        f'<polyline points="{route}" fill="none" stroke="#15803d" stroke-width="6"/>{"".join(dots)}</svg>'
        "<p>Roads &copy; OpenStreetMap contributors. Warehouses, shops and stock are made up.</p>",
        encoding="utf-8")


def parse_order(words):
    order = defaultdict(int)
    for word in words:
        item, _, qty = word.lower().partition(":")
        if not item or (qty and not qty.isdigit()) or qty == "0":
            raise ValueError(f"Can't read item '{word}'. Use milk or milk:2")
        order[item] += int(qty or 1)
    return dict(order)


def main():
    import areas        # here because both of these import this file
    import traffic
    ap = argparse.ArgumentParser(description="Fastest complete delivery to a dropped pin.")
    ap.add_argument("lat", type=float)
    ap.add_argument("lon", type=float)
    ap.add_argument("items", nargs="+", help="for example: milk bread:2")
    args = ap.parse_args()
    pin = (args.lat, args.lon)
    try:
        order = parse_order(args.items)
        data, coords, graph = areas.find(pin)
        options = plan(graph, coords, data, pin, order)
        best, free, middle = traffic.choose(options, coords)
    except (ValueError, RuntimeError, OSError) as e:
        sys.exit(str(e))

    print("\nWarehouses, closest first:")
    for o in options:
        if o["total"] == math.inf:
            result = "can't complete this order"
        elif o["stops"]:
            result = clock(o["total"]) + " via " + ", ".join(s["shop"]["name"] for s in o["stops"])
        else:
            result = clock(o["total"]) + " direct"
        print(f"  {o['warehouse']['name']:<13} {clock(o['direct']):>7} drive | "
              f"missing: {', '.join(o['missing']) or 'nothing':<16} | {result}")
    if not best:
        sys.exit("\nNo warehouse, even with shop stops, can complete this order.")

    if middle:
        print(f"\nIn the middle of {' and '.join(middle['between'])}. " + {
            "live": f"Live traffic picked {best['warehouse']['name']}.",
            "off": "Set TOMTOM_KEY to let live traffic decide.",
            "failed": "Live traffic didn't answer, so this uses estimated times."}[middle["status"]])
    print(f"\nCLOSEST WAREHOUSE: {clock(best['total'])}, " + (f"Rs {best['fee']} extra" if best["fee"] else "no extra fee"))
    print(f"  1. {best['warehouse']['name']}: pack {', '.join(best['has'])}")
    for n, s in enumerate(best["stops"], 2):
        print(f"  {n}. {s['shop']['name']}: pick up {', '.join(s['items'])} (shop gets Rs {s['bonus']} extra)")
    print(f"  {len(best['stops']) + 2}. House")
    if best["fee"] and free:
        gap = free["total"] - best["total"]
        print(f"\nOR PAY NOTHING EXTRA: {clock(free['total'])} from {free['warehouse']['name']}, "
              f"{clock(abs(gap))} {'later' if gap >= 0 else 'sooner'}")
    elif best["fee"]:
        print("\nNo single warehouse has everything, so there is no free option.")
    write_map(HERE / "route.html", graph, coords, data, pin, best)
    print("\nMap saved to route.html")


if __name__ == "__main__":
    main()
