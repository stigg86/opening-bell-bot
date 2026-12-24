# opening-bell-bot

Tests an opening-range breakout strategy on US stocks and gold (GLD). Standalone: it shares nothing with any other bot. Downloads market data from Alpaca, simulates the strategy on your machine and prints a verdict. It cannot place orders.

## Run it

1. Create a free Alpaca account and generate **paper** API keys.
2. You need Python 3.9 or newer. There is nothing to install.
3. From this folder:

```
python3 test_backtest.py                      # offline check, no keys needed
python3 backtest.py --start 2026-10-01        # short trial
python3 backtest.py                           # full test from January 2024
python3 backtest.py --symbols GLD --out gold  # gold only
```

It asks for your keys and hides the secret as you type. Keys are never saved. Downloads are cached in `market_data.sqlite`, so you can stop and resume.

Claude writes the code, Muse runs it, Stig approves changes. Muse's jobs are in `TASKS.md`.

## Rules

- Shares over $5 with 14-day average volume over 1 million and ATR over $0.50.
- At 09:35 New York time, take the 20 with the highest opening volume relative to their 14-day average.
- First 5 minutes up: buy a break of the high. Down: short a break of the low.
- Stop at 10% of ATR. Otherwise close at the bell.
- Risk up to 0.25% per trade, total positions up to 2x equity, stop for the day at a 2% loss.

The 2x cap is shared across 20 slots, so most trades will risk less than 0.25%.

## Reading the result

All three runs include $0.0035 per share commission. Slippage per side is 0, 5 or 15 bps (0.05% or 0.15%). Those are assumptions, not measurements.

It won't give a verdict on fewer than 200 trades, and it flags profits that could easily be luck. The short trial only checks that everything works.

The default start is 2024 because the original paper used 2016 to 2023. Don't tune settings until this period looks good: that destroys the test.

## Known limits

- Shorts are assumed to be available, with no borrowing fee. Check the Longs and Shorts lines.
- When a minute contains both the entry and the stop price, it assumes you were stopped out. `--optimistic` assumes the reverse.
- Trading halts and your own effect on the price are not modelled.
- Overnight jumps that look like share splits are skipped, which also drops a few genuine huge movers.
- Funds are filtered by name, so a few may slip through or be wrongly removed.
- The test uses data from all US exchanges. Alpaca's free live feed has IEX only, so a live bot may pick different stocks.

Run `python3 backtest.py --help` for every setting.
