"""The rate book and the price choice (spec 016, T005 and T009).

Every rate, price and amount is made up. Expected values are worked out by hand from the
spec (US1-AS7, US1-AS8, US6-AS1 to US6-AS4), never from what the code returns.
"""

import random
from datetime import timedelta
from decimal import ROUND_HALF_EVEN, Context, Decimal

import pytest

from agentic_investment_research.domain.market.market_data import FxRate
from agentic_investment_research.domain.performance.conversion import (
    HOLDINGS_EXPORT,
    PriceCandidate,
    RateBook,
    RateQuote,
    choose_price,
)
from agentic_investment_research.domain.performance.figures import (
    Missing,
    ValuationReason,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from tests.support.valuation_helpers import at, day, fx

QUOTIENT = Context(prec=34, rounding=ROUND_HALF_EVEN)
CONFIGURED = frozenset({"USD", "EUR", "SEK"})


def book(*rates: FxRate, source: str = "frankfurter") -> RateBook:
    return RateBook.from_rates("DKK", CONFIGURED, source, rates)


def quote(found: RateQuote | Missing) -> RateQuote:
    assert isinstance(found, RateQuote)
    return found


def converted(found: object) -> Amount:
    assert isinstance(found, Amount)
    return found


# T005: the rate book (research R6)


def test_rate_a_cross_rate_goes_through_the_base_currency() -> None:
    # US6-AS1: 100 USD into EUR is 100 x 6.50 / 7.46, with no USD/EUR rate
    rates = book(
        fx("USD", "DKK", "2026-12-11", "6.50"),
        fx("EUR", "DKK", "2026-12-11", "7.46"),
        # A stored cross pair is never looked up
        fx("USD", "EUR", "2026-12-11", "0.5"),
    )

    result = converted(
        rates.convert(Amount(Decimal(100), "USD"), "EUR", day("2026-12-11"))
    )

    assert result.currency == "EUR"
    assert result.value == QUOTIENT.divide(
        Decimal("100") * Decimal("6.50"), Decimal("7.46")
    )


def test_rate_a_stored_cross_pair_is_ignored_by_the_lookup() -> None:
    rates = book(fx("USD", "EUR", "2026-12-11", "0.5"))

    found = rates.rate("USD", day("2026-12-11"))

    assert found == Missing(ValuationReason.FX_RATE_MISSING)


def test_rate_a_stored_inverted_pair_converts_by_dividing() -> None:
    # US6-AS3: DKK -> USD stored as 0.15 gives 30 USD = 30 / 0.15 = 200 DKK
    rates = book(fx("DKK", "USD", "2026-12-11", "0.15"))

    result = rates.to_base(Amount(Decimal(30), "USD"), day("2026-12-11"))

    assert not isinstance(result, Missing)
    converted_amount, used = result
    assert converted_amount == Amount(Decimal(200), "DKK")
    assert used is not None and not used.direct and used.stored == Decimal("0.15")


def test_rate_an_inverted_pair_is_divided_once_never_multiplied_by_a_reciprocal() -> (
    None
):
    rates = book(fx("DKK", "USD", "2026-12-11", "0.15"))

    result = rates.to_base(Amount(Decimal(1), "USD"), day("2026-12-11"))

    assert not isinstance(result, Missing)
    # 1 / 0.15 at 34 digits, not 1 x (the reciprocal rounded) which would differ
    assert result[0].value == QUOTIENT.divide(Decimal(1), Decimal("0.15"))


def test_rate_a_direct_pair_multiplies_exactly() -> None:
    rates = book(fx("USD", "DKK", "2026-12-11", "6.123456"))

    result = rates.to_base(Amount(Decimal("1234.567891"), "USD"), day("2026-12-11"))

    assert not isinstance(result, Missing)
    # An exact product, with all its digits and no rounding
    assert result[0] == Amount(Decimal("7559.822159551296"), "DKK")


def test_rate_the_base_currency_needs_no_rate() -> None:
    rates = book()

    result = rates.to_base(Amount(Decimal("12.5"), "DKK"), day("2026-12-11"))

    assert result == (Amount(Decimal("12.5"), "DKK"), None)
    assert rates.convert(Amount(Decimal("12.5"), "DKK"), "DKK", day("2026-12-11")) == (
        Amount(Decimal("12.5"), "DKK")
    )


def test_rate_a_conversion_into_the_same_currency_is_the_amount() -> None:
    rates = book(fx("USD", "DKK", "2026-12-11", "6.50"))

    same = rates.convert(Amount(Decimal(7), "USD"), "USD", day("2026-12-11"))

    assert same == Amount(Decimal(7), "USD")


def test_rate_two_rates_on_one_date_give_the_same_choice_in_any_order() -> None:
    # US6-AS4 (rates)
    first = fx("USD", "DKK", "2026-12-11", "6.50", "frankfurter", at("2026-12-11", 8))
    second = fx("USD", "DKK", "2026-12-11", "6.52", "frankfurter", at("2026-12-11", 9))
    other = fx("USD", "DKK", "2026-12-11", "6.60", "other", at("2026-12-11", 23))
    inverted = fx(
        "DKK", "USD", "2026-12-11", "0.1534", "frankfurter", at("2026-12-11", 7)
    )
    rows = [first, second, other, inverted]

    chosen = set()
    for seed in range(12):
        random.Random(seed).shuffle(rows)
        chosen.add(quote(book(*rows).rate("USD", day("2026-12-11"))))

    assert len(chosen) == 1
    # The configured source first, then the latest retrieval
    assert chosen.pop().stored == Decimal("6.52")


def test_rate_the_configured_source_beats_another_source_on_the_same_date() -> None:
    mine = fx("USD", "DKK", "2026-12-11", "6.50", "frankfurter", at("2026-12-11", 8))
    other = fx("USD", "DKK", "2026-12-11", "6.60", "other", at("2026-12-11", 23))

    assert quote(book(mine, other).rate("USD", day("2026-12-11"))).stored == Decimal(
        "6.50"
    )
    assert quote(
        book(other, mine, source="other").rate("USD", day("2026-12-11"))
    ).stored == Decimal("6.60")


def test_rate_with_the_same_source_and_retrieval_the_direct_pair_wins() -> None:
    moment = at("2026-12-11")
    direct = fx("USD", "DKK", "2026-12-11", "6.50", "frankfurter", moment)
    inverted = fx("DKK", "USD", "2026-12-11", "0.15", "frankfurter", moment)

    assert quote(book(inverted, direct).rate("USD", day("2026-12-11"))).direct
    assert quote(book(direct, inverted).rate("USD", day("2026-12-11"))).direct


def test_rate_a_rate_dated_after_the_date_is_never_used() -> None:
    rates = book(fx("USD", "DKK", "2026-12-12", "7.00"))

    assert rates.rate("USD", day("2026-12-11")) == Missing(
        ValuationReason.FX_RATE_MISSING
    )


def test_rate_the_newest_earlier_rate_is_used_for_a_date_without_one() -> None:
    rates = book(
        fx("USD", "DKK", "2026-12-08", "6.40"),
        fx("USD", "DKK", "2026-12-09", "6.45"),
        fx("USD", "DKK", "2026-12-14", "6.99"),
    )

    found = quote(rates.rate("USD", day("2026-12-11")))

    assert (found.as_of, found.stored) == (day("2026-12-09"), Decimal("6.45"))


def test_rate_a_currency_that_is_not_configured_is_refused_before_any_lookup() -> None:
    rates = book(fx("NOK", "DKK", "2026-12-11", "0.60"))

    assert rates.rate("NOK", day("2026-12-11")) == Missing(
        ValuationReason.CURRENCY_NOT_CONFIGURED
    )
    assert rates.to_base(Amount(Decimal(1), "NOK"), day("2026-12-11")) == Missing(
        ValuationReason.CURRENCY_NOT_CONFIGURED
    )


def test_rate_a_configured_currency_without_a_stored_rate_is_missing() -> None:
    rates = book(fx("USD", "DKK", "2026-12-11", "6.50"))

    assert rates.rate("EUR", day("2026-12-11")) == Missing(
        ValuationReason.FX_RATE_MISSING
    )
    assert rates.convert(
        Amount(Decimal(1), "USD"), "EUR", day("2026-12-11")
    ) == Missing(ValuationReason.FX_RATE_MISSING)


def test_rate_a_pair_without_the_base_currency_is_not_a_quote() -> None:
    rates = book(
        fx("USD", "EUR", "2026-12-11", "0.9"), fx("EUR", "SEK", "2026-12-11", "11")
    )

    assert rates.rate("EUR", day("2026-12-11")) == Missing(
        ValuationReason.FX_RATE_MISSING
    )


@pytest.mark.parametrize(
    ("amount", "start", "end"),
    [
        ("1234.56", "USD", "EUR"),
        ("0.000001", "EUR", "USD"),
        ("987654321.123456", "USD", "DKK"),
        ("100", "DKK", "SEK"),
    ],
)
def test_rate_a_round_trip_returns_to_within_the_tolerance(
    amount: str, start: str, end: str
) -> None:
    # US6-AS2
    rates = book(
        fx("USD", "DKK", "2026-12-11", "6.5037"),
        fx("EUR", "DKK", "2026-12-11", "7.4601"),
        fx("DKK", "SEK", "2026-12-11", "1.5333"),
    )
    on = day("2026-12-11")
    original = Amount(Decimal(amount), start)

    there = converted(rates.convert(original, end, on))
    back = converted(rates.convert(there, start, on))

    assert back.currency == start
    assert abs(back.value - original.value) <= abs(original.value) * Decimal("1e-30")


# T009: the price choice (research R5)

PRICE_DAY = day("2026-12-11")


def price(
    as_of: str,
    close: str,
    source: str = "eodhd",
    currency: str = "USD",
    retrieved: int = 12,
) -> PriceCandidate:
    return PriceCandidate(
        as_of=day(as_of),
        close=Decimal(close),
        currency=currency,
        source=source,
        retrieved_at=at(as_of, retrieved),
    )


def test_price_a_snapshot_price_at_v_minus_1_beats_a_provider_price_at_v_minus_3() -> (
    None
):
    # US1-AS7
    provider = price("2026-12-08", "55")
    export = price("2026-12-10", "54", HOLDINGS_EXPORT)

    assert choose_price([provider, export], PRICE_DAY, "USD", "eodhd") == export
    assert choose_price([export, provider], PRICE_DAY, "USD", "eodhd") == export


def test_price_a_provider_price_beats_the_export_on_the_same_date() -> None:
    provider = price("2026-12-10", "55", retrieved=7)
    export = price("2026-12-10", "54", HOLDINGS_EXPORT, retrieved=23)

    assert choose_price([export, provider], PRICE_DAY, "USD", "eodhd") == provider


def test_price_a_snapshot_price_in_another_currency_is_ignored() -> None:
    # US1-AS8
    export = price("2026-12-10", "54", HOLDINGS_EXPORT, currency="EUR")
    provider = price("2026-12-08", "55")

    assert choose_price([export, provider], PRICE_DAY, "USD", "eodhd") == provider
    assert choose_price([export], PRICE_DAY, "USD", "eodhd") is None


def test_price_the_same_date_and_source_gives_the_latest_retrieval_then_the_highest_close() -> (
    None
):
    # US6-AS4 (prices)
    early = price("2026-12-11", "55.10", retrieved=8)
    late = price("2026-12-11", "55.00", retrieved=9)
    same_time_high = price("2026-12-11", "55.20", retrieved=9)
    rows = [early, late, same_time_high]

    chosen = set()
    for seed in range(12):
        random.Random(seed).shuffle(rows)
        chosen.add(choose_price(rows, PRICE_DAY, "USD", "eodhd"))

    assert chosen == {same_time_high}


def test_price_the_routed_source_beats_another_provider_on_the_same_date() -> None:
    routed = price("2026-12-11", "55", "eodhd", retrieved=7)
    other = price("2026-12-11", "56", "twelvedata", retrieved=23)

    assert choose_price([other, routed], PRICE_DAY, "USD", "eodhd") == routed
    assert choose_price([routed, other], PRICE_DAY, "USD", "twelvedata") == other


def test_price_with_everything_else_equal_the_source_name_decides() -> None:
    a = price("2026-12-11", "55", "aaa")
    b = price("2026-12-11", "55", "bbb")

    assert choose_price([a, b], PRICE_DAY, "USD", "eodhd") == choose_price(
        [b, a], PRICE_DAY, "USD", "eodhd"
    )


def test_price_a_future_date_is_ignored() -> None:
    future = price("2026-12-12", "99")
    old = price("2026-12-01", "50")

    assert choose_price([future, old], PRICE_DAY, "USD", "eodhd") == old
    assert choose_price([future], PRICE_DAY, "USD", "eodhd") is None
    assert (
        choose_price(
            [old], PRICE_DAY - timedelta(days=11) - timedelta(days=1), "USD", "eodhd"
        )
        is None
    )


def test_price_no_candidates_gives_none() -> None:
    assert choose_price([], PRICE_DAY, "USD", "eodhd") is None
