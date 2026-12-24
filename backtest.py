#!/usr/bin/env python3
"""Opening-range breakout ("stocks in play") backtester.

Standalone: Python 3.9+ standard library only. It downloads market data from
Alpaca and simulates trades on your own machine. It contains no code that can
place an order.

    python3 backtest.py                       # 2024-01-01 to last week
    python3 backtest.py --start 2025-01-01
    python3 backtest.py --symbols GLD         # same rules on gold only
"""
import argparse, collections, csv, datetime as dt, getpass, json, math, os, re
import sqlite3, statistics, sys, time, urllib.error, urllib.parse, urllib.request
from zoneinfo import ZoneInfo

DATA = "https://data.alpaca.markets/v2/stocks/bars"
TRADING = "https://paper-api.alpaca.markets/v2/"
NY, UTC = ZoneInfo("America/New_York"), dt.timezone.utc
LOOKBACK = 14                       # days used for ATR and average volume
EXCHANGES = {"NYSE", "NASDAQ", "AMEX", "ARCA", "BATS"}
FUND = re.compile(r"\b(ETF|ETN|ETNs|ETFs|ProShares|Direxion|iShares|SPDR|Invesco|"
                  r"Vanguard|GraniteShares|YieldMax|T-Rex|Warrants?|Rights?|Units?)\b", re.I)


# ---------------------------------------------------------------- Alpaca data
class Alpaca:
    def __init__(self, key, secret):
        self.headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}
        self.last = 0.0

    def get(self, url, params):
        full = url + "?" + urllib.parse.urlencode(params)
        for attempt in range(8):
            time.sleep(max(0, self.last + 0.32 - time.time()))   # under 200/min
            self.last = time.time()
            try:
                req = urllib.request.Request(full, headers=self.headers)
                with urllib.request.urlopen(req, timeout=60) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "replace")[:300]
                if e.code in (401, 403):
                    sys.exit(f"Alpaca refused the request ({e.code}): {body}\n"
                             "Check that you used your PAPER key and secret.")
                if e.code != 429 and e.code < 500:
                    raise ValueError(body)
                problem = f"HTTP {e.code}"
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                problem = str(e)
            wait = min(60, 2 ** (attempt + 1))
            print(f"\n  {problem}; retrying in {wait}s")
            time.sleep(wait)
        sys.exit("Gave up after repeated errors. Run it again: it resumes where it stopped.")

    def bars(self, symbols, timeframe, start, end):
        """Yield (symbol, bar) for every page."""
        symbols, token = list(symbols), None
        while symbols:
            p = dict(symbols=",".join(symbols), timeframe=timeframe, start=start, end=end,
                     limit=10000, adjustment="raw", feed="sip")
            if token:
                p["page_token"] = token
            try:
                page = self.get(DATA, p)
            except ValueError as e:
                bad = re.search(r"invalid symbol[s]?:?\s*([A-Z.]+)", str(e))
                if bad and bad.group(1) in symbols and not token:
                    symbols.remove(bad.group(1))
                    continue
                sys.exit(f"Alpaca rejected a data request: {e}")
            for sym, rows in (page.get("bars") or {}).items():
                for b in rows:
                    yield sym, b
            token = page.get("next_page_token")
            if not token:
                return


def open_db(path):
    db = sqlite3.connect(path)
    db.executescript("""
      PRAGMA journal_mode=WAL;
      CREATE TABLE IF NOT EXISTS daily(sym,day,o,h,l,c,v,PRIMARY KEY(sym,day)) WITHOUT ROWID;
      CREATE TABLE IF NOT EXISTS open5(day,sym,o,h,l,c,v,PRIMARY KEY(day,sym)) WITHOUT ROWID;
      CREATE TABLE IF NOT EXISTS min1(day,sym,m,o,h,l,c,PRIMARY KEY(day,sym,m)) WITHOUT ROWID;
      CREATE TABLE IF NOT EXISTS got_daily(sym,start,end,PRIMARY KEY(sym,start,end));
      CREATE TABLE IF NOT EXISTS got_min(day,sym,PRIMARY KEY(day,sym));
    """)
    return db


def chunks(seq, n):
    seq = list(seq)
    return [seq[i:i + n] for i in range(0, len(seq), n)]


