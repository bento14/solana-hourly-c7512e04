"""Hourly Solana paper-trading bot (bars-replay/v1).

hello -> batch -> orders: each bar, rank symbols by EMA trend + momentum,
hold the top names while trend is up, exit on trend break / stop-loss.
Paper replay only: no wallet, no real trading, orders are protocol dicts.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

HIST = {}
PEAK = {}


def ema(vals, span):
    k = 2.0 / (span + 1)
    out = vals[0]
    for v in vals[1:]:
        out = v * k + out * (1 - k)
    return out


def score(closes):
    if len(closes) < 13:
        return None
    fast, slow = ema(closes, 5), ema(closes, 12)
    mom6 = closes[-1] / closes[-7] - 1
    mom24 = closes[-1] / closes[-25] - 1 if len(closes) >= 25 else mom6
    vol = max(abs(closes[i] / closes[i - 1] - 1) for i in range(len(closes) - 6, len(closes)))
    if fast <= slow or mom6 <= 0:
        return None
    return (mom6 * 2 + mom24) / (0.02 + vol)


def on_batch(state, batch):
    for bar in batch["bars"]:
        HIST.setdefault(bar["symbol"], []).append(int(bar["c"]))
    if state.warming_up:
        return []
    scored = [(score(v), s) for s, v in HIST.items()]
    ranked = sorted((x for x in scored if x[0] is not None), reverse=True)
    want = {s for _, s in ranked[:2]}
    orders = []
    for sym, held in list(state.positions.items()):
        closes = HIST.get(sym, [])
        price = closes[-1] if closes else 0
        PEAK[sym] = max(PEAK.get(sym, price), price)
        stop = PEAK[sym] and price < PEAK[sym] * 0.94
        if sym not in want or stop:
            orders.append({"side": "sell", "symbol": sym, "qty": held.qty,
                           "max_slippage_bps": 300})
            PEAK.pop(sym, None)
    room_cash = state.cash
    for sc, sym in ranked[:2]:
        if sym in state.positions or room_cash <= 0:
            continue
        spend = min(room_cash // 2, state.weight_room(sym))
        impact = state.impact_bps(sym, spend) or 0
        if spend > 0 and impact < 150:
            orders.append({"side": "buy", "symbol": sym,
                           "notional_quote_units": spend, "max_slippage_bps": 300})
            room_cash -= spend
    return orders[: state.hello["caps"]["max_orders_per_bar"]]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
