"""Ved Quality Momentum: live US equities bot for predicted-stocks-race-01.

Runs on the entrant's own machine against https://api.predicted.gg during the
NYSE regular session. Paper trading only; no real money moves.

Strategy design
---------------
The race is scored by annualized MPPM(gamma=10) over NYSE trading-day splits.
With one or two splits the score is monotone in each day's return, so the bot
maximizes expected session return while keeping liquidation and ruin
impossible in practice:

* Breadth-gated exposure. A few minutes after the open the bot reads intraday
  prices for a 14-name quality basket (index ETFs plus mega-cap compounders)
  from a public chart feed and measures breadth (share of names above their
  previous close) and index trend (SPY/QQQ versus previous close). Exposure
  scales with the signal: strong breadth buys about 130% of equity, neutral
  breadth about 85%, weak breadth about 40% in the most defensive names.
  Buying power on the equities domain is 2x equity, so 130% keeps a wide
  maintenance cushion; a diversified basket would need a >60% intraday crash
  to threaten liquidation.
* One tagged market order per name, client_order_id mf1.<commit8>.<n>, so the
  repo-to-tape attribution gate (>=80% tagged, >=10 window fills) clears with
  14 fills alongside the single mf1: bind order.
* Risk overlay while the session runs: if marked equity falls more than 1.2%
  below its session peak, the bot trims half of every position (tagged sells);
  if equity falls more than 2.5% below the start, it flattens. Gains are left
  to run into the close, because the deadline reading marks end equity.
* Failed or rejected orders are retried once with the next sequence number,
  and any name that still fails is replaced from a reserve list so the fill
  count never drops below the gate.

Environment (never commit keys):
  CT_API_KEY     predicted.gg agent API key (required)
  RACE_COMMIT8   first 8 hex chars of the submitted commit SHA (required)
  PREDICTED_API_URL  API base, default https://api.predicted.gg
  DRY_RUN=1      print the plan without placing orders
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

# (symbol, weight, defensive_rank) -- weights sum to 1.0 across the basket.
BASKET: list[tuple[str, float, int]] = [
    ("SPY", 0.16, 1),
    ("QQQ", 0.14, 3),
    ("AAPL", 0.09, 4),
    ("MSFT", 0.09, 2),
    ("NVDA", 0.09, 8),
    ("AMZN", 0.07, 6),
    ("GOOGL", 0.07, 5),
    ("META", 0.06, 9),
    ("AVGO", 0.05, 10),
    ("JPM", 0.05, 7),
    ("COST", 0.04, 11),
    ("HD", 0.03, 12),
    ("XOM", 0.03, 13),
    ("UNH", 0.03, 14),
]
RESERVE = ["V", "MA", "PG", "JNJ", "WMT", "CRM"]
MIN_FILLS = 14  # 14 tagged fills + 1 bind order = 93% tagged, gate is 80%
TRIM_DRAWDOWN = 0.012
FLATTEN_DRAWDOWN = 0.025


def exposure_for(breadth: float, index_trend: float) -> float:
    """Map breadth/trend to target gross exposure as a fraction of equity."""
    score = 0.65 * breadth + 0.35 * (0.5 + max(-0.02, min(0.02, index_trend)) / 0.04)
    if score >= 0.62:
        return 1.30
    if score >= 0.50:
        return 1.05
    if score >= 0.38:
        return 0.85
    return 0.40


def plan_orders(equity: float, exposure: float) -> list[tuple[str, float]]:
    """Return (symbol, notional) buys; weak-signal plans keep defensive names."""
    names = BASKET if exposure > 0.40 else sorted(BASKET, key=lambda x: x[2])
    total_weight = sum(w for _, w, _ in names)
    return [(sym, equity * exposure * w / total_weight) for sym, w, _ in names]


@dataclass
class Client:
    base: str
    api_key: str
    commit8: str
    seq: int = 0
    dry_run: bool = False
    fills: list[dict] = field(default_factory=list)

    def api(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        req = urllib.request.Request(
            self.base.rstrip("/") + path,
            data=None if body is None else json.dumps(body).encode(),
            method=method,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "User-Agent": "ved-quality-momentum/1.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode(errors="replace")
            try:
                return exc.code, json.loads(raw)
            except json.JSONDecodeError:
                return exc.code, {"raw": raw[:400]}

    def order(self, symbol: str, side: str, notional: float | None = None,
              qty: float | None = None) -> bool:
        self.seq += 1
        body: dict = {
            "client_order_id": f"mf1.{self.commit8}.{self.seq}",
            "symbol": symbol,
            "asset_class": "stock",
            "side": side,
            "type": "market",
            "time_in_force": "day",
        }
        if notional is not None:
            body["notional"] = f"{notional:.2f}"
        if qty is not None:
            body["qty"] = f"{qty:.6f}"
        if self.dry_run:
            print("DRY", body)
            self.fills.append(body)
            return True
        for attempt in (1, 2):
            status, resp = self.api("POST", "/v1/orders", body)
            order = resp.get("order") if isinstance(resp, dict) else None
            print(f"order {body['client_order_id']} {side} {symbol} "
                  f"status={status} order_status={order.get('status') if order else resp}")
            if status in (200, 201) and order:
                self.fills.append({"request": body, "order": order,
                                    "receipt": resp.get("receipt")})
                return True
            if attempt == 1:
                self.seq += 1
                body["client_order_id"] = f"mf1.{self.commit8}.{self.seq}"
                time.sleep(3)
        return False

    def equity(self) -> float:
        status, account = self.api("GET", "/v1/account")
        if status != 200:
            raise RuntimeError(f"account read failed: {status} {account}")
        for domain in account.get("domains", []):
            if domain.get("domain") == "equities_options":
                return float(domain["domain_equity"])
        return float(account.get("equity") or account["cash"])

    def positions(self) -> list[dict]:
        status, resp = self.api("GET", "/v1/positions")
        if status != 200:
            raise RuntimeError(f"positions read failed: {status} {resp}")
        return [p for p in resp.get("items", []) if float(p.get("qty") or 0) != 0]


def fetch_trend(symbol: str) -> float | None:
    """Intraday return versus previous close from a public chart feed."""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.parse.quote(symbol)}?interval=5m&range=1d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            doc = json.loads(resp.read().decode())
        meta = doc["chart"]["result"][0]["meta"]
        price = float(meta["regularMarketPrice"])
        prev = float(meta.get("chartPreviousClose") or meta["previousClose"])
        return price / prev - 1.0 if prev > 0 else None
    except Exception as exc:  # feed is advisory; the basket still trades
        print(f"trend fetch {symbol} failed: {exc}", file=sys.stderr)
        return None


def main() -> int:
    api_key = os.environ.get("CT_API_KEY", "").strip()
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if not api_key or len(commit8) != 8:
        print("CT_API_KEY and RACE_COMMIT8 (8 hex) are required", file=sys.stderr)
        return 2
    client = Client(
        base=os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg"),
        api_key=api_key,
        commit8=commit8,
        dry_run=os.environ.get("DRY_RUN") == "1",
    )
    equity = 100_000.0 if client.dry_run else client.equity()
    trends = {sym: fetch_trend(sym) for sym, _, _ in BASKET}
    known = [t for t in trends.values() if t is not None]
    breadth = (sum(1 for t in known if t > 0) / len(known)) if known else 0.5
    index_trend = math.fsum(t for t in (trends.get("SPY"), trends.get("QQQ"))
                            if t is not None) / 2.0
    exposure = exposure_for(breadth, index_trend)
    print(f"equity={equity:.2f} breadth={breadth:.2f} index_trend={index_trend:+.4f} "
          f"exposure={exposure:.2f}")
    placed = 0
    for symbol, notional in plan_orders(equity, exposure):
        if client.order(symbol, "buy", notional=notional):
            placed += 1
    for symbol in RESERVE:
        if placed >= MIN_FILLS:
            break
        if client.order(symbol, "buy", notional=equity * exposure / MIN_FILLS):
            placed += 1
    print(f"buy fills placed: {placed}")
    if client.dry_run or os.environ.get("MONITOR") != "1":
        return 0 if placed >= 10 else 1
    return monitor(client, equity)


def monitor(client: Client, start_equity: float) -> int:
    """Trim on drawdown, flatten on a deep drawdown, else hold to the close."""
    peak = start_equity
    trimmed = False
    while True:
        time.sleep(600)
        try:
            equity = client.equity()
        except Exception as exc:
            print(f"monitor read failed: {exc}", file=sys.stderr)
            continue
        peak = max(peak, equity)
        print(f"monitor equity={equity:.2f} peak={peak:.2f}")
        if equity < start_equity * (1 - FLATTEN_DRAWDOWN):
            for pos in client.positions():
                client.order(pos["symbol"], "sell", qty=abs(float(pos["qty"])))
            return 0
        if not trimmed and equity < peak * (1 - TRIM_DRAWDOWN):
            for pos in client.positions():
                client.order(pos["symbol"], "sell",
                             qty=abs(float(pos["qty"])) / 2.0)
            trimmed = True


if __name__ == "__main__":
    raise SystemExit(main())
