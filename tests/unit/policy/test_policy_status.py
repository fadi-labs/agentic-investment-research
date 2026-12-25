"""Current-policy terminal projection and deterministic display."""

import logging
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import date
from decimal import Decimal
from io import StringIO
from typing import Any

import pytest

from agentic_investment_research.application.performance.valuation import (
    InstrumentInfo,
    PolicyStatus,
)
from agentic_investment_research.application.policy.policy import policy_inputs
from agentic_investment_research.application.portfolio.positions import AccountRebuild
from agentic_investment_research.application.settings.settings_models import (
    AccountSettings,
)
from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.performance.figures import PriceUsed
from agentic_investment_research.domain.performance.valuation import (
    AccountPosition,
    HoldingInput,
    ValuationInput,
    value_portfolio,
)
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyEvaluation,
    PolicyEvaluationInput,
    evaluate_policy,
)
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyStatus as ResultStatus,
)
from agentic_investment_research.domain.portfolio.instruments import ReferenceFields
from agentic_investment_research.interfaces.cli.policy_tables import (
    PolicyTable,
    policy_tables,
)
from agentic_investment_research.interfaces.cli.render.policy import print_policy
from agentic_investment_research.interfaces.cli.status_markdown import _policy
from tests.support.ledger_helpers import A, D, build, entry
from tests.support.market_data_fakes import FakeCalendars
from tests.support.market_data_harness import settings_with
from tests.unit.policy.test_investment_policy_reference import ON, reference_input


def rendered(status: PolicyStatus) -> str:
    output = StringIO()
    with redirect_stdout(output):
        print_policy(status)
    return output.getvalue()


def test_current_policy_prints_values_limits_review_basis_and_above_cap_info() -> None:
    inputs, identities = reference_input()
    evaluation = evaluate_policy(inputs)
    names = {identity: name for name, identity in identities.items()}

    text = rendered(PolicyStatus(evaluation, names, empty=False))

    assert "Current investment policy" in text
    assert "settings version 11" in text
    lines = [line.split() for line in text.splitlines()]
    assert ['"S"', "stock", "8.00%", "7.00%", "above", "limit", "(info)"] in lines
    assert any(
        line[:5] == ['"D"', "20.00%", "10.00%", "review", "flag"] for line in lines
    )
    assert "(average cost)" in text
    assert "(highest close 2026-10-01, held since 2026-09-28)" in text
    assert "To fix" not in text
    assert "Consider reducing" not in text


def test_current_policy_displays_conflicting_classifications_and_selected_cap() -> None:
    inputs, identities = reference_input()
    evaluation = evaluate_policy(inputs)
    identity = identities["S"]
    cap = next(
        result
        for result in evaluation.results
        if result.instrument == identity and result.rule == "single_stock_cap"
    )
    note = (
        "classification conflict [Synthetic S:stock, Synthetic S alternate:etf/broad]; "
        "applicable [single_stock_cap limit 0.07: breach, broad_etf_cap limit 0.08: ok]; "
        "selected single_stock_cap 0.07"
    )
    evaluation = replace(
        evaluation,
        results=tuple(
            replace(result, note=note) if result is cap else result
            for result in evaluation.results
        ),
    )

    text = rendered(PolicyStatus(evaluation, {identity: "Synthetic S"}, False))

    assert "classification conflict" in text
    assert "single_stock_cap limit 0.07: breach" in text
    assert "broad_etf_cap limit 0.08: ok" in text
    assert "selected single_stock_cap 0.07" in text


def test_stale_and_unavailable_results_keep_reason_and_incomplete_coverage() -> None:
    inputs, identities = reference_input()
    identity = identities["S"]
    cap = next(
        each
        for each in evaluate_policy(inputs).results
        if each.instrument == identity and each.rule == "single_stock_cap"
    )
    stale = replace(
        cap,
        stale=True,
        provenance=(PriceUsed(Decimal(1), "DKK", ON, "recorded", Freshness.STALE),),
    )
    evaluation = PolicyEvaluation(
        on=ON,
        settings_hash="synthetic-hash",
        settings_version=11,
        results=(stale,),
        incomplete=True,
        omitted_count=1,
        to_fix=("single_stock_cap:synthetic:price_missing",),
    )

    text = rendered(PolicyStatus(evaluation, {identity: "Synthetic S"}, empty=False))

    assert "own price or rate is old: recorded as of 2026-10-02" in text
    assert "Incomplete valuation: 1 holding(s) left out" in text
    assert "To fix:" in text and "price_missing" in text


EXPORTED = date(2026, 9, 28)


