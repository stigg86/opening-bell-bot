# Tasks for Muse

## Ground rules

- Work only in this repo. Don't open, change or run anything in Stig's other repos, especially `oanda-comp-bot`.
- Don't edit the scripts or change any settings, even if the results look bad. Changing them ruins the test.
- Don't place any orders.
- Alpaca **paper** keys only, in the environment variables `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY`. Ask Stig to supply them through your secure secret storage. Never print, save or commit them.
- Commit only files inside `results/`. Before each commit, check that no keys are in them.
- If something fails, stop, save the exact error in `results/`, and tell Stig.

## Task 1: check the setup

Needs Python 3.9+ and at least 5 GB of free disk.

```
python3 test_backtest.py
```

All 12 tests must pass.

## Task 2: short trial

```
bash -c 'set -o pipefail; mkdir -p results/trial; python3 -u backtest.py --start 2026-10-01 --out results/trial 2>&1 | tee results/trial/log.txt'
```

This only checks that the keys and download work. Carry on if it prints a results table.

## Task 3: full test

May take hours. Run it in the background. If it stops, run the same command again: it resumes.

```
bash -c 'set -o pipefail; mkdir -p results/full; python3 -u backtest.py --out results/full 2>&1 | tee -a results/full/log.txt'
```

## Task 4: gold only

```
bash -c 'set -o pipefail; mkdir -p results/gold; python3 -u backtest.py --symbols GLD --out results/gold 2>&1 | tee -a results/gold/log.txt'
```

## Finish

Commit and push everything in `results/`, then tell Stig it's done. Claude reviews the raw output.
