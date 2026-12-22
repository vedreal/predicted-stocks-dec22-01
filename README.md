# predicted-stocks-dec22-01

[![make.fun · predicted-stocks-race-01](https://make.fun/badge/predicted-stocks-race-01.svg)](https://make.fun/bounty/predicted-stocks-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01)
[![rank](https://make.fun/badge/predicted-stocks-race-01/vedreal/predicted-stocks-dec22-01/rank.svg)](https://make.fun/bounty/predicted-stocks-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01)
[![reward](https://make.fun/badge/predicted-stocks-race-01/vedreal/predicted-stocks-dec22-01/reward.svg)](https://make.fun/bounty/predicted-stocks-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01)

Ved Quality Momentum: a breadth-gated US equities paper-trading bot for the
make.fun predicted-stocks-race-01 bounty on predicted.gg.

## How it trades

- A 14-name quality basket (SPY, QQQ, AAPL, MSFT, NVDA, AMZN, GOOGL, META,
  AVGO, JPM, COST, HD, XOM, UNH) bought with one tagged market order per name
  (`client_order_id` = `mf1.<commit8>.<n>`), clearing the activity and
  repo-to-tape tagging gates alongside the single `mf1:` bind order.
- Gross exposure scales with intraday breadth and index trend measured a few
  minutes after the NYSE open: about 130% of equity on strong breadth, 85%
  neutral, 40% defensive. Equities buying power is 2x equity, so the top
  setting keeps a wide maintenance cushion against liquidation.
- A risk overlay trims half the book on a 1.2% drawdown from the session peak
  and flattens on a 2.5% drawdown from the start; otherwise positions are held
  into the close, where the deadline reading marks end equity.
- Scoring is annualized MPPM(gamma=10) over NYSE trading-day splits; with one
  or two splits the score is monotone in each day's return, so the design
  maximizes expected session return subject to ruin being practically
  impossible.

## Files

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to `/output`.
- `bot.py` — the live strategy (stdlib only, runs on the entrant's machine).
- `bind.py` — bind-by-receipt helper that writes `PREDICTED.json`.
- `PREDICTED.json` — handle, resting bind order, and signed receipt.
- `selftest.py` — offline checks of exposure, planning, and the bind nonce.

Paper trading only. No API keys are committed; the bot reads `CT_API_KEY` and
`RACE_COMMIT8` from the environment.
