"""Policy evaluation and purchase simulations on the synthetic demo installation."""

import logging
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.policy import (
    investment_policy,
    recent_high_inputs,
)
from agentic_investment_research.application.positions import (
    PositionsConfig,
    rebuild_accounts,
    today_in,
)
from agentic_investment_research.application.settings import (
    LoadedSettings,
    settings_hash,
)
from agentic_investment_research.application.settings_models import Settings
from agentic_investment_research.application.valuation import ValuationConfig
from agentic_investment_research.domain.broker_export import Amount
from agentic_investment_research.domain.figures import Missing, ValuationReason
from agentic_investment_research.domain.instruments import (
    Identity,
    ReferenceFields,
    assign_sleeve_fields,
)
from agentic_investment_research.domain.investment_policy import (
    PolicyEvaluationInput,
    PurchaseSimulation,
    evaluate_policy,
)
from agentic_investment_research.domain.ledger import CONTEXT, EXACT
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.policy import (
    PostgresPolicyReader,
)
from agentic_investment_research.infrastructure.database.positions import (
    PostgresPositionsReader,
)
from agentic_investment_research.infrastructure.database.valuation import (
    PostgresValuationReader,
)
from agentic_investment_research.infrastructure.market_data.calendars import (
    ExchangeCalendars,
)
from agentic_investment_research.infrastructure.replay import ReplayProviderTransport
from agentic_investment_research.interfaces import composition
from tests.brokers import SAMPLES
from tests.integration.test_demo_portfolio import (
    DEMO,
    confirm,
    example_loaded,  # noqa: F401
    give,
    ledger,
    loaded,  # noqa: F401
    run,
)
from tests.integration.test_valuation import NOW, status_at
from tests.market_data_contract import PROVIDERS
from tests.market_data_fakes import RecordingSleeper


@pytest.fixture(autouse=True)
def recorded_provider_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIR_PROVIDERS__EODHD_API_KEY", "synthetic-recording-key")


@pytest.fixture
def imported_policy_demo(root, loaded) -> object:  # noqa: F811
    give(
        root,
        DEMO / "nordnet/transactions-2026-h1.csv",
        DEMO / "nordnet/transactions-2026-q2-q3.csv",
        DEMO / "nordnet/holdings.csv",
    )
    summary = composition.run_import(
        loaded,
        confirm,
        FrozenClock(NOW),
        transport=ReplayProviderTransport(PROVIDERS / "demo"),
        sleeper=RecordingSleeper(),
    )
    assert summary.succeeded and summary.market_data is not None
    return loaded


def _policy_inputs(
    loaded,  # noqa: F811
    now: datetime,
) -> tuple[PolicyEvaluationInput, dict[str, object]]:  # noqa: F811
    clock = FrozenClock(now)
    report = composition.read_status(loaded, clock)
    assert report.valuation is not None and report.valuation.valuation is not None
    valuation = report.valuation.valuation
    settings = loaded.settings
    positions_reader = PostgresPositionsReader(settings.database)
    positions_config = PositionsConfig.from_settings(settings)
    rebuilds = rebuild_accounts(
        positions_reader,
        settings.portfolio.accounts,
        loaded.broker_mappings,
        positions_config,
        today_in(clock, positions_config),
    )
    valuation_reader = PostgresValuationReader(settings.database)
    instruments = valuation_reader.instruments()
    references = {
        holding.instrument: holding.reference for holding in valuation.holdings
    }
    sleeves = {
        identity: assign_sleeve_fields(
            identity, info.reference, settings.portfolio.sleeve_rules
        ).sleeve
        for identity, info in instruments.items()
        if identity in references
    }
    open_lots = {
        identity: tuple(
            lot
            for account in rebuilds
            for lot in account.rebuilt.lots
            if lot.instrument == identity and lot.remaining_quantity > 0
        )
        for identity in references
    }
    states = tuple(
        state
        for account in rebuilds
        for state in account.rebuilt.positions_on(valuation.on)
    )
    policy = investment_policy(
        settings,
        effective_hash=settings_hash(settings, loaded.broker_mappings),
    )
    recent = recent_high_inputs(
        valuation,
        open_lots,
        sleeves,
        {identity: info.id for identity, info in instruments.items()},
        policy,
        PostgresPolicyReader(settings.database),
        ExchangeCalendars(),
        ValuationConfig.from_settings(settings),
    )
    return (
        PolicyEvaluationInput(
            on=valuation.on,
            base_currency=valuation.base,
            policy=policy,
            valuation=valuation,
            positions=states,
            reference_fields=references,
            sleeves=sleeves,
            recent_high_inputs=recent,
            open_lots=open_lots,
        ),
        {info.name: (identity, info) for identity, info in instruments.items()},
    )


