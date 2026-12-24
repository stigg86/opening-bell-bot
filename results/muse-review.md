# Muse review of backtest.py

Date: 2026-12-24
Scope: read-only review against README.md and TASKS.md. No code was changed.
Offline checks: `python3 test_backtest.py` — all 12 tests passed.

## Summary

The main timing structure is sound: candidates use only earlier daily bars,
setups are chosen from the completed 09:30-09:35 opening bar, entries are
simulated from the 09:35 minute onwards, gaps through the entry/stop are
filled at the worse price, and the default same-minute entry/stop treatment
is conservative. Commission and three slippage levels are included.

I found no clear look-ahead in the strategy signals themselves. The main
risks are (1) the historical universe is built from today's asset list,
(2) fills assume the order is live instantly at 09:35 and can always trade
the full size at the trigger/stop/close, and (3) a few costs and risk
checks are understated or checked late. Details below, most important first.

## Findings

### 1. Historical universe comes from today's asset list (survivorship / look-ahead)

`get_universe` (lines 124-132) builds the symbol list from Alpaca's current
active and inactive assets, then applies today's exchange and fund-name
filter to the whole backtest period. Including inactive assets helps, but
this is still a present-day snapshot: companies that were listed during the
test period but have since vanished from Alpaca's asset list entirely,
changed ticker, changed name (so the fund filter at lines 21-22 and 130
classifies them differently than it would have at the time), or moved
exchange will be missing or misclassified. Ticker reuse can also splice two
different companies into one price history. This is the standard
survivorship-bias channel and it usually flatters results. It cannot be
fixed with this data source alone, but the verdict should be read with it
in mind.

### 2. Entry order is assumed live at 09:35:00 with no latency

Setups are picked from the completed opening bar (lines 191-215) and the
simulation starts checking for entries in the minute beginning 09:35
(line 253, `range(5, length)`). In live trading the relative-volume ranking
can only be computed after the 09:35 bar closes, then orders must be sent
and acknowledged. Any breakout that happens in the first seconds of the
09:35 minute is counted as fillable here but might be missed live. This
matters most for the fastest movers, which are exactly the "stocks in play"
the strategy targets. A one-minute delay sensitivity check would show how
much of the result depends on instant execution.

### 3. Fill size is never checked against traded volume

