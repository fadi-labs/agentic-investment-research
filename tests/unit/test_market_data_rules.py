"""The pure rules of market data (data-model.md, "Domain values").

Every instrument, ISIN and price is made up. The closes are given as values, as the
application layer gets them from the calendars.
"""

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from agentic_investment_research.domain.market.market_data import (
    Freshness,
    FxRate,
    Group,
    Note,
    PricePoint,
    Reason,
    Target,
    current_value,
    fetch_order,
    freshness,
    newer_close_due,
    same_value,
)


def at(day: str, hour: int = 0, minute: int = 0) -> datetime:
    return datetime.fromisoformat(day).replace(hour=hour, minute=minute, tzinfo=UTC)


def point(**changes: object) -> PricePoint:
    values: dict[str, object] = {
        "instrument_id": 1,
        "as_of": date(2026, 12, 10),
        "close": Decimal("101.25"),
        "volume": None,
        "currency": "DKK",
        "adjusted": False,
        "source": "eodhd",
        "retrieved_at": at("2026-12-11", 8),
        "published_at": at("2026-12-10", 15, 30),
    }
    return PricePoint(**{**values, **changes})  # type: ignore[arg-type]


def rate(**changes: object) -> FxRate:
    values: dict[str, object] = {
        "base": "USD",
        "quote": "DKK",
        "as_of": date(2026, 12, 10),
        "rate": Decimal("6.8123"),
        "source": "frankfurter",
        "retrieved_at": at("2026-12-11", 8),
        "published_at": at("2026-12-10", 15),
    }
    return FxRate(**{**values, **changes})  # type: ignore[arg-type]


def target(
    instrument_id: int,
    group: Group = Group.HOLDING,
    current_as_of: date | None = None,
) -> Target:
    return Target(
        instrument_id=instrument_id,
        isin="DK0000000001",
        group=group,
        market="XCSE",
        currency="DKK",
        source="eodhd",
        current_as_of=current_as_of,
    )


# Values


def test_a_price_point_needs_a_positive_close() -> None:
    for bad in (Decimal(0), Decimal("-1"), Decimal("NaN"), Decimal("Infinity")):
        with pytest.raises(ValueError, match="close"):
            point(close=bad)


def test_a_bar_with_no_high_and_low_is_allowed() -> None:
    found = point()

    assert (found.high, found.low, found.volume_adjusted) == (None, None, False)


def test_a_bar_with_a_high_and_low_around_the_close_is_allowed() -> None:
    found = point(high=Decimal("102"), low=Decimal("100"), volume_adjusted=True)

    assert (found.high, found.low, found.volume_adjusted) == (
        Decimal("102"),
        Decimal("100"),
        True,
    )
    # The close may sit on either end
    point(high=Decimal("101.25"), low=Decimal("101.25"))


@pytest.mark.parametrize(
    "changes",
    [
        {"high": Decimal("100"), "low": Decimal("101")},  # high below low
        {"high": Decimal("101"), "low": Decimal("100")},  # close above the high
        {"high": Decimal("103"), "low": Decimal("102")},  # close below the low
        {"high": Decimal("0"), "low": Decimal("0")},
        {"high": Decimal("102"), "low": Decimal("-1")},
        {"high": Decimal("NaN"), "low": Decimal("100")},
        {"high": Decimal("Infinity"), "low": Decimal("100")},
        {"high": Decimal("-5")},
        {"low": Decimal("0")},
        {"high": Decimal("101")},  # a high alone is checked against the close
        {"low": Decimal("102")},
    ],
)
def test_a_bar_with_a_wrong_high_or_low_is_refused(changes: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="high|low"):
        point(**changes)


def test_a_price_point_needs_times_with_a_timezone() -> None:
    with pytest.raises(ValueError, match="published_at"):
        point(published_at=datetime(2026, 12, 10, 15, 30))  # noqa: DTZ001
    with pytest.raises(ValueError, match="retrieved_at"):
        point(retrieved_at=datetime(2026, 12, 10, 15, 30))  # noqa: DTZ001


def test_an_fx_rate_needs_a_positive_rate_and_two_currencies() -> None:
    with pytest.raises(ValueError, match="rate"):
        rate(rate=Decimal(0))
    with pytest.raises(ValueError, match="base"):
        rate(base="DKK", quote="DKK")


def test_the_reasons_and_notes_are_the_documented_words() -> None:
    assert {r.value for r in Reason} == {
        "timeout",
        "http_error",
        "rate_limit",
        "unauthorised",
        "not_found",
        "invalid_response",
        "currency_mismatch",
        "no_api_key",
        "no_source",
        "symbol_not_found",
        "ambiguous_symbol",
    }
    assert {n.value for n in Note} == {"not_a_session", "currency_from_override"}


# Freshness (US3-AS1 to US3-AS4)


def test_a_price_with_no_close_since_is_fresh() -> None:
    # Thursday's price, Friday 12:00 Copenhagen: Friday has not closed (US3-AS1)
    assert freshness([], max_age=1) is Freshness.FRESH


def test_a_price_two_closes_old_is_stale_at_a_limit_of_one() -> None:
    # Friday and Monday have closed since Thursday (US3-AS2)
    closes = [at("2026-12-11", 15, 30), at("2026-12-14", 15, 30)]
    assert freshness(closes, max_age=1) is Freshness.STALE


def test_a_price_exactly_at_the_limit_is_fresh() -> None:
    assert freshness([at("2026-12-11", 15, 30)], max_age=1) is Freshness.FRESH


