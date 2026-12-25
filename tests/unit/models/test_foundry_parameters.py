"""Rendering the template parameters from the settings (spec 022, US1)."""

import json
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.models.foundry_setup import (
    BudgetSpec,
    DeploymentSpec,
    GuardrailSpec,
    SetupError,
    SetupParameters,
    render_parameters,
    to_arm_parameters,
)
from agentic_investment_research.application.settings.settings_models import Settings
from tests.support.foundry_fakes import MARKERS, PERSONAL, foundry_settings

Values = dict[str, dict[str, Any]]


def render(documented: Values, **kwargs: Any) -> SetupParameters:
    return render_parameters(foundry_settings(documented, **kwargs))


def refusal(settings: Settings) -> SetupError:
    with pytest.raises(SetupError) as error:
        render_parameters(settings)
    return error.value


def test_default_settings_give_one_deployment_for_each_distinct_model(
    documented: Values,
) -> None:
    parameters = render(documented)

    assert [d.name for d in parameters.deployments] == [
        "gpt-4.1-mini",
        "gpt-5-mini",
        "gpt-5-nano",
    ]
    assert all(isinstance(d, DeploymentSpec) for d in parameters.deployments)
    assert {d.sku for d in parameters.deployments} == {"GlobalStandard"}
    assert {d.capacity for d in parameters.deployments} == {50}
    assert all(d.model == d.name for d in parameters.deployments)
    assert parameters.location == "swedencentral"


def test_the_names_come_from_the_environment_values(documented: Values) -> None:
    parameters = render(documented)

    assert parameters.resource_group == "marker-group"
    assert parameters.account_name == "marker-account"
    assert parameters.project_name == "marker-project"
    assert parameters.subscription_id == "marker-subscription"
    assert parameters.github_repository == "marker-owner/marker-repo"


def test_agents_that_share_a_model_have_one_deployment(documented: Values) -> None:
    # research, critic and portfolio_assessor all use gpt-5-mini by default
    parameters = render(documented)

    assert [d.name for d in parameters.deployments].count("gpt-5-mini") == 1


def test_a_judge_that_is_an_agents_model_has_one_deployment(
    documented: Values,
) -> None:
    parameters = render(
        documented, changes={("evaluation", "judge"): {"model": "gpt-5-mini"}}
    )

    assert [d.name for d in parameters.deployments] == ["gpt-5-mini", "gpt-5-nano"]


def test_a_judge_model_alone_has_its_own_deployment(documented: Values) -> None:
    # The judge is deployed although no agent uses it
    names = [d.name for d in render(documented).deployments]

    assert "gpt-4.1-mini" in names


def test_the_eu_data_zone_gives_the_data_zone_sku_and_keeps_the_region(
    documented: Values,
) -> None:
    parameters = render(
        documented, changes={("models", "deployment_type"): "eu_data_zone"}
    )

    assert {d.sku for d in parameters.deployments} == {"DataZoneStandard"}
    assert parameters.location == "swedencentral"


def test_the_capacity_comes_from_the_setting(documented: Values) -> None:
    parameters = render(documented, changes={("models", "deployment_capacity"): 7})

    assert {d.capacity for d in parameters.deployments} == {7}


def test_a_capacity_that_is_not_positive_is_refused(documented: Values) -> None:
    settings = foundry_settings(documented)
    models = settings.models.model_copy(update={"deployment_capacity": 0})

    error = refusal(settings.model_copy(update={"models": models}))

    assert "models.deployment_capacity" in str(error)


def test_a_model_without_a_price_is_refused_naming_the_model_and_the_setting(
    documented: Values,
) -> None:
    prices = dict(documented["models"]["prices_per_million_tokens"])
    del prices["gpt-4.1-mini"]
    settings = foundry_settings(
        documented,
        changes={("models", "prices_per_million_tokens"): prices},
    )

    error = refusal(settings)

    assert "gpt-4.1-mini" in str(error)
    assert "models.prices_per_million_tokens" in str(error)
    assert "evaluation.judge.model" in str(error)


