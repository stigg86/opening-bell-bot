# Tasks for Muse

## Ground rules

1. **You never need the Alpaca keys.** Don't ask for them, accept them or look for them. Stig puts them straight into GitHub's encrypted secrets, and only the Backtest workflow reads them.
2. Work only in this repo. Don't open, change or run anything in Stig's other repos.
3. Don't edit `backtest.py`, `test_backtest.py` or anything in `.github/`. Report problems instead. Changing the strategy or its settings after seeing results ruins the test, and changing a workflow could expose the keys.
4. Don't write anything that places orders. There is no trading bot yet, on purpose: it only gets built if the strategy passes.
5. Commit only inside `results/`. Leave the workflow's own output exactly as it is, good or bad.
6. If something fails, stop, copy the exact error into `results/problems.md`, and tell Stig.

## What exists

- `backtest.py`: the strategy backtester. It downloads prices and simulates trades. It can't place orders.
- `test_backtest.py`: 12 offline checks, including a full run on made-up prices. No keys or internet needed.
- `.github/workflows/tests.yml`: runs those checks when code changes.
- `.github/workflows/backtest.yml`: runs the real backtest using Stig's secrets.

## Tasks, in order

### 1. Run the offline checks

```
python3 test_backtest.py
```

All 12 must pass. No keys, real or fake, are needed.

### 2. Review the code

Read `backtest.py` against the rules in `README.md` and look for mistakes, above all:

- anything using information before it would have been known
- fills that are better than you could really get
- costs left out or counted wrongly

Write what you find in `results/muse-review.md`, with line numbers. Say so if you find nothing. Don't fix anything yourself.

### 3. Wait for Stig

Tell Stig tasks 1 and 2 are done. He adds the keys to GitHub and says when they're in. Don't go further until he does.

### 4. Short trial

Start **Actions > Backtest > Run workflow** with `trial`, or run:

```
gh workflow run backtest.yml -f test=trial
```

If you don't have permission to start workflows, ask Stig to press the button. It should finish green and save a results table in `results/trial/log.txt`. This only proves the keys and download work, so ignore the profit or loss.

### 5. Full test

The same, with `full`. It may take hours. If it hits the time limit, start `full` again and it resumes. Stop and report it if that happens three times.

### 6. Gold only

The same, with `gold`. Wait for `full` to finish first.

### 7. Finish

Check that `results/full/` and `results/gold/` each contain `log.txt`, `equity.csv` and the three `trades_*.csv` files. Then tell Stig it's done. Claude reviews the raw output.
