"""Nothing private reaches a log line or a span from the `status` valuation (spec 016,
US7-AS8, REQ-023, SC-009).

The readers are seeded with distinctive made-up ISINs, names, quantities, prices, rates
and an account label. The sections are made as `status` makes them, with the real log
and trace output, and every seeded value, and every value, weight and return of the
valuation, is looked for in what was written.
"""

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.performance.valuation import (
    InstrumentInfo,
    SnapshotPrice,
)
from agentic_investment_research.application.portfolio.positions import SnapshotHoldings
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import (
    LoggingSettings,
    Settings,
)
from agentic_investment_research.application.status import status_report
from agentic_investment_research.application.status.status import StatusReport
from agentic_investment_research.domain.market.market_data import FxRate, PricePoint
from agentic_investment_research.domain.performance.valuation import Valuation
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from agentic_investment_research.domain.portfolio.ledger import LedgerEntry
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.telemetry.logs import (
    silence,
    start_logging,
)
from agentic_investment_research.infrastructure.telemetry.traces import Tracing
from agentic_investment_research.interfaces import composition
from agentic_investment_research.interfaces.cli.main import main
from agentic_investment_research.interfaces.cli.render.status import print_status
from tests.support.brokers import loaded_mapping
from tests.support.ledger_helpers import entry
from tests.support.market_data_fakes import FakeCalendars
from tests.support.market_data_harness import CLOSES, make_isin, settings_with

pytestmark = pytest.mark.usefixtures("restored_process")

RUN_ID = "0123456789abcdef0123456789abcdef"
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
BANK = Identity(isin=make_isin("DK000000071"), mic="XCSE", currency="DKK")
TECH = Identity(isin=make_isin("US000000072"), mic="XNAS", currency="USD")
PAPER = Identity(isin=make_isin("DK000000073"), mic="XCSE", currency="DKK")
UNPRICED = Identity(isin=make_isin("DK000000074"), mic="XCSE", currency="DKK")
SEEDED = {
    "name_bank": "Plantedname Holdings A/S",
    "name_tech": "Zebrafinch Capital",
    "quantity": "424242.5",
    "price": "7771.123",
    "rate": "13.71337",
    "snapshot_price": "3331.777",
    "account_ref": "ACC-5551234-ZZ",
    "label": "Plantedlabel depot",
}
COUNT_FIELDS = {"accounts", "holdings", "unavailable", "stale"}
STANDARD = {"timestamp", "level", "logger", "event", "run_id", "correlation_id"}
FAILURE_TEXT = "Plantedfailure9988 reader said no"


def at(day: str, hour: int = 12) -> datetime:
    return datetime.fromisoformat(f"{day}T{hour:02}:00:00+00:00")


class Readers:
    """A `PositionsReader` and a `ValuationReader` of one account, with seeded values."""

    def __init__(self, fail: bool = False) -> None:
        self._fail = fail

    # Positions

    def ledger_entries(self, broker: str) -> tuple[LedgerEntry, ...]:
        q = SEEDED["quantity"]
        rows = [
            entry("buy", "2026-04-01", "b1", instrument=BANK, quantity=q,
                  price="7000 DKK", fees="0 DKK", amount="-2970000 DKK"),
            entry("buy", "2026-04-02", "b2", instrument=TECH, quantity=q,
                  price="500 USD", fees="0 DKK", amount="-1000000 DKK", fx="6.5"),
            entry("buy", "2026-04-03", "b3", instrument=PAPER, quantity="3",
                  price="100 DKK", fees="0 DKK", amount="-300 DKK"),
            entry("buy", "2026-04-04", "b4", instrument=UNPRICED, quantity="5",
                  price="100 DKK", fees="0 DKK", amount="-500 DKK"),
            entry("dividend", "2026-05-01", "d1", instrument=TECH, amount="12345.67 DKK"),
            entry("deposit", "2026-05-02", "c1", amount="4242.42 USD"),
        ]  # fmt: skip
        return tuple(rows)

    def current_holdings(self, broker: str) -> SnapshotHoldings | None:
        return None

    def instrument_names(self) -> Mapping[Identity, str]:
        return {BANK: SEEDED["name_bank"], TECH: SEEDED["name_tech"]}

    # Valuation

    def instruments(self) -> Mapping[Identity, InstrumentInfo]:
        if self._fail:
            raise RuntimeError(FAILURE_TEXT)
        return {
            BANK: InstrumentInfo(1, SEEDED["name_bank"], "XCSE", ReferenceFields(sector="Planted")),
            TECH: InstrumentInfo(2, SEEDED["name_tech"], "XNAS", ReferenceFields()),
            PAPER: InstrumentInfo(3, "Paper", "XCSE", ReferenceFields()),
            UNPRICED: InstrumentInfo(4, "Unpriced", "XCSE", ReferenceFields()),
        }  # fmt: skip

    def stored_prices(
        self, instrument_ids: Sequence[int], on: date
    ) -> Mapping[int, tuple[PricePoint, ...]]:
        def point(number: int, close: str, currency: str, as_of: str) -> PricePoint:
            return PricePoint(
                instrument_id=number,
                as_of=date.fromisoformat(as_of),
                close=Decimal(close),
                volume=None,
                currency=currency,
                adjusted=False,
                source="eodhd",
                retrieved_at=at(as_of),
                published_at=at(as_of, 16),
            )

        return {
            1: (point(1, SEEDED["price"], "DKK", "2026-12-11"),),
            2: (point(2, "611.5", "USD", "2026-12-04"),),  # old: stale
        }

    def snapshot_prices(self, broker: str) -> tuple[SnapshotPrice, ...]:
        return (
            SnapshotPrice(
                PAPER, Decimal(SEEDED["snapshot_price"]), "DKK", date(2026, 12, 10), at("2026-12-10", 20)
            ),
        )  # fmt: skip

    def base_rates(self, base: str, on: date) -> tuple[FxRate, ...]:
        return (
            FxRate(
                base="USD",
                quote="DKK",
                as_of=date(2026, 12, 11),
                rate=Decimal(SEEDED["rate"]),
                source="frankfurter",
                retrieved_at=at("2026-12-11"),
                published_at=at("2026-12-11"),
            ),
        )


