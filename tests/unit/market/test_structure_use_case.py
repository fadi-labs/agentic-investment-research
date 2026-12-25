"""The structure step of the market data update, on fakes (spec 021, US3 and US4).

Every instrument, symbol, price and split is made up. Nothing here reads the network.
The history window is made short, with small swing windows.
"""

import json
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.market.structure import StructureRow
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
)
from agentic_investment_research.domain.market.structure import StructureReason
from tests.support.market_data_fakes import FakeStructureStore, ok
from tests.support.market_data_harness import (
    BANK,
    UNROUTED,
    World,
    euronext,
    good_answers,
    instrument,
)

Documented = dict[str, dict[str, Any]]
THURSDAY = date(2026, 12, 10)
UP = "100 105 110 105 100 110 120 113 106 112 118".split()
BENCHMARK = instrument(
    BANK,
    instrument_id=2,
    isin="DK0000000027",
    held=False,
    benchmark_markets=("XCSE",),
)
WATCHED = instrument(
    BANK, instrument_id=4, isin="DK0000000043", held=False, on_watchlist=True
)
SMALL: dict[str, Any] = {
    "technicals__structure__min_sessions": 5,
    "technicals__structure__swing__left_bars": 2,
    "technicals__structure__swing__right_bars": 2,
    "technicals__use_adjusted_prices": True,
}


def weekdays(count: int, last: date = THURSDAY) -> list[date]:
    found: list[date] = []
    current = last
    while len(found) < count:
        if current.weekday() < 5:
            found.append(current)
        current -= timedelta(days=1)
    return found[::-1]


def answers(
    prices: list[str] = UP, splits: str = "[]", failing: str | None = None
) -> Any:
    """EODHD gives the path as the newest sessions, and the split list given."""

    def answer(request: ProviderRequest) -> Response:
        if request.provider == "eodhd" and request.path.startswith("/eod/"):
            return ok(
                json.dumps(
                    [
                        {
                            "date": day.isoformat(),
                            "close": float(price),
                            "high": float(price),
                            "low": float(price),
                            "volume": 1000,
                        }
                        for day, price in zip(
                            weekdays(len(prices)), prices, strict=True
                        )
                    ]
                )
            )
        if request.provider == "eodhd" and request.path.startswith("/splits/"):
            return ok(splits)
        return good_answers(request)

    return answer


def world(documented: Documented, *inputs: Any, **kwargs: Any) -> World:
    kwargs.setdefault("answers", answers())
    kwargs.setdefault(
        "instrument_overrides__instruments",
        [
            {"match": {"isin": each.isin}, "symbols": {"eodhd": "SYN.CO"}}
            for each in inputs
            if each.mic == "XCSE"
        ],
    )
    return World(documented, inputs=list(inputs), **{**SMALL, **kwargs})


def rows(w: World, instrument_id: int = 1) -> dict[str, StructureRow]:
    return {
        each.result.kind: each
        for each in w.structure_store.results
        if each.instrument_id == instrument_id
    }


def reasons(w: World, instrument_id: int = 1) -> set[StructureReason | None]:
    found = rows(w, instrument_id)
    assert set(found) == {"swings", "market_state", "zones"}
    return {each.result.reason for each in found.values()}


def test_held_benchmark_and_watchlist_targets_get_their_three_results(
    documented: Documented,
) -> None:
    w = world(documented, BANK, BENCHMARK, WATCHED)

    summary = w.run()

    for number in (1, 2, 4):
        found = rows(w, number)
        state = found["market_state"]
        assert state.result.status == "ok"
        assert state.as_of == THURSDAY
        assert state.source_series["provider"] == "eodhd"
        assert state.source_series["adjustment"] == "split"
        assert state.source_series["last"] == THURSDAY.isoformat()
        assert state.parameters == w.config.structure
    assert summary.structure["eodhd"].computed == 9
    assert summary.structure["eodhd"].failed == 0
    assert summary.structure_failed is False


def test_a_second_update_adds_nothing(documented: Documented) -> None:
    w = world(documented, BANK)
    w.run()

    summary = w.run()

    assert len(w.structure_store.results) == 3
    found = summary.structure["eodhd"]
    assert (found.computed, found.unavailable, found.already_stored) == (0, 0, 3)


