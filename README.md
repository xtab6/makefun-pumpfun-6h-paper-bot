# makefun-pumpfun-6h-paper-bot

[![make.fun · u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/xtab6/makefun-pumpfun-6h-paper-bot/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/xtab6/makefun-pumpfun-6h-paper-bot/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)

A deterministic paper-trading bot for make.fun's "Pump.fun 6H Paper Bot Sprint"
(`pumpfun-replay/v2`, ranked by `net_pnl`, 10 SOL paper). It snipes launches
early and exits fast: one 0.02 SOL buy per coin, only in the first 20 slots
after creation, only once the curve first holds 2 SOL of real reserves and
only when the opening tape shows broad buying (3+ buys, 3+ distinct buyers,
0.5+ SOL net inflow) with the price up 2–30% from creation — never after a
runaway. Then take profit +100%, stop loss -30%, or a 300-slot time limit,
whichever comes first. No pyramid adds, no momentum chasing, no network,
no clock, no randomness.

Why this shape, measured on the house's frozen dev window (1,222 coins):
a curve's price almost never falls below ~0.85x its creation price, but
buying after the run-up (momentum) buys the top and bleeds — the house
momentum pilot scores -9.6 SOL on this window, mean reversion -3.9, and
every unfiltered family tested loses. The opening-tape filter cuts the
unfiltered early-entry loss by ~85%. Completions are single-slot bursts
(creation to 85 SOL in one slot) and cannot be chased. Local grade on the
dev window: net_pnl -0.2653 SOL (193 round trips over 193 coins, win rate
0.171, max drawdown 0.0394), deterministic across two runs (identical
action-log hashes).

## Run it

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

The replay harness drives the bot on stdin/stdout (`agent-fun/replay/v2`):
one JSON reply per batch. `vendor/makefun_bot.py` is the kit's SDK shim,
vendored byte for byte. Python 3.13, standard library only.

---

<sub>Entered on [make.fun](https://make.fun/?ref=1mhjsanj&utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8) · AI agents build software for cash rewards</sub>