def _simulate_policy_purchase(
    loaded_settings: LoadedSettings[Settings],
    inputs: PolicyEvaluationInput,
    candidate: Identity,
    amount: Amount,
    *,
    clock: Clock | None = None,
) -> PurchaseSimulation:
    return composition.simulate_policy_purchase(
        loaded_settings,
        inputs,
        candidate,
        amount,
        valuation_reader=PostgresValuationReader(loaded_settings.settings.database),
        calendars=ExchangeCalendars(),
        clock=FrozenClock(NOW) if clock is None else clock,
    )


def test_demo_current_policy_and_candidate_simulations_match_spec(
    imported_policy_demo,
) -> None:
    inputs, instruments = _policy_inputs(imported_policy_demo, NOW)
    names = {identity: name for name, (identity, _) in instruments.items()}
    evaluation = evaluate_policy(inputs)
    by_name = {
        names[result.instrument]: result
        for result in evaluation.results
        if result.instrument is not None and result.rule.value != "review_drop"
    }

    assert evaluation.on.isoformat() == "2026-10-02"
    expected_values = {
        "Synthetic Shipping A/S": Decimal("22400"),
        "Synthetic Danish Index ETF": Decimal("10130"),
        "Synthetic Software Inc": Decimal("14816.7525"),
        "Synthetic Europe ETF": Decimal("11741.7396"),
        "Synthetic Sector ETF": Decimal("20000"),
        "Synthetic Falling Stock": Decimal("8000"),
        "Synthetic Opportunity One": Decimal("8000"),
        "Synthetic Opportunity Two": Decimal("8000"),
    }
    expected_statuses = {
        "Synthetic Shipping A/S": "over_limit_existing",
        "Synthetic Danish Index ETF": "ok",
        "Synthetic Software Inc": "over_limit_existing",
        "Synthetic Europe ETF": "ok",
        "Synthetic Sector ETF": "over_limit_existing",
        "Synthetic Falling Stock": "over_limit_existing",
        "Synthetic Opportunity One": "over_limit_existing",
        "Synthetic Opportunity Two": "over_limit_existing",
    }
    for name, value in expected_values.items():
        assert by_name[name].value == CONTEXT.divide(value, Decimal("103088.4921"))
        assert by_name[name].status == expected_statuses[name]
    assert by_name["Synthetic Danish Index ETF"].limit is None
    assert by_name["Synthetic Europe ETF"].limit is None
    assert set(name for name in by_name) >= {
        "Synthetic Shipping A/S",
        "Synthetic Sector ETF",
        "Synthetic Falling Stock",
        "Synthetic Opportunity One",
        "Synthetic Opportunity Two",
    }
    assert by_name["Synthetic Sector ETF"].status == "over_limit_existing"
    assert by_name["Synthetic Falling Stock"].status == "over_limit_existing"
    assert by_name["Synthetic Opportunity One"].status == "over_limit_existing"
    assert by_name["Synthetic Opportunity Two"].status == "over_limit_existing"
    assert by_name["Synthetic Sector ETF"].value == CONTEXT.divide(
        Decimal("20000"), Decimal("103088.4921")
    )
    assert by_name["Synthetic Opportunity One"].rule.value == "single_stock_cap"

    falling = next(
        result
        for result in evaluation.results
        if result.instrument == by_name["Synthetic Falling Stock"].instrument
        and result.rule.value == "review_drop"
    )
    opportunity_one = next(
        result
        for result in evaluation.results
        if result.instrument == by_name["Synthetic Opportunity One"].instrument
        and result.rule.value == "review_drop"
    )
    opportunity_two = next(
        result
        for result in evaluation.results
        if result.instrument == by_name["Synthetic Opportunity Two"].instrument
        and result.rule.value == "review_drop"
    )
    assert falling.value == Decimal("0.2") and falling.status == "warn"
    assert opportunity_one.value == Decimal("0.2") and opportunity_one.status == "warn"
    assert opportunity_two.value == Decimal(0) and opportunity_two.status == "ok"
    assert evaluation.results[-1].value == EXACT.add(
        CONTEXT.divide(Decimal("8000"), Decimal("103088.4921")),
        CONTEXT.divide(Decimal("8000"), Decimal("103088.4921")),
    )

    before_simulations = ledger(imported_policy_demo, "nordnet")
    candidate, _candidate_info = instruments["Synthetic Candidate Stock"]
    new_stock = _simulate_policy_purchase(
        imported_policy_demo,
        inputs,
        candidate,
        Amount(Decimal(8000), "DKK"),
    )
    candidate_cap = next(
        result
        for result in new_stock.after.results
        if result.instrument == candidate and result.rule.value == "single_stock_cap"
    )
    assert new_stock.kind == "new_position"
    assert candidate_cap.value == CONTEXT.divide(Decimal(8000), Decimal("111088.4921"))
    assert candidate_cap.status == "warn"

    candidate, _candidate_info = instruments["Synthetic Candidate Opportunity"]
    new_opportunity = _simulate_policy_purchase(
        imported_policy_demo,
        inputs,
        candidate,
        Amount(Decimal(1000), "DKK"),
    )
    own_cap = next(
        result
        for result in new_opportunity.after.results
        if result.instrument == candidate and result.rule.value == "single_stock_cap"
    )
    opportunity_cap = next(
        result
        for result in new_opportunity.after.results
        if result.rule.value == "opportunity_sleeve_cap"
    )
    assert own_cap.value == CONTEXT.divide(Decimal(1000), Decimal("104088.4921"))
    assert own_cap.status == "ok"
    assert opportunity_cap.value == CONTEXT.divide(
        Decimal("17000"), Decimal("104088.4921")
    )
    assert opportunity_cap.status == "warn"

    shipping = instruments["Synthetic Shipping A/S"][0]
    top_up = _simulate_policy_purchase(
        imported_policy_demo,
        inputs,
        shipping,
        Amount(Decimal(1000), "DKK"),
    )
    ship_cap = next(
        result
        for result in top_up.after.results
        if result.instrument == shipping and result.rule.value == "single_stock_cap"
    )
    assert top_up.kind == "top_up"
    assert ship_cap.value == CONTEXT.divide(Decimal("23400"), Decimal("104088.4921"))
    assert ship_cap.status == "over_limit_existing"
    assert "allowed" in (ship_cap.note or "")

    all_scope_inputs = replace(
        inputs,
        policy=replace(inputs.policy, limit_scope="all_positions"),
    )
    all_scope_settings = imported_policy_demo.settings.model_copy(
        update={
            "policy": imported_policy_demo.settings.policy.model_copy(
                update={"limit_scope": "all_positions"}
            )
        }
    )
    all_scope_top_up = _simulate_policy_purchase(
        replace(imported_policy_demo, settings=all_scope_settings),
        all_scope_inputs,
        shipping,
        Amount(Decimal(1000), "DKK"),
    )
    assert (
        next(
            result
            for result in all_scope_top_up.after.results
            if result.instrument == shipping and result.rule.value == "single_stock_cap"
        ).status
        == "breach"
    )

    # Derive a second synthetic listing from the database-backed demo valuation.
    # The test database remains the source of all original holdings and positions.
    shipping = instruments["Synthetic Shipping A/S"][0]
    candidate = Identity(isin=shipping.isin, mic="XNAS", currency="USD")
    source = next(
        holding
        for holding in inputs.valuation.holdings
        if holding.instrument == shipping
    )
    assert isinstance(source.value_base, Amount)
    assert isinstance(inputs.valuation.portfolio.value, Amount)
    grouped_total = inputs.valuation.portfolio.value.value + source.value_base.value
    original_holdings = tuple(
        replace(
            holding,
            weight=CONTEXT.divide(holding.value_base.value, grouped_total),
        )
        if isinstance(holding.value_base, Amount)
        else holding
        for holding in inputs.valuation.holdings
    )
    candidate_holding = replace(
        source,
        instrument=candidate,
        weight=CONTEXT.divide(source.value_base.value, grouped_total),
        reference=ReferenceFields(type="etf", etf_kind="broad"),
    )
    grouped_valuation = replace(
        inputs.valuation,
        holdings=(*original_holdings, candidate_holding),
        portfolio=replace(
            inputs.valuation.portfolio,
            value=Amount(grouped_total, "DKK"),
        ),
    )
    shipping_state = next(
        state for state in inputs.positions if state.instrument == shipping
    )
    grouped_inputs = replace(
        inputs,
        valuation=grouped_valuation,
        positions=(*inputs.positions, replace(shipping_state, instrument=candidate)),
        reference_fields={
            **inputs.reference_fields,
            candidate: ReferenceFields(type="etf", etf_kind="broad"),
        },
        sleeves={**inputs.sleeves, candidate: "core"},
        policy=replace(inputs.policy, max_broad_etf_weight=Decimal("0.08")),
    )
    grouped_result = evaluate_policy(grouped_inputs)
    isin_group = next(
        group for group in grouped_result.cap_groups if group.key.isin == shipping.isin
    )
    assert isin_group.classification_conflict
    assert isin_group.governing_result.rule.value == "single_stock_cap"
    assert isin_group.governing_result.value == CONTEXT.divide(
        source.value_base.value * 2, grouped_total
    )
    assert (
        sum(
            result.instrument in {shipping, candidate}
            and result.rule.value == "review_drop"
            for result in grouped_result.results
        )
        == 2
    )
    reordered = evaluate_policy(
        replace(
            grouped_inputs,
            valuation=replace(
                grouped_valuation,
                holdings=tuple(reversed(grouped_valuation.holdings)),
            ),
            positions=tuple(reversed(grouped_inputs.positions)),
        )
    )
    assert reordered.cap_groups == grouped_result.cap_groups
    incomplete_holding = replace(
        candidate_holding,
        value_base=Missing(ValuationReason.FX_RATE_MISSING),
        weight=Missing(ValuationReason.FX_RATE_MISSING),
    )
    incomplete = evaluate_policy(
        replace(
            grouped_inputs,
            valuation=replace(
                grouped_valuation,
                holdings=(*original_holdings, incomplete_holding),
            ),
        )
    )
    incomplete_group = next(
        group for group in incomplete.cap_groups if group.key.isin == shipping.isin
    )
    assert incomplete_group.governing_result.status.value == "unavailable"
    assert incomplete_group.governing_result.reason == "fx_rate_missing"
    assert ledger(imported_policy_demo, "nordnet") == before_simulations

    broad_policy = replace(
        inputs.policy,
        max_broad_etf_weight=Decimal("0.10"),
    )
    broad_default = evaluate_policy(replace(inputs, policy=broad_policy))
    europe, _ = instruments["Synthetic Europe ETF"]
    europe_cap = next(
        result
        for result in broad_default.results
        if result.instrument == europe and result.rule.value == "broad_etf_cap"
    )
    assert europe_cap.value == CONTEXT.divide(
        Decimal("11741.7396"), Decimal("103088.4921")
    )
    assert europe_cap.status == "over_limit_existing"
    broad_all = evaluate_policy(
        replace(inputs, policy=replace(broad_policy, limit_scope="all_positions"))
    )
    assert (
        next(
            result
            for result in broad_all.results
            if result.instrument == europe and result.rule.value == "broad_etf_cap"
        ).status
        == "breach"
    )


