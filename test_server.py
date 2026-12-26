import json
import unittest

import server

COORDS = {i: (12.9, 77.6 + i / 1000) for i in range(4)}
GRAPH = {i: [(j, 60) for j in (i - 1, i + 1) if j in COORDS] for i in COORDS}
DATA = {"area": {"lat": 12.9, "lon": 77.6, "radius_m": 500}, "packing_seconds": 120, "shop_stop_seconds": 60,
        "warehouses": [{"name": "A", "lat": 12.9, "lon": 77.6, "stock": {"milk": 2}},
                       {"name": "Empty", "lat": 12.9, "lon": 77.603, "stock": {}}],
        "shops": [{"name": "S", "lat": 12.9, "lon": 77.601, "stock": {"butter": 1}}]}


def ask(data, body):
    return server.plan_response(body, lambda pin: (data, COORDS, GRAPH))


class Tests(unittest.TestCase):
    def ask(self, **change):
        body = {"lat": 12.9, "lon": 77.602, "items": {"milk": 1, "butter": 1}, **change}
        return ask(DATA, body)["options"]

    def test_plan(self):
        best, empty = self.ask()
        self.assertEqual(best["stops"], [{"shop": "S", "items": ["butter"], "bonus": 5}])
        self.assertEqual(best["path"], [COORDS[0], COORDS[1], COORDS[2]])
        self.assertIsNone(empty["total"])
        json.dumps([best, empty], allow_nan=False)      # browsers reject Infinity

    def test_choice_between_closest_and_free(self):
        body = {"lat": 12.9, "lon": 77.601, "items": {"milk": 1, "butter": 1}}
        only_paid = ask(DATA, body)
        self.assertEqual((only_paid["closest"], only_paid["free"]), (0, None))
        full = {"name": "Full", "lat": 12.9, "lon": 77.603, "stock": {"milk": 1, "butter": 1}}
        both = ask({**DATA, "warehouses": [*DATA["warehouses"], full], "shop_stop_seconds": 30}, body)
        fast, free = both["options"][both["closest"]], both["options"][both["free"]]
        self.assertEqual((fast["warehouse"], fast["fee"], free["warehouse"], free["fee"]), ("A", 5, "Full", 0))
        self.assertLess(fast["total"], free["total"])

    def test_bad_requests(self):
        for bad in ({"items": {}}, {"items": {"milk": 0}}, {"items": {"milk": 1.5}}, {"items": ["milk"]},
                    {"items": {"milk": True}}, {"lat": "x"}, {"lat": float("nan")}, {"lon": 999},
                    {"lat": 28.6}, {"items": {str(i): 1 for i in range(13)}}):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.ask(**bad)

    def test_setup_lists_every_item(self):
        self.assertEqual(server.setup(DATA)["items"], ["butter", "milk"])


if __name__ == "__main__":
    unittest.main()
