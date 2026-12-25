"""The entry of the assessor tools (spec 036, T005, T009, T016): strict definitions, bad
calls as tool errors, the listing a name means, and the conversion of `weight_pct`.
Every name and value is made up."""

import json
import logging
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.assessor import (
    assessor_results,
    assessor_tools,
)
from agentic_investment_research.application.assessor.assessor_tools import ToolResult
from agentic_investment_research.application.research_tool_names import TOOL_NAMES
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import Identity
from tests.support.assessor_cases import D2, HELD, C, D, N, Rig, U, build_rig

Documented = dict[str, dict[str, Any]]
TRADES = ("simulate_purchase", "simulate_sale")
UNKNOWN = "US0000000002"


@pytest.fixture
def rig(documented: Documented) -> Rig:
    return build_rig(documented)


def arguments(name: str, identity: Identity = D, **changes: Any) -> dict[str, Any]:
    if name == "get_exposure":
        return {**changes}
    found: dict[str, Any] = {"isin": identity.isin, "exchange": None}
    if name != "get_risk":
        found["weight_pct"] = 5
    return {**found, **changes}


# US5-AS1: five strict definitions


def test_there_are_five_definitions_with_the_contracts_arguments(rig: Rig) -> None:
    definitions = rig.tools.definitions()

    assert [each.name for each in definitions] == [
        "get_exposure",
        "check_policy",
        "get_risk",
        "simulate_purchase",
        "simulate_sale",
    ]
    fields = {each.name: list(each.parameters["properties"]) for each in definitions}
    assert fields == {
        "get_exposure": [],
        "check_policy": ["isin", "exchange", "weight_pct"],
        "get_risk": ["isin", "exchange"],
        "simulate_purchase": ["isin", "exchange", "weight_pct"],
        "simulate_sale": ["isin", "exchange", "weight_pct"],
    }


def test_every_definition_is_strict_and_no_argument_can_carry_a_size(rig: Rig) -> None:
    for each in rig.tools.definitions():
        parameters = each.parameters
        assert each.strict and parameters["type"] == "object"
        assert parameters["required"] == list(parameters["properties"])
        assert parameters["additionalProperties"] is False
        for name, schema in parameters["properties"].items():
            assert name in {"isin", "exchange", "weight_pct"}
            if name == "weight_pct":
                assert schema["maximum"] == 100 and schema["exclusiveMinimum"] == 0


def test_the_optional_arguments_are_nullable(rig: Rig) -> None:
    nullable = {
        (each.name, name)
        for each in rig.tools.definitions()
        for name, schema in each.parameters["properties"].items()
        if "null" in schema["type"]
    }

    assert nullable == {
        ("check_policy", "exchange"),
        ("check_policy", "weight_pct"),
        ("get_risk", "isin"),
        ("get_risk", "exchange"),
        ("simulate_purchase", "exchange"),
        ("simulate_sale", "exchange"),
    }


# US5-AS2: every bad call is a tool error that names the argument and no value


@pytest.mark.parametrize("name", ["check_policy", *TRADES])
@pytest.mark.parametrize(
    "value",
    [0, -1, 100.5, 10**400, float("nan"), float("inf"), "5", True, [5]],
    ids=["zero", "below", "above", "huge", "nan", "inf", "text", "bool", "list"],
)
def test_a_bad_weight_is_refused(rig: Rig, name: str, value: object) -> None:
    found = rig.error(name, arguments(name, weight_pct=value))

    assert (found.code, found.argument) == ("invalid_arguments", "weight_pct")


@pytest.mark.parametrize(
    ("name", "changes", "argument"),
    [
        ("check_policy", {"isin": "not an isin"}, "isin"),
        ("check_policy", {"isin": None}, "isin"),
        ("check_policy", {"exchange": "COPENHAGEN"}, "exchange"),
        ("check_policy", {"exchange": 1}, "exchange"),
        ("check_policy", {"amount": 8000}, "amount"),
        ("simulate_sale", {"weight_pct": None}, "weight_pct"),
        ("simulate_purchase", {"quantity": 1}, "quantity"),
        ("get_exposure", {"isin": "DK0000000019"}, "isin"),
        ("get_risk", {"isin": None, "exchange": "XCSE"}, "exchange"),
        ("get_risk", {"weight_pct": 5}, "weight_pct"),
    ],
)
def test_a_bad_argument_is_named(
    rig: Rig, name: str, changes: Mapping[str, Any], argument: str
) -> None:
    found = rig.error(name, arguments(name, **changes))

    assert (found.code, found.argument) == ("invalid_arguments", argument)


