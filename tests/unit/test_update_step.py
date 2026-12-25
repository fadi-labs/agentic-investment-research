"""The order of the update step, its lock and what a failure leaves running (spec 037,
research R1). Nothing connects: the ledger and each step are stand-ins."""

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from agentic_investment_research.application.evidence.evidence_update import (
    EvidenceSummary,
)
from agentic_investment_research.application.market.market_data import MarketDataSummary
from agentic_investment_research.application.portfolio.instruments import (
    ResolutionSummary,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.application.update import update_step
from agentic_investment_research.application.update.importing import ImportSummary
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.interfaces import composition

NOW = datetime(2026, 12, 24, 8, tzinfo=UTC)
RESOLVED = ResolutionSummary(0, 0, 0, 0, 0, False)


@pytest.fixture
def loaded(root: Path, monkeypatch: pytest.MonkeyPatch) -> LoadedSettings[Settings]:
    monkeypatch.chdir(root)
    for name in list(os.environ):
        if name.upper().startswith("AIR_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv(
        "AIR_BROKERS__ACCOUNT_HASH_KEY", "synthetic-hash-key-for-tests-0001"
    )
    account = {"id": "a", "broker": "nordnet", "type": "regular", "label": "Synthetic"}
    monkeypatch.setenv("AIR_PORTFOLIO__ACCOUNTS", json.dumps([account]))
    return composition.load_settings()


class Steps:
    """Stands for every part of the step, and keeps what ran in which order."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.ran: list[str] = []
        self.market_error: Exception | None = None
        self.instruments_error: Exception | None = None
        self.evidence = EvidenceSummary(nothing_to_fetch=True)
        monkeypatch.setattr(update_step, "import_exports", self._files)
        monkeypatch.setattr(update_step, "resolve_instruments", self._instruments)

    @contextmanager
    def exclusive(self) -> Iterator[None]:
        self.ran.append("lock")
        yield
        self.ran.append("unlock")

    def _files(self, **arguments: Any) -> ImportSummary:
        self.ran.append("files")
        return ImportSummary(())

    def _instruments(self, *args: Any, **options: Any) -> ResolutionSummary:
        self.ran.append("instruments")
        if self.instruments_error is not None:
            raise self.instruments_error
        return RESOLVED

    def _market(self) -> MarketDataSummary:
        self.ran.append("market")
        if self.market_error is not None:
            raise self.market_error
        return MarketDataSummary(sources={})

    def _evidence(self) -> EvidenceSummary:
        self.ran.append("evidence")
        return self.evidence

    def run(self, loaded: LoadedSettings[Settings]) -> ImportSummary:
        return update_step.run_update(
            loaded,
            lambda name, day: None,
            FrozenClock(NOW),
            folder=None,  # type: ignore[arg-type]
            reader=None,  # type: ignore[arg-type]
            ledger=self,  # type: ignore[arg-type]
            instruments=None,  # type: ignore[arg-type]
            update_market=self._market,
            update_evidence=self._evidence,
        )


def test_files_instruments_market_and_evidence_run_in_order_under_the_lock(
    loaded: LoadedSettings[Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    steps = Steps(monkeypatch)

    summary = steps.run(loaded)

    assert steps.ran == [
        "lock",
        "files",
        "instruments",
        "market",
        "evidence",
        "unlock",
    ]
    assert summary.evidence == steps.evidence
    assert summary.market_data == MarketDataSummary(sources={})


def test_a_failed_market_update_does_not_stop_the_evidence(
    loaded: LoadedSettings[Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    steps = Steps(monkeypatch)
    steps.market_error = RuntimeError("synthetic")

    summary = steps.run(loaded)

    assert steps.ran[-3:] == ["market", "evidence", "unlock"]
    assert summary.market_data_failed is True
    assert summary.evidence == steps.evidence
    assert summary.succeeded


def test_a_failed_instrument_resolution_ends_the_run_and_fails_it(
    loaded: LoadedSettings[Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    steps = Steps(monkeypatch)
    steps.instruments_error = RuntimeError("synthetic")

    summary = steps.run(loaded)

    assert steps.ran == ["lock", "files", "instruments", "unlock"]
    assert summary.instruments_failed is True
    assert summary.evidence is None
    assert not summary.succeeded
