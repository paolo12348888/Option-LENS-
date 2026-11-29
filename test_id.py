import unittest, datetime, opt


def day_bars(d, base, drift_per_bar=0.0, vol=100_000, n=78, wiggle=0.15, spike_at=None):
    """Barre da 5 minuti della sessione regolare (9:30-16:00 ET = 14:30-21:00 UTC in inverno)."""
    out, p = [], base
    for i in range(n):
        t = datetime.datetime(d.year, d.month, d.day, 14, 30, tzinfo=datetime.timezone.utc) + datetime.timedelta(minutes=5 * i)
        o = p; c = p + drift_per_bar + (wiggle if i % 2 else -wiggle)
        v = vol * (4 if spike_at == i else 1)
        out.append({"t": t.isoformat().replace("+00:00", "Z"), "o": o, "h": max(o, c) + 0.05, "l": min(o, c) - 0.05, "c": c, "v": v}); p = c
    return out


def history(days=8, today_kwargs=None):
    ds = [datetime.date(2026, 11, 2) + datetime.timedelta(days=i) for i in range(days)]
    ds = [d for d in ds if d.weekday() < 5]
    bars = []
    for d in ds[:-1]: bars += day_bars(d, 100.0)
    kw = dict(today_kwargs or {}); base = kw.pop("base", 100.0)
    bars += day_bars(ds[-1], base, **kw)
    return bars


class I(unittest.TestCase):
    def test_trend_day(self):
        r = opt.intraday_read(history(today_kwargs={"drift_per_bar": 0.08, "wiggle": 0.02}), daily_sd=5.0, symbol="X")
        self.assertEqual(r["day_type"], "direzionale"); self.assertGreater(r["last"], r["vwap"]); self.assertEqual(r["or_state"], "sopra")

    def test_range_day(self):
        r = opt.intraday_read(history(), daily_sd=5.0)
        self.assertEqual(r["day_type"], "di range"); self.assertGreaterEqual(r["vwap_crosses"], 4)

    def test_rvol_and_profile(self):
        r = opt.intraday_read(history(today_kwargs={"vol": 200_000}))
        self.assertAlmostEqual(r["rvol"], 2.0, places=1)
        self.assertTrue(r["val"] <= r["poc"] <= r["vah"])

    def test_spike_and_sigma(self):
        r = opt.intraday_read(history(today_kwargs={"spike_at": 30}), daily_sd=2.0)
        self.assertEqual(len(r["spikes"]), 1); self.assertEqual(r["spikes"][0]["hm"], "12:00")
        self.assertIn("range_sd", r["sd"])

    def test_prev_close_and_gap(self):
        b = history(today_kwargs={"base": 103.0})
        r = opt.intraday_read(b)
        self.assertAlmostEqual(r["gap_pct"], (103.0 / r["prev_close"] - 1) * 100, places=1)

    def test_premarket_and_empty(self):
        b = history()
        d = datetime.datetime(2026, 11, 9, 13, 0, tzinfo=datetime.timezone.utc)   # 8:00 ET
        for k in range(6):
            t = d + datetime.timedelta(minutes=5 * k)
            b.append({"t": t.isoformat().replace("+00:00", "Z"), "o": 99, "h": 99.5 + k * 0.1, "l": 98.5, "c": 99, "v": 1000})
        b.sort(key=lambda x: x["t"])
        r = opt.intraday_read(b)
        self.assertIsNotNone(r["pm_high"])
        with self.assertRaises(ValueError): opt.intraday_read([])


if __name__ == "__main__": unittest.main()