@pytest.mark.parametrize("name", ["check_policy", "get_risk", *TRADES])
def test_a_missing_argument_is_named(rig: Rig, name: str) -> None:
    given = arguments(name)
    del given["exchange"]

    found = rig.error(name, given)

    assert (found.code, found.argument) == ("invalid_arguments", "exchange")


def test_arguments_that_are_not_an_object_are_refused(rig: Rig) -> None:
    assert rig.error("get_exposure", [1]).code == "invalid_arguments"
    assert rig.error("get_exposure", None).code == "invalid_arguments"


@pytest.mark.parametrize("name", ["get_news", "sell", 5, None])
def test_an_unknown_tool_is_refused(rig: Rig, name: object) -> None:
    assert rig.error(name, {}).code == "unknown_tool"


@pytest.mark.parametrize("name", ["check_policy", "get_risk", *TRADES])
def test_an_unknown_isin_is_refused(rig: Rig, name: str) -> None:
    found = rig.error(name, arguments(name, isin=UNKNOWN))

    assert (found.code, found.argument) == ("unknown_instrument", "isin")


@pytest.mark.parametrize("name", ["get_risk", "simulate_sale"])
def test_an_exchange_given_as_a_market_code_is_accepted(rig: Rig, name: str) -> None:
    found = rig.tools.call(name, arguments(name, D, exchange="XCSE"))

    assert isinstance(found, ToolResult)


def test_a_bad_exchange_of_get_risk_is_refused(rig: Rig) -> None:
    found = rig.error("get_risk", {"isin": D.isin, "exchange": "xcse"})

    assert (found.code, found.argument) == ("invalid_arguments", "exchange")


# R4: which listing is meant


def two_listings(documented: Documented) -> Rig:
    return build_rig(documented, held={**HELD, D2: (125, 100)})


@pytest.mark.parametrize("name", ["get_risk", *TRADES, "check_policy"])
def test_two_held_listings_need_the_exchange(documented: Documented, name: str) -> None:
    rig = two_listings(documented)

    found = rig.error(name, arguments(name, D))

    assert (found.code, found.argument) == ("invalid_arguments", "exchange")
    assert isinstance(
        rig.tools.call(name, arguments(name, D, exchange="XNYS")), ToolResult
    )


def test_check_policy_without_a_weight_needs_no_exchange(
    documented: Documented,
) -> None:
    rig = two_listings(documented)

    found = rig.result("check_policy", isin=D.isin, exchange=None, weight_pct=None)

    reviews = {
        each["exchange"]
        for each in found["portfolio"]["policy"]["results"]
        if each["rule"] == "review_drop"
    }
    assert reviews == {"XCSE", "XNYS"}


def test_the_one_held_listing_is_meant_when_another_is_known(
    documented: Documented,
) -> None:
    rig = build_rig(documented)
    rig.store.add(D2)

    found = rig.result("simulate_sale", isin=D.isin, exchange=None, weight_pct=5)

    assert found["instrument"]["exchange"] == "XCSE"


def test_an_exchange_that_lists_no_such_isin_is_refused(rig: Rig) -> None:
    found = rig.error("check_policy", arguments("check_policy", exchange="XSTO"))

    assert (found.code, found.argument) == ("invalid_arguments", "exchange")


def test_the_envelope_names_the_chosen_listing(rig: Rig) -> None:
    found = rig.result("check_policy", isin=D.isin, exchange=None, weight_pct=None)

    assert found["tool"] == "check_policy"
    assert found["as_of"] == "2026-12-11"
    assert found["instrument"]["isin"] == D.isin
    assert found["instrument"]["exchange"] == "XCSE"
    assert found["instrument"]["name"] == f"Synthetic &lt;{D.isin}&gt;"
    assert found["instrument"]["source_ref"] == f"instrument:{D.isin}"


# REQ-004, R3: the conversion. R is 100,000 with D at 10,000 and N at 16,000


