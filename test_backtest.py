"""Offline checks: python3 test_backtest.py  (no Alpaca account needed)"""
import contextlib, datetime as dt, io, os, random, tempfile, unittest
import backtest as bt


def cfg(*x):
    return bt.parse(["--cash", "100000", "--commission", "0", "--delay", "0", *x])


def pick(side=1, level=100.0, atr=10.0, vol=1e9):
    return dict(sym="X", side=side, level=level, atr=atr, rel=3.0, vol=vol)      # stop is 1.00 away


def sim(p, bars, a=None, slip=0, length=9):
    return bt.sim_day([p], {"X": dict(enumerate(bars, 5))}, length, 100000, a or cfg("--top", "1"), slip)


class Rules(unittest.TestCase):
    # risk 0.25% of 100k = 250, stop 1.00 away -> 250 shares
    def test_long_held_to_close(self):
        t, = sim(pick(), [(99.5, 99.9, 99.4, 99.8), (99.8, 100.5, 99.7, 100.4), (100.4, 103, 100.2, 103), (103, 104, 102, 103.5)])
        self.assertEqual((t["shares"], t["entry"], t["exit"], t["why"]), (250, 100, 103.5, "close"))
        self.assertAlmostEqual(t["pnl"], 875)

    def test_short_mirrors_long(self):
        t, = sim(pick(-1), [(100.2, 100.3, 99.5, 99.6), (99.6, 99.8, 97, 97)])
        self.assertAlmostEqual(t["pnl"], 750)

    def test_stop_and_gap_through_stop(self):
        t, = sim(pick(), [(99.9, 100.5, 99.8, 100.4), (100, 100.1, 98.5, 98.7)])
        self.assertAlmostEqual(t["pnl"], -250)
        t, = sim(pick(), [(99.9, 100.5, 99.8, 100.4), (97, 98, 96, 97)])
        self.assertAlmostEqual(t["pnl"], -750)

    def test_gap_entry_pays_worse_price(self):
        t, = sim(pick(), [(102, 102.5, 101.5, 102.2)])
        self.assertEqual(t["entry"], 102)

    def test_no_breakout_no_trade(self):
        self.assertEqual(sim(pick(), [(99, 99.9, 98, 99)] * 4), [])

    def test_slippage_hurts_both_ways(self):
        for side, bars in ((1, [(99.9, 100.5, 99.8, 100)]), (-1, [(100.1, 100.2, 99.5, 100)])):
            t, = sim(pick(side), bars, slip=10)
            self.assertAlmostEqual(t["pnl"], -50)       # 0.10 a side x 250 shares

    def test_unclear_minute(self):
        bars = [(98.9, 100.5, 98.8, 100.4), (100.4, 102, 100.3, 102)]
        self.assertEqual(sim(pick(), bars)[0]["why"], "stop")
        self.assertEqual(sim(pick(), bars, cfg("--top", "1", "--optimistic"))[0]["why"], "close")

    def test_daily_limit(self):
        a = cfg("--top", "1", "--day-limit", "0.001")   # 100 dollars
        t, = sim(pick(), [(99.9, 100.2, 99.4, 99.5), (99.4, 105, 99.3, 105)], a)
        self.assertEqual((t["exit"], t["why"]), (99.4, "daily limit"))

    def test_leverage_cap(self):
        t, = sim(pick(atr=1), [(99.9, 100.5, 99.95, 100.4)], cfg("--top", "1", "--leverage", "1"))
        self.assertEqual(t["shares"], 1000)


    def test_delay_misses_first_minute(self):
        a = cfg("--top", "1", "--delay", "1")
        up = (99.9, 101, 99.8, 100.9)
        self.assertEqual(sim(pick(), [up, (99.5, 99.9, 99.4, 99.6)], a), [])
        t, = sim(pick(), [up, (101, 102, 100.9, 102)], a)       # late: pays the higher price
        self.assertEqual((t["entry"], t["entry_min"]), (101, 6))

    def test_volume_cap(self):
        t, = sim(pick(vol=5000), [(99.9, 100.5, 99.8, 100.4)])
        self.assertEqual(t["shares"], 50)

    def test_stale_close_is_flagged(self):
        bars = [(99.9, 100.5, 99.8, 100.4)]
        self.assertTrue(sim(pick(), bars, length=60)[0]["stale"])
        self.assertFalse(sim(pick(), bars, length=9)[0]["stale"])