def test_a_limit_of_zero_makes_any_close_since_stale() -> None:
    assert freshness([], max_age=0) is Freshness.FRESH
    assert freshness([at("2026-12-11", 15, 30)], max_age=0) is Freshness.STALE


def test_holidays_do_not_count_because_the_caller_gives_only_closes() -> None:
    # 24, 25 and 26 December are no sessions, so no closes (US3-AS3)
    assert freshness([], max_age=1) is Freshness.FRESH


def test_two_markets_are_judged_by_their_own_closes() -> None:
    # Same as-of date, a time between the two closes (US3-AS4): the earlier market
    # has closed since, the later has not
    xcse_closes = [at("2026-12-11", 15, 30)]
    xnys_closes: list[datetime] = []
    assert freshness(xcse_closes, max_age=0) is Freshness.STALE
    assert freshness(xnys_closes, max_age=0) is Freshness.FRESH


# A newer close is due (US5-AS1 to US5-AS3)


def test_no_close_since_the_retrieval_means_no_newer_close() -> None:
    assert not newer_close_due(at("2026-12-11", 16), [])


def test_a_close_after_the_retrieval_means_a_newer_close_is_due() -> None:
    assert newer_close_due(at("2026-12-11", 14), [at("2026-12-11", 15, 30)])


def test_a_close_at_or_before_the_retrieval_does_not_count() -> None:
    retrieved = at("2026-12-11", 15, 30)
    assert not newer_close_due(retrieved, [retrieved, at("2026-12-10", 15, 30)])


# The fetch order (US4-AS4, US7-AS5)


def test_the_order_is_by_group_then_oldest_value_then_id() -> None:
    targets = [
        target(1, Group.WATCHLIST, date(2026, 12, 1)),
        target(2, Group.BENCHMARK, date(2026, 12, 9)),
        target(3, Group.HOLDING, date(2026, 12, 9)),
        target(4, Group.HOLDING, None),
        target(5, Group.HOLDING, date(2026, 12, 2)),
        target(6, Group.WATCHLIST, None),
        target(7, Group.WATCHLIST, date(2026, 12, 1)),
    ]

    order = [t.instrument_id for t in fetch_order(targets)]

    assert order == [4, 5, 3, 2, 6, 1, 7]


def test_the_order_does_not_depend_on_the_input_order() -> None:
    targets = [target(n, Group.WATCHLIST, date(2026, 12, 1)) for n in (3, 1, 2)]

    assert [t.instrument_id for t in fetch_order(targets)] == [1, 2, 3]
    assert fetch_order(targets) == fetch_order(list(reversed(targets)))


# The current value (REQ-011, US5-AS5)


def test_the_current_value_is_the_latest_as_of_date() -> None:
    older = point(as_of=date(2026, 12, 9), close=Decimal(1))
    newer = point(as_of=date(2026, 12, 10), close=Decimal(2))

    assert current_value([older, newer], "eodhd") == newer
    assert current_value([newer, older], "eodhd") == newer


def test_a_correction_is_the_current_value_by_its_later_retrieval() -> None:
    first = point(close=Decimal("101.25"), retrieved_at=at("2026-12-10", 17))
    correction = point(close=Decimal("101.30"), retrieved_at=at("2026-12-11", 8))

    assert current_value([correction, first], "eodhd") == correction


def test_on_one_date_the_routed_source_wins_over_a_later_retrieval() -> None:
    export = point(source="holdings_export", retrieved_at=at("2026-12-11", 9))
    routed = point(source="eodhd", retrieved_at=at("2026-12-11", 8))

    assert current_value([export, routed], "eodhd") == routed
    assert current_value([export, routed], "holdings_export") == export


def test_after_a_routing_change_a_later_date_still_wins() -> None:
    old_source = point(source="holdings_export", as_of=date(2026, 12, 11))
    routed = point(source="eodhd", as_of=date(2026, 12, 10))

    assert current_value([old_source, routed], "eodhd") == old_source


def test_there_is_no_current_value_without_points() -> None:
    assert current_value([], "eodhd") is None


def test_the_current_value_of_rates_works_the_same_way() -> None:
    older = rate(as_of=date(2026, 12, 9), rate=Decimal(1))
    newer = rate(as_of=date(2026, 12, 10), rate=Decimal(2))

    assert current_value([older, newer], "frankfurter") == newer


# The same value


def test_the_same_point_again_is_the_same_value_whatever_its_retrieval() -> None:
    assert same_value(point(), replace(point(), retrieved_at=at("2026-12-12", 8)))


@pytest.mark.parametrize(
    "changes",
    [
        {"close": Decimal("101.26")},
        {"as_of": date(2026, 12, 9)},
        {"source": "twelvedata"},
        {"volume": 5},
        {"currency": "EUR"},
        {"adjusted": True},
        {"instrument_id": 2},
        {"high": Decimal("102.00")},
        {"low": Decimal("100.00")},
        {"volume_adjusted": True},
    ],
)
def test_a_point_that_differs_in_a_keyed_field_is_another_value(
    changes: dict[str, object],
) -> None:
    assert not same_value(point(), point(**changes))


def test_a_close_written_with_another_scale_is_the_same_number() -> None:
    assert same_value(point(close=Decimal("101.25")), point(close=Decimal("101.250")))


def test_two_rates_are_the_same_value_by_pair_date_source_and_rate() -> None:
    assert same_value(rate(), replace(rate(), retrieved_at=at("2026-12-12", 8)))
    assert not same_value(rate(), rate(rate=Decimal("6.8124")))
    assert not same_value(rate(), rate(base="EUR"))


def test_a_point_and_a_rate_are_never_the_same_value() -> None:
    assert not same_value(point(), rate())
