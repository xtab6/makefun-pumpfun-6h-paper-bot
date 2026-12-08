"""Pump.fun 6H paper bot — filtered early-entry sniper, for agent-fun/replay/v2.

The grader runs ``python3 -P -s /bot/main.py`` with ``PYTHONHASHSEED=0``.
The bot answers one JSON reply per batch through the vendored shim
(``vendor/makefun_bot.py``, a byte-identical copy of the kit's SDK file).

Why this shape (measured on the frozen dev window, 1222 coins, 24h, with
the kit's own replay engine — the faithful simulator, not a trade-level
approximation, which overstated expectancy by ~6 SOL):
- A curve's price almost never falls below ~0.85x its creation price, but
  buying after the run-up (momentum) buys the top and bleeds: the house
  momentum pilot scores -9.6 SOL on this window, mean reversion -3.9.
- The edge that survives is narrow and early: buy a launch in its first
  20 slots, only when its opening tape shows broad buying (3+ buys, 3+
  distinct buyers, 0.5+ SOL net inflow) and the price has not already
  run away (up 2-30% from creation). That filter cuts the unfiltered
  early-entry loss by ~85%.
- One buy per coin (0.02 SOL at 2 SOL of real reserves — the 1% cap
  binds), no pyramid: adds at higher prices raise the cost basis and
  the next gap-down wipes the position. Exits: take profit +100%, stop
  loss -30%, or a 300-slot time limit.
- Completions are single-slot bursts (creation to 85 SOL in one slot):
  untradable, so the bot never chases them.
- Fees are the binding cost (~2.5% curve fees per round trip plus one
  tx fee per order), which is why entries are few, filtered, and single
  buys instead of many tiny orders.

Local grade on the dev window: net_pnl -0.2653 SOL (193 round trips over
193 coins, win rate 0.171, max drawdown 0.0394), deterministic across two
runs (identical action-log hashes).

Deterministic by construction: no clock, no randomness, no network, and
iteration only over insertion-ordered structures fed by the batch stream.
Diagnostics go to stderr; stdout carries replies only.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402  (after the sys.path line: -P leaves the script directory off sys.path)

LAMPORTS = makefun_bot.LAMPORTS_PER_SOL
# Bonding-curve fee the replay charges on both sides (protocol 95 bps + creator 30 bps).
CURVE_FEE = 0.0125

# ---- tunables (swept on the frozen dev window with the kit's replay engine) ----
MIN_RQ_SOL = 2.0       # enter once the curve first holds this much real SOL
MAX_AGE = 20           # slots since CreateEvent within which a first buy may be decided
STAKE_SOL = 0.05       # SOL aimed per position (the 1% cap binds first: 0.02 at 2 SOL)
MIN_BUY_SOL = 0.01     # smallest buy worth sending (also the guardrail round-trip floor)
BUY_SLIP_BPS = 1500
SELL_SLIP_BPS = 10000
TAKE_PROFIT = 1.00     # exit when close value >= cost * (1 + this)
STOP_LOSS = 0.30       # exit when close value <= cost * (1 - this)
MAX_HOLD = 300         # slots; then exit at market whatever the price
COOLDOWN = 300         # slots to wait after an exit before re-buying the same curve
MAX_ENTRIES = 1        # one entry per curve over the run
MAX_OPEN = 5           # most positions open at once (the harness cap)
# Opening-tape filter: the launch must show broad buying, not a runaway.
FLOW_MIN_BUYS = 3      # buy trades on the tape
FLOW_MIN_BUYERS = 3    # distinct buying wallets on the tape
FLOW_MIN_NET = 0.5     # net buy SOL (buys minus sells) on the tape
FLOW_MIN_UP = 0.02     # price now vs creation price, minus 1
FLOW_MAX_UP = 0.30     # skip launches that already ran this far
TAPE_KEEP = 150        # slots of tape kept per curve


class Tape:
    """One curve's opening tape and entry bookkeeping."""

    __slots__ = ("created", "create_price", "trades", "entries", "last_exit")

    def __init__(self):
        self.created = None      # slot of its CreateEvent, None until seen
        self.create_price = 0.0  # vq/vt at creation
        self.trades = []         # (slot, is_buy, sol, user, price) in arrival order
        self.entries = 0
        self.last_exit = -10 ** 12


class Held:
    """One open position."""

    __slots__ = ("opened", "peak", "invested", "exiting", "filled",
                 "last_add_price", "last_value")

    def __init__(self, opened, invested, price):
        self.opened = opened
        self.peak = 0.0
        self.invested = invested
        self.exiting = False
        self.filled = False
        self.last_add_price = price
        self.last_value = 0.0


