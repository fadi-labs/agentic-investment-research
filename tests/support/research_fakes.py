"""Shared fakes and builders of the research tool tests (spec 026).

In-memory stand-ins for the read ports, the shipped settings, a rig that builds
`ResearchTools` from them, and the list of sensitive values that no result may hold.
Every name, number and text is made up.
"""

import atexit
import json
import shutil
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

from agentic_investment_research.application.market.market_data import (
    MarketDataConfig,
)
from agentic_investment_research.application.research.research_context import (
    ResearchLimits,
)
from agentic_investment_research.application.research.research_reader import (
    CoverageNote,
    EvidenceKind,
    EvidencePage,
    FundamentalGap,
    InstrumentIdentity,
    StoredEvidence,
)
from agentic_investment_research.application.research.research_tools import (
    ResearchTools,
)
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.allowlist import Narrowing
from agentic_investment_research.domain.evidence.filings import (
    Concept,
    EvidenceItem,
    FeedReason,
    FilingsReason,
    Language,
)
from agentic_investment_research.domain.market.market_data import PricePoint
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.settings.loader import load
from tests.paths import ROOT
from tests.support.filings_fakes import FakeFilingsStore
from tests.support.market_data_fakes import (
    FakeCalendars,
    FakePriceHistoryStore,
    FakeStore,
    FakeStructureStore,
)
from tests.support.market_data_harness import CLOSES, NOW

CONFIG = ROOT / "config"
ACCOUNT = {"id": "main", "broker": "nordnet", "type": "regular", "label": "Synthetic"}
ISIN = "DK0000000019"  # a made-up ISIN with a valid check digit
OTHER_ISIN = "US0000000036"
DAY = timedelta(days=1)


@cache
def _shipped() -> Settings:
    """Read the shipped `config/` once, in a copy of the folder that is removed at exit."""
    root = Path(tempfile.mkdtemp(prefix="air-research-"))
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    shutil.copytree(CONFIG, root / "config", ignore=shutil.ignore_patterns("local"))
    return load(
        Settings, root, {"AIR_PORTFOLIO__ACCOUNTS": json.dumps([ACCOUNT])}
    ).settings


def shipped_settings(**edits: Any) -> Settings:
    """The settings of `config/` as shipped, with edits as `area__name=value`."""
    settings = _shipped()
    for path, value in edits.items():
        area, name = path.split("__", 1)
        changed = getattr(settings, area).model_copy(update={name: value})
        settings = settings.model_copy(update={area: changed})
    return settings


def identity(
    instrument_id: int = 1,
    isin: str = ISIN,
    **changes: Any,
) -> InstrumentIdentity:
    values: dict[str, Any] = {
        "instrument_id": instrument_id,
        "isin": isin,
        "name": "Synthetic Bank A/S",
        "ticker": "SYNB",
        "exchange": "XCSE",
        "instrument_type": "stock",
        "sector": "Financials",
        "country": "DK",
        "currency": "DKK",
        "updated_at": NOW - 3 * DAY,
        **changes,
    }
    return InstrumentIdentity(**values)


def evidence_item(
    kind: EvidenceKind,
    instrument_id: int = 1,
    *,
    key: str = "a1",
    title: str = "Synthetic headline",
    text: str | None = "Synthetic text of the item.",
    published_at: datetime | None = NOW - DAY,
    **changes: Any,
) -> EvidenceItem:
    feed = kind != "filing"
    values: dict[str, Any] = {
        "kind": kind,
        "instrument_id": instrument_id,
        "source": "synthetic_source",
        "provider_item_id": key,
        "url": f"https://example.test/{key}",
        "title": title,
        "published_at": published_at,
        "published_reason": None
        if published_at is not None
        else (
            FeedReason.NO_PUBLICATION_TIME if feed else FilingsReason.NO_ACCEPTANCE_TIME
        ),
        "retrieved_at": NOW,
        "content_hash": "c" * 64,
        "text": text,
        "text_reason": None,
        "truncated": False if text is not None else None,
        "original_size": None if text is None else len(text),
        "filing_type": None if feed else "10-K",
        "language": Language.EN if feed else None,
        **changes,
    }
    if text is None and "text_reason" not in changes:
        values["text_reason"] = FilingsReason.TEXT_UNAVAILABLE
    return EvidenceItem(**values)


