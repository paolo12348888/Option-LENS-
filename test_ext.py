import unittest, datetime, os
os.environ.pop("DEMO_DATA", None)
import server

class T(unittest.TestCase):
    def test_dst(self):
        self.assertEqual(server.et_offset_hours(datetime.datetime(2026,11,25,12,tzinfo=datetime.timezone.utc)), -5)
        self.assertEqual(server.et_offset_hours(datetime.datetime(2026,7,1,12,tzinfo=datetime.timezone.utc)), -4)
        self.assertEqual(server.et_offset_hours(datetime.datetime(2026,11,1,5,59,tzinfo=datetime.timezone.utc)), -4)
        self.assertEqual(server.et_offset_hours(datetime.datetime(2026,11,1,6,0,tzinfo=datetime.timezone.utc)), -5)
    def test_pre(self):
        snap={"latestTrade":{"p":148.67,"t":"2026-11-25T11:09:00Z"},
              "dailyBar":{"c":155.38,"t":"2026-11-24T05:00:00Z"},"prevDailyBar":{"c":165.05,"t":"2026-11-23T05:00:00Z"}}
        r=server.parse_alpaca(snap)
        self.assertEqual(r["phase"],"pre-market"); self.assertEqual(r["et"],"06:09"); self.assertEqual(r["ref"],155.38)
    def test_pre_with_today_bar_uses_prev(self):
        snap={"latestTrade":{"p":10,"t":"2026-11-25T12:00:00Z"},
              "dailyBar":{"c":9.5,"t":"2026-11-25T05:00:00Z"},"prevDailyBar":{"c":9.0,"t":"2026-11-24T05:00:00Z"}}
        self.assertEqual(server.parse_alpaca(snap)["ref"],9.0)
    def test_after(self):
        snap={"latestTrade":{"p":150,"t":"2026-11-24T22:30:00Z"},"dailyBar":{"c":155,"t":"2026-11-24T05:00:00Z"},"prevDailyBar":{"c":165,"t":"2026-11-23T05:00:00Z"}}
        r=server.parse_alpaca(snap); self.assertEqual(r["phase"],"after-hours"); self.assertEqual(r["ref"],155)
    def test_no_trade(self):
        with self.assertRaises(ValueError): server.parse_alpaca({})
    def test_no_keys(self):
        server.ALPACA_ID=server.ALPACA_SECRET=""
        with self.assertRaises(ValueError): server.ext_quote("NVDA")
    def test_bad_symbol(self):
        with self.assertRaises(ValueError): server.ext_quote("../x")

class T2(unittest.TestCase):
    def test_sip_pre(self):
        now=datetime.datetime(2026,11,25,12,5,tzinfo=datetime.timezone.utc).timestamp()   # 07:05 ET
        mn={"bars":[{"t":"2026-11-25T11:48:00Z","c":148.67}]}
        dy={"bars":[{"t":"2026-11-24T05:00:00Z","c":155.38},{"t":"2026-11-23T05:00:00Z","c":165.05}]}
        r=server.parse_alpaca_sip(mn,dy,now)
        self.assertEqual(r["phase"],"pre-market"); self.assertEqual(r["price"],148.67); self.assertEqual(r["ref"],155.38); self.assertEqual(r["age_min"],16)
    def test_sip_pre_ignores_today_bar(self):
        now=datetime.datetime(2026,11,25,14,30,tzinfo=datetime.timezone.utc).timestamp()
        mn={"bars":[{"t":"2026-11-25T14:00:00Z","c":10}]}
        dy={"bars":[{"t":"2026-11-25T05:00:00Z","c":9.9},{"t":"2026-11-24T05:00:00Z","c":9.0}]}
        self.assertEqual(server.parse_alpaca_sip(mn,dy,now)["ref"],9.0)
    def test_sip_after_uses_today(self):
        now=datetime.datetime(2026,11,24,22,0,tzinfo=datetime.timezone.utc).timestamp()
        mn={"bars":[{"t":"2026,".replace(",","-11-24T21:40:00Z")[0:0]+"2026-11-24T21:40:00Z","c":153.66}]}
        dy={"bars":[{"t":"2026-11-24T05:00:00Z","c":155.38}]}
        r=server.parse_alpaca_sip(mn,dy,now); self.assertEqual(r["phase"],"after-hours"); self.assertEqual(r["ref"],155.38)
    def test_sip_empty(self):
        with self.assertRaises(ValueError): server.parse_alpaca_sip({"bars":[]},{},0)
    def test_fallback_to_iex_on_403(self):
        import urllib.error,io
        server.ALPACA_ID,server.ALPACA_SECRET="a","b"; server.ALPACA_FEED="sip"; server.EXT_CACHE.clear()
        calls=[]
        def fake(path,params):
            calls.append(params.get("feed"))
            if params.get("feed")=="sip": raise urllib.error.HTTPError("u",403,"f",{},io.BytesIO(b""))
            return {"latestTrade":{"p":1.5,"t":"2026-11-24T21:40:00Z"},"dailyBar":{"c":2,"t":"2026-11-24T05:00:00Z"},"prevDailyBar":{"c":3,"t":"2026-11-23T05:00:00Z"}}
        server._alp_get=fake
        r=server.ext_quote("XYZ"); self.assertEqual(r["price"],1.5); self.assertEqual(calls,["sip","iex"])

class T3(unittest.TestCase):
    def mk(self, drift):
        bars={}
        for s in server.ROT_SYMS:
            p=100; arr=[]
            for d in range(25):
                p*=1+(drift.get(s,0.0) if d>=19 else 0.0)
                arr.append({"t":"2026-10-%02dT05:00:00Z"%(d+1),"c":p})
            bars[s]=arr
        return bars
    def test_rotation_out_of_tech(self):
        d={"XLK":-0.02,"SMH":-0.02,"QQQ":-0.01,"XLV":0.01,"XLP":0.01,"XLU":0.01,"SPY":-0.002}
        r=server.rotation_from_bars(self.mk(d))
        self.assertIn("rotazione fuori dalla tecnologia", r["read"][1]["text"])
        self.assertEqual(len(r["read"]), 3)
    def test_risk_off(self):
        d={k:-0.01 for k in server.ROT_SYMS if k!="TLT"}; d["TLT"]=0.005
        r=server.rotation_from_bars(self.mk(d))
        self.assertIn("fuga dal rischio", r["read"][1]["text"])
    def test_returns(self):
        r=server.rotation_from_bars(self.mk({"XLK":-0.02}))
        x=[y for y in r["rows"] if y["sym"]=="XLK"][0]; self.assertAlmostEqual(x["r1"],-2.0,1); self.assertIsNotNone(x["r20"])
if __name__=="__main__": unittest.main()
