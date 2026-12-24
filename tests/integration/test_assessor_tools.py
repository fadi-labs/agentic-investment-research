"""The assessor tools on the stored reference portfolio R (spec 036, T015, REQ-002,
REQ-003, US2-AS8, US5-AS3): they agree with what `status` computes, give the same answer
twice, change no row and send no request.
"""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from agentic_investment_research.application.assessor_results import (
    percent,
    policy_result,
    shown,
)
from agentic_investment_research.application.settings_models import DatabaseSettings
from agentic_investment_research.application.status import StatusReport
from agentic_investment_research.domain.allowlist import Narrowing
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.interfaces import composition
from tests.assessor_cases import D, N
from tests.integration.assessor_support import (
    every_call,
    loaded_for,
    seed,
    tools_for,
)
from tests.integration.research_support import migrated  # noqa: F401
from tests.integration.test_research_tools_readonly import row_counts
from tests.network_guard import attempts
from tests.returns_app import NOW


@pytest.fixture
def status(
    migrated: DatabaseSettings,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> StatusReport:
    seed(migrated)
    # `status` names files under the current folder: not those of the repository
    monkeypatch.chdir(tmp_path)
    return composition.read_status(loaded_for(migrated), FrozenClock(NOW))


def result(db: DatabaseSettings, name: str, **arguments: Any) -> dict[str, Any]:
    found = tools_for(db).call(name, arguments)
    assert not hasattr(found, "code"), found.payload
    return found.payload


def test_the_reference_weights_are_those_of_status(
    migrated: DatabaseSettings,  # noqa: F811
    status: StatusReport,
) -> None:
    assert status.valuation is not None and status.valuation.valuation is not None
    valuation = status.valuation.valuation

    found = result(migrated, "get_exposure")["portfolio"]

    weights = {each["isin"]: each["weight_pct"] for each in found["holdings"]}
    assert (weights[N.isin], weights[D.isin]) == ("16.00", "10.00")
    assert weights == {
        each.instrument.isin: percent(each.weight)
        for each in valuation.holdings
        if isinstance(each.weight, Decimal)
    }
    assert isinstance(valuation.exposure, tuple)
    assert found["exposure"] == {
        name: [
            {
                "name": group.key,
                "weight_pct": percent(group.weight),
                "stale": bool(group.coverage.stale),
            }
            for group in each.groups
        ]
        for each in valuation.exposure
        for dimension, name in (
            ("currency", "by_currency"),
            ("sector", "by_sector"),
            ("geography", "by_region"),
        )
        if each.dimension == dimension
    }


def test_the_policy_results_are_those_of_status(
    migrated: DatabaseSettings,  # noqa: F811
    status: StatusReport,
) -> None:
    assert status.policy is not None
    evaluation = status.policy.evaluation
    expected = [
        policy_result(each, evaluation.on, Narrowing())
        for each in evaluation.results
        if each.instrument is None or each.instrument.isin == N.isin
    ]

    found = result(
        migrated, "check_policy", isin=N.isin, exchange=None, weight_pct=None
    )
    sale = result(migrated, "simulate_sale", isin=N.isin, exchange=None, weight_pct=5)

    assert found["portfolio"]["policy"]["results"] == expected
    assert sale["portfolio"]["simulation"]["before"]["results"] == expected


def test_the_risk_figures_are_those_of_status(
    migrated: DatabaseSettings,  # noqa: F811
    status: StatusReport,
) -> None:
    assert status.risk is not None and status.risk.result is not None
    portfolio = status.risk.result.portfolio
    assert isinstance(portfolio.volatility, Decimal)
    assert isinstance(portfolio.max_drawdown, Decimal)

    analytics = result(migrated, "get_risk", isin=None, exchange=None)["portfolio"][
        "analytics"
    ]

    assert analytics["volatility_pct"] == shown(portfolio.volatility)
    assert analytics["max_drawdown_pct"] == shown(portfolio.max_drawdown)
    assert analytics["top_n_weight_pct"] == "92.00"
    assert len(analytics["holdings"]) == 6


def test_two_runs_are_equal_apart_from_the_time_and_nothing_is_written(
    migrated: DatabaseSettings,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed(migrated)
    before = row_counts(migrated)
    assert before["transactions"] > 0 and before["price_points"] > 0
    sent: list[object] = []

    def refuse(*args: Any, **kwargs: Any) -> Any:
        sent.append(args)
        raise AssertionError("a tool sent a request")

    monkeypatch.setattr(httpx.Client, "send", refuse)
    monkeypatch.setattr(httpx.AsyncClient, "send", refuse)
    guarded = len(attempts())

    first = every_call(tools_for(migrated))
    second = every_call(
        composition.make_assessor_tools(
            loaded_for(migrated), FrozenClock(NOW + timedelta(minutes=1))
        )
    )

    for (name, one), (_, other) in zip(first, second, strict=True):
        left, right = dict(one.payload), dict(other.payload)
        left.pop("generated_at", None)
        right.pop("generated_at", None)
        assert left == right, name
    assert row_counts(migrated) == before
    assert sent == []
    assert len(attempts()) == guarded