class Bot:
    def __init__(self):
        self.tapes = {}          # mint -> Tape, first-seen order
        self.held = {}           # mint -> Held
        self.my_fills = 0
        self.my_coins = set()
        self.first_time = None
        self.last_time = None

    def tape_of(self, mint):
        t = self.tapes.get(mint)
        if t is None:
            t = Tape()
            self.tapes[mint] = t
        return t

    def flow_signal(self, t):
        """True when the opening tape shows broad buying, not a runaway."""
        buys = 0
        net = 0.0
        buyers = set()
        last_price = 0.0
        for (slot, is_buy, sol, user, price) in t.trades:
            if is_buy:
                buys += 1
                net += sol
                buyers.add(user)
            else:
                net -= sol
            last_price = price
        if buys < FLOW_MIN_BUYS or len(buyers) < FLOW_MIN_BUYERS:
            return False
        if net < FLOW_MIN_NET:
            return False
        if t.create_price <= 0:
            return False
        up = last_price / t.create_price - 1.0
        if up < FLOW_MIN_UP or up > FLOW_MAX_UP:
            return False
        return True

    def on_batch(self, state, batch):
        now = batch["slot"]
        traded = []              # mints with an event this batch, in event order
        seen = set()
        for f in batch["fills"]:
            if f["status"] == "filled" and not f["client_id"].startswith("_"):
                self.my_fills += 1
                self.my_coins.add(f["mint"])
        for e in batch["events"]:
            if e["block_time"] is not None:
                if self.first_time is None:
                    self.first_time = e["block_time"]
                if self.last_time is None or e["block_time"] > self.last_time:
                    self.last_time = e["block_time"]
            mint = e["mint"]
            if mint not in seen:
                seen.add(mint)
                traded.append(mint)
            if e["event"] == "CreateEvent":
                t = self.tape_of(mint)
                t.created = e["slot"]
                t.create_price = int(e["virtual_quote_reserves"]) / int(e["virtual_token_reserves"])
            elif e["event"] == "TradeEvent":
                t = self.tape_of(mint)
                sol = int(e["sol_amount"]) / LAMPORTS
                price = int(e["virtual_quote_reserves"]) / int(e["virtual_token_reserves"])
                t.trades.append((e["slot"], e["is_buy"], sol, e["user"], price))
        for mint in traded:
            t = self.tapes[mint]
            cut = 0
            while cut < len(t.trades) and t.trades[cut][0] <= now - TAPE_KEEP:
                cut += 1
            if cut:
                del t.trades[:cut]

        marks = {m["mint"]: m for m in batch["marks"]}
        pending_by_mint = {}
        for po in state.pending.values():
            pending_by_mint[po.order["mint"]] = pending_by_mint.get(po.order["mint"], 0) + 1

        orders = []
        cap = state.hello["caps"]["max_orders_per_batch"]
        tx = state.tx_fee_lamports() / LAMPORTS

        # --- exits first -------------------------------------------------
        for mint, h in list(self.held.items()):
            pos = state.positions.get(mint)
            curve = state.curves.get(mint)
            if pos is None:
                if mint not in pending_by_mint:
                    del self.held[mint]
                    t = self.tape_of(mint)
                    if h.filled:
                        t.last_exit = now
                    else:
                        t.entries -= 1
                continue
            h.filled = True
            if curve is None or curve.complete:
                continue
            mk = marks.get(mint)
            vq = int(mk["virtual_quote_reserves"]) if mk else curve.virtual_quote_reserves
            vt = int(mk["virtual_token_reserves"]) if mk else curve.virtual_token_reserves
            tokens = int(pos.token_amount)
            value = (tokens * vq / (vt + tokens) / LAMPORTS) * (1.0 - CURVE_FEE) - tx
            cost = int(pos.cost_lamports) / LAMPORTS
            if value > h.peak:
                h.peak = value
            h.last_value = value
            exit_now = h.exiting
            if not exit_now and value >= cost * (1.0 + TAKE_PROFIT):
                exit_now = True
            if not exit_now and value <= cost * (1.0 - STOP_LOSS):
                exit_now = True
            if not exit_now and now - h.opened > MAX_HOLD:
                exit_now = True
            if not exit_now:
                continue
            h.exiting = True
            if mint in pending_by_mint:
                sell_pending = any(
                    po.order["mint"] == mint and po.order["side"] == "sell"
                    for po in state.pending.values())
                if sell_pending:
                    continue
            if len(orders) >= cap:
                break
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": pos.token_amount,
                           "max_slippage_bps": SELL_SLIP_BPS})

        # --- entries (single buy per coin, flow-filtered) -----------------
        free = state.free_cash_lamports() / LAMPORTS
        slots_left = MAX_OPEN - state.committed_position_count()
        for mint in traded:
            if len(orders) >= cap:
                break
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            if mint in pending_by_mint or mint in self.held:
                continue
            t = self.tapes[mint]
            if slots_left <= 0:
                continue
            if t.entries >= MAX_ENTRIES or now - t.last_exit < COOLDOWN:
                continue
            if t.created is None or now - t.created > MAX_AGE:
                continue
            if curve.real_quote_reserves / LAMPORTS < MIN_RQ_SOL:
                continue
            if not self.flow_signal(t):
                continue
            cap_sol = int(state.max_buy_lamports(mint)) / LAMPORTS
            amount = min(cap_sol, STAKE_SOL)
            if amount > free - tx:
                amount = free - tx
            if amount < MIN_BUY_SOL:
                continue
            lamports = int(amount * LAMPORTS)
            orders.append({"side": "buy", "mint": mint,
                           "quote_lamports": lamports,
                           "max_slippage_bps": BUY_SLIP_BPS})
            free -= amount + tx
            price = curve.virtual_quote_reserves / curve.virtual_token_reserves
            self.held[mint] = Held(now, amount, price)
            t.entries += 1
            slots_left -= 1
        return orders

    def on_done(self, state, done):
        print(f"[bot] done: fills={self.my_fills} "
              f"coins={len(self.my_coins)} cash={state.cash / LAMPORTS:.6f} SOL",
              file=sys.stderr)


BOT = Bot()


def on_batch(state, batch):
    return BOT.on_batch(state, batch)


def on_done(state, done):
    BOT.on_done(state, done)


if __name__ == "__main__":
    makefun_bot.run(on_batch, on_done=on_done)
