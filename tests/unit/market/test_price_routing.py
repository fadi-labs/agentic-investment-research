"""The next-provider rule (spec 028, REQ-006, REQ-013, SC-005): one pure function."""

from datetime import date
from itertools import product

import pytest

from agentic_investment_research.domain.market.market_data import Reason
from agentic_investment_research.domain.market.price_routing import (
    FALLBACK_REASONS,
    HOLDINGS_EXPORT,
    Availability,
    current_source,
    next_provider,
)

A, B = "massive", "eodhd"


def free(provider: str, remaining: int = 5) -> Availability:
    return Availability(provider, remaining=remaining)


def spent(provider: str, wait: float | None) -> Availability:
    return Availability(provider, remaining=0, wait_seconds=wait)


def skipped(provider: str, reason: Reason) -> Availability:
    return Availability(provider, skip=reason)


def choose(
    routes: tuple[str, ...],
    availability: list[Availability],
    wait_left: float = 300,
    tried: tuple[str, ...] = (),
):
    return next_provider(
        routes, {each.provider: each for each in availability}, wait_left, tried=tried
    )


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        (free(A), free(B), A),
        (free(A), spent(B, None), A),
        (spent(A, None), free(B), B),
        (spent(A, None), spent(B, None), None),
        (spent(A, 30), free(B), A),  # the wait fits, so the first is waited for
        (spent(A, 301), free(B), B),  # it does not fit: the next one
        (spent(A, 301), spent(B, 10), B),
        (spent(A, 301), spent(B, 301), None),
        (skipped(A, Reason.NO_API_KEY), free(B), B),
        (skipped(A, Reason.NO_SOURCE), skipped(B, Reason.NO_API_KEY), None),
    ],
)
def test_the_first_entry_that_can_serve_is_chosen(
    first: Availability, second: Availability, expected: str | None
) -> None:
    assert choose((A, B), [first, second]).provider == expected


def test_a_wait_that_fits_is_returned_with_the_choice() -> None:
    choice = choose((A,), [spent(A, 42)])

    assert (choice.provider, choice.wait_seconds) == (A, 42)


def test_a_wait_of_exactly_what_is_left_fits() -> None:
    assert choose((A,), [spent(A, 300)], wait_left=300).provider == A
    assert choose((A,), [spent(A, 300)], wait_left=299).provider is None


def test_a_cap_of_zero_never_waits_but_an_immediate_provider_is_used() -> None:
    assert choose((A,), [spent(A, 5)], wait_left=0).provider is None
    choice = choose((A,), [free(A)], wait_left=0)
    assert (choice.provider, choice.wait_seconds) == (A, 0)


def test_a_day_limit_is_never_waited_for() -> None:
    assert choose((A,), [spent(A, None)], wait_left=10**9).provider is None


@pytest.mark.parametrize("remaining", [0, 1, 7])
@pytest.mark.parametrize("second", [0, 1, 7])
def test_every_combination_of_remaining_requests_for_two_providers(
    remaining: int, second: int
) -> None:
    availability = [
        Availability(A, remaining=remaining, wait_seconds=None),
        Availability(B, remaining=second, wait_seconds=None),
    ]

    choice = choose((A, B), availability)

    expected = A if remaining else B if second else None
    assert choice.provider == expected


def test_holdings_export_is_always_available_and_last() -> None:
    routes = (A, HOLDINGS_EXPORT)

    assert choose(routes, [spent(A, None)]).provider == HOLDINGS_EXPORT
    assert choose(routes, [skipped(A, Reason.NO_API_KEY)]).provider == HOLDINGS_EXPORT
    assert choose(routes, [free(A)]).provider == A


def test_tried_entries_are_left_out_and_not_counted_as_skipped() -> None:
    choice = choose((A, B), [free(A), free(B)], tried=(A,))
    assert choice.provider == B
    assert choice.skipped == ()

    choice = choose((A, B), [free(A), free(B)], tried=(A, B))
    assert choice.provider is None
    assert choice.reason is Reason.NO_SOURCE


def test_skipped_entries_are_listed_in_order() -> None:
    choice = choose(
        (A, B), [skipped(A, Reason.NO_API_KEY), spent(B, None)], wait_left=0
    )

    assert choice.skipped == ((A, Reason.NO_API_KEY), (B, Reason.RATE_LIMIT))


@pytest.mark.parametrize(
    ("availability", "reason"),
    [
        # a limit is the reason when any entry was skipped for it
        ([spent(A, None), skipped(B, Reason.NO_API_KEY)], Reason.RATE_LIMIT),
        ([skipped(A, Reason.NO_API_KEY), spent(B, 500)], Reason.RATE_LIMIT),
        # otherwise the last skip
        (
            [skipped(A, Reason.NO_SOURCE), skipped(B, Reason.NO_API_KEY)],
            Reason.NO_API_KEY,
        ),
        (
            [skipped(A, Reason.NO_API_KEY), skipped(B, Reason.NO_SOURCE)],
            Reason.NO_SOURCE,
        ),
        (
            [skipped(A, Reason.RATE_LIMIT), skipped(B, Reason.NO_API_KEY)],
            Reason.RATE_LIMIT,
        ),
    ],
)
def test_the_reason_when_none_is_left(
    availability: list[Availability], reason: Reason
) -> None:
    choice = choose((A, B), availability, wait_left=100)

    assert choice.provider is None
    assert choice.reason is reason


def test_an_empty_list_has_no_source() -> None:
    choice = choose((), [])

    assert (choice.provider, choice.reason) == (None, Reason.NO_SOURCE)


def test_unauthorised_alone_does_not_move_on() -> None:
    assert Reason.UNAUTHORISED not in FALLBACK_REASONS
    assert FALLBACK_REASONS == frozenset(Reason) - {Reason.UNAUTHORISED}


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        ({}, A),  # nothing stored: the first entry
        ({B: date(2026, 12, 18)}, B),
        ({A: date(2026, 12, 18), B: date(2026, 12, 17)}, A),
        ({A: date(2026, 12, 17), B: date(2026, 12, 18)}, B),
        ({A: date(2026, 12, 18), B: date(2026, 12, 18)}, A),  # a tie: list order
        ({"other": date(2026, 12, 19)}, A),  # not in the list: not counted
    ],
)
def test_the_current_source_has_the_newest_stored_date(
    stored: dict[str, date], expected: str
) -> None:
    assert current_source((A, B), stored) == expected


def test_a_tie_follows_the_list_order_not_the_mapping_order() -> None:
    day = date(2026, 12, 18)

    assert current_source((B, A), {A: day, B: day}) == B


def test_availability_cases_never_choose_a_provider_that_cannot_serve() -> None:
    reasons = [None, Reason.NO_API_KEY, Reason.NO_SOURCE, Reason.RATE_LIMIT]
    for skip, remaining, wait in product(reasons, (0, 3), (None, 10.0, 1000.0)):
        each = Availability(A, skip=skip, remaining=remaining, wait_seconds=wait)
        choice = choose((A,), [each], wait_left=60)
        can = skip is None and (remaining > 0 or (wait is not None and wait <= 60))
        assert (choice.provider == A) is can
