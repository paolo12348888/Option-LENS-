import unittest, datetime, math, opt, server


def doc(book, index=100000.0, ts="2026-12-03T10:00:00Z"):
    return {"timestamp": ts, "deribit": {"book": book, "index": index}}


def row(name, iv=50, oi=10, vol=0, mark=0.02, und=100000.0, bid=None, ask=None):
    return {"instrument_name": name, "mark_iv": iv, "mark_price": mark, "open_interest": oi, "volume": vol, "underlying_price": und, "bid_price": bid, "ask_price": ask}


class Parse(unittest.TestCase):
    def test_names_and_fields(self):
        spot, asof, cs = opt.parse_deribit(doc([row("BTC-7DEC26-95000-P", 55, 12.5, 3, 0.01, 100100), row("ETH-27MAR27-3d5-C"), row("XYZ-1-2-C"), row("BTC-7DEC26-95000-X")]))
        self.assertEqual(spot, 100000.0); self.assertEqual(asof, datetime.date(2026, 12, 3)); self.assertEqual(len(cs), 2)
        c = cs[0]
        self.assertEqual((c["exp"], c["type"], c["k"], c["m"]), (datetime.date(2026, 12, 7), "P", 95000.0, 1))
        self.assertAlmostEqual(c["iv"], 0.55); self.assertEqual(c["oi"], 12.5)           # open interest frazionario non troncato
        self.assertAlmostEqual(c["mid"], 0.01 * 100000.0)                              # premio convertito in $
        self.assertEqual(cs[1]["k"], 3.5)                                              # strike con 'd' come virgola

    def test_greeks(self):
        _, _, cs = opt.parse_deribit(doc([row("BTC-31DEC26-100000-C", 50), row("BTC-31DEC26-100000-P", 50), row("BTC-31DEC26-60000-P", 50)]))
        c, p, otm = cs
        self.assertGreater(c["delta"], 0.45); self.assertLess(c["delta"], 0.6); self.assertAlmostEqual(c["delta"] - p["delta"], 1.0, places=6)   # parità call/put
        self.assertAlmostEqual(c["gamma"], p["gamma"], places=12); self.assertGreater(c["gamma"], otm["gamma"])
        self.assertLess(abs(otm["delta"]), 0.1)

    def test_bid_ask_mid(self):
        _, _, cs = opt.parse_deribit(doc([row("BTC-7DEC26-100000-C", bid=0.01, ask=0.03, mark=0.5)]))
        self.assertAlmostEqual(cs[0]["mid"], 0.02 * 100000.0)


class Analyse(unittest.TestCase):
    def setUp(self):
        self.old = server.DEMO; server.DEMO = True

    def tearDown(self):
        server.DEMO = self.old

    def test_full_analysis(self):
        r = server.analyse_symbol("bitcoin")
        self.assertTrue(r["crypto"]); self.assertEqual(r["symbol"], "BTC"); self.assertEqual(r["mult"], 1)
        self.assertEqual(r["trade_date"], r["asof"]); self.assertGreater(len(r["expiries"]), 3)
        self.assertEqual(r["trade_date"], datetime.datetime.now(datetime.timezone.utc).date().isoformat())   # nessuna "ultima seduta": sempre oggi UTC

    def test_daily_sigma_uses_365(self):
        r = server.analyse_symbol("ETH"); iv = r["intraday"]["iv"]
        self.assertAlmostEqual(r["intraday"]["daily_sd"], r["spot"] * iv / 100 * math.sqrt(1 / 365), delta=r["spot"] * 0.0002)

    def test_multiplier_used(self):                      # GEX e premi: 1 moneta per contratto, non 100
        _, asof, cs = opt.parse_deribit(server.demo_deribit_doc("BTC")); spot = 97000.0
        c = max(cs, key=lambda c: c["gamma"] * c["oi"])
        self.assertAlmostEqual(opt.gex_of(c, spot), c["gamma"] * c["oi"] * spot * spot * 0.01 / 1e6)

    def test_all_expiries_for_crypto(self):             # il thread guardava una scadenza lontana: deve esserci nell'elenco e nel grafico
        d = server.demo_deribit_doc("BTC"); now = datetime.datetime.now(datetime.timezone.utc); far = (now + datetime.timedelta(days=112)).date()
        tag = "%d%s%s" % (far.day, far.strftime("%b").upper(), far.strftime("%y"))
        for dd in range(70, 76):                            # altre scadenze intermedie: la lontana è oltre le prime 10
            e = (now + datetime.timedelta(days=dd)).date()
            d["deribit"]["book"].append({"instrument_name": "BTC-%d%s%s-60000-C" % (e.day, e.strftime("%b").upper(), e.strftime("%y")), "mark_iv": 55, "mark_price": 0.05, "open_interest": 10.0, "volume": 0, "underlying_price": 97000.0})
        for k, oi in ((40000, 3012.0), (55000, 400.0), (70000, 900.0)):
            d["deribit"]["book"].append({"instrument_name": "BTC-%s-%d-P" % (tag, k), "mark_iv": 60, "mark_price": 0.02, "open_interest": oi, "volume": 1, "underlying_price": 97000.0})
        d["deribit"]["book"] += [{"instrument_name": "BTC-%s-%d-C" % (tag, 97000), "mark_iv": 55, "mark_price": 0.05, "open_interest": 100.0, "volume": 0, "underlying_price": 97000.0}]
        d["deribit"]["index"] = 57000.0                      # prezzo realistico: 40.000 è circa -30%, oltre la vecchia finestra del 25%
        r = opt.analyse(d, "BTC"); iso = far.isoformat()
        self.assertGreater(len(r["expiries"]), 10)
        self.assertIn(iso, r["by_exp"]); self.assertIn(iso, [e["exp"] for e in r["expiries"]])
        x = [e for e in r["expiries"] if e["exp"] == iso][0]
        self.assertEqual(x["put_oi_top"]["k"], 40000.0); self.assertEqual(x["put_oi_top"]["oi"], 3012.0)     # il muro di put del thread
        self.assertTrue(any(row["k"] == 40000.0 for row in r["by_exp"][iso]))       # con la vecchia finestra del 25% questo strike spariva dal grafico

    def test_stock_still_first_ten(self):
        r = server.analyse_symbol("NVDA"); self.assertLessEqual(len(r["expiries"]), 10)

    def test_stock_unchanged(self):                      # le azioni continuano a usare 100 e 252
        r = server.analyse_symbol("NVDA"); self.assertFalse(r["crypto"]); self.assertEqual(r["mult"], 100)

    def test_aliases_and_routing(self):
        for s, w in (("btc", "BTC"), ("Bitcoin", "BTC"), ("ETH-USD", "ETH"), ("ethereum", "ETH"), ("NVDA", None), ("BTCX", None), ("COIN", None), ("IBIT", None)):
            self.assertEqual(server.crypto_sym(s), w)

    def test_alpaca_functions_refuse_crypto(self):
        for fn in (server.ext_quote, server.wyckoff_query, server.intraday_query):
            with self.assertRaises(ValueError): fn("BTC")

    def test_phone_mode_post(self):
        j = server.analyse_doc("btc", server.demo_deribit_doc("BTC")); self.assertEqual(j["symbol"], "BTC"); self.assertTrue(j["crypto"])

    def test_realized_uses_365(self):
        j = server.volctx_query("BTC", 60.0)
        self.assertAlmostEqual(j["touch"]["sd_pct"], round(60 / 100 / math.sqrt(365) * 100, 2), places=2)
        self.assertIn("normality", j)


if __name__ == "__main__":
    unittest.main()
