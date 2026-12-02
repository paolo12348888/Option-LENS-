import unittest, math, random, datetime
import opt, server


def bars(n=260, vol=0.02, seed=1):
    r = random.Random(seed); p = 100.0; out = []
    for i in range(n):
        p *= math.exp(r.gauss(0, vol)); out.append({"t": "2026-01-01T05:00:00Z", "c": p})
    return out


class VolCtx(unittest.TestCase):
    def test_chain_fields(self):
        r = opt.analyse(server.demo_doc("NVDA"), "NVDA"); v = r["volctx"]
        self.assertIsNotNone(v); self.assertGreater(v["atm_iv"], 5)
        self.assertEqual(v["skew25"], round(v["p25"]["iv"] - v["c25"]["iv"], 1))
        self.assertEqual(v["wing_put"], round(v["p10"]["iv"] - v["atm_iv"], 1))

    def test_realized_matches_vol(self):
        j = opt.realized_context(bars(vol=0.02), 40.0)
        self.assertAlmostEqual(j["rv_year"], 0.02 * math.sqrt(252) * 100, delta=5)

    def test_touch_frequency_normal(self):
        j = opt.realized_context(bars(n=2000, vol=0.02, seed=3), 100 * 0.02 * math.sqrt(252))   # IV uguale alla vol vera
        self.assertEqual(j["touch"]["n"], 250)
        self.assertAlmostEqual(j["touch"]["f1"], 31.7, delta=10)

    def test_ratio_reads(self):
        hi = opt.realized_context(bars(vol=0.01), 60.0); lo = opt.realized_context(bars(vol=0.03), 20.0)
        self.assertGreater(hi["ratio"], 1.3); self.assertIn("premio alto", hi["reads"][0])
        self.assertLess(lo["ratio"], 0.95); self.assertIn("sotto la volatilità", lo["reads"][0])

    def test_few_events_warning(self):
        j = opt.realized_context(bars(vol=0.01), 60.0)       # IV altissima: quasi nessun movimento oltre 2σ
        self.assertTrue(any("poco affidabile" in x for x in j["reads"]))

    def test_recent_returns(self):
        j = opt.realized_context(bars(vol=0.02), 40.0); self.assertEqual(len(j["recent"]), 10)
        self.assertAlmostEqual(j["recent"][-1]["pct"], 100 * (bars(vol=0.02)[-1]["c"] / bars(vol=0.02)[-2]["c"] - 1), places=1)

    def test_short_history_rejected(self):
        with self.assertRaises(ValueError): opt.realized_context(bars(n=20), 30.0)

    def test_no_iv(self):
        j = opt.realized_context(bars(), None); self.assertIsNone(j["touch"]); self.assertIsNone(j["ratio"])

    def test_server_demo(self):
        old = server.DEMO; server.DEMO = True
        try:
            j = server.volctx_query("NVDA", 30.0); self.assertIn("rv20", j)
            self.assertIsNone(server.volctx_query("NVDA", 9999)["touch"])       # iv fuori scala ignorata
            with self.assertRaises(ValueError): server.volctx_query("../x", 30)
        finally: server.DEMO = old


if __name__ == "__main__":
    unittest.main()
