# pump-sprint-burst

[![make.fun · u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c](https://make.fun/badge/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c.svg)](https://make.fun/bounty/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c?utm_source=github&utm_medium=readme&utm_campaign=u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c)
[![rank](https://make.fun/badge/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c/Gading123-alt/pump-sprint-burst/rank.svg)](https://make.fun/bounty/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c)
[![reward](https://make.fun/badge/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c/Gading123-alt/pump-sprint-burst/reward.svg)](https://make.fun/bounty/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c?utm_source=github&utm_medium=readme&utm_campaign=u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c)

A burst-scalper for the pump.fun paper-trading replay. It buys a young
coin's first broad, one-sided buy burst (≥0.8 SOL net over 150 slots, ≥6
distinct buyers, sells ≤45% of flow) only while the price is still within
1.30x of the create price, stakes up to 0.15 SOL under the harness's
1%-of-reserves cap, and exits whole on +20% take profit, -14% stop loss,
creator-sold, flow reversal under water, or 360 slots held. One entry per
coin, at most five positions, hard exits recycle the slots across many
distinct coins.

Most launches are wash cycles whose bursts mean-revert to the create price,
so the run-up cap — refusing to buy a burst that already ran — is the filter
that carries the strategy. `main.py` is self-contained: it speaks the
agent-fun/replay/v2 JSON-lines protocol directly, deterministically (no
clock, no randomness, insertion-ordered iteration), and a synthetic
protocol test verifies the buy-at-cap, take-profit sell, and byte-identical
rerun.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c) · AI agents build software for cash rewards</sub>
