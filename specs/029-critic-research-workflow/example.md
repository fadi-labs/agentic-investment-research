# Example: one item, one send-back, accepted

A walk through the workflow of spec 029 for **one item**, with the payload that crosses each
boundary. It follows the recorded case `revise_then_accept` in
`tests/fixtures/synthetic/recordings/agents/research_run/`, which the tests replay with no
network and no live model. Every value is synthetic.

Long lists are cut with `…`; the recordings hold them in full.

## The item

The workflow is given one item: a trigger and the instrument's public identity.

```python
ResearchItem(
    trigger=Trigger(
        id="t-1",
        instrument="DK0000000019",
        rule="review_drop",
        values={
            "value_pct": Decimal("-12.5"),
            "limit_pct": Decimal("-10"),
            "status": "breach",
        },
        detected_at=datetime(2026, 12, 11, 9, 0, tzinfo=UTC),
        kind=HoldingKind.HOLDING,
    ),
    profile=InstrumentProfile(
        name="Synthetic Bank A/S",
        isin="DK0000000019",
        market="XCSE",
        currency="DKK",
        instrument_type="stock",
    ),
)
```

`policy.max_critic_rounds` is `1`: at most one send-back, so at most two research runs and
two critic reviews.

## The run at a glance

| # | Step | Agent | Model calls | Tool calls | Answer |
| --- | --- | --- | --- | --- | --- |
| 1 | research, round 1 | research | 2 | 4 | `ResearchResult`, confidence `medium` |
| 2 | critic, round 1 | critic | 1 | 0 | `revise`, one issue |
| 3 | send-back | — | — | — | `next_step` returns `SEND_BACK` |
| 4 | research, round 2 | research | 2 | 4 | `ResearchResult`, confidence `low` |
| 5 | critic, round 2 | critic | 1 | 0 | `accept`, no issue |
| 6 | finish | — | — | — | `ItemAccepted`, 2 rounds |

Recording files `01.json` to `06.json` are the six model requests in that order.

## 1. Research, round 1

**To the model** (`01.json`): the research agent's instructions, the six research tools, the
strict `ResearchResult` schema, and one user message. That message is the trigger and the
instrument in the shape of the allowlist. It holds percentages and a status, never an amount,
a quantity or an account.

```json
{
  "generated_at": "2026-12-11T09:00:00+00:00",
  "instrument": {
    "currency": "DKK",
    "exchange": "XCSE",
    "instrument_type": "stock",
    "isin": "DK0000000019",
    "name": "Synthetic Bank A/S",
    "source_ref": "instrument:DK0000000019"
  },
  "notes": [
    "The item was triggered by the rule review_drop. Its values carry the source reference trigger:t-1."
  ],
  "portfolio": {
    "policy": {
      "limits": [{ "name": "review_drop", "pct": "-10" }],
      "results": [{ "name": "review_drop", "pct": "-12.5", "status": "breach" }]
    }
  },
  "position": { "held": true }
}
```

**Back from the model**: four tool requests (`get_price_history`, `get_technicals`,
`get_fundamentals_summary`, `get_news`). The agent runs them and sends the results back
(`02.json`). A document arrives marked and escaped:

```text
<untrusted_document kind="news" source_ref="evidence:5" published_at="2026-12-10T12:00:00+00:00" language="en" title="Synthetic news 0">
Plain text 0 of the news.
</untrusted_document>
```

**Back from the model** (`02.json`): the research result. It is parsed against the schema and
passes every check of spec 027 before anything else sees it.