def progress(label, i, n):
    if sys.stdout.isatty():
        print(f"\r  {label}: {i}/{n}", end="" if i < n else "\n", flush=True)
    elif i == n or i % max(1, n // 20) == 0:        # keep log files short
        print(f"  {label}: {i}/{n}", flush=True)


def at(day, minutes):
    """UTC timestamp for `minutes` after 09:30 New York time."""
    d = dt.datetime.fromisoformat(day).replace(hour=9, minute=30, tzinfo=NY)
    return (d.astimezone(UTC) + dt.timedelta(minutes=minutes))


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def get_calendar(api, start, end):
    """[(day, session length in minutes)], so half days close at the right time."""
    out = []
    for c in api.get(TRADING + "calendar", {"start": start, "end": end}):
        h, m = map(int, c["close"].split(":"))
        if start <= c["date"] <= end:
            out.append((c["date"], h * 60 + m - 570))
    return out


def get_universe(api):
    """Listed shares, including delisted ones so dead companies aren't ignored."""
    syms = set()
    for status in ("active", "inactive"):
        for a in api.get(TRADING + "assets", {"status": status, "asset_class": "us_equity"}):
            if (a.get("exchange") in EXCHANGES and re.fullmatch(r"[A-Z]{1,5}(\.[AB])?", a["symbol"])
                    and not FUND.search(a.get("name") or "")):
                syms.add(a["symbol"])
    return sorted(syms)


def load_daily(api, db, symbols, start, end):
    have = {r[0] for r in db.execute("SELECT sym FROM got_daily WHERE start<=? AND end>=?", (start, end))}
    todo = chunks([s for s in symbols if s not in have], 200)
    for i, group in enumerate(todo, 1):
        rows = [(s, b["t"][:10], b["o"], b["h"], b["l"], b["c"], b["v"])
                for s, b in api.bars(group, "1Day", start, end)]
        with db:
            db.executemany("INSERT OR REPLACE INTO daily VALUES(?,?,?,?,?,?,?)", rows)
            db.executemany("INSERT OR REPLACE INTO got_daily VALUES(?,?,?)", [(s, start, end) for s in group])
        progress("daily bars", i, len(todo))


def find_candidates(db, symbols, cal, first, a):
    """{day index: {symbol: (ATR, previous close)}} using only earlier days' data."""
    index = {d: i for i, (d, _) in enumerate(cal)}
    out = collections.defaultdict(dict)
    for sym in symbols:
        rows = [(index[r[0]],) + r[1:] for r in
                db.execute("SELECT day,o,h,l,c,v FROM daily WHERE sym=? ORDER BY day", (sym,))
                if r[0] in index]
        by = {r[0]: r for r in rows}
        for i in range(first, len(cal)):
            win = [by.get(j) for j in range(i - LOOKBACK - 1, i)]
            if None in win:
                continue
            tr, vol, split = 0.0, 0.0, False
            for prev, cur in zip(win, win[1:]):
                _, o, h, l, c, v = cur
                pc = prev[4]
                split |= not 0.6 < o / pc < 1.8          # looks like a share split
                tr += max(h, pc) - min(l, pc)
                vol += v
            atr = tr / LOOKBACK
            if not split and vol / LOOKBACK >= a.min_volume and atr > a.min_atr:
                out[i][sym] = (atr, win[-1][4])
    return out


def load_open5(api, db, cal, cands, first):
    """The 09:30-09:35 bar for each candidate, plus the 14 days before it."""
    for i in range(first - LOOKBACK, len(cal)):
        day = cal[i][0]
        need = set()
        for j in range(max(i, first), min(i + LOOKBACK + 1, len(cal))):
            need |= cands.get(j, {}).keys()
        need -= {r[0] for r in db.execute("SELECT sym FROM open5 WHERE day=?", (day,))}
        for group in chunks(sorted(need), 200):
            got = {s: b for s, b in api.bars(group, "5Min", iso(at(day, 0)),
                                             iso(at(day, 5) - dt.timedelta(seconds=1)))}
            with db:
                db.executemany("INSERT OR REPLACE INTO open5 VALUES(?,?,?,?,?,?,?)",
                    [(day, s, *([got[s][k] for k in "ohlcv"] if s in got else [None] * 4 + [0]))
                     for s in group])
        progress("opening bars", i - first + LOOKBACK + 1, len(cal) - first + LOOKBACK)


def pick_setups(db, cal, cands, first, a):
    """The day's top stocks by relative opening volume, known at 09:35."""
    vols, setups = collections.defaultdict(dict), {}
    for i in range(first - LOOKBACK, len(cal)):
        bars = {r[0]: r[1:] for r in db.execute("SELECT sym,o,h,l,c,v FROM open5 WHERE day=?", (cal[i][0],))}
        if i >= first:
            found = []
            for sym, (atr, prev_close) in cands.get(i, {}).items():
                b = bars.get(sym)
                past = [vols[j].get(sym, 0) for j in range(i - LOOKBACK, i)]
                past = [v for v in past if v > 0]
                if not b or not b[4] or len(past) < 10:
                    continue
                o, h, l, c, v = b
                rel = v / statistics.fmean(past)
                if (o <= a.min_price or o == c or not 0.6 < o / prev_close < 1.8
                        or (rel < 1 and not a.symbols)):
                    continue
                side = 1 if c > o else -1
                found.append(dict(sym=sym, side=side, level=h if side > 0 else l, atr=atr, rel=rel, vol=v))
            found.sort(key=lambda s: (-s["rel"], s["sym"]))
            setups[i] = found[:a.top]
        vols[i] = {s: b[4] for s, b in bars.items()}
        vols.pop(i - LOOKBACK - 1, None)
    return setups


def load_minutes(api, db, cal, setups):
    for n, (i, picks) in enumerate(sorted(setups.items()), 1):
        day, length = cal[i]
        have = {r[0] for r in db.execute("SELECT sym FROM got_min WHERE day=?", (day,))}
        need = sorted({s["sym"] for s in picks} - have)
        if need:
            t0, rows = at(day, 0), []
            for s, b in api.bars(need, "1Min", iso(at(day, 5)), iso(at(day, length - 1))):
                t = dt.datetime.strptime(b["t"][:16], "%Y-%m-%dT%H:%M").replace(tzinfo=UTC)
                rows.append((day, s, int((t - t0).total_seconds() // 60), b["o"], b["h"], b["l"], b["c"]))
            with db:
                db.executemany("INSERT OR REPLACE INTO min1 VALUES(?,?,?,?,?,?,?)", rows)
                db.executemany("INSERT OR REPLACE INTO got_min VALUES(?,?)", [(day, s) for s in need])
        progress("minute bars", n, len(setups))


# ----------------------------------------------------------------- simulation
def sim_day(picks, bars, length, equity, a, slip_bps):
    """One session. `bars` is {symbol: {minute: (o,h,l,c)}}. Returns trades.

    Shorts are handled by flipping the sign of every price, so one set of rules
    covers both directions: "up" is always the winning way.
    """
    slip, trades, live, halted = slip_bps / 1e4, [], [], False
    for p in picks:
        dist = a.stop_atr * p["atr"]
        shares = math.floor(min(equity * a.risk / dist, equity * a.leverage / a.top / p["level"],
                                p["vol"] * a.max_volume))
        if shares > 0:
            live.append(dict(p, dist=dist, shares=shares, entry=None))

    def leave(t, raw, m, why):
        t.update(exit=raw - slip * abs(raw), exit_min=m, why=why)
        t["pnl"] = t["shares"] * (t["exit"] - t["entry"]) - 2 * a.commission * t["shares"]
        trades.append(t)

    for m in range(5, length):
        still = []
        for t in live:
            b = bars.get(t["sym"], {}).get(m)
            if b is None:
                still.append(t)
                continue
            o, h, l, c = b if t["side"] > 0 else (-b[0], -b[2], -b[1], -b[3])
            if halted:                                  # daily loss limit was hit
                if t["entry"] is not None:
                    leave(t, o, m, "daily limit")
                continue
            if t["entry"] is None:
                if m < 5 + a.delay:                     # still ranking and sending orders
                    still.append(t)
                    continue
                level = t["level"] * t["side"]
                if h < level:
                    still.append(t)
                    continue
                raw = max(o, level)                     # gapped through: worse price
                t.update(entry=raw + slip * abs(raw), entry_min=m, stop=raw - t["dist"], last=c, last_min=m)
                if l <= t["stop"]:
                    # Did the low come before or after the entry? Certain if we
                    # entered at the open or closed below the stop; else a guess.
                    sure = o >= level or c <= t["stop"]
                    t["unsure"] = not sure
                    if sure or not a.optimistic:
                        leave(t, t["stop"], m, "stop")
                        continue
            elif l <= t["stop"]:
                leave(t, min(o, t["stop"]), m, "stop")
                continue
            t.update(last=c, last_min=m)
            still.append(t)
        live = still
        if not halted:
            day_pnl = sum(t["pnl"] for t in trades) + sum(
                t["shares"] * (t["last"] - t["entry"]) for t in live if t["entry"] is not None)
            halted = day_pnl <= -a.day_limit * equity
    for t in live:
        if t["entry"] is not None:
            t["stale"] = length - 1 - t["last_min"] > 10
            leave(t, t["last"], length - 1, "close")
    return trades


def run(db, cal, setups, a):
    names = [("No slippage", 0.0), ("Realistic", a.realistic), ("Harsh", a.harsh)]
    res = [dict(name=n, bps=b, equity=a.cash, curve=[], trades=[], limits=0) for n, b in names]
    for i, picks in sorted(setups.items()):
        day, length = cal[i]
        bars = collections.defaultdict(dict)
        if picks:
            wanted = {p["sym"] for p in picks}
            for s, m, o, h, l, c in db.execute("SELECT sym,m,o,h,l,c FROM min1 WHERE day=?", (day,)):
                if s in wanted:
                    bars[s][m] = (o, h, l, c)
        for r in res:
            ts = sim_day(picks, bars, length, r["equity"], a, r["bps"]) if r["equity"] > 0 else []
            for t in ts:
                t["day"] = day
            r["trades"] += ts
            r["limits"] += any(t["why"] == "daily limit" for t in ts)
            r["equity"] += sum(t["pnl"] for t in ts)
            r["curve"].append((day, r["equity"]))
    return res


# -------------------------------------------------------------------- results
def stats(curve, cash):
    vals = [cash] + [v for _, v in curve]
    rets = [b / x - 1 if x > 0 else 0 for x, b in zip(vals, vals[1:])]
    peak, dd = cash, 0
    for v in vals:
        peak = max(peak, v)
        dd = max(dd, 1 - v / peak)
    sd = statistics.pstdev(rets) if rets else 0
    return dict(total=vals[-1] / cash - 1, dd=dd,
                sharpe=statistics.fmean(rets) / sd * math.sqrt(252) if sd else 0)


def report(res, spy, a, out):
    head = f"{'':<14}{'Return':>9}{'Worst fall':>12}{'Sharpe':>8}{'Trades':>8}{'Win rate':>10}{'Final':>12}"
    print("\n" + head + "\n" + "-" * len(head))
    for r in res:
        s, n = stats(r["curve"], a.cash), len(r["trades"])
        win = sum(t["pnl"] > 0 for t in r["trades"]) / n if n else 0
        print(f"{r['name']:<14}{s['total']:>9.1%}{s['dd']:>12.1%}{s['sharpe']:>8.2f}{n:>8}{win:>10.1%}{r['equity']:>12,.0f}")
    if spy:
        s = stats(spy, a.cash)
        print(f"{'Just hold SPY':<14}{s['total']:>9.1%}{s['dd']:>12.1%}{s['sharpe']:>8.2f}   (before dividends)")

    zero, real, harsh = res
    if not real["trades"]:
        print("\nNo trades were taken, so there is nothing to judge.")
    else:
        print("\nRealistic run in detail")
        start = a.cash
        ends = {d[:4]: v for d, v in real["curve"]}
        for year, v in ends.items():
            print(f"  {year}: {v / start - 1 if start > 0 else 0:+.1%}")
            start = v
        for label, side in (("Longs", 1), ("Shorts", -1)):
            ts = [t for t in real["trades"] if t["side"] == side]
            print(f"  {label}: {len(ts)} trades, {sum(t['pnl'] for t in ts):+,.0f}")
        n = len(real["trades"])
        print(f"  Days stopped by the daily loss limit: {real['limits']}")
        print(f"  Trades where minute data can't show if the stop was hit: "
              f"{sum(t.get('unsure', False) for t in real['trades']) / n:.1%} "
              f"(counted as {'survived' if a.optimistic else 'stopped out'})")
        print(f"  Closed at a price over 10 minutes old (halted or barely trading): "
              f"{sum(t.get('stale', False) for t in real['trades'])}")
        value = sum(t["shares"] * abs(t["entry"]) for t in zero["trades"])
        edge = sum(t["pnl"] for t in zero["trades"]) / value * 1e4 / 2
        print(f"  Rough break-even slippage: {edge:.1f} bps per side "
              f"(realistic assumes {a.realistic:g}, harsh {a.harsh:g})")
        won = [r["equity"] > a.cash for r in res]
        rets = [y / x - 1 for x, y in zip([a.cash] + [v for _, v in real["curve"]], [v for _, v in real["curve"]]) if x > 0]
        sd = statistics.stdev(rets) if len(rets) > 1 else 0
        tstat = statistics.fmean(rets) / sd * math.sqrt(len(rets)) if sd else 0
        print(f"  Luck check (t-stat): {tstat:.1f} (above 2 is hard to explain by luck alone)")
        print("\nVERDICT: " + (
            f"too few trades to judge ({n}; needs 200 or more). Test a longer period." if n < 200
            else "profitable at realistic costs, but could easily be luck. Not proven." if won[1] and tstat < 2
            else "survives all three cost levels. Worth paper trading; not proof it will make money." if all(won)
            else "makes money at realistic costs but not harsh ones. Fragile: measure real slippage on paper first." if won[1]
            else "only wins with free, perfect fills. Bin it." if won[0]
            else "loses even with no slippage. Bin it."))
    os.makedirs(out, exist_ok=True)
    cols = "day sym side rel level atr shares entry_min entry stop exit_min exit why pnl".split()
    for r in res:
        slug = r["name"].lower().replace(" ", "_")
        with open(os.path.join(out, f"trades_{slug}.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(cols)
            for t in r["trades"]:
                w.writerow([abs(t[c]) if c in ("entry", "stop", "exit") else t[c] for c in cols])
    with open(os.path.join(out, "equity.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["day"] + [r["name"] for r in res])
        w.writerows([d, *(round(r["curve"][k][1], 2) for r in res)]
                    for k, (d, _) in enumerate(real["curve"]))
    print(f"\nEvery trade is saved in the '{out}' folder.")


def parse(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--start", default="2024-01-01")
    p.add_argument("--end", default=(dt.date.today() - dt.timedelta(days=7)).isoformat())
    p.add_argument("--symbols", help="only these, comma separated, e.g. GLD (skips the unusual-volume filter)")
    p.add_argument("--cash", type=float, default=25000)
    p.add_argument("--risk", type=float, default=0.0025, help="risk per trade, 0.0025 = 0.25%%")
    p.add_argument("--day-limit", type=float, default=0.02, help="stop for the day at this loss, 0.02 = 2%%")
    p.add_argument("--leverage", type=float, default=2.0, help="most the whole book can hold, times equity")
    p.add_argument("--top", type=int, default=20, help="stocks per day")
    p.add_argument("--stop-atr", type=float, default=0.10, help="stop distance as a share of 14-day ATR")
    p.add_argument("--delay", type=int, default=1, help="minutes after 09:35 before orders are live")
    p.add_argument("--max-volume", type=float, default=0.01, help="largest order as a share of opening-bar volume")
    p.add_argument("--realistic", type=float, default=5, help="slippage per side in bps (5 = 0.05%%)")
    p.add_argument("--harsh", type=float, default=15)
    p.add_argument("--commission", type=float, default=0.0035, help="dollars per share per side")
    p.add_argument("--min-price", type=float, default=5)
    p.add_argument("--min-volume", type=float, default=1e6)
    p.add_argument("--min-atr", type=float, default=0.5)
    p.add_argument("--optimistic", action="store_true", help="assume unclear same-minute stops were not hit")
    p.add_argument("--db", default="market_data.sqlite")
    p.add_argument("--out", default="results")
    a = p.parse_args(argv)
    a.symbols = sorted({s.strip().upper() for s in a.symbols.split(",") if s.strip()}) if a.symbols else None
    if a.symbols:
        a.top = min(a.top, len(a.symbols))
    return a


def main(a, api):
    db = open_db(a.db)
    warm = (dt.date.fromisoformat(a.start) - dt.timedelta(days=60)).isoformat()
    cal = get_calendar(api, warm, a.end)
    first = next((i for i, (d, _) in enumerate(cal) if d >= a.start), None)
    if first is None:
        sys.exit("No trading days in that date range.")
    symbols = a.symbols or get_universe(api)
    print(f"Testing {cal[first][0]} to {cal[-1][0]}: {len(cal) - first} sessions, {len(symbols)} symbols")
    load_daily(api, db, sorted(set(symbols) | {"SPY"}), warm, a.end)
    cands = find_candidates(db, symbols, cal, first, a)
    load_open5(api, db, cal, cands, first)
    setups = pick_setups(db, cal, cands, first, a)
    load_minutes(api, db, cal, setups)
    print("Simulating...")
    res = run(db, cal, setups, a)
    closes = db.execute("SELECT day,c FROM daily WHERE sym='SPY' AND day BETWEEN ? AND ? ORDER BY day",
                        (cal[first - 1][0], cal[-1][0])).fetchall()
    spy = [(d, a.cash * c / closes[0][1]) for d, c in closes[1:]]
    report(res, spy, a, a.out)
    return res


if __name__ == "__main__":
    args = parse()
    key = os.environ.get("APCA_API_KEY_ID") or input("Alpaca PAPER key ID: ").strip()
    secret = os.environ.get("APCA_API_SECRET_KEY") or getpass.getpass("Alpaca PAPER secret (hidden): ").strip()
    try:
        main(args, Alpaca(key, secret))
    except KeyboardInterrupt:
        sys.exit("\nStopped. Run it again to resume the download.")