def test_an_agent_model_without_a_price_names_the_agent_setting(
    documented: Values,
) -> None:
    settings = foundry_settings(documented)
    agent = settings.models.agents.triage.model_copy(update={"model": "gpt-9-unpriced"})
    agents = settings.models.agents.model_copy(update={"triage": agent})
    models = settings.models.model_copy(update={"agents": agents})

    error = refusal(settings.model_copy(update={"models": models}))

    assert "gpt-9-unpriced" in str(error)
    assert "models.agents.triage.model" in str(error)


def test_a_model_without_the_gpt_prefix_is_refused_naming_the_setting(
    documented: Values,
) -> None:
    prices = {
        **documented["models"]["prices_per_million_tokens"],
        "other-model": {"input": Decimal(1), "output": Decimal(2)},
    }
    judge = {"model": "other-model"}
    settings = foundry_settings(
        documented,
        changes={
            ("models", "prices_per_million_tokens"): prices,
            ("evaluation", "judge"): judge,
        },
    )

    error = refusal(settings)

    assert "other-model" in str(error)
    assert "evaluation.judge.model" in str(error)


@pytest.mark.parametrize("variable", sorted(PERSONAL))
def test_each_missing_personal_value_is_named_and_none_is_guessed(
    documented: Values, variable: str
) -> None:
    error = refusal(foundry_settings(documented, without=(variable,)))

    assert variable in str(error)
    assert sum(name in str(error) for name in PERSONAL) == 1


def test_several_missing_values_are_all_named(documented: Values) -> None:
    both = ("AIR_MODELS__PROJECT_NAME", "AIR_BUDGET__ALERT_RECIPIENT")

    error = refusal(foundry_settings(documented, without=both))

    assert all(name in str(error) for name in both)


@pytest.mark.parametrize(
    ("variable", "bad"),
    [
        ("AIR_MODELS__RESOURCE_NAME", "has_underscore"),
        ("AIR_MODELS__RESOURCE_NAME", "has space"),
        ("AIR_MODELS__RESOURCE_NAME", "--option"),
        ("AIR_MODELS__RESOURCE_GROUP", "-leading-dash"),
        ("AIR_MODELS__PROJECT_NAME", "bad name"),
        ("AIR_EVALUATION__GITHUB_REPOSITORY", "no-slash"),
        ("AIR_EVALUATION__GITHUB_REPOSITORY", "a/b/c"),
        ("AIR_BUDGET__ALERT_RECIPIENT", "not-an-address"),
    ],
)
def test_a_malformed_personal_value_is_refused_by_variable_without_the_value(
    documented: Values, variable: str, bad: str
) -> None:
    area, key, _ = PERSONAL[variable]
    settings = foundry_settings(documented, changes={(area, key): bad})

    error = refusal(settings)

    assert variable in str(error)
    assert bad not in str(error)


def test_a_valid_resource_name_with_digits_and_hyphens_is_accepted(
    documented: Values,
) -> None:
    parameters = render(
        documented, changes={("models", "resource_name"): "Research-01-x"}
    )

    assert parameters.account_name == "Research-01-x"


# T004: guardrail, budget, refusals, ARM file


def test_the_guardrail_follows_the_settings(documented: Values) -> None:
    parameters = render(documented)

    assert parameters.guardrail == GuardrailSpec(
        name="research-guardrail",
        severity="Medium",
        user_prompt_attack="block",
        document_attack="block",
    )


def test_severity_low_gives_low_with_both_shields_blocking(documented: Values) -> None:
    parameters = render(
        documented, changes={("guardrails", "content_filters"): {"severity": "low"}}
    )

    assert parameters.guardrail.severity == "Low"
    assert parameters.guardrail.user_prompt_attack == "block"
    assert parameters.guardrail.document_attack == "block"


def test_the_default_budget_warns_at_80_percent(documented: Values) -> None:
    parameters = render(documented)

    assert parameters.budget == BudgetSpec(
        amount=Decimal(50),
        warn_percent=80,
        cap_percent=100,
        recipient="marker@example.test",
        currency="DKK",
    )


@pytest.mark.parametrize(
    ("cap", "warn", "percent"),
    [(50, 33, 66), (50, 50, 100), (30, 10, 33), (50, 0, 0), (7, 1, 14)],
)
def test_the_warning_is_a_whole_percent_rounded_down(
    documented: Values, cap: int, warn: int, percent: int
) -> None:
    parameters = render(
        documented,
        changes={
            ("budget", "model_monthly_cap"): Decimal(cap),
            ("budget", "model_monthly_warn_at"): Decimal(warn),
        },
    )

    assert parameters.budget.warn_percent == percent
    assert parameters.budget.cap_percent == 100


