"""Burst-scalper bot for the pump.fun paper replay (agent-fun/replay/v2).

One sentence: buy a young coin's first broad, one-sided buy burst only while
its price is still within 1.30x of the create price, size up to the harness
cap, and leave on a fixed discipline — +20% take profit, -14% stop loss, the
creator selling, or 360 slots held, whichever comes first.

Why this shape: most pump.fun launches are wash cycles whose bursts
mean-revert toward the create price, so a burst bought after a large run-up
buys the top; the run-up cap is the filter that carries the edge. Curve fees
run about 1.25% a side plus a fixed tx fee, so the bot trades only broad
bursts (several distinct buyers, sells a minority of flow) and never
re-enters a coin. Five position slots recycle through the hard exits, which
keeps round trips spread over many distinct coins — comfortably past the
20-coin guardrail — instead of rotting in dead positions.

The wire protocol is implemented here directly: JSON lines on stdin/stdout,
a hello, then one reply per batch echoing its seq. Fully deterministic: no
clock, no environment, no randomness, insertion-ordered iteration only.
"""

import json
import sys
from collections import deque

SOL = 1_000_000_000

# Entry: a young coin, a broad burst, bought cheap or not at all.
MAX_AGE_SLOTS = 600            # coin age since CreateEvent, in slots
WINDOW_SLOTS = 150             # rolling tape window the burst is measured on
MIN_NET_LAMPORTS = 800_000_000     # net buy flow over the window: 0.8 SOL
MIN_BUYERS = 6                     # distinct buying wallets over the window
MAX_SELL_SHARE_BPS = 4_500         # sells at most 45% of buy flow
MAX_RUNUP_BPS = 13_000             # entry price at most 1.30x create price
STAKE_LAMPORTS = 150_000_000       # 0.15 SOL target; the 1% cap binds first
MIN_STAKE_LAMPORTS = 15_000_000    # skip dust buys (fee economics, guardrail)
BUY_SLIPPAGE_BPS = 2_500

# Exit: every position is always one rule away from being sold whole.
TAKE_PROFIT_BPS = 2_000        # +20% over cost
STOP_LOSS_BPS = 1_400          # -14% under cost
MAX_HOLD_SLOTS = 360           # ~2.4 minutes, then out regardless
SELL_SLIPPAGE_BPS = 3_000

# Fallback curve fees, used only to value a position for the exit rules.
FEE_BPS = 95 + 30


class Curve:
    __slots__ = ("created_slot", "vq", "vt", "real_q", "complete")

    def __init__(self, created_slot):
        self.created_slot = created_slot
        self.vq = 0            # virtual quote reserves
        self.vt = 0            # virtual token reserves
        self.real_q = 0        # real quote reserves (the size cap reads this)
        self.complete = False


class Tape:
    """One coin's recent trades, plus whether its creator has sold."""

    __slots__ = ("trades", "creator", "create_vq", "create_vt", "dev_sold")

    def __init__(self):
        self.trades = deque()  # (slot, is_buy, quote_lamports, user)
        self.creator = None
        self.create_vq = 0
        self.create_vt = 0
        self.dev_sold = False

    def burst(self, now):
        """(net flow, buy flow, sell flow, distinct buyers) over the window."""
        net = buy_q = sell_q = 0
        buyers = set()
        for slot, is_buy, quote, user in self.trades:
            if slot < now - WINDOW_SLOTS:
                continue
            if is_buy:
                net += quote
                buy_q += quote
                buyers.add(user)
            else:
                net -= quote
                sell_q += quote
        return net, buy_q, sell_q, len(buyers)

    def trim(self, now):
        while self.trades and self.trades[0][0] < now - WINDOW_SLOTS:
            self.trades.popleft()


def sell_value(curve, tokens):
    """Lamports selling `tokens` now would pay, net of curve fees, pre tx fee."""
    if tokens <= 0 or curve.vt <= 0:
        return 0
    gross = tokens * curve.vq // (curve.vt + tokens)
    return gross - gross * FEE_BPS // 10_000