class FakeResearchReader:
    """A `ResearchReader` in memory. It keeps a count of its calls."""

    def __init__(self, *identities: InstrumentIdentity) -> None:
        self.identities = {each.isin: each for each in identities}
        self.items: dict[tuple[int, str], list[StoredEvidence]] = {}
        self.notes: dict[tuple[int, str], CoverageNote] = {}
        self.gaps: dict[int, dict[Concept, FundamentalGap]] = {}
        self.fail = False
        self.calls = 0
        self._ids = 0

    def add(self, item: EvidenceItem) -> StoredEvidence:
        self._ids += 1
        stored = StoredEvidence(self._ids, item)
        self.items.setdefault((item.instrument_id, item.kind), []).append(stored)
        return stored

    def _check(self) -> None:
        self.calls += 1
        if self.fail:
            raise RuntimeError("the secret text of a failed read")

    def instrument(self, isin: str) -> InstrumentIdentity | None:
        self._check()
        return self.identities.get(isin)

    def evidence(
        self, instrument_id: int, kind: EvidenceKind, since: datetime, limit: int
    ) -> EvidencePage:
        self._check()
        inside = [
            each
            for each in self.items.get((instrument_id, kind), [])
            if each.item.published_at is None or each.item.published_at >= since
        ]
        dated = sorted(
            (e for e in inside if e.item.published_at is not None),
            key=lambda e: (-(e.item.published_at or NOW).timestamp(), e.id),
        )
        undated = sorted(
            (e for e in inside if e.item.published_at is None), key=lambda e: e.id
        )
        return EvidencePage(tuple([*dated, *undated][:limit]), len(inside))

    def coverage(self, instrument_id: int, kind: EvidenceKind) -> CoverageNote:
        self._check()
        return self.notes.get(
            (instrument_id, kind), CoverageNote(None, None, None, None)
        )

    def fundamental_gaps(self, instrument_id: int) -> Mapping[Concept, FundamentalGap]:
        self._check()
        return self.gaps.get(instrument_id, {})


@dataclass
class Rig:
    """`ResearchTools` and the in-memory parts it reads."""

    settings: Settings
    tools: ResearchTools
    reader: FakeResearchReader
    prices: FakeStore
    history: FakePriceHistoryStore
    structure: FakeStructureStore
    filings: FakeFilingsStore
    clock: FrozenClock
    config: MarketDataConfig
    limits: ResearchLimits = field(init=False)

    def __post_init__(self) -> None:
        self.limits = ResearchLimits.from_settings(self.settings)


def build_rig(
    settings: Settings,
    *identities: InstrumentIdentity,
    narrowing: Narrowing | None = None,
    now: datetime = NOW,
) -> Rig:
    reader = FakeResearchReader(*(identities or (identity(),)))
    prices, history = FakeStore(), FakePriceHistoryStore()
    structure, filings = FakeStructureStore(), FakeFilingsStore()
    clock = FrozenClock(now)
    config = MarketDataConfig.from_settings(settings)
    tools = ResearchTools(
        reader=reader,
        bars=prices,
        indicators=history,
        structure=structure,
        fundamentals=filings,
        calendars=FakeCalendars(CLOSES),
        config=config,
        limits=ResearchLimits.from_settings(settings),
        clock=clock,
        narrowing=narrowing or Narrowing(),
    )
    return Rig(
        settings, tools, reader, prices, history, structure, filings, clock, config
    )


def bar(
    as_of: date,
    close: str = "100.50",
    *,
    instrument_id: int = 1,
    source: str = "twelvedata",
    **changes: Any,
) -> PricePoint:
    values: dict[str, Any] = {
        "instrument_id": instrument_id,
        "as_of": as_of,
        "close": Decimal(close),
        "volume": 12345,
        "currency": "DKK",
        "adjusted": False,
        "source": source,
        "retrieved_at": datetime(as_of.year, as_of.month, as_of.day, 22, tzinfo=UTC),
        "published_at": datetime(as_of.year, as_of.month, as_of.day, 16, tzinfo=UTC),
        "high": Decimal(close) + Decimal("1.25"),
        "low": Decimal(close) - Decimal("1.25"),
        **changes,
    }
    return PricePoint(**values)


# Values that must never appear in a tool result (brd/09, "Never sent")
SENSITIVE = {
    "account_number": "SE-9988-7766-5544",
    "account_ref": "ACC-4455-6677-8899",
    "quantity": "7391.25",
    "market_value": "2468013.57",
    "cost_total": "1357924.68",
    "cash": "112233.44",
    "avg_cost": "183.37",
    "realised": "98765.43",
}
SENSITIVE_NAMES = (
    "account_number",
    "account_ref",
    "quantity",
    "market_value",
    "cost_total",
    "cost_basis",
    "cash",
    "avg_cost",
    "realised",
    "transactions",
    "holdings",
)


def all_calls(rig: Rig, isin: str = ISIN, days: int | None = None) -> dict[str, Any]:
    """Call each of the six tools with a valid call, and give the results by name."""
    from agentic_investment_research.application.research_tool_names import TOOL_NAMES

    results: dict[str, Any] = {}
    for name in TOOL_NAMES:
        arguments: dict[str, Any] = {"isin": isin}
        if name not in ("get_technicals", "get_fundamentals_summary"):
            arguments["days"] = days
        results[name] = rig.tools.call(name, arguments)
    return results
