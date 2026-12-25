# Contract: workflow step, spans and report

## Workflow

`decide` sends an accept to `assess`. `assess` reads the context, runs the assessor once, calls `decide_category` and sends the end to `finish`. Every failure is a typed end with stage `assessor`, or `workflow_failed` with step `assessor`; only `budget_reached` affects later items. The run takes the assessor and the context reader from the composition.

## Spans and log fields

- Span `assessor` under `item`, with `outcome`, `reason` and `category`; agent and tool spans under it.
- `agent` gains `portfolio_assessor`; `category` is new, with a fixed list. brd/08's field table, `config/logging.yaml` and settings version 26 change together.

## Report

`interfaces/cli/render/item_report.py`: `item_report_lines(item, disclaimer) -> list[str]`. It writes no file and captures no output.

Sections, in order, for an assessed item: instrument; category and reasons (with the proposed one if it differs; the stale-data reason names each value and its date), the caps that blocked the proposal with their figures, and notes; what happened; case for; case against; instrument view; portfolio fit; policy results; unknowns; invalidation conditions; sources with as-of; disclaimer.

Insufficient: instrument; "Insufficient evidence"; reasons and gaps; facts; source links; disclaimer.

Blocked: instrument; "Blocked by safety filter"; guardrail categories; facts; source links; disclaimer.

All model and retrieved text is made plain (control characters removed, markup escaped) before it is put in a line.