def test_a_purchase_weight_is_that_part_of_the_portfolio_value(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    bought: list[Amount] = []
    real = assessor_tools.simulate_purchase_with_effect

    def spy(loaded: Any, sources: Any, listing: Identity, amount: Amount) -> Any:
        bought.append(amount)
        return real(loaded, sources, listing, amount)

    monkeypatch.setattr(assessor_tools, "simulate_purchase_with_effect", spy)

    rig.result("simulate_purchase", isin=C.isin, exchange=None, weight_pct=10)

    assert bought == [Amount(Decimal(10_000), "DKK")]


def shares(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> list[Decimal]:
    sold: list[Decimal] = []
    real = assessor_tools.simulate_sale_with_effect

    def spy(loaded: Any, sources: Any, listing: Identity, share: Decimal) -> Any:
        sold.append(share)
        return real(loaded, sources, listing, share)

    monkeypatch.setattr(assessor_tools, "simulate_sale_with_effect", spy)
    return sold


@pytest.mark.parametrize(
    ("identity", "weight", "share"),
    [
        (D, 5, "0.5"),
        (D, 2.5, "0.25"),
        (N, 16.00, "1"),  # the weight as shown
        (D, 10, "1"),
    ],
)
def test_a_sale_weight_is_a_share_of_the_holding(
    rig: Rig,
    monkeypatch: pytest.MonkeyPatch,
    identity: Identity,
    weight: float,
    share: str,
) -> None:
    sold = shares(rig, monkeypatch)

    rig.result("simulate_sale", isin=identity.isin, exchange=None, weight_pct=weight)

    assert sold == [Decimal(share)]


@pytest.mark.parametrize(
    ("quantities", "shown"),
    # 2 of 3 is 66.666..%, which is shown rounded up; 1 of 3 is 33.33%, rounded down
    [((2, 1), 66.67), ((1, 2), 33.33)],
    ids=["rounds-up", "rounds-down"],
)
def test_the_shown_weight_sells_all_of_it(
    documented: Documented,
    monkeypatch: pytest.MonkeyPatch,
    quantities: tuple[int, int],
    shown: float,
) -> None:
    first, second = quantities
    # D is 80 a share and N 100: these quantities give values of 400 to 200
    rig = build_rig(documented, held={D: (first * 5, 100), N: (second * 4, 100)})
    sold = shares(rig, monkeypatch)
    weights = {
        each["isin"]: each["weight_pct"]
        for each in rig.result("get_exposure")["portfolio"]["holdings"]
    }
    assert weights[D.isin] == f"{shown:.2f}"

    rig.result("simulate_sale", isin=D.isin, exchange=None, weight_pct=shown)

    assert sold == [Decimal(1)]


def test_a_weight_above_the_shown_one_is_refused_though_below_the_exact_one(
    documented: Documented, monkeypatch: pytest.MonkeyPatch
) -> None:
    # D is a third of the portfolio, 33.333..%, which is shown as 33.33
    rig = build_rig(documented, held={D: (5, 100), N: (8, 100)})
    sold = shares(rig, monkeypatch)

    found = rig.error(
        "simulate_sale", {"isin": D.isin, "exchange": None, "weight_pct": 33.332}
    )

    assert found.argument == "weight_pct"
    assert sold == []


@pytest.mark.parametrize(
    ("identity", "weight", "argument"),
    [(D, 10.01, "weight_pct"), (D, 100, "weight_pct"), (C, 1, "isin"), (U, 1, "isin")],
)
def test_a_sale_of_more_than_is_held_is_refused_and_nothing_evaluated(
    rig: Rig,
    monkeypatch: pytest.MonkeyPatch,
    identity: Identity,
    weight: float,
    argument: str,
) -> None:
    sold = shares(rig, monkeypatch)

    found = rig.error(
        "simulate_sale",
        {"isin": identity.isin, "exchange": None, "weight_pct": weight},
    )

    assert (found.code, found.argument) == ("invalid_arguments", argument)
    assert sold == []


@pytest.mark.parametrize("name", ["simulate_purchase", "check_policy"])
def test_no_portfolio_value_makes_a_trade_unavailable(
    documented: Documented, name: str
) -> None:
    rig = build_rig(documented, held={})

    found = rig.result(name, isin=C.isin, exchange=None, weight_pct=10)

    assert found["portfolio"]["unavailable"] == {"reason": "no_portfolio_value"}
    assert "simulation" not in found["portfolio"]


# REQ-011, REQ-012: failures, refusals and logs


def test_a_failed_read_is_a_tool_error(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    rig.store.closed = True
    caplog.set_level(logging.INFO)

    found = rig.error("get_exposure", {})

    assert found.code == "read_failed"
    assert "4711" not in found.json()
    # The app's formatter writes the type of an error only, never its message
    assert all("4711" not in record.getMessage() for record in caplog.records)


def test_a_refused_field_blocks_the_whole_result(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def leaking(*args: object, **kwargs: object) -> dict[str, Any]:
        return {"policy": {"results": [{"quantity": "4711"}]}}

    monkeypatch.setattr(assessor_tools, "policy_part", leaking)
    caplog.set_level(logging.INFO)

    found = rig.error(
        "check_policy", {"isin": D.isin, "exchange": None, "weight_pct": None}
    )

    assert found.code == "blocked_by_allowlist"
    assert "4711" not in found.json() and "4711" not in caplog.text
    (record,) = [r for r in caplog.records if r.getMessage() == "assessor_tool_call"]
    assert record.__dict__["refused_path"] == "portfolio.policy.results[].quantity"


def test_a_log_line_holds_the_tool_and_the_outcome_only(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)

    rig.result("simulate_sale", isin=D.isin, exchange=None, weight_pct=5)
    rig.error("simulate_sale", {"isin": D.isin, "exchange": None, "weight_pct": 99})

    records = [r for r in caplog.records if r.getMessage() == "assessor_tool_call"]
    assert [(r.__dict__["tool"], r.__dict__["outcome"]) for r in records] == [
        ("simulate_sale", "ok"),
        ("simulate_sale", "failed"),
    ]
    for record in records:
        text = json.dumps({k: str(v) for k, v in record.__dict__.items()})
        assert D.isin not in text
    assert D.isin not in caplog.text


def test_no_error_message_repeats_a_value(rig: Rig) -> None:
    for name, given in (
        ("simulate_sale", {"isin": D.isin, "exchange": None, "weight_pct": 99.77}),
        ("check_policy", {"isin": "SECRET-4711", "exchange": None, "weight_pct": 1}),
        ("get_risk", {"isin": None, "exchange": "SECRET-4711"}),
    ):
        text = rig.error(name, given).json()
        assert "99.77" not in text and "4711" not in text


# US5-AS4


def test_the_research_tools_are_still_the_six() -> None:
    assert TOOL_NAMES == (
        "get_price_history",
        "get_technicals",
        "get_fundamentals_summary",
        "get_recent_filings",
        "get_announcements",
        "get_news",
    )


def test_the_shipped_setting_limits_holdings_at_50(documented: Documented) -> None:
    settings = Settings.model_validate(documented)

    assert settings.research_tools.max_holdings == 50


def test_a_weight_between_the_exact_and_the_shown_one_sells_all(
    documented: Documented, monkeypatch: pytest.MonkeyPatch
) -> None:
    # D is two thirds of the portfolio: 66.666...% exactly, shown as 66.67
    rig = build_rig(documented, held={D: (10, 100), N: (4, 100)})
    sold = shares(rig, monkeypatch)

    rig.result("simulate_sale", isin=D.isin, exchange=None, weight_pct=66.668)

    assert sold == [Decimal(1)]


@pytest.mark.parametrize("weights", [True, False])
@pytest.mark.parametrize("gain", [True, False])
@pytest.mark.parametrize("field", ["pct", "name"])
def test_a_shared_field_never_leaves_in_a_policy_result(
    documented: Documented,
    monkeypatch: pytest.MonkeyPatch,
    weights: bool,
    gain: bool,
    field: str,
) -> None:
    rig = build_rig(
        documented,
        privacy__share_with_models__weights=weights,
        privacy__share_with_models__unrealised_gain_pct=gain,
    )
    written = assessor_results.policy_result
    monkeypatch.setattr(
        assessor_results,
        "policy_result",
        lambda *args: {**written(*args), field: "10.00"},
    )

    error = rig.error(
        "check_policy", {"isin": D.isin, "exchange": None, "weight_pct": None}
    )

    assert error.code == "blocked_by_allowlist"
