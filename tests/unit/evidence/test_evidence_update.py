"""The evidence part of the update step: who is asked, in which order, and what one
failing kind leaves standing (spec 037). Instruments and names are made up."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from agentic_investment_research.application.evidence.evidence_update import (
    EvidenceKind,
    EvidenceSummary,
    evidence_instruments,
    update_evidence,
)
from agentic_investment_research.application.evidence.feeds import AnnouncementsResult
from agentic_investment_research.application.market.market_data import TargetInput
from agentic_investment_research.infrastructure.telemetry.logs import error_fields

NOW = datetime(2026, 12, 24, 8, tzinfo=UTC)


def target(
    number: int,
    *,
    held: bool = False,
    watched: bool = False,
    benchmark: bool = False,
) -> TargetInput:
    return TargetInput(
        instrument_id=number,
        isin=f"US00000000{number:02}",
        mic="XNAS",
        currency="USD",
        name=f"Synthetic {number} Inc",
        ticker=f"SYN{number}",
        held=held,
        benchmark_markets=("us",) if benchmark else (),
        on_watchlist=watched,
        current_as_of=None,
    )


TARGETS = (
    target(1, watched=True),
    target(2, held=True),
    target(3, benchmark=True),  # not held and not watched
    target(4, held=True),
    target(5, watched=True, benchmark=True),
)


class Kind:
    """Stands for one use case: it keeps the ids it was asked for."""

    def __init__(self, result: Any, success: dict[int, datetime] | None = None) -> None:
        self.result = result
        self.success = success or {}
        self.asked: list[int] = []
        self.ran = False

    def last_success(self) -> dict[int, datetime]:
        return self.success

    def run(self, instruments: Sequence[Any]) -> Any:
        self.ran = True
        self.asked = [each.id for each in instruments]
        return self.result


def kinds() -> dict[str, Kind]:
    # Instrument 2 was checked yesterday, so 4 goes first among the holdings, and 5
    # before 1 among the watchlist
    return {
        "filings": Kind((), {2: NOW - timedelta(days=1), 1: NOW}),
        "announcements": Kind(AnnouncementsResult()),
        "news": Kind((), {4: NOW}),
    }


def update(
    found: dict[str, Kind], targets: Sequence[TargetInput] = TARGETS
) -> EvidenceSummary:
    return update_evidence(lambda: targets, **found)  # type: ignore[arg-type]


def test_holdings_and_watchlist_are_asked_and_a_benchmark_only_is_not() -> None:
    found = kinds()

    summary = update(found)

    for each in found.values():
        assert sorted(each.asked) == [1, 2, 4, 5]
    assert summary.filings == () and summary.news == ()
    assert summary.announcements == AnnouncementsResult()
    assert summary.failed == frozenset()
    assert summary.nothing_to_fetch is False


def test_each_kind_has_its_own_order_holdings_first() -> None:
    found = kinds()

    update(found)

    assert found["filings"].asked == [4, 2, 5, 1]
    assert found["news"].asked == [2, 4, 1, 5]


def test_no_holding_and_no_watchlist_is_nothing_to_fetch_and_nothing_runs() -> None:
    found = kinds()

    summary = update(found, (target(3, benchmark=True),))

    assert summary == EvidenceSummary(nothing_to_fetch=True)
    assert not any(each.ran for each in found.values())


# One kind that stops unexpectedly (REQ-013, US3-AS4)

SECRET = "SYNT Synthetic Holding Inc https://example.test/?token=made-up-key"


@pytest.mark.parametrize("broken", ["filings", "announcements", "news"])
def test_a_kind_that_raises_is_marked_failed_and_the_others_still_run(
    broken: str, caplog: pytest.LogCaptureFixture
) -> None:
    found = kinds()

    def fail(instruments: object) -> None:
        raise RuntimeError(SECRET)

    found[broken].run = fail  # type: ignore[assignment,method-assign]

    summary = update(found)

    assert summary.failed == {EvidenceKind(broken)}
    assert getattr(summary, broken) is None
    for name, each in found.items():
        if name != broken:
            assert each.ran
            assert getattr(summary, name) is not None
    assert [record.getMessage() for record in caplog.records] == ["unexpected_error"]
    # The formatter reads only the type and the place of the error
    (record,) = caplog.records
    assert record.exc_info is not None
    fields = error_fields(record.exc_info[1])
    assert fields["error_type"] == "RuntimeError"
    assert SECRET not in str(fields)
    # Nothing else of the record holds a name, ticker, address, key or message text
    # pytest's own handler writes `exc_text` with the whole traceback
    skipped = ("exc_info", "exc_text")
    other = {k: v for k, v in record.__dict__.items() if k not in skipped}
    assert all(part not in str(other) for part in ("made-up-key", "SYNT", "Holding"))


def test_a_failing_instrument_read_marks_every_kind_and_raises_nothing() -> None:
    found = kinds()

    def fail() -> Sequence[TargetInput]:
        raise RuntimeError(SECRET)

    summary = update_evidence(fail, **found)  # type: ignore[arg-type]

    assert summary.failed == set(EvidenceKind)
    assert not any(each.ran for each in found.values())


def test_the_instruments_of_evidence_are_held_or_watched_each_once() -> None:
    both = target(6, held=True, watched=True)

    found = evidence_instruments((*TARGETS, both))

    # 3 is a benchmark only; a sold instrument is not among the targets at all
    assert sorted(found) == [1, 2, 4, 5, 6]
    assert found[6].held
    assert not evidence_instruments((target(3, benchmark=True), target(7)))


def test_filings_are_told_the_type_of_the_instrument() -> None:
    # spec 038, REQ-009
    found = kinds()
    seen: list[str | None] = []

    def run(instruments: Sequence[Any]) -> tuple[()]:
        seen.extend(each.type for each in instruments)
        return ()

    found["filings"].run = run  # type: ignore[assignment,method-assign]

    update(found, (replace(target(1, held=True), type="etf"), target(2, held=True)))

    assert sorted(seen, key=str) == [None, "etf"]
