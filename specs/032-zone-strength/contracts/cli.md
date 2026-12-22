# Contract: zones in `status`

Changes the zone lines of `specs/021-market-structure-levels/contracts/cli.md`. Everything else there stays, including `import`'s output. Values below are synthetic.

## Terminal

```text
        support     100.00 – 101.00  4 touches  strong
        support     90.00 – 91.00  5 touches  strong  broken 2026-05-06
        resistance  130.00 – 131.00  3 touches  not strong: too few separate touches since the break  broken 2026-10-14
        resistance  140.00 – 142.00  3 touches  not strong: too old, weak reaction
```

## `status --report`

The same words in the zone's cell, with no new column:

```text
100.00 – 101.00 (4 touches, strong)
130.00 – 131.00 (3 touches, not strong: too few separate touches since the break, broken 2026-10-14)
```

## Words

| Reason | Shown as |
| --- | --- |
| `too_few_touches`, no break | `too few separate touches` |
| `too_few_touches`, after a break | `too few separate touches since the break` |
| `too_old` | `too old` |
| `rejection_unknown` | `reaction not yet known` |
| `weak_rejection` | `weak reaction` |

- Several reasons are separated by commas, in the order of REQ-007.
- `broken <date>` is the last break and comes last, also for a strong zone.
- `N touches` counts all touches of the zone, as before. It can be higher than the number of separate touches the reason is about, so the reason always says `separate`: 4 touches at sessions 20, 24, 28 and 32 are only 2 separate ones.
- Rejection values are stored but not shown.
- A zone without an assessment shows `strong` or nothing, as before (research R7).

## The line that explains the terms

It keeps what spec 021 says about support, resistance and touches, and replaces the sentence on strong zones with:

> A strong zone was touched several separate times since the price last closed through it, at least once recently, and the price moved clearly away.

It still ends by saying that this describes past prices and predicts nothing.

## `get_technicals`

`zones.items[]` keeps exactly `bottom`, `top`, `role`, `strength`, `confirmed` and `touches`. `parameters` lists the five new settings by their field names.
