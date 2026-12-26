"""Map page for the router. Run `python server.py`, then open http://localhost:8765"""
import json
import math
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import areas
import router
import traffic

PORT = 8765


def setup(data):
    """What the page needs to draw an area."""
    places = lambda key: [{k: p[k] for k in ("name", "lat", "lon", "stock")} for p in data[key]]
    items = sorted({i for key in ("warehouses", "shops") for p in data[key] for i in p["stock"]})
    return {"id": areas.area_id(data["area"]), "area": data["area"], "items": items,
            "warehouses": places("warehouses"), "shops": places("shops")}


def plan_response(body, find=areas.find):
    """Check the page's request, run the router and return plain JSON data."""
    try:
        pin = (float(body["lat"]), float(body["lon"]))
        order = {str(k): v for k, v in body["items"].items()}
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ValueError("Send lat, lon and items.") from None
    if not (abs(pin[0]) <= 90 and abs(pin[1]) <= 180):
        raise ValueError("That is not a valid location.")
    if not order:
        raise ValueError("Tick at least one item.")
    if len(order) > 12:
        raise ValueError("Choose 12 items or fewer.")
    if any(type(q) is not int or q < 1 for q in order.values()):
        raise ValueError("Quantities must be whole numbers from 1.")
    finite = lambda x: None if x == math.inf else x
    data, coords, graph = find(pin)
    options = router.plan(graph, coords, data, pin, order)
    # Positions in the list, or None. The page offers both when they differ.
    *picks, middle = traffic.choose(options, coords)
    closest, free = (next((i for i, o in enumerate(options) if o is pick), None) for pick in picks)
    return {"place": setup(data), "middle": middle, "closest": closest, "free": free, "options": [{
        "warehouse": o["warehouse"]["name"], "has": o["has"], "missing": o["missing"],
        "total": finite(o["total"]), "fee": o["fee"], "live": o["live"],
        "stops": [{"shop": s["shop"]["name"], "items": s["items"], "bonus": s["bonus"]} for s in o["stops"]],
        "path": [coords[n] for n in o["path"]],
    } for o in options]}


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            self.reply(200, (router.HERE / "page.html").read_bytes(), "text/html")
        elif self.path == "/api/setup":
            self.reply(200, setup(json.loads((router.HERE / "data.json").read_text(encoding="utf-8"))))
        else:
            self.reply(404, {"error": "Not found"})

    def do_POST(self):
        if self.path != "/api/plan":
            return self.reply(404, {"error": "Not found"})
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 10_000:
                raise ValueError("Bad request size.")
            result = plan_response(json.loads(self.rfile.read(size)))
        except ValueError as e:
            return self.reply(400, {"error": str(e)})
        except (RuntimeError, OSError) as e:
            return self.reply(503, {"error": str(e)})
        self.reply(200, result)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else PORT
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Open http://localhost:{port}  (Ctrl+C to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
