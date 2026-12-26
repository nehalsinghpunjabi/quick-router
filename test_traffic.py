import io
import json
import math
import os
import unittest
import urllib.error
from unittest import mock

import move
import traffic

COORDS = {1: (1.0, 1.0), 2: (2.0, 2.0), 3: (3.0, 3.0), 9: (9.0, 9.0)}
SHOP = {"shop": {"name": "S", "lat": 5.0, "lon": 5.0}}


def trip(name, node, direct, *stops, total=None):
    return {"warehouse": {"name": name}, "direct": direct, "drive": direct, "stops": list(stops), "live": False,
            "total": 120 + direct + 60 * len(stops) if total is None else total, "path": [node, 9]}


class Traffic(unittest.TestCase):
    def setUp(self):
        traffic._cache.clear()
        for patch in (mock.patch.dict(os.environ), ):
            patch.start(); self.addCleanup(patch.stop)
        os.environ.pop("TOMTOM_KEY", None)

    def run_choose(self, options, times, key="k"):
        asked = []
        def drive(points, key):
            asked.append(points)
            return times[points[0]]
        return traffic.choose(options, COORDS, key, drive), asked

    def test_traffic_decides_in_the_middle(self):
        a, b = trip("A", 1, 200, SHOP), trip("B", 2, 230)
        (closest, free, note), asked = self.run_choose([a, b], {COORDS[1]: 900, COORDS[2]: 300})
        self.assertIs(closest, b); self.assertIs(free, b)
        self.assertEqual((note["status"], b["total"], a["total"]), ("live", 420, 1080))
        self.assertIn([COORDS[1], (5.0, 5.0), COORDS[9]], asked)     # goes through the shop

    def test_clear_closest_never_asks(self):
        a, b = trip("A", 1, 100), trip("B", 2, 161)
        (closest, _, note), asked = self.run_choose([a, b], {})
        self.assertIs(closest, a); self.assertIsNone(note); self.assertEqual(asked, [])

    def test_far_free_trip_is_compared_live_but_not_picked(self):
        a, b, far = trip("A", 1, 100, SHOP), trip("B", 2, 120, SHOP), trip("C", 3, 400)
        (closest, free, _), asked = self.run_choose([a, b, far], {COORDS[1]: 300, COORDS[2]: 200, COORDS[3]: 50})
        self.assertIs(closest, b); self.assertIs(free, far)
        self.assertEqual(len(asked), 3); self.assertTrue(far["live"])

    def test_no_key_or_failure_keeps_the_estimate(self):
        a, b = trip("A", 1, 200), trip("B", 2, 210)
        (closest, _, note), asked = self.run_choose([a, b], {}, key=None)
        self.assertEqual((closest is a, note["status"], asked), (True, "off", []))
        (closest, _, note), _ = self.run_choose([a, b], {})          # KeyError inside
        self.assertEqual((closest is a, note["status"], a["total"]), (True, "failed", 320))
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.HTTPError("", 403, "", {}, None)):
            self.assertEqual(traffic.choose([a, b], COORDS, "k")[2]["status"], "failed")

    def test_impossible_warehouse_is_not_in_the_middle(self):
        a, b = trip("A", 1, 200), trip("B", 2, 200, total=math.inf)
        self.assertIsNone(self.run_choose([a, b], {})[0][2])

    def test_reads_reply_and_caches(self):
        reply = json.dumps({"routes": [{"summary": {"travelTimeInSeconds": 321}}]}).encode()
        with mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: io.BytesIO(reply)) as web:
            for _ in range(2):
                self.assertEqual(traffic.live_drive([(1, 2), (3, 4)], "k"), 321)
        self.assertEqual(web.call_count, 1)
        self.assertIn("/1.000000,2.000000:3.000000,4.000000/json?traffic=true", web.call_args[0][0])


class Move(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(move.parse("(12.91161, 77.64)"), (12.91161, 77.64))
        for bad in ("", "my house", "12.9", "95, 10", "1,2,3"):
            with self.subTest(bad), self.assertRaises(ValueError):
                move.parse(bad)

    def test_keeps_layout_and_rounds_the_point(self):
        old = {"area": {"name": "x", "lat": 12.9, "lon": 77.6, "radius_m": 1}, "shops": [],
               "warehouses": [{"name": "A", "lat": 12.91, "lon": 77.61}]}
        new = move.moved(old, 28.63284, 77.21961)
        self.assertEqual((new["area"]["lat"], new["area"]["lon"]), (28.633, 77.22))
        gap = lambda d: move.router.metres((d["area"]["lat"], d["area"]["lon"]),
                                           (d["warehouses"][0]["lat"], d["warehouses"][0]["lon"]))
        self.assertAlmostEqual(gap(old), gap(new), delta=3)
        self.assertEqual(old["area"]["name"], "x")


if __name__ == "__main__":
    unittest.main()
