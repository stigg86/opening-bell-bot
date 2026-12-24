# opening-bell-bot

Tests an opening-range breakout strategy on US stocks and gold (GLD). Standalone: it shares nothing with any other bot. Downloads market data from Alpaca, simulates the strategy on your machine and prints a verdict. It cannot place orders.

## Run it on GitHub

The normal way. Your Alpaca **paper** keys stay in GitHub's encrypted secrets, so no person or AI has to handle them.

One-off setup, in a browser, by the repo owner only:

1. Go to **Settings > Secrets and variables > Actions > New repository secret**.
2. Add `APCA_API_KEY_ID` with the paper key ID.
3. Add `APCA_API_SECRET_KEY` with the paper secret.

Then go to **Actions > Backtest > Run workflow** and pick `trial`, `full` or `gold`. Results are saved in `results/`. If a run hits the time limit, start the same one again: it resumes from the saved download.

## Run it on your own computer

Python 3.9 or newer, nothing to install.

```
python3 test_backtest.py                      # offline check, no keys needed
python3 backtest.py --start 2026-10-01        # asks for your paper keys, hides the secret
```

Claude writes the code, Muse checks it and runs the tests, Stig holds the keys. Muse's jobs are in `TASKS.md`.

## Rules

- Shares over $5 with 14-day average volume over 1 million and ATR over $0.50.
- At 09:35 New York time, take the 20 with the highest opening volume relative to their 14-day average.
- First 5 minutes up: buy a break of the high. Down: short a break of the low.
- Orders go live at 09:36, allowing a minute to rank stocks and send them. No order exceeds 1% of opening-bar volume.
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
- Trading halts and your own effect on the price are not modelled. The report counts trades closed at an old price.
- The symbol list is today's, including delisted companies Alpaca still lists. Any it has dropped are missing, which probably flatters the results.
- Overnight jumps that look like share splits are skipped, which also drops a few genuine huge movers.
- Funds are filtered by name, so a few may slip through or be wrongly removed.
- The test uses data from all US exchanges. Alpaca's free live feed has IEX only, so a live bot may pick different stocks.

Run `python3 backtest.py --help` for every setting.
