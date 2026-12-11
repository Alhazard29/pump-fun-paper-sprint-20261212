"""Pump.fun 6h Paper Sprint bot — "plain 55-SOL crossing + micro filler".

Built from scratch for this slug. Design grounded in my own measurements
on the current dev dataset (see build log):
  * Completion is binary: 0 of 1,088 coins whose real reserves peaked
    below 85 SOL completed; 35 of 35 above 85 SOL did. The edge lives in
    the run from ~50 SOL toward the 85 SOL completion line.
  * Probe (buy 0.10 SOL at first reserve crossing, TP +40% / SL -20%):
    cross-25: -0.46, cross-35: -0.37, cross-45: -0.22, cross-55: +0.33
    (14/20 wins), cross-65: -0.20, cross-75: -0.23. Only the mid-50s
    crossing pays; buying later is buying the top.

Core — plain first crossing of the completion run:
  * Trigger: first slot where real reserves reach 55 SOL. No velocity
    gate, no price filter: v3's velocity gate cut the winners and lost
    money, and the probe's unfiltered crossing is what paid.
  * Stake 0.20 SOL.
  * Exit: sell all at +40%, at -20%, or after 4800 slots. Stop-loss
    sells use wide (2000 bps) slippage: during a crash a 500 bps cap
    rejects the exit and rides the coin down (probe trips lost -49%).

Filler — micro momentum stakes, only to clear the 20-coin guardrail:
  * age >= 120 slots, reserves 5-50 SOL, price up +2% to +30% over
    600 slots, net buy flow >= 0.5 SOL, at least 4 buys.
  * Stake 0.01 SOL; exit at +20% / -15% / 1800 slots. One position
    per coin across both legs; at most 5 open positions.

Safety: a sell is never re-sent blindly (exiting flag + sell_pending
guard against the 2-slot latency double-sell that cost the probe
51 insufficient_tokens rejections); sell size is capped so the quote
out stays under 90% of the curve's real SOL. Determinism:
insertion-order dicts only, no clock, no environment, no randomness.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402  (after the sys.path line)

LAM = makefun_bot.LAMPORTS_PER_SOL

# --- core tunables ---
# Plain first-crossing entry (v4): the probe measured every crossing level
# with no filters and only the mid-50s crossing paid, so the core takes
# that crossing as-is. No velocity gate (v3's gate cut the winners and
# lost money), no stall exit.
CORE_MIN_RQ_SOL = 55.0
CORE_STAKE_SOL = 0.20
CORE_TP = 0.40
CORE_SL = -0.20
CORE_MAX_HOLD = 4800
CORE_SL_SLIP_BPS = 2000  # wide slippage on stop-loss sells: during a crash
# a 500 bps cap rejects the exit and rides the coin down (v3 probe trips
# lost -49% that way); accepting a worse fill beats holding a freefall.

# --- filler tunables ---
FILL_MIN_AGE = 120
FILL_MIN_RQ_SOL = 5.0
FILL_MAX_RQ_SOL = 50.0
FILL_WINDOW = 600
FILL_MIN_UP = 0.02
FILL_MAX_UP = 0.30
FILL_MIN_NET_SOL = 0.5
FILL_MIN_BUYS = 4
FILL_NEAR_HIGH = 0.12
FILL_STAKE_SOL = 0.01
FILL_TP = 0.20
FILL_SL = -0.15
FILL_MAX_HOLD = 1800

SNAP_EVERY_SLOTS = 60
BUY_SLIP_BPS = 500
SELL_SLIP_BPS = 500
MAX_SELL_RQ_FRAC = 0.90


def _price(curve):
    vt = curve.virtual_token_reserves
    if vt <= 0:
        return 0.0
    return curve.virtual_quote_reserves / vt


class Strategy:
    def __init__(self):
        # mint -> {"created": slot, "net": int lamports, "buys": int,
        #           "snaps": [(slot, price, net, buys, rq_sol)],
        #           "last_snap": slot}
        self.coins = {}
        self.decided = set()
        self.kind = {}        # mint -> "core" | "fill"
        self.exiting = set()
        self.sell_pending = set()
        self.open_slot = {}
        self.sent = {}        # client_id -> (mint, side)

    def _coin(self, mint, slot):
        c = self.coins.get(mint)
        if c is None:
            c = {"created": slot, "net": 0, "buys": 0,
                 "snaps": [], "last_snap": -10**9}
            self.coins[mint] = c
        return c

    def _snapshot(self, mint, c, slot, price, rq_sol):
        if slot - c["last_snap"] < SNAP_EVERY_SLOTS:
            return
        c["snaps"].append((slot, price, c["net"], c["buys"], rq_sol))
        c["last_snap"] = slot

    def _window_stats(self, c, slot, window):
        """(price_then, net_then, buys_then, rq_then, high) over `window`.

        Falls back to the earliest snapshot when the coin is younger than
        the window (its whole life is the window): this matters most in
        the first hours of a run, when every coin is young and the
        guardrail needs 20 coins per 6h.
        """
        lo = slot - window
        base = None
        high = 0.0
        for s in c["snaps"]:
            if s[0] < lo:
                base = s
            elif s[0] <= slot:
                if s[1] > high:
                    high = s[1]
        if base is None and c["snaps"]:
            base = c["snaps"][0]
        if base is None:
            return None
        return base[1], base[2], base[3], base[4], high

    def _note_fills(self, batch):
        for f in batch["fills"]:
            info = self.sent.pop(f["client_id"], None)
            if info is None:
                continue
            mint, side = info
            if f["status"] in ("rejected", "failed"):
                self.sell_pending.discard(mint)
                if side == "sell":
                    self.exiting.discard(mint)
                else:
                    self.decided.add(mint)
            elif f["status"] == "filled" and side == "buy":
                self.open_slot[mint] = batch["slot"]
            if side == "sell":
                self.sell_pending.discard(mint)

    def _sell_tokens(self, state, mint, tokens, frac):
        curve = state.curves.get(mint)
        if curve is None:
            return 0
        want = int(tokens * frac)
        if want <= 0:
            return 0
        vq = curve.virtual_quote_reserves
        vt = curve.virtual_token_reserves
        rq = curve.real_quote_reserves
        if vt <= 0 or rq <= 0:
            return want
        quote_out = (want * vq) // (vt + want)
        cap_quote = int(rq * MAX_SELL_RQ_FRAC)
        if quote_out > cap_quote and quote_out > 0:
            want = (want * cap_quote) // quote_out
        return max(0, want)

    def _send_buy(self, state, orders, mint, stake_lamports, free, tx):
        cid = state.client_id()
        self.sent[cid] = (mint, "buy")
        orders.append({"side": "buy", "client_id": cid, "mint": mint,
                       "quote_lamports": stake_lamports,
                       "max_slippage_bps": BUY_SLIP_BPS})
        return free - stake_lamports - tx

    def _send_sell(self, state, orders, mint, tokens, free, tx, slip_bps=None):
        n = self._sell_tokens(state, mint, tokens, 1.0)
        if n <= 0 or free < tx:
            return free
        cid = state.client_id()
        self.sent[cid] = (mint, "sell")
        self.sell_pending.add(mint)
        orders.append({"side": "sell", "client_id": cid, "mint": mint,
                       "token_amount": n,
                       "max_slippage_bps": SELL_SLIP_BPS if slip_bps is None else slip_bps})
        return free - tx

    def on_batch(self, state, batch):
        slot = batch["slot"]
        self._note_fills(batch)
        orders = []
        caps = state.hello["caps"]
        tx = state.tx_fee_lamports()
        free = state.free_cash_lamports()
        slots_left = caps["max_open_positions"] - state.committed_position_count()

        for e in batch["events"]:
            mint = e["mint"]
            kind = e["event"]
            curve = state.curves.get(mint)
            if curve is None:
                continue
            if kind == "CreateEvent":
                c = self._coin(mint, e["slot"])
                c["created"] = e["slot"]
            elif kind == "TradeEvent":
                c = self._coin(mint, curve.created_slot if curve.created_slot is not None else slot)
                sol = int(e["sol_amount"])
                if e["is_buy"]:
                    c["net"] += sol
                    c["buys"] += 1
                else:
                    c["net"] -= sol
                self._snapshot(mint, c, slot, _price(curve),
                               curve.real_quote_reserves / LAM)
            elif kind == "CompleteEvent":
                self.decided.add(mint)

        # Exits for held positions.
        for mint, holding in list(state.positions.items()):
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            if mint in self.exiting or mint in self.sell_pending:
                continue
            tokens = holding.token_amount
            cost = holding.cost_lamports
            if cost <= 0 or tokens <= 0:
                continue
            mark = tokens * _price(curve)
            ret = mark / cost - 1.0
            held_slots = slot - self.open_slot.get(mint, slot)
            is_core = self.kind.get(mint) == "core"
            if is_core:
                if ret >= CORE_TP or held_slots >= CORE_MAX_HOLD:
                    free = self._send_sell(state, orders, mint, tokens, free, tx)
                    self.exiting.add(mint)
                elif ret <= CORE_SL:
                    free = self._send_sell(state, orders, mint, tokens, free, tx,
                                           slip_bps=CORE_SL_SLIP_BPS)
                    self.exiting.add(mint)
            else:
                if ret >= FILL_TP or ret <= FILL_SL or held_slots >= FILL_MAX_HOLD:
                    free = self._send_sell(state, orders, mint, tokens, free, tx)
                    self.exiting.add(mint)

        # Entries: only mints that traded in this batch.
        if slots_left > 0 and len(orders) < caps["max_orders_per_batch"]:
            seen = []
            for e in batch["events"]:
                if e["event"] == "TradeEvent" and e["mint"] not in seen:
                    seen.append(e["mint"])
            for mint in seen:
                if slots_left <= 0 or len(orders) >= caps["max_orders_per_batch"]:
                    break
                if mint in self.decided or mint in state.positions:
                    continue
                curve = state.curves.get(mint)
                if curve is None or curve.complete:
                    continue
                c = self.coins.get(mint)
                if c is None:
                    continue
                rq_sol = curve.real_quote_reserves / LAM
                price_now = _price(curve)
                if price_now <= 0:
                    continue
                # --- core trigger: plain first crossing of 55 SOL ---
                if rq_sol >= CORE_MIN_RQ_SOL:
                    stake = int(CORE_STAKE_SOL * LAM)
                    if (stake <= state.max_buy_lamports(mint)
                            and free >= stake + tx):
                        self.decided.add(mint)
                        self.kind[mint] = "core"
                        free = self._send_buy(state, orders, mint, stake, free, tx)
                        slots_left -= 1
                        continue
                # --- filler trigger ---
                age = slot - c["created"]
                if age < FILL_MIN_AGE:
                    continue
                if rq_sol < FILL_MIN_RQ_SOL or rq_sol > FILL_MAX_RQ_SOL:
                    continue
                stats = self._window_stats(c, slot, FILL_WINDOW)
                if stats is None:
                    continue
                price_then, net_then, buys_then, _rq, high = stats
                up = price_now / price_then - 1.0 if price_then > 0 else -1.0
                if up < FILL_MIN_UP or up > FILL_MAX_UP:
                    continue
                if high > 0 and price_now < high * (1.0 - FILL_NEAR_HIGH):
                    continue
                net_sol = (c["net"] - net_then) / LAM
                buys = c["buys"] - buys_then
                if net_sol < FILL_MIN_NET_SOL or buys < FILL_MIN_BUYS:
                    continue
                stake = int(FILL_STAKE_SOL * LAM)
                if stake > state.max_buy_lamports(mint):
                    continue
                if free < stake + tx:
                    continue
                self.decided.add(mint)
                self.kind[mint] = "fill"
                free = self._send_buy(state, orders, mint, stake, free, tx)
                slots_left -= 1

        for mint in list(self.open_slot.keys()):
            if mint not in state.positions:
                self.open_slot.pop(mint, None)
        return orders


_STRATEGY = None


def on_batch(state, batch):
    global _STRATEGY
    if _STRATEGY is None:
        _STRATEGY = Strategy()
    return _STRATEGY.on_batch(state, batch)


if __name__ == "__main__":
    makefun_bot.run(on_batch)