def test_a_split_with_a_later_ex_date_is_not_applied(documented: Documented) -> None:
    # US1-AS8, research R2: the newest bar is 2026-12-10
    later = '[{"date":"2026-12-14","split":"2.000000/1.000000"}]'
    plain = world(documented, BANK)
    split = world(documented, BANK, answers=answers(splits=later))

    plain.run()
    split.run()

    for kind, row in rows(split).items():
        assert row.result == rows(plain)[kind].result
        assert row.series_key == rows(plain)[kind].series_key


def test_a_split_up_to_the_newest_bar_adjusts_the_prices_before_it(
    documented: Documented,
) -> None:
    on = f'[{{"date":"{THURSDAY.isoformat()}","split":"2.000000/1.000000"}}]'
    w = world(documented, BANK, answers=answers(splits=on))

    w.run()

    swings = rows(w)["swings"].result.content
    assert isinstance(swings, tuple)
    assert [each.price for each in swings] == [  # type: ignore[union-attr]
        Decimal(55),
        Decimal(50),
        Decimal(60),
        Decimal(53),
    ]


def test_a_target_with_no_bars_has_no_history_as_of_the_latest_session(
    documented: Documented,
) -> None:
    w = world(documented, UNROUTED, **euronext(documented))  # no provider routed

    summary = w.run()

    assert reasons(w, 3) == {StructureReason.NO_HISTORY}
    assert {each.as_of for each in rows(w, 3).values()} == {THURSDAY}
    assert summary.structure["holdings_export"].unavailable == 3


def test_a_split_list_still_awaited_is_splits_pending(
    documented: Documented,
) -> None:
    def no_splits(request: ProviderRequest) -> Response:
        if request.path.startswith("/splits/"):
            return Response(500, b"")
        return answers()(request)

    w = world(documented, BANK, answers=no_splits)

    w.run()

    assert reasons(w) == {StructureReason.SPLITS_PENDING}


def test_adjustment_off_is_unavailable(documented: Documented) -> None:
    w = world(documented, BANK, technicals__use_adjusted_prices=False)

    w.run()

    assert reasons(w) == {StructureReason.ADJUSTMENT_OFF}
    assert rows(w)["swings"].source_series["adjustment"] == "none"


def test_a_history_shorter_than_the_window_is_computed(
    documented: Documented,
) -> None:
    w = world(documented, BANK)
    assert w.config.history_days == 260

    w.run()

    found = rows(w)["swings"]
    assert found.result.status == "ok"
    assert found.source_series["first"] == weekdays(len(UP))[0].isoformat()


def test_one_failing_instrument_does_not_stop_the_others(
    documented: Documented, caplog: pytest.LogCaptureFixture
) -> None:
    class Failing(FakeStructureStore):
        def add_structure_results(self, found: Any) -> int:
            if any(each.instrument_id == 1 for each in found):
                raise RuntimeError("secret-looking text 5647382910")
            return super().add_structure_results(found)

    w = world(documented, BANK, WATCHED, structure_store=Failing())

    summary = w.run()

    assert rows(w, 4)["zones"].result.status == "ok"
    found = summary.structure["eodhd"]
    assert (found.computed, found.failed) == (3, 1)
    assert summary.structure_failed is False
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors) == 1
    assert "5647382910" not in errors[0].getMessage()
    assert errors[0].exc_info is not None
    assert errors[0].exc_info[1].__traceback__ is None  # type: ignore[union-attr]


def test_a_failing_step_is_reported_and_the_prices_stay_stored(
    documented: Documented, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("broken")

    monkeypatch.setattr(
        "agentic_investment_research.application.market.structure.compute_and_store_structure",
        broken,
    )
    w = world(documented, BANK)

    summary = w.run()

    assert summary.structure_failed is True
    assert summary.structure == {}
    assert summary.sources["eodhd"].fetched == 1


def test_the_update_sends_the_same_requests_with_and_without_the_step(
    documented: Documented, monkeypatch: pytest.MonkeyPatch
) -> None:
    # US4-AS4, SC-007
    with_step = world(documented, BANK, WATCHED)
    with_step.run()
    monkeypatch.setattr(
        "agentic_investment_research.application.market.structure.compute_and_store_structure",
        lambda *args: {},
    )
    without = world(documented, BANK, WATCHED)

    without.run()

    assert with_step.structure_store.results
    assert not without.structure_store.results
    assert [(r.provider, r.path) for r in with_step.requests()] == [
        (r.provider, r.path) for r in without.requests()
    ]