@pytest.fixture
def loaded(documented: dict[str, dict[str, Any]]) -> LoadedSettings[Settings]:
    values = {area: dict(items) for area, items in documented.items()}
    values["portfolio"]["accounts"] = [
        {
            "id": SEEDED["account_ref"],
            "broker": "nordnet",
            "type": "regular",
            "label": SEEDED["label"],
        }
    ]
    return LoadedSettings(
        settings=settings_with(values),
        profile="dev",
        broker_mappings=(loaded_mapping("nordnet"),),
    )


def start(documented: dict[str, dict[str, Any]]) -> Tracing:
    values = documented["logging"]
    chosen = {**values["tracing"], "exporter": "console"}
    settings = LoggingSettings.model_validate({**values, "tracing": chosen})
    silence()
    start_logging(settings, RUN_ID)
    return Tracing(settings, RUN_ID)


def run_status(
    loaded: LoadedSettings[Settings], tracing: Tracing, readers: Readers
) -> Any:
    reconciliation, valuation = status_report.positions_and_valuation(
        loaded,
        readers,  # type: ignore[arg-type]
        readers,
        FakeCalendars(CLOSES),
        composition.status_files(loaded),
        FrozenClock(NOW),
    )
    span = tracing.provider.get_tracer(main.__module__).start_span("status")
    span.set_attributes(valuation.counts)
    span.end()
    return reconciliation, valuation


def written(capsys: pytest.CaptureFixture[str]) -> tuple[str, list[dict[str, Any]]]:
    output = capsys.readouterr().err
    return output, [json.loads(line) for line in output.splitlines()]


def figures_of(found: Valuation) -> list[str]:
    """Every value, weight and return of the valuation, as text of 7 digits or more."""
    texts: list[str] = []
    for each in found.holdings:
        for figure in (
            each.value_trading,
            each.value_base,
            each.cost_trading,
            each.cost_base,
            each.unrealised,
            each.price_effect,
            each.currency_effect,
        ):
            if isinstance(figure, Amount):
                texts.append(f"{figure.value:f}")
        for number in (each.weight, each.unrealised_pct):
            if isinstance(number, Decimal):
                texts.append(f"{number:f}")
    for line in found.cash:
        if isinstance(line.value_base, Amount):
            texts.append(f"{line.value_base.value:f}")
    if isinstance(found.portfolio.value, Amount):
        texts.append(f"{found.portfolio.value.value:f}")
    return [text.replace("-", "")[:8] for text in texts if len(text) >= 7]


def test_the_seeded_valuation_has_figures_stale_values_and_unavailable_ones(
    loaded: LoadedSettings[Settings], documented: dict[str, dict[str, Any]]
) -> None:
    _, found = run_status(loaded, start(documented), Readers())

    assert found.valuation is not None
    assert len(found.valuation.holdings) == 4
    assert found.valuation.unavailable  # the unpriced holding
    assert found.valuation.stale_values >= 1
    assert found.valuation.cash
    assert len(figures_of(found.valuation)) >= 10