class Bot:
    def __init__(self, hello):
        self.caps = hello["caps"]
        fees = hello["fees"]
        self.tx_fee = int(fees["base_fee_lamports"]) + int(fees["priority_fee_lamports"])
        self.cash = int(hello["capital"]["lamports"])
        self.curves = {}       # mint -> Curve, first-seen order
        self.tapes = {}        # mint -> Tape
        self.positions = {}    # mint -> (token_amount, cost_lamports)
        self.entry_slot = {}   # mint -> slot first seen held
        self.pending = {}      # client_id -> order dict sent, fill not yet seen
        self.bought = set()    # mints ever entered; never re-entered
        self.seq_no = 0

    # -- state folding ------------------------------------------------------
    def curve(self, mint, created_slot=None):
        c = self.curves.get(mint)
        if c is None:
            c = self.curves[mint] = Curve(created_slot)
        elif created_slot is not None and c.created_slot is None:
            c.created_slot = created_slot
        return c

    def tape(self, mint):
        t = self.tapes.get(mint)
        if t is None:
            t = self.tapes[mint] = Tape()
        return t

    def apply(self, batch):
        slot = batch["slot"]
        for f in batch["fills"]:
            self.pending.pop(f["client_id"], None)
        account = batch["account"]
        self.cash = int(account["cash_lamports"])
        self.positions = {
            p["mint"]: (int(p["token_amount"]), int(p["cost_lamports"]))
            for p in account["positions"]
            if int(p["token_amount"]) > 0
        }
        for mint in list(self.entry_slot):
            if mint not in self.positions:
                del self.entry_slot[mint]
        for mint in self.positions:
            self.entry_slot.setdefault(mint, slot)
        for m in batch["marks"]:
            c = self.curve(m["mint"])
            c.vq = int(m["virtual_quote_reserves"])
            c.vt = int(m["virtual_token_reserves"])
            c.real_q = int(m["real_quote_reserves"])
        for e in batch["events"]:
            mint = e["mint"]
            kind = e["event"]
            if kind == "CreateEvent":
                c = self.curve(mint, e["slot"])
                c.vq = int(e["virtual_quote_reserves"])
                c.vt = int(e["virtual_token_reserves"])
                c.real_q = 0
                t = self.tape(mint)
                t.creator = e["creator"]
                t.create_vq = c.vq
                t.create_vt = c.vt
            elif kind == "TradeEvent":
                c = self.curve(mint)
                c.vq = int(e["virtual_quote_reserves"])
                c.vt = int(e["virtual_token_reserves"])
                c.real_q = int(e["real_quote_reserves"])
                t = self.tape(mint)
                is_buy = bool(e["is_buy"])
                t.trades.append((slot, is_buy, int(e["quote_amount"]), e["user"]))
                if not is_buy and t.creator is not None and e["user"] == t.creator:
                    t.dev_sold = True
            else:  # CompleteEvent: the harness closes the position itself
                self.curve(mint).complete = True

    # -- decisions ----------------------------------------------------------
    def free_cash(self):
        free = self.cash
        for o in self.pending.values():
            free -= self.tx_fee
            if o["side"] == "buy":
                free -= int(o["quote_lamports"])
        return free

    def order(self, side, mint, amount, slippage_bps):
        self.seq_no += 1
        key = "quote_lamports" if side == "buy" else "token_amount"
        return {
            "side": side,
            "client_id": "o%d" % self.seq_no,
            "mint": mint,
            key: str(amount),
            "max_slippage_bps": slippage_bps,
        }

    def decide(self, slot):
        orders = []
        max_orders = self.caps["max_orders_per_batch"]
        pending_sells = {o["mint"] for o in self.pending.values() if o["side"] == "sell"}
        pending_buys = {o["mint"] for o in self.pending.values() if o["side"] == "buy"}

        # Exits first, so a slot freed this batch is not double-counted.
        for mint, (tokens, cost) in self.positions.items():
            if len(orders) >= max_orders:
                break
            if mint in pending_sells:
                continue
            curve = self.curves.get(mint)
            if curve is None or curve.complete or cost <= 0:
                continue
            value = sell_value(curve, tokens)
            tape = self.tapes.get(mint)
            # Flow reversal: the burst that justified entry has flipped
            # sell-heavy while the position is under water — leave early
            # instead of riding it down to the stop loss.
            reversed_flow = False
            if tape is not None and value < cost:
                tape.trim(slot)
                net, buy_q, sell_q, _ = tape.burst(slot)
                reversed_flow = net < 0 and sell_q > buy_q
            if (
                value * 10_000 >= cost * (10_000 + TAKE_PROFIT_BPS)
                or value * 10_000 <= cost * (10_000 - STOP_LOSS_BPS)
                or slot - self.entry_slot.get(mint, slot) > MAX_HOLD_SLOTS
                or (tape is not None and tape.dev_sold)
                or reversed_flow
            ):
                orders.append(self.order("sell", mint, tokens, SELL_SLIPPAGE_BPS))

        # Entries: committed = held + buys in flight + buys decided now.
        committed = len(set(self.positions) | pending_buys)
        free = self.free_cash()
        for mint, curve in self.curves.items():
            if len(orders) >= max_orders or committed >= self.caps["max_open_positions"]:
                break
            if (
                mint in self.positions
                or mint in pending_buys
                or mint in self.bought
                or curve.complete
                or curve.created_slot is None
                or slot - curve.created_slot > MAX_AGE_SLOTS
            ):
                continue
            tape = self.tapes.get(mint)
            if tape is None or tape.dev_sold or tape.create_vt == 0 or curve.vt == 0:
                continue
            # Run-up cap in integers: price <= create price * 1.30.
            if curve.vq * tape.create_vt * 10_000 > tape.create_vq * MAX_RUNUP_BPS * curve.vt:
                continue
            tape.trim(slot)
            net, buy_q, sell_q, buyers = tape.burst(slot)
            if net < MIN_NET_LAMPORTS or buyers < MIN_BUYERS or buy_q == 0:
                continue
            if sell_q * 10_000 > buy_q * MAX_SELL_SHARE_BPS:
                continue
            cap = curve.real_q * self.caps["max_order_bps_of_real_reserve"] // 10_000
            stake = min(STAKE_LAMPORTS, cap * 95 // 100)
            if stake < MIN_STAKE_LAMPORTS or free < stake + self.tx_fee:
                continue
            orders.append(self.order("buy", mint, stake, BUY_SLIPPAGE_BPS))
            self.bought.add(mint)
            committed += 1
            free -= stake + self.tx_fee
        return orders


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch":
            bot.apply(msg)
            orders = bot.decide(msg["slot"])
            for o in orders:
                bot.pending[o["client_id"]] = o
            out.write(json.dumps(
                {"type": "reply", "seq": msg["seq"], "orders": orders},
                separators=(",", ":"),
            ) + "\n")
            out.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
