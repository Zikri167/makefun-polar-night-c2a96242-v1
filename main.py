"""Polar Night SOL Hourly Sprint bot (bars-replay/v1).

Three sleeves over seven hourly Solana symbols, decided on each bar's close
and filled by the harness at the next bar's open:

* Dip A/B: buy symbols that fell hard over 24h / 36h once the last hour
  stops falling; take profit, stop out, or leave after a day.
* Trend: only when almost the whole board is up over 18h, buy the
  strongest names; leave on a 4% pullback from the peak close, a hard
  stop, or when the 18h return turns negative.
* Probe: tiny insurance buys late in a quiet window so the minimum
  trade count is met even if no sleeve ever fires.

No new buys from bar 70 on, so a 72-bar final window is not entered at
the very end; exits keep running. Fully deterministic: fixed symbol
order breaks every tie, no clock, no environment, no randomness.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOLS = ["FARTCOIN", "JITOSOL", "POPCAT", "RAY", "SOL", "WETH", "WIF"]
ORDER = {symbol: i for i, symbol in enumerate(SYMBOLS)}
PROBE_PREFERENCE = ["SOL", "WETH", "JITOSOL"]
PROBE_BARS = (42, 54, 64)

SLIPPAGE_BPS = 300
MIN_BUY_QUOTE = 50_000_000  # $50 in micro-USDC
MAX_EXPOSURE = 0.96
SYMBOL_ROOM = 0.245
LAST_BUY_BAR = 69  # no new buys at seq >= 70


class Bot:
    def __init__(self):
        self.closes = {symbol: {} for symbol in SYMBOLS}  # symbol -> seq -> close
        self.meta = {}  # symbol -> {"kind", "entry_seq", "peak"}
        self.last_buy = {}  # symbol -> seq of last buy order
        self.pending_buy = set()
        self.pending_sell = set()
        self.fills = 0

    # -- helpers ---------------------------------------------------------
    def ret(self, symbol, seq, bars):
        """Close-to-close return over `bars` bars ending at `seq`, or None."""
        now = self.closes[symbol].get(seq)
        then = self.closes[symbol].get(seq - bars)
        if now is None or then is None or then == 0:
            return None
        return now / then - 1.0

    def reconcile(self, state):
        """Drop metadata for orders the market refused last bar."""
        for symbol in self.pending_buy:
            if symbol not in state.positions:
                self.meta.pop(symbol, None)
        for symbol in self.pending_sell:
            if symbol not in state.positions:
                self.meta.pop(symbol, None)
        self.pending_buy = set()
        self.pending_sell = set()

    # -- main callback ---------------------------------------------------
    def on_batch(self, state, batch):
        seq = state.seq
        for fill in batch.get("fills", []):
            # Only our own fills count toward the trade minimum; the
            # harness's end-of-window flattening is not a trade we chose.
            if fill.get("status") == "filled" and not str(
                fill.get("client_id", "")
            ).startswith("_"):
                self.fills += 1
        for bar in batch.get("bars", []):
            symbol = bar["symbol"]
            if symbol in self.closes:
                self.closes[symbol][seq] = int(bar["c"])
        self.reconcile(state)

        # Track peak close since entry for everything still held.
        for symbol, holding in state.positions.items():
            close = self.closes[symbol].get(seq)
            meta = self.meta.get(symbol)
            if meta is None:
                self.meta[symbol] = {"kind": "dip", "entry_seq": seq, "peak": close}
            elif close is not None and (meta["peak"] is None or close > meta["peak"]):
                meta["peak"] = close

        if state.warming_up:
            return []

        orders = []
        selling = set()

        # 1. Exits first, in fixed symbol order; always the whole position.
        for symbol in SYMBOLS:
            holding = state.positions.get(symbol)
            if holding is None or holding.qty <= 0:
                continue
            meta = self.meta[symbol]
            close = self.closes[symbol].get(seq)
            value = state.value(symbol, holding.qty)
            pos_ret = value / holding.cost - 1.0 if holding.cost > 0 else 0.0
            age = seq - meta["entry_seq"]
            leave = False
            if meta["kind"] == "dip":
                leave = pos_ret >= 0.06 or pos_ret <= -0.06 or age >= 24
            elif meta["kind"] == "trend":
                peak = meta["peak"]
                pullback = close / peak - 1.0 if close is not None and peak else 0.0
                ret18 = self.ret(symbol, seq, 18)
                leave = pullback <= -0.04 or pos_ret <= -0.06 or (ret18 is not None and ret18 < 0)
            elif meta["kind"] == "probe":
                leave = age >= 2
            if leave:
                selling.add(symbol)
                self.pending_sell.add(symbol)
                orders.append(
                    {
                        "side": "sell",
                        "symbol": symbol,
                        "qty": holding.qty,
                        "max_slippage_bps": SLIPPAGE_BPS,
                    }
                )

        if seq > LAST_BUY_BAR:
            return orders

        equity = state.equity
        exposure_value = sum(
            state.value(symbol, holding.qty)
            for symbol, holding in state.positions.items()
            if symbol not in selling
        )
        planned = 0
        bought = set()
        trend_bought = 0

        def try_buy(symbol, target_frac, kind):
            nonlocal planned, trend_bought
            # Never order a symbol with no bar yet (a guaranteed no_bar
            # rejection), and never size off a non-positive equity.
            if equity <= 0 or self.closes[symbol].get(seq) is None:
                return False
            target = int(target_frac * equity)
            held_value = 0
            if symbol in state.positions:
                held_value = state.value(symbol, state.positions[symbol].qty)
            room = int(SYMBOL_ROOM * equity) - held_value
            exposure_room = int(MAX_EXPOSURE * equity) - exposure_value - planned
            amount = min(target, state.cash - planned, room, exposure_room)
            if amount < MIN_BUY_QUOTE:
                return False
            orders.append(
                {
                    "side": "buy",
                    "symbol": symbol,
                    "notional_quote_units": amount,
                    "max_slippage_bps": SLIPPAGE_BPS,
                }
            )
            planned += amount
            bought.add(symbol)
            if kind == "trend":
                trend_bought += 1
            self.meta[symbol] = {
                "kind": kind,
                "entry_seq": seq,
                "peak": self.closes[symbol].get(seq),
            }
            self.last_buy[symbol] = seq
            self.pending_buy.add(symbol)
            return True

        def dip_candidates(lookback, threshold):
            found = []
            for symbol in SYMBOLS:
                if symbol in state.positions or symbol in selling or symbol in bought:
                    continue
                if seq - self.last_buy.get(symbol, -10**9) < 6:
                    continue
                move = self.ret(symbol, seq, lookback)
                last_hour = self.ret(symbol, seq, 1)
                if move is None or last_hour is None:
                    continue
                if move <= threshold and last_hour >= -0.005:
                    found.append((move, ORDER[symbol], symbol))
            found.sort()
            return [symbol for _, _, symbol in found]

        # 2. Dip sleeve A: 24h washout, biggest position.
        if seq >= 24:
            for symbol in dip_candidates(24, -0.05)[:2]:
                try_buy(symbol, 0.245, "dip")

        # 3. Dip sleeve B: deeper 36h washout, smaller position.
        if seq >= 36:
            for symbol in dip_candidates(36, -0.065)[:2]:
                try_buy(symbol, 0.18, "dip")

        # 4. Trend sleeve: broad 18h strength, buy the leaders.
        if seq >= 18:
            ret18 = {symbol: self.ret(symbol, seq, 18) for symbol in SYMBOLS}
            breadth = sum(1 for value in ret18.values() if value is not None and value > 0)
            if breadth >= 6:
                ranked = sorted(
                    (symbol for symbol in SYMBOLS if ret18[symbol] is not None),
                    key=lambda symbol: (-ret18[symbol], ORDER[symbol]),
                )[:5]
                trend_held = sum(
                    1
                    for symbol in state.positions
                    if symbol not in selling
                    and self.meta.get(symbol, {}).get("kind") == "trend"
                )
                for symbol in ranked:
                    if ret18[symbol] < 0.025:
                        continue
                    if symbol in state.positions or symbol in selling or symbol in bought:
                        continue
                    if trend_held + trend_bought >= 5:
                        break
                    try_buy(symbol, 0.14, "trend")

        # 5. Probe insurance: keep the 8-trade minimum reachable in a
        #    quiet final window without touching an active one.
        if seq in PROBE_BARS and self.fills + len(state.positions) < 8:
            for symbol in PROBE_PREFERENCE:
                if symbol in state.positions or symbol in selling or symbol in bought:
                    continue
                if try_buy(symbol, 0.02, "probe"):
                    break

        return orders


_bot = Bot()
makefun_bars.run(_bot.on_batch)
