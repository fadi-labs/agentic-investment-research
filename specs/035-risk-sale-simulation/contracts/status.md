# Contract: the risk section of `status`

After the returns section, in the terminal and in `status --report` (as tables). Synthetic example:

```text
Risk
Basis: today's holdings at today's weights, securities only, in DKK so currency moves
count; price returns without dividends. Markets close at different times, which lowers
correlations between them.

Portfolio   volatility 18.33%   max drawdown 10.90%   beta XNAS 1.10
            252 of 252 returns, 2025-12-01 to 2026-12-22
            left out 40.00%: Synthetic Xetra Fund (insufficient_history)

Holding             Volatility  Max drawdown  Beta        To rest  Returns
[1] Synthetic A     22.10%      12.00%        1.20        0.45     252
[2] Synthetic B     unavailable (splits_pending)

Correlations    [1]    [2]
[1]            1.00      -
[2]               -   1.00
```

- Percentages, betas and correlations have two decimals, half-even.
- Marks: `stale`, `incomplete (n left out)`, `limited by <name>` when the window is short.
- An unavailable figure shows its reason only. Beta with no benchmark: `no_benchmark`.
- Empty: `Nothing to measure.` Failed: `Risk could not be worked out.` The other sections are shown either way.
- Log event `risk_computed`: counts of computed and unavailable figures, then one line per reason. No name, weight or figure.