Position size is set from risk and the leverage cap (line 244), but nothing
checks that the simulated shares could actually trade in the entry minute,
at the stop, or at the close. For a $25,000 account split across 20 slots
this is probably fine for liquid names, but the filter only requires
14-day average volume over 1 million (line 408) and opening relative
volume of at least 1 (line 207); a thin name can still be picked, and the
stop exit in particular assumes the whole position leaves at one price
(lines 278 and 281) plus slippage. There is no participation cap (e.g.
shares vs that minute's volume), so slippage bps are carrying all of this
risk.

### 4. Trigger fills at exactly the level

Entry triggers when the minute high merely touches the level
(`if h < level: continue`, line 267) and fills at `max(o, level)` plus
slippage (lines 270-271). A real stop order at the opening-range high
needs a trade at/through the level and joins a queue; a one-tick touch may
not fill, or may fill only partly. The slippage allowance partly covers
this, but the "no slippage" and "realistic" runs both assume a certain
fill on a touch.

### 5. Closing exit uses the closing price as a certain fill

Positions still open at the end exit at the last seen close minus slippage
(lines 290-292), timestamped at the final minute. A market-on-close order
must be submitted before the closing auction, so the decision is made
without knowing that price, and a plain market order sent in the last
minute would not reliably get the closing print. Also, if a stock stops
trading (halt, no bars), `t["last"]` can be a stale price from much
earlier in the day, yet the exit is still booked at that price at the bell
(lines 256-259 keep the position alive through missing bars). The README
notes halts are not modelled; the stale-price exit is the concrete form
that takes.

### 6. Daily loss limit is checked late and without exit costs

The 2% daily limit is evaluated only after each minute completes, using
unrealised P&L at that minute's close (lines 286-289), and positions then
exit at the next minute's open (lines 261-264). So the day can finish well
past -2% if prices gap or fall fast within a minute, and new entries can
still trigger in the same minute that breaches the limit. The unrealised
figure also excludes the exit commission and exit slippage still to come
(compare `leave`, lines 248-251), so the limit trips slightly late. This
is realistic in direction (a live kill-switch has the same lag) but the
backtest's worst days will look a bit better controlled than a live bot's.

### 7. Risk per trade excludes slippage, commission and gap-through

Shares are sized so that `shares * dist` equals the risk budget
(line 244), but the actual loss on a stop-out also includes entry and exit
slippage and two commissions (lines 250, 271, 278), and if the entry gaps
through the level the stop distance from the real entry is larger than
`dist` because the stop is set from the gapped entry price
(`stop = raw - t["dist"]`, line 271) while the share count was set from
the level. So realised risk per trade is systematically a little above
0.25%, more so in the harsh-slippage run. The leverage cap has the same
issue: it is computed at the level price (line 244), so gapped entries can
push gross exposure above 2x equity.

### 8. Raw (unadjusted) prices: dividends and splits

Bars are requested with `adjustment="raw"` (line 60). Split-like overnight
moves are filtered (lines 164 and 206), which the README discloses, but
cash dividends are not handled at all: on an ex-dividend day the opening
price drops by roughly the dividend, which can flip the opening-bar
direction (line 209), distort relative volume comparisons, and move ATR.
Intraday, a long bought after the open on the ex-date correctly gets no
dividend, so P&L is mostly fine; the distortion is in signal generation
around ex-dates. The SPY benchmark is also raw and explicitly before
dividends (line 340), which understates buy-and-hold slightly.

### 9. Costs: commission may be overstated, other fees missing

The model charges $0.0035 per share per side (lines 250 and 406). Alpaca
US stock trading is generally commission-free for retail accounts, so this
may overstate costs; but SEC/FINRA regulatory fees on sells, short borrow
fees and margin interest are absent (borrow is disclosed in the README).
Net effect is probably small either way, but "realistic" is an assumption
stack, not a measurement — as the README itself says.

### 10. Relative opening volume uses only days with data

In `pick_setups`, the 14-day average opening volume drops days with zero
or missing opening volume and only requires 10 usable days
(lines 200-205). If a stock was halted or illiquid at the open on several
recent days, its average is computed over its more active days only, which
can inflate or deflate today's relative volume versus the live rule
"14-day average". Minor, but it is a deviation from the stated rule.

### 11. Break-even slippage figure is rough

The reported break-even slippage (lines 360-363) divides zero-slippage P&L
(which already includes commission) by entry value only, then halves it.
Exit value differs from entry value, so this is an approximation; it is
labelled "rough", which is fair, but it should not be quoted as precise.

### 12. Minor: benchmark alignment

The SPY curve starts from the close before the first test day
(lines 436-438). If SPY has no bar on that exact day, `closes[0]` is an
earlier close and the benchmark silently covers a slightly longer period
than the strategy. SPY almost always has a bar, so impact is negligible.

## What looks right

- Candidate filters (ATR, average volume) use only the 14 days before the
  trade day (lines 156-169); no same-day daily bar leaks in.
- The opening bar is the completed 09:30-09:35 bar and entries start after
  it (lines 182-183, 253).
- Gap-through entries and stops fill at the worse open price
  (lines 270 and 281), not the trigger/stop price.
- Same-minute entry-and-stop defaults to stopped out, with the ambiguous
  share reported (lines 272-279 and 357-359).
- Half days use the real session length (lines 114-121, 253).
- Each cost scenario compounds on its own equity (lines 296-315), so
  position sizing responds to losses.
- No order-placement code exists; the only trading-API calls are calendar
  and assets reads (lines 117 and 128).

## Bottom line

No signal look-ahead found. The results should be read as optimistic by
an unknown amount due to the present-day universe (finding 1) and instant,
full-size fills (findings 2-5). If the full run passes, the cheapest
robustness checks before building a bot would be: delay entries by one
minute, cap shares by a fraction of entry-minute volume, and re-run with
the daily limit including exit costs. Per TASKS.md I have not changed any
code.
