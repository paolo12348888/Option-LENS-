import unittest, math, random, opt, server


def bars(g, n=300, vol=0.02):
    p = 100.0; out = []
    for _ in range(n):
        p *= 1 + g() * vol; out.append({"t": "2026-01-01T05:00:00Z", "c": p})
    return out


class N(unittest.TestCase):
    def test_pvalues(self):                                    # valori critici noti al 5%
        self.assertAlmostEqual(opt.chi2_sf(14.067, 7), 0.05, places=3)
        self.assertAlmostEqual(opt.chi2_sf(16.919, 9), 0.05, places=3)
        self.assertAlmostEqual(opt.chi2_sf(3.841, 1), 0.05, places=3)
        self.assertEqual(opt.chi2_sf(0, 5), 1.0)

    def test_normal_no_alert(self):
        r = random.Random(2); j = opt.normality_check(bars(lambda: r.gauss(0, 1)), 32.0)
        self.assertGreater(j["shape"]["p"], 0.05); self.assertEqual(j["alerts"], []); self.assertEqual(sum(j["shape"]["obs"]), j["n"])

    def test_false_alarm_rate(self):                           # su dati normali l'allarme sulla forma scatta circa il 5% delle volte
        r = random.Random(11); hit = 0
        for _ in range(300):
            j = opt.normality_check(bars(lambda: r.gauss(0, 1)), None); hit += j["shape"]["p"] < 0.05
        self.assertLess(hit / 300, 0.11)

    def test_fat_tails_alert(self):
        r = random.Random(5)

        def t4():
            z = r.gauss(0, 1); q = sum(r.gauss(0, 1) ** 2 for _ in range(4)); return z / math.sqrt(q / 4) * math.sqrt(0.5)
        j = opt.normality_check(bars(t4), 32.0)
        self.assertGreater(j["kurt"], 2); self.assertIn("code", [a["kind"] for a in j["alerts"]])

    def test_negative_skew_alert(self):
        r = random.Random(9)
        g = lambda: (r.gauss(0, 0.7) if r.random() > 0.04 else -r.uniform(3, 5))          # crolli occasionali
        j = opt.normality_check(bars(g, n=300), None)
        self.assertLess(j["skew"], -0.5); self.assertIn("asimm", [a["kind"] for a in j["alerts"]])
        self.assertGreater(j["tails"]["dn2"], j["tails"]["up2"])

    def test_asymmetry_wording_and_min_events(self):
        r = random.Random(9)
        g = lambda: (r.gauss(0, 0.7) if r.random() > 0.04 else -r.uniform(3, 5))
        j = opt.normality_check(bars(g, n=300), None)
        txt = [a["text"] for a in j["alerts"] if a["kind"] == "asimm"][0]
        self.assertIn("oltre -2σ contro", txt); self.assertIn("oltre +2σ", txt)
        self.assertIn("%d oltre -2σ" % j["tails"]["dn2"], txt)          # stesso ordine e stessi numeri della riga sotto

    def test_pvalue_format(self):
        self.assertEqual(opt._pfmt(0.0), "<0,001"); self.assertEqual(opt._pfmt(0.0004), "<0,001")
        self.assertEqual(opt._pfmt(0.0123), "=0,012")

    def test_iv_calibration(self):
        r = random.Random(1); b = bars(lambda: r.gauss(0, 1), vol=0.03)                    # vol vera ≈ 48%
        low = opt.normality_check(b, 25.0); self.assertTrue(any(a["kind"] == "iv" and a["level"] == "bad" for a in low["alerts"]))
        high = opt.normality_check(b, 90.0); self.assertTrue(any(a["kind"] == "iv" and a["level"] == "ok" for a in high["alerts"]))
        ok = opt.normality_check(b, 100 * 0.03 * math.sqrt(252)); self.assertFalse(any(a["kind"] == "iv" for a in ok["alerts"]))

    def test_false_alarm_rate_all(self):                       # su dati normali con IV esatta, gli avvisi restano rari
        hit = 0
        for s in range(300):
            r = random.Random(500 + s); j = opt.normality_check(bars(lambda: r.gauss(0, 1), vol=0.03), 100 * 0.03 * math.sqrt(252)); hit += bool(j["alerts"])
        self.assertLess(hit / 300, 0.12)

    def test_hist_sums(self):
        r = random.Random(3); j = opt.normality_check(bars(lambda: r.gauss(0, 1)), None)
        self.assertEqual(sum(h["obs"] for h in j["hist"]), j["n"]); self.assertAlmostEqual(sum(h["exp"] for h in j["hist"]), j["n"], delta=0.1)
        self.assertIsNone(j["calib"])

    def test_short(self):
        self.assertIsNone(opt.normality_check(bars(lambda: 0.5, n=40), 30.0))

    def test_in_realized_context(self):
        r = random.Random(6); j = opt.realized_context(bars(lambda: r.gauss(0, 1)), 30.0)
        self.assertIsNotNone(j["normality"]); self.assertIsNotNone(j["normality"]["calib"])


if __name__ == "__main__":
    unittest.main()
