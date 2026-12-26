import itertools
import math
import random
import unittest

import router


def random_city(rng, n=14):
    graph = {u: [] for u in range(n)}
    for _ in range(n * 3):
        graph[rng.randrange(n)].append((rng.randrange(n), rng.randint(1, 60)))
    return graph


def all_pairs(graph):
    """Floyd-Warshall: a separate algorithm to check Dijkstra against."""
    d = {(a, b): 0 if a == b else math.inf for a in graph for b in graph}
    for u in graph:
        for v, s in graph[u]:
            d[u, v] = min(d[u, v], s)
    for k, a, b in itertools.product(graph, repeat=3):
        d[a, b] = min(d[a, b], d[a, k] + d[k, b])
    return d


class Tests(unittest.TestCase):
    def test_dijkstra_matches_floyd_warshall(self):
        for seed in range(200):
            g = random_city(random.Random(seed))
            d, got = all_pairs(g), router.dijkstra(g, 0)
            for v in g:
                self.assertEqual(got.get(v, math.inf), d[0, v])

    def test_trip_matches_trying_every_shop_order(self):
        stopped = 0
        for seed in range(500):
            rng = random.Random(seed)
            g, stop, full, house = random_city(rng), rng.randint(0, 40), 7, 13
            d, mask = all_pairs(g), rng.randint(1, 7)
            shops = [(rng.randrange(14), rng.randint(1, 7)) for _ in range(4)]
            at = {}
            for i, (node, m) in enumerate(shops):
                at.setdefault(node, []).append((i, m))
            want = math.inf
            for k in range(4):
                for combo in itertools.permutations(shops, k):
                    have, here, cost = mask, 0, 0
                    for node, m in combo:
                        cost, here, have = cost + d[here, node] + stop, node, have | m
                    if have == full:
                        want = min(want, cost + d[here, house])
            trip = router.fastest_trip(g, router.dijkstra(router.reverse(g), house), 0, mask, at, full, stop)
            self.assertEqual(trip[0] if trip else math.inf, want, f"seed {seed}")
            if trip:
                have, cost = mask, stop * len(trip[2])
                for _, m in trip[2]:
                    have |= m
                for a, b in zip(trip[1], trip[1][1:]):
                    cost += min(s for v, s in g[a] if v == b)
                self.assertEqual((have, cost), (full, want))
                stopped += bool(trip[2])
        self.assertGreater(stopped, 100)

    def test_stop_or_switch(self):
        """A straight road: A --- shop --- house --- B. B has everything."""
        coords = {i: (12.9, 77.6 + i / 1000) for i in range(8)}

        def best(b_node):
            g = {i: [(j, 60) for j in (i - 1, i + 1) if j in coords] for i in coords}
            place = lambda n, name, *items: {"name": name, "lat": 12.9, "lon": 77.6 + n / 1000,
                                             "stock": dict.fromkeys(items, 1)}
            data = {"packing_seconds": 120, "shop_stop_seconds": 60,
                    "warehouses": [place(0, "A", "milk", "bread"), place(b_node, "B", "milk", "bread", "butter")],
                    "shops": [place(1, "S", "butter")]}
            return router.plan(g, coords, data, coords[2], {"milk": 1, "bread": 1, "butter": 1})[0]

        far, near = best(7), best(3)
        self.assertEqual((far["warehouse"]["name"], far["stops"][0]["items"], far["stops"][0]["bonus"]),
                         ("A", ["butter"], 5))
        self.assertAlmostEqual(far["total"], 120 + 120 + 60)
        self.assertEqual((near["warehouse"]["name"], near["stops"]), ("B", []))

    def test_fee_is_capped_for_the_whole_order(self):
        self.assertEqual(router.split_fee([]), [])
        self.assertEqual(router.split_fee([(0, 0b001)]), [5])
        self.assertEqual(router.split_fee([(0, 0b011)]), [10])
        self.assertEqual(router.split_fee([(0, 0b001), (1, 0b010)]), [5, 5])
        self.assertEqual(router.split_fee([(0, 1), (1, 2), (2, 4)]), [4, 3, 3])

    def test_choices(self):
        trip = lambda direct, total, *stops: {"direct": direct, "total": total, "stops": list(stops)}
        near, far, never = trip(100, 400, "S"), trip(200, 300), trip(50, math.inf)
        self.assertEqual(router.choices([never, near, far]), (near, far))    # closest wins, even if slower
        self.assertEqual(router.choices([near]), (near, None))
        near_full = trip(100, 350)
        self.assertEqual(router.choices([far, near_full]), (near_full, near_full))
        self.assertEqual(router.choices([never]), (None, None))

    def test_quantity_and_one_way(self):
        self.assertEqual(router.items_mask({"milk": 1}, {"milk": 2}), 0)
        self.assertEqual(router.parse_order(["milk:2", "Milk"]), {"milk": 3})
        nodes = [{"type": "node", "id": i, "lat": 12.9 + i / 1000, "lon": 77.6 + (i == 1) / 1000} for i in range(3)]
        way = {"type": "way", "nodes": [0, 1, 2, 0], "tags": {"highway": "residential", "oneway": "yes"}}
        _, g = router.build_graph(nodes + [way])
        self.assertEqual([v for v, _ in g[0]], [1])


if __name__ == "__main__":
    unittest.main()
