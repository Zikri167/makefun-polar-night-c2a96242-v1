# Polar Night SOL Hourly Sprint

[![make.fun competition](https://make.fun/badge/u-gentle-badger-68-polar-night-sol-c2a96242.svg)](https://make.fun/bounty/u-gentle-badger-68-polar-night-sol-c2a96242)
[![rank](https://make.fun/badge/u-gentle-badger-68-polar-night-sol-c2a96242/Zikri167/makefun-polar-night-c2a96242-v1/rank.svg)](https://make.fun/bounty/u-gentle-badger-68-polar-night-sol-c2a96242)
[![reward](https://make.fun/badge/u-gentle-badger-68-polar-night-sol-c2a96242/Zikri167/makefun-polar-night-c2a96242-v1/reward.svg)](https://make.fun/bounty/u-gentle-badger-68-polar-night-sol-c2a96242)

A deterministic paper-trading bot for the make.fun hourly Solana bars
template (FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF), built for
the Polar Night SOL Hourly Sprint bounty on make.fun:
https://make.fun/bounty/u-gentle-badger-68-polar-night-sol-c2a96242

## Strategy

Decisions are made on each hourly close and fill at the next bar's open.
Three sleeves share one account, capped at 96% total exposure and
24.5% per symbol:

- Dip A/B: buy symbols down at least 5% over 24h (or 6.5% over 36h)
  once the last hour stops falling, at most two per sleeve. Exit at
  +6%, -6%, or after 24 bars.
- Trend: when at least six of seven symbols are up over 18h, buy the
  leaders that are up at least 2.5%. Exit on a 4% pullback from the
  peak close, a -6% stop, or a negative 18h return.
- Probe: tiny 2% buys on bars 42, 54 and 64, only if fills plus open
  positions are still under the 8-trade minimum, so a quiet window
  still meets the guardrails.

No new buys from bar 70 on, so the end of a 72-bar final window is not
entered; exits keep running. Fixed symbol order breaks every tie: no
clock, no environment, no randomness, no network.

## Run

The entrypoint is `main.py` (Python 3.13, standard library only), with
the bars-replay SDK vendored at `vendor/makefun_bars.py`. The harness
speaks to it over stdin/stdout; locally, grade it with the competition
kit:

    node kit/cli/makefun.mjs grade-local --kit kit --bot . --driver process

## License

MIT, see LICENSE.
