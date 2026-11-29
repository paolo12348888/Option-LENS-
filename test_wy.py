import unittest, datetime, opt


def bar(i, o, h, l, c, v):
    d = (datetime.date(2026, 1, 1) + datetime.timedelta(days=i)).isoformat()
    return {"t": d + "T05:00:00Z", "o": o, "h": h, "l": l, "c": c, "v": v}


def flat(n=80, base=100.0):
    out = []
    for i in range(n):
        c = base + (0.4 if i % 2 else -0.4)
        o = base + (-0.4 if i % 2 else 0.4)
        out.append(bar(i, o, max(o, c) + 0.3, min(o, c) - 0.3, c, 1_000_000))
    return out


def drift(n, start, step, vol=1_000_000, closepos=0.5):
    out, p = [], start
    for i in range(n):
        o, c = p, p + step
        rng = 1.0
        lo, hi = min(o, c) - 0.2, max(o, c) + 0.2
        out.append(bar(i, o, hi, lo, c, vol)); p = c
    return out


class W(unittest.TestCase):
    def kinds(self, r): return [e["kind"] for e in r["events"]]

    def test_too_short(self):
        with self.assertRaises(ValueError): opt.wyckoff(flat(30))

    def test_spring(self):
        b = flat(80)
        b.append(bar(80, 100.0, 101.0, 97.0, 100.6, 2_000_000))        # rompe il minimo recente ma chiude sopra
        r = opt.wyckoff(b)
        self.assertIn("SPRING", self.kinds(r)); self.assertEqual(r["events"][0]["bias"], 1)

    def test_upthrust(self):
        b = flat(80)
        b.append(bar(80, 100.0, 103.5, 99.5, 99.8, 2_000_000))         # rompe il massimo recente ma chiude sotto
        r = opt.wyckoff(b)
        self.assertIn("UPTHRUST", self.kinds(r)); self.assertEqual(r["events"][0]["bias"], -1)

    def test_selling_climax(self):
        b = drift(75, 130.0, -0.4)
        last = b[-1]["c"]
        b.append(bar(75, last, last + 0.2, last - 3.2, last - 1.0, 4_000_000))   # barra ampia, volume 4x, chiude lontano dal minimo
        r = opt.wyckoff(b)
        self.assertIn("SC", self.kinds(r))

    def test_hidden_accumulation(self):
        b, p = [], 120.0
        for i in range(80):
            c = p - 0.3                                                # il prezzo scende di 0,3 a seduta
            if i < 55:
                o, h, l = p, p + 0.1, c - 0.1
            else:                                                      # apre con gap in basso e chiude vicino al massimo
                o = p - 0.8; l = o - 0.1; c = o + 0.5; h = c + 0.05
            b.append(bar(i, o, h, l, c, 1_000_000)); p = c
        r = opt.wyckoff(b)
        self.assertLess(r["flow"]["ret20"], -2.0)
        self.assertGreater(r["flow"]["adl20"], 0.08)
        self.assertTrue(any("accumulazione nascosta" in x for x in r["reasons"]))

    def test_uptrend_phase_and_shape(self):
        r = opt.wyckoff(drift(100, 80.0, 0.3))
        self.assertEqual(r["trend"], "su"); self.assertIn("Rialzo", r["phase"])
        self.assertEqual(len(r["series"]), 90)
        self.assertIn(r["confidence"], ("bassa", "media", "alta")); self.assertIn(r["bias"], ("rialzista", "ribassista", "neutro"))

    def test_relative_strength(self):
        r = opt.wyckoff(drift(100, 80.0, 0.3), bench=drift(100, 100.0, 0.0))
        self.assertGreater(r["flow"]["rs20"], 0)




class WS(unittest.TestCase):
    def test_server_demo(self):
        import os
        os.environ["DEMO_DATA"] = "1"
        import importlib, server
        importlib.reload(server)
        r = server.wyckoff_query("nvda")
        self.assertEqual(r["symbol"], "NVDA"); self.assertTrue(r["events"] is not None)
        for bad in ("^SPX", "../x", ""):
            with self.assertRaises(ValueError): server.wyckoff_query(bad)


if __name__ == "__main__": unittest.main()