class FakeAlpaca(bt.Alpaca):
    """Pure random prices, served in the same shape as Alpaca. No edge exists here."""
    def __init__(self, n=30):
        self.syms, self.cache, self.limit = [f"A{chr(65 + i // 26)}{chr(65 + i % 26)}" for i in range(n)] + ["SPY"], {}, 5000
        self.calls = 0

    def session(self, s, day):
        if (s, day) not in self.cache:
            r = random.Random(s + day)
            p, vol, bars = 50 * (1 + r.random()), r.choice([1, 1, 2, 5]), []
            for _ in range(390):
                path = [p]
                for _ in range(30):
                    p *= 1 + r.gauss(0, 0.0003)
                    path.append(p)
                bars.append((path[0], max(path), min(path), p, 10000 * vol))
            self.cache[s, day] = bars
        return self.cache[s, day]

    @staticmethod
    def merge(b):
        return dict(o=b[0][0], h=max(x[1] for x in b), l=min(x[2] for x in b), c=b[-1][3], v=sum(x[4] for x in b))

    def get(self, url, p):
        self.calls += 1
        if url.endswith("assets"):
            return [dict(symbol=s, exchange="NYSE", name="Co") for s in self.syms if p["status"] == "active"]
        d, days = dt.date.fromisoformat(p["start"][:10]), []
        while d.isoformat() <= p["end"][:10]:
            if d.weekday() < 5:
                days.append(d.isoformat())
            d += dt.timedelta(1)
        if url.endswith("calendar"):
            return [dict(date=x, open="09:30", close="16:00") for x in days]
        rows = []
        for s in sorted(p["symbols"].split(",")):
            for day in days:
                b = self.session(s, day)
                if p["timeframe"] == "1Day":
                    rows.append((s, dict(self.merge(b), t=day + "T05:00:00Z")))
                elif p["timeframe"] == "5Min":
                    assert p["start"] == bt.iso(bt.at(day, 0))
                    rows.append((s, dict(self.merge(b[:5]), t=p["start"])))
                else:
                    rows += [(s, dict(self.merge([b[m]]), t=bt.iso(bt.at(day, m)))) for m in range(5, 390)]
        k = int(p.get("page_token", 0))
        out = {}
        for s, b in rows[k:k + self.limit]:
            out.setdefault(s, []).append(b)
        return dict(bars=out, next_page_token=str(k + self.limit) if len(rows) > k + self.limit else None)


class Pipeline(unittest.TestCase):
    def test_random_prices_have_no_edge_and_cache_works(self):
        with tempfile.TemporaryDirectory() as d:
            a = cfg("--start", "2024-02-20", "--end", "2024-04-05", "--top", "10",
                    "--db", os.path.join(d, "x.sqlite"), "--out", os.path.join(d, "r"))
            api = FakeAlpaca()
            res = bt.main(a, api)
            ts = res[0]["trades"]
            self.assertGreater(len(ts), 150)
            rs = [t["pnl"] / (t["shares"] * t["dist"]) for t in ts]
            mean = sum(rs) / len(rs)
            err = (sum((x - mean) ** 2 for x in rs) / len(rs) / len(rs)) ** 0.5
            print(f"random data: {len(rs)} trades, average {mean:+.3f}R, standard error {err:.3f}")
            self.assertLess(mean, 3 * err)              # a fake profit would mean a cheating bug
            self.assertGreater(res[0]["equity"], res[1]["equity"])
            self.assertGreater(res[1]["equity"], res[2]["equity"])
            before = api.calls
            again = bt.main(a, api)
            self.assertEqual(api.calls - before, 3)     # calendar and two symbol lists only
            self.assertEqual(again[0]["equity"], res[0]["equity"])

    def test_small_sample_gets_no_verdict(self):
        with tempfile.TemporaryDirectory() as d:
            text = io.StringIO()
            with contextlib.redirect_stdout(text):
                bt.main(cfg("--symbols", "AAA", "--start", "2024-02-20", "--end", "2024-03-20",
                            "--db", os.path.join(d, "x"), "--out", os.path.join(d, "r")), FakeAlpaca())
            self.assertIn("too few trades", text.getvalue())

    def test_summer_and_winter_open(self):
        self.assertEqual(bt.iso(bt.at("2024-01-10", 0)), "2024-01-10T14:30:00Z")
        self.assertEqual(bt.iso(bt.at("2024-07-10", 0)), "2024-07-10T13:30:00Z")


if __name__ == "__main__":
    unittest.main()