def status_with_stale(*stale: str) -> PolicyStatus:
    """The reference portfolio on fresh `eodhd` prices, except the named holdings, which
    are on an old price of the holdings export."""
    inputs, identities = reference_input()
    old = {identities[name] for name in stale}
    holdings = tuple(
        replace(
            each,
            stale=True,
            price=replace(
                each.price,
                source="holdings_export",
                as_of=EXPORTED,
                freshness=Freshness.STALE,
            ),
        )
        if each.instrument in old
        else replace(each, price=replace(each.price, source="eodhd"))
        for each in inputs.valuation.holdings
    )
    evaluation = evaluate_policy(
        replace(inputs, valuation=replace(inputs.valuation, holdings=holdings))
    )
    names = {identity: name for name, identity in identities.items()}
    return PolicyStatus(evaluation, names, empty=False)


def tables_of(status: PolicyStatus) -> tuple[PolicyTable, PolicyTable]:
    sizes, drops = policy_tables(
        status.evaluation, lambda holding: status.names.get(holding, "?")
    )
    return sizes, drops


def test_each_holding_has_one_row_in_each_table() -> None:
    sizes, drops = tables_of(status_with_stale())

    holdings = ["B", "D", "N", "O1", "O2", "S"]
    assert sorted(row[0] for row in drops.rows) == holdings
    assert sorted(row[0] for row in sizes.rows) == [
        *holdings[:3],
        "O1",
        "O2",
        "Opportunity sleeve, all holdings",
        "S",
    ]


def test_only_the_stale_holding_shows_an_old_price() -> None:
    sizes, drops = tables_of(status_with_stale("O1"))

    notes = {row[0]: row[-1] for row in sizes.rows}
    old = "own price or rate is old: holdings_export as of 2026-09-28"
    assert notes.pop("O1") == old
    assert set(notes.values()) == {""}
    prices = {row[0]: row[-1] for row in drops.rows}
    assert prices.pop("O1") == "80.00 (2026-09-28, old: holdings_export)"
    assert not any("old" in price for price in prices.values())


def test_stale_holdings_are_listed_once_below_the_weights() -> None:
    sizes, drops = tables_of(status_with_stale("O1", "D"))

    assert sizes.note is not None and drops.note is None
    assert sizes.note.count("holdings_export as of 2026-09-28") == 1
    assert "O1" in sizes.note and "D" in sizes.note
    assert "eodhd" not in sizes.note


def test_another_stale_listing_of_the_position_is_its_own_evidence() -> None:
    """The cap covers all listings of an ISIN, so an old price of either is its own."""
    status = status_with_stale("O1")
    cap = next(
        each
        for each in status.evaluation.results
        if each.rule == "single_stock_cap" and status.names.get(each.instrument) == "O1"
    )
    assert cap.instrument is not None
    other = replace(cap, instrument=replace(cap.instrument, mic="XNAS", currency="USD"))
    evaluation = replace(status.evaluation, results=(other,))

    (sizes,) = policy_tables(evaluation, lambda holding: "other")

    assert sizes.rows[0][-1].endswith("holdings_export as of 2026-09-28")


def test_nothing_is_called_old_when_everything_is_fresh() -> None:
    text = rendered(status_with_stale())

    assert "stale" not in text and " old" not in text


def test_terminal_and_report_show_the_same_tables() -> None:
    status = status_with_stale("O1")
    text, report = rendered(status), "\n".join(_policy(status))

    for table in tables_of(status):
        assert f"  {table.title}\n" in text
        assert f"### {table.title}\n" in report
        for row in table.rows:
            assert f"| {' | '.join(row)} |" in report
            assert all(cell in text for cell in row)
    assert "Weights use old prices or rates for: O1 (holdings_export" in report
    assert 'Weights use old prices or rates for: "O1" (holdings_export' in text


def test_results_that_are_not_ok_come_first_in_each_table() -> None:
    for table in tables_of(status_with_stale()):
        ok = [row[4 if table.headers[1] == "Type" else 3] == "ok" for row in table.rows]
        assert True in ok and False in ok
        assert ok == sorted(ok)


def test_a_breach_and_an_unavailable_result_say_so() -> None:
    status = status_with_stale()
    cap = next(r for r in status.evaluation.results if r.rule == "single_stock_cap")
    drop = next(r for r in status.evaluation.results if r.rule == "review_drop")
    results = (
        replace(cap, status=ResultStatus.BREACH),
        replace(
            cap,
            status=ResultStatus.UNAVAILABLE,
            value=None,
            limit=None,
            reason="missing_type",
        ),
        replace(
            drop,
            status=ResultStatus.UNAVAILABLE,
            value=None,
            reason="history_incomplete",
            review_basis=None,
        ),
    )
    shown, drops = tables_of(
        replace(status, evaluation=replace(status.evaluation, results=results))
    )

    assert shown.rows[0][4] == "above limit (breach)"
    assert shown.rows[1][1:5] == ("unknown", "—", "—", "unavailable (missing_type)")
    assert drops.rows[0][1:] == (
        "—",
        "10.00%",
        "unavailable (history_incomplete)",
        "—",
        "—",
    )