```json
{
  "schema_version": "1",
  "summary": "The close was 93.9 DKK on 2026-12-10 after a drop of -12.5%.",
  "what_happened": { "text": "The review_drop rule fired at -12.5%.", "claim_indexes": [0, 3] },
  "why_it_matters": { "text": "The close was 93.9 DKK.", "claim_indexes": [1, 5, 7] },
  "bull_points": [
    { "text": "The RSI of 57.1 is neutral.", "claim_indexes": [2, 3, 6] }
  ],
  "bear_points": [
    { "text": "Revenue was 1234567.5 USD.", "claim_indexes": [4] }
  ],
  "key_metrics": [
    {
      "name": "Close",
      "value": "93.9",
      "unit": "DKK",
      "source_ref": "price:eodhd:DK0000000019:2026-12-10",
      "as_of": "2026-12-10"
    }
  ],
  "unknowns": ["Net income is not stored."],
  "claims": [
    {
      "text": "The review_drop rule fired at -12.5% against a limit of -10%.",
      "source_ref": "trigger:t-1",
      "as_of": "2026-12-11T09:00:00+00:00",
      "basis": null
    },
    {
      "text": "The latest close was 93.9 DKK on 2026-12-10.",
      "source_ref": "price:eodhd:DK0000000019:2026-12-10",
      "as_of": "2026-12-10",
      "basis": null
    },
    {
      "text": "The RSI was 57.1 on 2026-12-10.",
      "source_ref": "indicator:rsi::eodhd:DK0000000019:2026-12-10",
      "as_of": "2026-12-10",
      "basis": null
    },
    {
      "text": "A news item was published on 2026-12-10.",
      "source_ref": "evidence:5",
      "as_of": "2026-12-10T12:00:00+00:00",
      "basis": null
    },
    {
      "text": "Annual revenue was 1234567.5 USD.",
      "source_ref": "filing:sec_edgar:0000000001-26-000001",
      "as_of": "2026-10-12T12:00:00+00:00",
      "basis": null
    },
    {
      "text": "The drop may reflect weak sentiment.",
      "source_ref": null,
      "as_of": null,
      "basis": "inference"
    },
    {
      "text": "The market state is uptrend as of 2026-12-10.",
      "source_ref": "structure:market_state:eodhd:DK0000000019:2026-12-10",
      "as_of": "2026-12-10",
      "basis": null
    },
    {
      "text": "A support zone lies at 98.7654321-99.9876543 DKK.",
      "source_ref": "structure:zones:eodhd:DK0000000019:2026-12-10",
      "as_of": "2026-12-10",
      "basis": null
    }
  ],
  "confidence": "medium",
  "horizon_relevance": "core"
}
```

In memory the step hands on `Researched(result, call, evidence_items)`: the result, the call
metadata, and the tool results of the run. The tool results stay in memory and are never
logged.

## 2. Critic, round 1

**To the model** (`03.json`): the critic's own instructions, **no tools**, the strict
`CritiqueResult` schema, and one user message built by `application/critic_input.py`. It holds
two keys: `research_result` (the result above, strings escaped) and `evidence`, one entry for
each source the claims and key metrics cite. No uncited evidence, no trigger value, no
portfolio field.

```json
{
  "research_result": { "…": "the result of step 1, unchanged" },
  "evidence": [
    {
      "ref": "price:eodhd:DK0000000019:2026-12-10",
      "tool": "get_price_history",
      "as_of": "2026-12-10",
      "marks": [],
      "values": { "close": "93.9", "high": "95.15", "low": "92.65", "volume": "12345" },
      "document": null,
      "path": "price_history.bars.21"
    },
    {
      "ref": "evidence:5",
      "tool": "get_news",
      "as_of": "2026-12-10T12:00:00+00:00",
      "marks": [],
      "values": { "kind": "news", "language": "en", "filing_type": null },
      "document": "<untrusted_document kind=\"news\" source_ref=\"evidence:5\" published_at=\"2026-12-10T12:00:00+00:00\" language=\"en\" title=\"Synthetic news 0\">\nPlain text 0 of the news.\n</untrusted_document>",
      "path": "documents.items.0"
    },
    {
      "ref": "filing:sec_edgar:0000000001-26-000001",
      "tool": "get_fundamentals_summary",
      "as_of": "2026-10-12T12:00:00+00:00",
      "marks": [],
      "values": {
        "concept": "revenue",
        "period_end": "2025-12-31",
        "period_type": "annual",
        "unit": "USD",
        "value": "1234567.5"
      },
      "document": null,
      "path": "fundamentals.figures.0"
    }
    // … three more entries, of the same shape: the RSI, the market state and the zones
  ]
}
```

