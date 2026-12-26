import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import areas
import router


def grid(n, lat=20.0, lon=80.0, step=0.004):
    """OpenStreetMap-style data for an n x n grid of two-way streets around a point."""
    at = lambda r, c: r * n + c
    nodes = [{"type": "node", "id": at(r, c), "lat": lat + (r - n / 2) * step, "lon": lon + (c - n / 2) * step}
             for r in range(n) for c in range(n)]
    lines = [[at(r, c) for c in range(n)] for r in range(n)] + [[at(r, c) for r in range(n)] for c in range(n)]
    return nodes + [{"type": "way", "nodes": line, "tags": {"highway": "track"}} for line in lines]


class Areas(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        areas._loaded.clear()
        self.counts, self.asked, self.size = (10, 50, 500), [], 12

        def overpass(query):
            self.asked.append(query)
            if "out count" in query:
                return {"elements": [{"tags": {"ways": str(c)}} for c in self.counts]}
            return {"elements": grid(self.size) if self.size else []}
        base = Path(tmp.name)
        (base / "data.json").write_text((router.HERE / "data.json").read_text(encoding="utf-8"), encoding="utf-8")
        for target, name, value in ((router, "HERE", base), (areas, "FOLDER", base / "areas"), (router, "overpass", overpass)):
            patch = mock.patch.object(target, name, value)
            patch.start(); self.addCleanup(patch.stop)

    def test_new_area_is_made_once_and_stays_the_same(self):
        data, coords, graph = areas.find((20.00012, 80.00034))
        self.assertEqual((data["area"]["kind"], len(data["warehouses"]), len(data["shops"])), ("rural", 3, 6))
        self.assertEqual(len({(p["lat"], p["lon"]) for p in data["warehouses"] + data["shops"]}), 9)
        self.assertNotIn("20.00012", "".join(self.asked))            # only the rounded point is sent
        areas._loaded.clear()
        again, _, _ = areas.find((20.01, 80.01))
        self.assertEqual(again, data); self.assertEqual(len(self.asked), 2)
        best = router.plan(graph, coords, data, (20.0, 80.0), {"milk": 1, "bread": 1, "butter": 1})[0]
        self.assertLess(best["total"], 7200)

    def test_kind_follows_road_count(self):
        for counts, kind in (((5000, 9, 9), "city"), ((299, 40, 40), "rural"), ((7, 24, 173), "remote")):
            self.counts = counts
            self.assertEqual(areas.first_kind(1, 1), kind)

    def test_only_cities_are_slowed(self):
        secs = {}
        for kind in ("city", "rural", "remote", None):
            area = {"lat": 20.0, "lon": 80.0, "radius_m": 1, "tracks": True, **({"kind": kind} if kind else {})}
            _, graph = router.load_roads(area)
            secs[kind] = graph[0][0][1]
        self.assertAlmostEqual(secs["city"], secs["rural"] * 1.5)
        self.assertEqual((secs["remote"], secs[None]), (secs["rural"], secs["city"]))   # data.json is a city

    def test_no_roads(self):
        self.counts = (0, 0, 0)
        with self.assertRaisesRegex(ValueError, "no roads"):
            areas.find((10.0, 90.0))
        self.counts, self.size = (1, 50, 50), 3                      # too few, even at the widest
        with self.assertRaisesRegex(ValueError, "too few"):
            areas.find((20.0, 80.0))
        self.assertEqual(list(areas.FOLDER.glob("area_*")), [])

    def test_bad_pin(self):
        with self.assertRaises(ValueError):
            areas.find((float("nan"), 1))


class Busy(unittest.TestCase):
    def test_retries_then_gives_a_clear_message(self):
        ok = mock.MagicMock()
        ok.__enter__.return_value.read.return_value = b'{"elements": []}'
        with mock.patch("time.sleep") as nap, mock.patch("urllib.request.urlopen", side_effect=[OSError(), OSError(), ok]):
            self.assertEqual(router.overpass("q"), {"elements": []})
            nap.assert_called_once()
        with mock.patch("time.sleep"), mock.patch("urllib.request.urlopen", side_effect=OSError()):
            with self.assertRaisesRegex(RuntimeError, "try again"):
                router.overpass("q")


if __name__ == "__main__":
    unittest.main()