def test_review_prices_show_two_decimals_and_keep_the_exact_basis() -> None:
    status = status_with_stale()
    exact = Decimal("522.6746268656716417910447761194029")
    review = next(
        each for each in status.evaluation.results if each.review_basis is not None
    )
    assert review.review_basis is not None
    basis = replace(
        review.review_basis, basis_price=exact, current_price=Decimal("384")
    )
    evaluation = replace(
        status.evaluation, results=(replace(review, review_basis=basis),)
    )
    shown = replace(status, evaluation=evaluation)

    for text in (rendered(shown), "\n".join(_policy(shown))):
        assert "522.67 (" in text and "384.00 (" in text and "522.674" not in text
    assert basis.basis_price == exact


def test_empty_policy_succeeds_with_nothing_to_check() -> None:
    evaluation = PolicyEvaluation(
        on=date(2026, 10, 2),
        settings_hash="synthetic-hash",
        settings_version=11,
        results=(),
    )

    assert "nothing to check" in rendered(PolicyStatus(evaluation, {}, empty=True))


def test_repeated_status_projection_is_byte_identical() -> None:
    inputs, identities = reference_input()
    evaluation = evaluate_policy(inputs)
    names = {identity: name for name, identity in identities.items()}
    status = PolicyStatus(evaluation, names, empty=False)
    first = rendered(status)
    second = rendered(status)

    assert first.encode() == second.encode()


# The one assembly of the policy inputs (spec 035, T002)


def _assembled(
    documented: dict[str, dict[str, Any]],
    reader: object = None,
) -> PolicyEvaluationInput:
    entries = (
        entry(
            "buy",
            "2026-09-28",
            "b1",
            instrument=A,
            quantity="10",
            price="100 DKK",
            amount="-1000 DKK",
        ),
        entry(
            "buy",
            "2026-09-30",
            "b2",
            instrument=D,
            quantity="5",
            price="200 DKK",
            amount="-1000 DKK",
        ),
    )
    rebuilt = build(entries, until=ON)
    account = AccountRebuild(
        AccountSettings(id="main", broker="nordnet", type="x", label="Main"),
        entries,
        rebuilt,
    )
    instruments = {
        A: InstrumentInfo(1, "Synthetic A", "XCSE", ReferenceFields(type="stock")),
        D: InstrumentInfo(
            2, "Synthetic D", "XCSE", ReferenceFields(type="etf", etf_kind="broad")
        ),
    }
    states = rebuilt.positions_on(ON)
    valuation = value_portfolio(
        ValuationInput(
            on=ON,
            base="DKK",
            top_n=5,
            settings_hash="synthetic-policy-hash",
            holdings=tuple(
                HoldingInput(
                    state.instrument,
                    instruments[state.instrument].reference,
                    (AccountPosition("main", state),),
                    PriceUsed(Decimal("100"), "DKK", ON, "recorded", Freshness.FRESH),
                    None,
                )
                for state in states
            ),
        )
    )
    return policy_inputs(
        settings_with(documented),
        effective_hash="synthetic-policy-hash",
        valuation=valuation,
        instruments=instruments,
        rebuilds=[account],
        calendars=FakeCalendars({"XCSE": (16, 0)}),
        policy_history_reader=reader,  # type: ignore[arg-type]
    )


def test_policy_inputs_assembles_what_the_status_evaluation_reads(
    documented: dict[str, dict[str, Any]],
) -> None:
    inputs = _assembled(documented)

    assert (inputs.on, inputs.base_currency) == (ON, "DKK")
    assert inputs.policy.settings_hash == "synthetic-policy-hash"
    assert [state.instrument for state in inputs.positions] == [A, D]
    assert inputs.reference_fields == {
        A: ReferenceFields(type="stock"),
        D: ReferenceFields(type="etf", etf_kind="broad"),
    }
    assert inputs.sleeves == {A: "core_stock", D: "core"}
    assert [lot.trade_date for lot in inputs.open_lots[A]] == [date(2026, 9, 28)]
    assert [lot.trade_date for lot in inputs.open_lots[D]] == [date(2026, 9, 30)]
    assert inputs.recent_high_inputs == {}
    results = evaluate_policy(inputs).results
    assert {result.instrument for result in results if result.instrument} == {A, D}


def test_a_recent_high_read_that_fails_leaves_the_evidence_empty(
    documented: dict[str, dict[str, Any]], caplog: pytest.LogCaptureFixture
) -> None:
    class Failing:
        def recent_histories(self, requests: tuple[Any, ...]) -> Any:
            raise RuntimeError("synthetic")

    caplog.set_level(logging.ERROR)
    inputs = _assembled(documented, Failing())

    assert inputs.recent_high_inputs == {}
    assert [record.getMessage() for record in caplog.records] == ["unexpected_error"]