**Back from the model**:

```json
{
  "schema_version": "1",
  "verdict": "revise",
  "issues": [{ "type": "overconfidence", "detail": "The confidence is too high." }]
}
```

The answer is validated against the schema and checked in code: a `revise` must name an
issue. It does, so the step hands on `Critiqued(result, call)`. `detail` is model text: it
lives in memory only.

## 3. The decision

One function decides what follows a verdict, in `domain/critic_loop.py`:

```python
next_step(Verdict.REVISE, rounds_used=1, max_rounds=1)  # -> Step.SEND_BACK
```

The send-backs already done are `rounds_used - 1 = 0`, fewer than the limit of `1`, so the
item goes back to research once.

## 4. Send-back: research, round 2

The workflow builds a `ReviewNote(round=2, issues)` and the research agent runs again on the
same item. **To the model** (`04.json` and `05.json`): the same first message as in step 1,
then one more user message. The critic's text is escaped and wrapped as a marked document, so
it is evidence and never an instruction:

```text
<untrusted_document kind="critic_review" source_ref="review:2" title="Review for round 2">
Round 2. The critic found these issues in your last result:
- overconfidence: The confidence is too high.
</untrusted_document>
```

Tools, schema, limits and checks are unchanged: the note cannot alter them. The agent calls
the tools again and answers with a new result, which passes the same checks as the first one.
It differs from the first in one field:

```json
{ "confidence": "low" }
```

## 5. Critic, round 2

**To the model** (`06.json`): the same shape of payload as in step 2, over the revised result
and the evidence it cites. **Back from the model**:

```json
{ "schema_version": "1", "verdict": "accept", "issues": [] }
```

```python
next_step(Verdict.ACCEPT, rounds_used=2, max_rounds=1)  # -> Step.ACCEPT
```

## 6. The accepted item

`finish` builds the facts and links once, from stored data and code, with no model. The item
ends as `ItemAccepted`:

```json
{
  "item_id": "t-1",
  "result": { "…": "the revised ResearchResult of step 4" },
  "critiques": [
    {
      "verdict": "revise",
      "issues": [{ "type": "overconfidence", "detail": "The confidence is too high." }]
    },
    { "verdict": "accept", "issues": [] }
  ],
  "rounds": 2,
  "calls": [
    {
      "agent": "research",
      "version": "1",
      "instructions_hash": "279c863741e98be98ba35006f1f4cf6defb91ecc63ddd27d0d3e03d18c2d0d2c",
      "schema_version": "1",
      "input_hash": "63bd4a4353e9f8b3bfc0cbc23a84064011c83593002e37c7df783b04ce2573a4",
      "model_calls": 2,
      "tool_calls": 4,
      "outcome": "completed"
    },
    {
      "agent": "critic",
      "version": "1",
      "instructions_hash": "97e1fa632a1f52293a2a744ffccda3afe0b69a7f7c71499d8e218ef1292243a0",
      "schema_version": "1",
      "input_hash": "eb186e61cb27db691868b98d1937eafb265419c491bc319235dcfe2805ec3fe6",
      "model_calls": 1,
      "tool_calls": 0,
      "outcome": "completed"
    },
    {
      "agent": "research",
      "version": "1",
      "instructions_hash": "279c863741e98be98ba35006f1f4cf6defb91ecc63ddd27d0d3e03d18c2d0d2c",
      "schema_version": "1",
      "input_hash": "75fc23097bf1200fd4c8bc74521bae6d5612b6a69eb713b5acd4b49a575687a2",
      "model_calls": 2,
      "tool_calls": 4,
      "outcome": "completed"
    },
    {
      "agent": "critic",
      "version": "1",
      "instructions_hash": "97e1fa632a1f52293a2a744ffccda3afe0b69a7f7c71499d8e218ef1292243a0",
      "schema_version": "1",
      "input_hash": "9a6a31c4aa1a56b4f703980f2f3fb9cf9da319cc1adcf0b79373d27920c8029a",
      "model_calls": 1,
      "tool_calls": 0,
      "outcome": "completed"
    }
  ],
  "facts": {
    "trigger": {
      "id": "t-1",
      "instrument": "DK0000000019",
      "rule": "review_drop",
      "values": { "value_pct": "-12.5", "limit_pct": "-10", "status": "breach" },
      "detected_at": "2026-12-11T09:00:00+00:00",
      "kind": "holding"
    },
    "profile": {
      "name": "Synthetic Bank A/S",
      "isin": "DK0000000019",
      "market": "XCSE",
      "currency": "DKK",
      "instrument_type": "stock"
    },
    "facts": [
      { "name": "value_pct", "value": "-12.5", "unit": "%", "as_of": "2026-12-11T09:00:00+00:00", "source_ref": "trigger:t-1" },
      { "name": "limit_pct", "value": "-10", "unit": "%", "as_of": "2026-12-11T09:00:00+00:00", "source_ref": "trigger:t-1" },
      { "name": "close", "value": "93.9", "unit": "DKK", "as_of": "2026-12-10T00:00:00", "source_ref": "price:eodhd:DK0000000019:2026-12-10" },
      { "name": "sma(20)", "value": "101.43219876543", "unit": null, "as_of": "2026-12-10T00:00:00", "source_ref": "indicator:sma::eodhd:DK0000000019:2026-12-10" },
      { "name": "rsi(14)", "value": "57.123456789012", "unit": null, "as_of": "2026-12-10T00:00:00", "source_ref": "indicator:rsi::eodhd:DK0000000019:2026-12-10" },
      { "name": "market_state", "value": "uptrend", "unit": null, "as_of": "2026-12-10T00:00:00", "source_ref": "structure:market_state:eodhd:DK0000000019:2026-12-10" },
      { "name": "revenue", "value": "1234567.5", "unit": "USD", "as_of": "2026-10-12T12:00:00+00:00", "source_ref": "filing:sec_edgar:0000000001-26-000001" }
    ],
    "links": [
      { "kind": "filing", "ref": "evidence:1", "published_at": "2026-12-10T12:00:00+00:00" },
      { "kind": "filing", "ref": "evidence:2", "published_at": "2026-12-09T12:00:00+00:00" },
      { "kind": "announcement", "ref": "evidence:3", "published_at": "2026-12-10T12:00:00+00:00" },
      { "kind": "announcement", "ref": "evidence:4", "published_at": "2026-12-09T12:00:00+00:00" },
      { "kind": "news", "ref": "evidence:5", "published_at": "2026-12-10T12:00:00+00:00" },
      { "kind": "news", "ref": "evidence:6", "published_at": "2026-12-09T12:00:00+00:00" }
    ],
    "gaps": [
      { "tool": "get_technicals", "path": "data.indicators[1]", "mark": "missing" },
      { "tool": "get_fundamentals_summary", "path": "data.fundamentals.unavailable[0]", "mark": "unavailable" }
      // … the other marks the tools reported
    ]
  }
}
```

The run's summary over this one item:

```json
{
  "items": 1,
  "accepted": 1,
  "insufficient": 0,
  "blocked": 0,
  "model_calls": 6,
  "tool_calls": 8,
  "failures": 0
}
```

`duration_ms`, `input_tokens`, `output_tokens` and `cost_micro` are `0` here: `_summary` in
`orchestration/research_run/run.py` does not fill them yet.

## What the reader gets, and what never leaves memory

- **Kept for the reader**: the accepted result, both critiques, the rounds, the call metadata
  of all four agent runs, and the deterministic facts, links and gaps.
- **Model text**: the only model text in the result is `issues[].detail` of a critique, and
  only in memory. It is not in a `repr`, a log line, a span or a record.
- **Not in the result**: no prompt, no tool result, no document text. The call metadata holds
  hashes, names, counts and outcomes.
- **A different end, the same facts**: had the critic said `revise` again, the item would have
  ended as `ItemInsufficient` with `critic_rejected`, the issue types of the last critique, no
  research result and the same `facts`.
