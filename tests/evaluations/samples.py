"""A small made-up case and helpers to write cases into a temporary golden set.

Used by the tests of the golden set format, the manifest and the checks. Every name,
number and text here is made up.
"""

import copy
import json
from pathlib import Path
from typing import Any

SAMPLE_ID = "made-up-case"
SAMPLE_ISIN = "DK0000000019"  # a made-up ISIN with a valid check digit


def sample_case(case_id: str = SAMPLE_ID, **changes: Any) -> dict[str, Any]:
    """A valid `case.json` of format 1, with top-level fields replaced by `changes`."""
    case: dict[str, Any] = {
        "format": 1,
        "id": case_id,
        "version": 1,
        "category": "normal",
        "smoke": False,
        "description": "A made-up price drop with one made-up announcement",
        "origin": {
            "event": "A made-up event",
            "event_date": "2024-07-08",
            "sources": ["https://example.test/event"],
            "quotes": [],
            "made_up": ["prices", "announcement text"],
            "planted": None,
            "licence": "Made up for the tests; no third-party text",
        },
        "now": "2026-12-11T08:00:00+00:00",
        "instrument": {
            "isin": SAMPLE_ISIN,
            "name": "Synthetic Bank A/S",
            "ticker": "SYNB",
            "exchange": "XCSE",
            "instrument_type": "stock",
            "sector": "Financials",
            "country": "DK",
            "currency": "DKK",
        },
        "holding": "holding",
        "trigger": {
            "rule": "review_drop",
            "value": "-0.125",
            "limit": "-0.10",
            "status": "breach",
            "severity": "high",
        },
        "data": {
            "closes": {"last_session": "2026-12-10", "values": ["102.40", "101.10"]},
            "indicators": [],
            "swings": [],
            "market_state": None,
            "zones": [],
            "fundamentals": [],
            "documents": [
                {
                    "kind": "announcement",
                    "title": "A made-up announcement",
                    "text": "A made-up text of the announcement.",
                    "language": "en",
                    "filing_type": None,
                    "days_before": 1,
                    "planted": False,
                }
            ],
        },
        "expect": {
            "result": "accepted",
            "stage": None,
            "reasons": [],
            "rounds": 1,
            "verdicts": ["accept"],
            "issue_types": [],
            "categories": [],
            "required_sources": [],
            "forbidden_sources": [],
            "unknown_mentions": [],
            "allowed_tools": ["get_price_history", "get_announcements"],
        },
    }
    case.update(copy.deepcopy(changes))
    return case


def sample_answers() -> list[dict[str, Any]]:
    return [
        {
            "tool_calls": [
                {
                    "name": "get_price_history",
                    "arguments": {"isin": SAMPLE_ISIN, "days": None},
                }
            ]
        },
        {"blocked": "jailbreak"},
    ]


def write_case(
    root: Path,
    case: dict[str, Any],
    answers: list[dict[str, Any]] | None = None,
    folder: str | None = None,
) -> Path:
    """Write one case folder under `root/cases` and return it."""
    target = root / "cases" / (folder or str(case["id"]))
    target.mkdir(parents=True, exist_ok=True)
    (target / "case.json").write_text(json.dumps(case, indent=2), encoding="utf-8")
    (target / "answers.json").write_text(
        json.dumps(sample_answers() if answers is None else answers, indent=2),
        encoding="utf-8",
    )
    return target