def test_a_changed_cap_changes_the_budget(documented: Values) -> None:
    parameters = render(
        documented, changes={("budget", "model_monthly_cap"): Decimal("62.5")}
    )

    assert parameters.budget.amount == Decimal("62.5")
    assert parameters.budget.warn_percent == 64


def test_a_cap_of_zero_is_refused(documented: Values) -> None:
    error = refusal(
        foundry_settings(
            documented,
            changes={
                ("budget", "model_monthly_cap"): Decimal(0),
                ("budget", "model_monthly_warn_at"): Decimal(0),
            },
        )
    )

    assert "budget.model_monthly_cap" in str(error)


def test_key_access_that_stays_on_is_refused(documented: Values) -> None:
    auth = {**documented["models"]["auth"], "disable_local_auth": False}

    error = refusal(foundry_settings(documented, changes={("models", "auth"): auth}))

    assert "models.auth.disable_local_auth" in str(error)
    assert "key access" in str(error)


def test_the_api_key_mode_is_refused(documented: Values) -> None:
    auth = {
        **documented["models"]["auth"],
        "disable_local_auth": False,
        "mode": "api_key",
    }

    error = refusal(foundry_settings(documented, changes={("models", "auth"): auth}))

    assert "models.auth.mode" in str(error)


def test_spotlighting_is_refused_with_the_reason(documented: Values) -> None:
    shields = {**documented["guardrails"]["prompt_shields"], "spotlighting": True}

    error = refusal(
        foundry_settings(
            documented, changes={("guardrails", "prompt_shields"): shields}
        )
    )

    assert "guardrails.prompt_shields.spotlighting" in str(error)
    assert "API version" in str(error)


def test_the_arm_parameters_hold_what_the_template_needs(documented: Values) -> None:
    arm = to_arm_parameters(render(documented))

    values = {name: item["value"] for name, item in arm["parameters"].items()}
    assert values == {
        "location": "swedencentral",
        "accountName": "marker-account",
        "projectName": "marker-project",
        "deployments": [
            {"name": n, "model": n, "sku": "GlobalStandard", "capacity": 50}
            for n in ("gpt-4.1-mini", "gpt-5-mini", "gpt-5-nano")
        ],
        "guardrailName": "research-guardrail",
        "filterSeverity": "Medium",
        "budgetAmount": "50",
        "budgetWarnPercent": 80,
        "budgetRecipient": "marker@example.test",
    }
    assert arm["$schema"].startswith("https://")
    json.dumps(arm)  # serialisable


def test_the_ids_azure_supplies_are_added_by_the_caller(documented: Values) -> None:
    arm = to_arm_parameters(
        render(documented),
        maintainer_object_id="maintainer-id",
        evaluation_object_id="evaluation-id",
        budget_start_date="2026-12-01",
    )

    values = {name: item["value"] for name, item in arm["parameters"].items()}
    assert values["maintainerObjectId"] == "maintainer-id"
    assert values["evaluationObjectId"] == "evaluation-id"
    assert values["budgetStartDate"] == "2026-12-01"


def test_a_fractional_amount_is_written_as_plain_text(documented: Values) -> None:
    arm = to_arm_parameters(
        render(documented, changes={("budget", "model_monthly_cap"): Decimal("62.50")})
    )

    assert arm["parameters"]["budgetAmount"]["value"] == "62.50"


def test_no_message_or_file_holds_a_personal_value_it_does_not_need(
    documented: Values,
) -> None:
    arm_text = json.dumps(to_arm_parameters(render(documented)))
    # The template needs the names and the recipient, and nothing else
    for marker in ("marker-subscription", "marker-group", "marker-owner"):
        assert marker not in arm_text

    messages = []
    for variable in PERSONAL:
        messages.append(str(refusal(foundry_settings(documented, without=(variable,)))))
    auth = {**documented["models"]["auth"], "disable_local_auth": False}
    messages.append(
        str(refusal(foundry_settings(documented, changes={("models", "auth"): auth})))
    )
    for message in messages:
        assert not any(marker in message for marker in MARKERS)