def test_no_log_line_or_span_holds_a_seeded_value_or_a_figure(
    loaded: LoadedSettings[Settings],
    documented: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, found = run_status(loaded, start(documented), Readers())

    output, lines = written(capsys)
    assert lines
    for value in SEEDED.values():
        assert value not in output
    for private in (BANK, TECH, PAPER, UNPRICED):
        assert private.isin not in output
    for text in figures_of(found.valuation):
        assert text not in output
    for word in ("Planted", "Paper", "Unpriced", "price_missing", "USD", "DKK"):
        assert word not in output


def test_the_event_has_only_its_four_counts(
    loaded: LoadedSettings[Settings],
    documented: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, found = run_status(loaded, start(documented), Readers())

    _, lines = written(capsys)
    (event,) = [line for line in lines if line.get("event") == "portfolio_valued"]
    assert set(event) - STANDARD == COUNT_FIELDS
    assert all(type(event[name]) is int for name in COUNT_FIELDS)
    assert {name: event[name] for name in COUNT_FIELDS} == found.counts
    assert found.counts["accounts"] == 1 and found.counts["holdings"] == 4
    spans = [line for line in lines if "attributes" in line]
    assert spans
    for name in COUNT_FIELDS:
        assert spans[-1]["attributes"][name] == found.counts[name]


def test_a_failure_logs_the_error_type_and_not_its_text_and_leaves_the_rest(
    loaded: LoadedSettings[Settings],
    documented: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    start(documented)

    reconciliation, found = status_report.positions_and_valuation(
        loaded,
        Readers(),  # type: ignore[arg-type]
        Readers(fail=True),
        FakeCalendars(CLOSES),
        composition.status_files(loaded),
        FrozenClock(NOW),
    )

    output, lines = written(capsys)
    assert found.failed is True and found.valuation is None
    assert reconciliation.failed is False  # the other section is untouched
    assert FAILURE_TEXT not in output
    assert "Plantedfailure" not in output
    errors = [line for line in lines if line.get("event") == "unexpected_error"]
    assert [e["error_type"] for e in errors] == ["RuntimeError"]
    assert not any(line.get("event") == "portfolio_valued" for line in lines)
    assert any(line.get("event") == "positions_reconciled" for line in lines)


def test_a_failure_of_the_rebuild_fails_both_sections_and_logs_once(
    loaded: LoadedSettings[Settings],
    documented: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    start(documented)

    class Broken(Readers):
        def ledger_entries(self, broker: str) -> tuple[LedgerEntry, ...]:
            raise RuntimeError(FAILURE_TEXT)

    reconciliation, found = status_report.positions_and_valuation(
        loaded,
        Broken(),  # type: ignore[arg-type]
        Readers(),
        FakeCalendars(CLOSES),
        composition.status_files(loaded),
        FrozenClock(NOW),
    )

    output, lines = written(capsys)
    assert reconciliation.failed is True and found.failed is True
    assert FAILURE_TEXT not in output
    assert len([line for line in lines if line.get("event") == "unexpected_error"]) == 1


def test_no_account_logs_no_event(
    documented: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    start(documented)
    nothing = LoadedSettings(settings=settings_with(documented), profile="dev")

    _, found = status_report.positions_and_valuation(
        nothing,
        Readers(),  # type: ignore[arg-type]
        Readers(),
        FakeCalendars(CLOSES),
        composition.status_files(nothing),
        FrozenClock(NOW),
    )

    _, lines = written(capsys)
    assert found.empty is True
    assert not any(line.get("event") == "portfolio_valued" for line in lines)


def test_a_failing_policy_keeps_the_valuation_and_says_so(
    loaded: LoadedSettings[Settings],
    documented: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(inputs: object) -> None:
        raise RuntimeError(FAILURE_TEXT)

    monkeypatch.setattr(status_report, "evaluate_policy", broken)

    _, found = run_status(loaded, start(documented), Readers())

    output, lines = written(capsys)
    assert found.failed is False and found.valuation is not None
    assert found.policy is None and found.policy_failed is True
    assert FAILURE_TEXT not in output
    errors = [line for line in lines if line.get("event") == "unexpected_error"]
    assert [e["error_type"] for e in errors] == ["RuntimeError"]
    assert any(line.get("event") == "portfolio_valued" for line in lines)

    print_status(StatusReport((), 0, no_accounts=True, valuation=found))
    shown = capsys.readouterr().out
    assert "Portfolio value" in shown
    assert "Current investment policy\n  Policy could not be checked.\n" in shown
