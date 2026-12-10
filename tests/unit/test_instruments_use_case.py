"""`resolve_instruments` with an in-memory store (spec 010, research R2 and R13)."""

import json
import logging
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import pytest

from agentic_investment_research.application.instruments import (
    RunMarker,
    WriteResult,
    resolve_instruments,
)
from agentic_investment_research.domain.instruments import (
    HoldingRef,
    HoldingSource,
    Identity,
    Instrument,
    Link,
    Resolution,
    TransactionSource,
)
from agentic_investment_research.infrastructure.clock import FrozenClock

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)
MARKETS = {"nordnet": {"synthetic copenhagen": "XCSE"}}


def holding(number: int, **changes: Any) -> HoldingSource:
    values: dict[str, Any] = {
        "ref": HoldingRef(snapshot_id=1, row_number=number),
        "broker": "nordnet",
        "account_id": 1,
        "name": "Synthetic Bank A/S",
        "isin": "DK0000000019",
        "ticker": None,
        "market_text": "Synthetic Copenhagen",
        "currency": "DKK",
        "is_current": True,
    }
    return HoldingSource(**{**values, **changes})


@dataclass
class MemoryStore:
    """Keeps what is written, and counts the writes."""

    holdings: tuple[HoldingSource, ...] = ()
    instrument_rows: tuple[Instrument, ...] = ()
    link_rows: tuple[Link, ...] = ()
    marker: RunMarker | None = None
    writes: list[Resolution] = field(default_factory=list)
    fail: bool = False

    def holding_sources(self) -> tuple[HoldingSource, ...]:
        return self.holdings

    def transaction_sources(self) -> tuple[TransactionSource, ...]:
        return ()

    def instruments(self) -> tuple[Instrument, ...]:
        return self.instrument_rows

    def links(self) -> tuple[Link, ...]:
        return self.link_rows

    def benchmarks(self) -> dict[str, Identity]:
        return {}

    def run_marker(self) -> RunMarker | None:
        return self.marker

    def write(self, resolution: Resolution, marker: RunMarker) -> WriteResult:
        if self.fail:
            raise RuntimeError("the database is gone")
        self.writes.append(resolution)
        known = {i.identity: i for i in self.instrument_rows}
        new = [i for i in resolution.instruments if i.identity not in known]
        numbered = tuple(
            replace(i, id=100 + n) if i.id is None else i
            for n, i in enumerate(resolution.instruments)
        )
        links_changed = len(set(resolution.links) - set(self.link_rows)) + len(
            set(self.link_rows) - set(resolution.links)
        )
        self.instrument_rows = numbered
        self.link_rows = resolution.links
        self.marker = marker
        return WriteResult(
            new_ids=tuple(100 + n for n, i in enumerate(new)),
            links_changed=links_changed,
        )


def test_the_first_run_adds_the_instruments_and_links() -> None:
    store = MemoryStore(
        holdings=(
            holding(2),
            holding(3, isin="IE0000000012", market_text="Synthetic Paris"),
            holding(4, isin=None),
        )
    )

    summary = resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)

    assert (summary.in_use, summary.new, summary.completed) == (1, 1, 0)
    assert (summary.unresolved, summary.links_changed, summary.changed) == (2, 3, True)
    assert len(store.writes) == 1
    assert store.marker is not None
    assert store.marker.resolved_at == NOW
    assert len(store.link_rows) == 3


def test_a_second_run_changes_nothing() -> None:
    store = MemoryStore(
        holdings=(holding(2), holding(3, market_text="Synthetic Paris"))
    )
    resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)

    summary = resolve_instruments(store, FrozenClock(LATER), markets=MARKETS)

    assert (summary.new, summary.completed, summary.links_changed) == (0, 0, 0)
    assert summary.changed is False
    assert (summary.in_use, summary.unresolved) == (1, 1)
    assert [i.id for i in store.instrument_rows] == [100]  # the id is kept


def test_only_the_current_snapshot_counts_as_unresolved() -> None:
    # One gap in three monthly snapshots, and a gap in a sold holding's old snapshot.
    old = {"is_current": False}
    store = MemoryStore(
        holdings=(
            holding(2, isin=None),
            holding(2, isin=None, ref=HoldingRef(snapshot_id=0, row_number=2), **old),
            holding(3, isin=None, ref=HoldingRef(snapshot_id=-1, row_number=3), **old),
            holding(4),
        )
    )

    summary = resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)

    assert summary.unresolved == 1
    assert summary.counts["instruments_unresolved"] == 1
    assert len(store.link_rows) == 4  # the old rows are still resolved and linked


def test_nothing_to_resolve_is_a_run_with_zero_counts() -> None:
    summary = resolve_instruments(MemoryStore(), FrozenClock(NOW), markets=MARKETS)

    assert summary.counts == {
        "instruments": 0,
        "instruments_new": 0,
        "instruments_completed": 0,
        "instruments_unresolved": 0,
        "links_changed": 0,
    }
    assert summary.changed is False


def test_the_markets_of_the_enabled_mappings_decide_the_exchange() -> None:
    store = MemoryStore(holdings=(holding(2),))

    resolve_instruments(
        store, FrozenClock(NOW), markets={"nordnet": {"synthetic copenhagen": "XCSE"}}
    )
    first = store.instrument_rows[0].identity
    other = MemoryStore(holdings=(holding(2),))
    resolve_instruments(
        other, FrozenClock(NOW), markets={"nordnet": {"synthetic copenhagen": "XETR"}}
    )

    assert (first.mic, other.instrument_rows[0].identity.mic) == ("XCSE", "XETR")


def test_a_failed_write_is_raised_and_nothing_is_logged_as_resolved(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = MemoryStore(holdings=(holding(2),), fail=True)

    with caplog.at_level(logging.INFO), pytest.raises(RuntimeError):
        resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)

    assert [r.msg for r in caplog.records] == []


def test_the_run_logs_one_event_with_counts_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    planted = [
        holding(
            2, name="Planted Name Ltd", ticker="PLNT", market_text="Planted Market"
        ),
        holding(3, name="Planted Bank", isin="DK0000000019"),
    ]
    store = MemoryStore(holdings=tuple(planted))

    with caplog.at_level(logging.INFO):
        resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)

    (record,) = [r for r in caplog.records if r.msg == "instruments_resolved"]
    counts = {
        name: getattr(record, name)
        for name in (
            "instruments",
            "instruments_new",
            "instruments_completed",
            "instruments_unresolved",
            "links_changed",
        )
    }
    assert counts == {
        "instruments": 1,
        "instruments_new": 1,
        "instruments_completed": 0,
        "instruments_unresolved": 1,
        "links_changed": 2,
    }
    text = json.dumps({k: str(v) for k, v in record.__dict__.items() if k != "args"})
    for value in ("Planted", "PLNT", "DK0000000019", "Synthetic Copenhagen"):
        assert value not in text
