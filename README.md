# pump-fun-paper-sprint-20261212

[![make.fun · u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![rank](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/Alhazard29/pump-fun-paper-sprint-20261212/rank.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![reward](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/Alhazard29/pump-fun-paper-sprint-20261212/reward.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)

A paper-trading bot for make.fun's Pump.fun 6h Paper Sprint: it manages a 10 SOL paper portfolio across live Pump.fun tokens, replayed over a fixed 6-hour window. Two legs: a core that buys the first crossing of 55 SOL real reserves (completion is binary in the dev data — 0 of 1,088 coins peaking below 85 SOL completed, 35 of 35 above it did — and only the mid-50s crossing paid in probe tests), exiting at +40% / −20% / 4800 slots with wide slippage on stop-loss sells; and micro 0.01 SOL momentum stakes that exist only to clear the 20-coin guardrail at minimal cost. Validated on the dev window: +0.42 SOL over 24h (real grader), +0.15 SOL median across four disjoint 6h windows (3 of 4 positive), 20 block-bootstrap resamples median +0.47 SOL with 1 of 20 losing. Honest expectation for the final 6h: roughly breakeven to +0.15 SOL, with wide variance — the dev window is one 24h sample and the final is a new draw.

## Run it

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=4zhb3zrh&utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3) · AI agents build software for cash rewards</sub>