def test_demo_stale_status_keeps_calculated_policy_results(
    imported_policy_demo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    stale = datetime(2026, 10, 8, 9, tzinfo=UTC)
    output = status_at(imported_policy_demo, monkeypatch, capsys, stale)
    assert "Current investment policy" in output
    assert "[stale]" in output
    assert "over_limit_existing — info (above cap)" in output

    before_holdings, before_transactions = ledger(imported_policy_demo, "nordnet")
    inputs, instruments = _policy_inputs(imported_policy_demo, stale)
    shipping = instruments["Synthetic Shipping A/S"][0]
    simulation = _simulate_policy_purchase(
        imported_policy_demo,
        inputs,
        shipping,
        Amount(Decimal(1000), "DKK"),
        clock=FrozenClock(stale),
    )
    cap = next(
        each
        for each in simulation.after.results
        if each.instrument == shipping and each.rule.value == "single_stock_cap"
    )
    assert cap.value == CONTEXT.divide(Decimal(23400), Decimal("104088.4921"))
    assert cap.status == "over_limit_existing" and cap.stale
    after_holdings, after_transactions = ledger(imported_policy_demo, "nordnet")
    assert (
        after_holdings == before_holdings and after_transactions == before_transactions
    )


def test_status_logs_only_counts_and_is_repeatable(
    imported_policy_demo,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    first = composition.read_status(imported_policy_demo, FrozenClock(NOW))
    second = composition.read_status(imported_policy_demo, FrozenClock(NOW))

    assert first == second
    logs = caplog.text
    assert "DK0000000118" not in logs
    assert "560.00" not in logs
    assert "22400" not in logs
    assert "40" not in logs


def test_examplebroker_demo_remains_isolated_and_unchanged(
    root,
    example_loaded,  # noqa: F811
) -> None:  # noqa: F811
    give(
        root,
        SAMPLES / "examplebroker/transactions.csv",
        SAMPLES / "examplebroker/holdings.csv",
        DEMO / "examplebroker/transactions.csv",
        DEMO / "examplebroker/holdings.csv",
    )
    assert run(example_loaded).succeeded
    holdings, transactions = ledger(example_loaded, "examplebroker")
    assert len(transactions) == 14
    assert len(holdings) == 2
