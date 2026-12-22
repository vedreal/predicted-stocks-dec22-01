"""Offline self-tests for bot.py and bind.py (no network, no keys)."""

import re

import bind
import bot


def main() -> int:
    weights = sum(w for _, w, _ in bot.BASKET)
    assert abs(weights - 1.0) < 1e-9, weights
    assert len(bot.BASKET) == 14
    assert bot.exposure_for(0.9, 0.01) == 1.30
    assert bot.exposure_for(0.55, 0.0) == 1.05
    assert bot.exposure_for(0.45, -0.002) == 0.85
    assert bot.exposure_for(0.1, -0.015) == 0.40
    plan = bot.plan_orders(100_000.0, 1.30)
    assert len(plan) == 14
    assert abs(sum(n for _, n in plan) - 130_000.0) < 0.01
    defensive = bot.plan_orders(100_000.0, 0.40)
    assert defensive[0][0] == "SPY"
    assert abs(sum(n for _, n in defensive) - 40_000.0) < 0.01
    nonce = bind.bind_nonce("predicted-stocks-race-01", "acct", "agt_x")
    assert re.fullmatch(r"mf1:[a-z2-7]{40}", nonce), nonce
    assert nonce == bind.bind_nonce("predicted-stocks-race-01", "acct", "agt_x")
    print("selftest OK: basket, exposure ladder, plans, bind nonce")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
