"""Comparing what the settings expect with what Azure reports (spec 022)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.models.foundry_setup import (
    AccountFact,
    ActualState,
    BudgetFact,
    BudgetNotification,
    CheckItem,
    CheckReport,
    CredentialFact,
    DeploymentFact,
    FilterFact,
    IdentityFact,
    PolicyFact,
    RoleFact,
    SetupParameters,
    build_check_report,
    expected_credential,
    render_parameters,
)
from tests.support.foundry_fakes import foundry_settings

Values = dict[str, dict[str, Any]]
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
HARM = ("Hate", "Sexual", "Violence", "Selfharm")


def parameters(documented: Values, **changes: object) -> SetupParameters:
    return render_parameters(foundry_settings(documented, **changes))  # type: ignore[arg-type]


def policy(
    name: str = "research-guardrail",
    severity: str = "Medium",
    *,
    completion: str | None = None,
    shields: tuple[str, ...] = ("Jailbreak", "Indirect Attack"),
    blocking: bool = True,
) -> PolicyFact:
    filters = [FilterFact(h, "Prompt", severity, blocking) for h in HARM]
    filters += [
        FilterFact(h, "Completion", completion or severity, blocking) for h in HARM
    ]
    filters += [FilterFact(s, "Prompt", None, True) for s in shields]
    return PolicyFact(name=name, base="Microsoft.DefaultV2", filters=tuple(filters))


def good_identity(expected: SetupParameters) -> IdentityFact:
    return IdentityFact(
        app_count=1,
        service_principal=True,
        credentials=(expected_credential(expected),),
        app_secret_count=0,
        principal_secret_count=0,
    )


def good_budget(expected: SetupParameters) -> BudgetFact:
    budget = expected.budget
    return BudgetFact(
        amount=budget.amount,
        period="Monthly Cost",
        notifications=(
            BudgetNotification(budget.warn_percent, (budget.recipient,)),
            BudgetNotification(budget.cap_percent, (budget.recipient,)),
        ),
    )


def healthy(expected: SetupParameters) -> ActualState:
    return ActualState(
        identity=good_identity(expected),
        budget=good_budget(expected),
        account=AccountFact(disable_local_auth=True, location=expected.location),
        project_present=True,
        deployments=tuple(
            DeploymentFact(d.name, d.model, d.sku, d.capacity, expected.guardrail.name)
            for d in expected.deployments
        ),
        policy=policy(),
        deployed_at=NOW,
    )


def item(report: CheckReport, area: str, subject: str) -> CheckItem:
    (found,) = [i for i in report.items if i.area == area and i.subject == subject]
    return found


def test_a_healthy_state_passes_and_lists_every_deployment_with_its_guardrail(
    documented: Values,
) -> None:
    expected = parameters(documented)

    report = build_check_report(expected, healthy(expected), NOW)

    assert [i for i in report.items if i.status == "fail"] == []
    assert report.exit_status == 0
    assert report.read_at == NOW
    line = item(report, "deployment", "gpt-5-mini")
    assert line.status == "pass"
    assert line.actual == (
        "guardrail research-guardrail, medium/medium, "
        "prompt attack block, document attack block"
    )
    assert {i.subject for i in report.items if i.area == "deployment"} >= {
        "gpt-4.1-mini",
        "gpt-5-mini",
        "gpt-5-nano",
    }


def test_the_report_has_a_line_for_each_item(documented: Values) -> None:
    expected = parameters(documented)

    lines = build_check_report(expected, healthy(expected), NOW).lines()

    assert any(
        line.startswith("PASS")
        and "deployment" in line
        and "gpt-5-mini" in line
        and "guardrail research-guardrail, medium/medium" in line
        for line in lines
    )


def test_a_deployment_on_the_default_policy_fails_with_expected_and_actual(
    documented: Values,
) -> None:
    expected = parameters(documented)
    state = healthy(expected)
    changed = tuple(
        replace(d, policy_name="Microsoft.DefaultV2") if d.name == "gpt-5-mini" else d
        for d in state.deployments
    )

    report = build_check_report(expected, replace(state, deployments=changed), NOW)

    failed = item(report, "deployment", "gpt-5-mini")
    assert failed.status == "fail"
    assert "research-guardrail" in failed.expected
    assert failed.actual == "guardrail Microsoft.DefaultV2"
    assert report.exit_status == 1
    assert "FAIL" in "\n".join(report.lines())
    assert "->" in [x for x in report.lines() if "gpt-5-mini" in x][0]


def test_a_missing_deployment_fails_as_missing(documented: Values) -> None:
    expected = parameters(documented)
    state = healthy(expected)
    state = replace(state, deployments=state.deployments[1:])
    missing = expected.deployments[0].name

    report = build_check_report(expected, state, NOW)

    assert item(report, "deployment", missing).status == "fail"
    assert item(report, "deployment", missing).actual == "missing"
    assert report.exit_status == 1


def test_a_deployment_on_another_type_fails(documented: Values) -> None:
    expected = parameters(documented)
    state = healthy(expected)
    changed = (replace(state.deployments[0], sku="Standard"), *state.deployments[1:])

    report = build_check_report(expected, replace(state, deployments=changed), NOW)

    failed = item(report, "deployment", f"{expected.deployments[0].name} type")
    assert (failed.status, failed.expected, failed.actual) == (
        "fail",
        "GlobalStandard",
        "Standard",
    )


def test_an_unrequested_deployment_is_unexpected_and_does_not_fail(
    documented: Values,
) -> None:
    expected = parameters(documented)
    state = healthy(expected)
    extra = DeploymentFact("gpt-9-extra", "gpt-9-extra", "GlobalStandard", 1, "x")

    report = build_check_report(
        expected, replace(state, deployments=(*state.deployments, extra)), NOW
    )

    assert item(report, "deployment", "gpt-9-extra").status == "unexpected"
    assert report.exit_status == 0
    assert any(line.startswith("UNEXPECTED") for line in report.lines())


def test_a_changed_severity_fails_the_policy_and_the_deployments(
    documented: Values,
) -> None:
    expected = parameters(documented)
    state = replace(healthy(expected), policy=policy(severity="High"))

    report = build_check_report(expected, state, NOW)

    assert item(report, "guardrail", "research-guardrail").status == "fail"
    assert item(report, "deployment", "gpt-5-mini").status == "fail"
    assert "high/high" in item(report, "deployment", "gpt-5-mini").actual


def test_severity_that_differs_on_output_is_shown(documented: Values) -> None:
    expected = parameters(documented)
    state = replace(healthy(expected), policy=policy(completion="Low"))

    report = build_check_report(expected, state, NOW)

    assert "medium/low" in item(report, "deployment", "gpt-5-mini").actual
    assert report.exit_status == 1


@pytest.mark.parametrize(
    ("shields", "words"),
    [
        (("Jailbreak",), "document attack off"),
        (("Indirect Attack",), "prompt attack off"),
    ],
)
def test_a_missing_shield_fails(
    documented: Values, shields: tuple[str, ...], words: str
) -> None:
    expected = parameters(documented)
    state = replace(healthy(expected), policy=policy(shields=shields))

    report = build_check_report(expected, state, NOW)

    assert words in item(report, "deployment", "gpt-5-mini").actual
    assert report.exit_status == 1


def test_a_filter_that_does_not_block_fails(documented: Values) -> None:
    expected = parameters(documented)
    state = replace(healthy(expected), policy=policy(blocking=False))

    report = build_check_report(expected, state, NOW)

    assert "not blocking" in item(report, "deployment", "gpt-5-mini").actual
    assert report.exit_status == 1


def test_a_missing_policy_fails(documented: Values) -> None:
    expected = parameters(documented)
    state = replace(healthy(expected), policy=None)

    report = build_check_report(expected, state, NOW)

    assert item(report, "guardrail", "research-guardrail").actual == "missing"
    assert report.exit_status == 1


def test_a_severity_of_low_is_expected_when_the_settings_say_low(
    documented: Values,
) -> None:
    expected = parameters(
        documented, changes={("guardrails", "content_filters"): {"severity": "low"}}
    )
    state = replace(healthy(expected), policy=policy(severity="Low"))

    report = build_check_report(expected, state, NOW)

    assert report.exit_status == 0
    assert "low/low" in item(report, "deployment", "gpt-5-mini").actual


def test_a_missing_resource_and_project_fail(documented: Values) -> None:
    expected = parameters(documented)
    state = replace(healthy(expected), account=None, project_present=False)

    report = build_check_report(expected, state, NOW)

    assert item(report, "resource", "account").actual == "missing"
    assert item(report, "project", "project").actual == "missing"
    assert report.exit_status == 1


def test_the_report_names_no_id_or_personal_value(documented: Values) -> None:
    expected = parameters(documented)

    text = "\n".join(build_check_report(expected, healthy(expected), NOW).lines())

    for marker in ("marker-subscription", "marker-group", "marker-account", "marker@"):
        assert marker not in text


@pytest.mark.parametrize(
    ("value", "status", "actual"),
    [
        (True, "pass", "true"),
        (False, "fail", "false"),
        (None, "fail", "unknown"),
    ],
)
def test_key_access_must_be_off(
    documented: Values, value: bool | None, status: str, actual: str
) -> None:
    expected = parameters(documented)
    state = replace(
        healthy(expected),
        account=AccountFact(disable_local_auth=value, location=expected.location),
    )

    report = build_check_report(expected, state, NOW)

    found = item(report, "key_access", "resource")
    assert (found.status, found.expected, found.actual) == (
        status,
        "true",
        actual,
    )
    assert report.exit_status == (0 if value else 1)


USER = "Cognitive Services User"
AI_USER = "Azure AI User"
THREE_ROLES = (
    RoleFact("maintainer", USER, "account"),
    RoleFact("evaluation", USER, "account"),
    RoleFact("evaluation", AI_USER, "project"),
)


def with_roles(
    expected: SetupParameters, roles: tuple[RoleFact, ...], **changes: Any
) -> ActualState:
    return replace(healthy(expected), roles=roles, **changes)


def test_the_three_roles_pass(documented: Values) -> None:
    expected = parameters(documented)

    report = build_check_report(expected, with_roles(expected, THREE_ROLES), NOW)

    roles = [i for i in report.items if i.area == "role"]
    assert {(i.subject, i.expected, i.status) for i in roles} == {
        ("maintainer on account", USER, "pass"),
        ("evaluation on account", USER, "pass"),
        ("evaluation on project", AI_USER, "pass"),
    }
    assert report.exit_status == 0


def test_a_broader_role_fails(documented: Values) -> None:
    expected = parameters(documented)
    roles = (
        RoleFact("maintainer", USER, "account"),
        RoleFact("maintainer", "Cognitive Services Contributor", "account"),
        *THREE_ROLES[1:],
    )

    report = build_check_report(expected, with_roles(expected, roles), NOW)

    found = item(report, "role", "maintainer on account")
    assert found.status == "fail"
    assert found.actual == f"Cognitive Services Contributor, {USER}"
    assert report.exit_status == 1


def test_a_replaced_role_fails(documented: Values) -> None:
    expected = parameters(documented)
    roles = (RoleFact("maintainer", "Owner", "account"), *THREE_ROLES[1:])

    report = build_check_report(expected, with_roles(expected, roles), NOW)

    assert item(report, "role", "maintainer on account").status == "fail"


def test_a_young_missing_assignment_is_applying_and_does_not_fail(
    documented: Values,
) -> None:
    expected = parameters(documented)
    state = with_roles(
        expected, THREE_ROLES[:2], deployed_at=NOW - timedelta(minutes=4, seconds=59)
    )

    report = build_check_report(expected, state, NOW)

    found = item(report, "role", "evaluation on project")
    assert (found.status, found.actual) == ("applying", "missing")
    assert report.exit_status == 0
    assert any(line.startswith("APPLYING") for line in report.lines())


def test_an_old_missing_assignment_fails(documented: Values) -> None:
    expected = parameters(documented)
    state = with_roles(
        expected, THREE_ROLES[:2], deployed_at=NOW - timedelta(minutes=5)
    )

    report = build_check_report(expected, state, NOW)

    assert item(report, "role", "evaluation on project").status == "fail"
    assert report.exit_status == 1


def test_a_missing_assignment_with_no_known_deployment_time_fails(
    documented: Values,
) -> None:
    expected = parameters(documented)

    report = build_check_report(
        expected, with_roles(expected, (), deployed_at=None), NOW
    )

    assert item(report, "role", "maintainer on account").status == "fail"


def test_a_role_for_another_principal_is_unexpected_and_never_removed(
    documented: Values,
) -> None:
    expected = parameters(documented)
    roles = (*THREE_ROLES, RoleFact("other", USER, "account"))

    report = build_check_report(expected, with_roles(expected, roles), NOW)

    assert item(report, "role", "other on account").status == "unexpected"
    assert report.exit_status == 0


# The identity


def test_the_expected_credential_is_limited_to_the_environment_of_the_repository(
    documented: Values,
) -> None:
    credential = expected_credential(parameters(documented))

    assert credential == CredentialFact(
        name="live-evals",
        issuer="https://token.actions.githubusercontent.com",
        subject="repo:marker-owner/marker-repo:environment:live-evals",
        audience="api://AzureADTokenExchange",
    )


def test_a_good_identity_passes(documented: Values) -> None:
    expected = parameters(documented)

    report = build_check_report(expected, healthy(expected), NOW)

    assert item(report, "identity", "app registration").status == "pass"
    assert item(report, "identity", "service principal").status == "pass"
    assert item(report, "credential", "federated credential").status == "pass"
    assert item(report, "credential", "app secrets and certificates").status == "pass"
    found = item(report, "credential", "service principal secrets and certificates")
    assert found.status == "pass"


def test_a_wrong_subject_fails_and_is_not_shown(documented: Values) -> None:
    expected = parameters(documented)
    wrong = replace(expected_credential(expected), subject="repo:x/y:environment:other")
    state = replace(
        healthy(expected),
        identity=replace(good_identity(expected), credentials=(wrong,)),
    )

    report = build_check_report(expected, state, NOW)

    found = item(report, "credential", "federated credential")
    assert found.status == "fail"
    assert "subject differs" in found.actual
    assert "x/y" not in "\n".join(report.lines())
    assert report.exit_status == 1


@pytest.mark.parametrize("count", [0, 2])
def test_one_federated_credential_is_required(documented: Values, count: int) -> None:
    expected = parameters(documented)
    credentials = (expected_credential(expected),) * count
    state = replace(
        healthy(expected),
        identity=replace(good_identity(expected), credentials=credentials),
    )

    report = build_check_report(expected, state, NOW)

    assert item(report, "credential", "federated credential").status == "fail"


@pytest.mark.parametrize("secrets", [1, 2])
def test_a_secret_or_certificate_on_the_app_fails(
    documented: Values, secrets: int
) -> None:
    expected = parameters(documented)
    state = replace(
        healthy(expected),
        identity=replace(good_identity(expected), app_secret_count=secrets),
    )

    report = build_check_report(expected, state, NOW)

    found = item(report, "credential", "app secrets and certificates")
    assert (found.status, found.actual) == ("fail", str(secrets))
    other = item(report, "credential", "service principal secrets and certificates")
    assert other.status == "pass"
    assert report.exit_status == 1


@pytest.mark.parametrize("secrets", [1, 2])
def test_a_secret_or_certificate_on_the_service_principal_fails(
    documented: Values, secrets: int
) -> None:
    expected = parameters(documented)
    state = replace(
        healthy(expected),
        identity=replace(good_identity(expected), principal_secret_count=secrets),
    )

    report = build_check_report(expected, state, NOW)

    found = item(report, "credential", "service principal secrets and certificates")
    assert (found.status, found.actual) == ("fail", str(secrets))
    assert item(report, "credential", "app secrets and certificates").status == "pass"
    assert report.exit_status == 1


# Region, model and capacity


def test_a_healthy_state_has_the_region_the_model_and_the_capacity(
    documented: Values,
) -> None:
    expected = parameters(documented)

    report = build_check_report(expected, healthy(expected), NOW)

    assert item(report, "resource", "region").status == "pass"
    assert item(report, "deployment", "gpt-5-mini model").status == "pass"
    assert item(report, "deployment", "gpt-5-mini capacity").status == "pass"


@pytest.mark.parametrize("seen", ["Sweden Central", "swedencentral"])
def test_the_region_may_be_written_with_spaces_and_capitals(
    documented: Values, seen: str
) -> None:
    expected = parameters(documented)
    state = replace(
        healthy(expected),
        account=AccountFact(disable_local_auth=True, location=seen),
    )

    report = build_check_report(expected, state, NOW)

    assert item(report, "resource", "region").status == "pass"


@pytest.mark.parametrize("seen", ["northeurope", None])
def test_another_region_fails_with_expected_and_actual(
    documented: Values, seen: str | None
) -> None:
    expected = parameters(documented)
    state = replace(
        healthy(expected),
        account=AccountFact(disable_local_auth=True, location=seen),
    )

    report = build_check_report(expected, state, NOW)

    found = item(report, "resource", "region")
    assert (found.status, found.expected, found.actual) == (
        "fail",
        expected.location,
        seen or "unknown",
    )
    assert report.exit_status == 1


def test_another_model_or_capacity_fails(documented: Values) -> None:
    expected = parameters(documented)
    state = healthy(expected)
    changed = tuple(
        replace(d, model="gpt-9-other", capacity=d.capacity + 1)
        if d.name == "gpt-5-mini"
        else d
        for d in state.deployments
    )

    report = build_check_report(expected, replace(state, deployments=changed), NOW)

    model = item(report, "deployment", "gpt-5-mini model")
    assert (model.status, model.expected, model.actual) == (
        "fail",
        "gpt-5-mini",
        "gpt-9-other",
    )
    capacity = item(report, "deployment", "gpt-5-mini capacity")
    assert capacity.status == "fail"
    assert capacity.expected == "50"
    assert capacity.actual == "51"
    assert item(report, "deployment", "gpt-5-nano capacity").status == "pass"
    assert report.exit_status == 1


@pytest.mark.parametrize("apps", [0, 2])
def test_exactly_one_app_registration_is_required(
    documented: Values, apps: int
) -> None:
    expected = parameters(documented)
    state = replace(
        healthy(expected),
        identity=replace(good_identity(expected), app_count=apps),
    )

    report = build_check_report(expected, state, NOW)

    assert item(report, "identity", "app registration").status == "fail"


def test_a_missing_service_principal_fails(documented: Values) -> None:
    expected = parameters(documented)
    state = replace(
        healthy(expected),
        identity=replace(good_identity(expected), service_principal=False),
    )

    report = build_check_report(expected, state, NOW)

    assert item(report, "identity", "service principal").actual == "missing"


# The budget


def with_budget(expected: SetupParameters, budget: BudgetFact | None) -> ActualState:
    return replace(healthy(expected), budget=budget)


def test_a_budget_that_follows_the_settings_passes(documented: Values) -> None:
    expected = parameters(documented)

    report = build_check_report(expected, healthy(expected), NOW)

    budget = {i.subject: i for i in report.items if i.area == "budget"}
    assert {s: i.status for s, i in budget.items()} == {
        "period": "pass",
        "amount": "pass",
        "thresholds": "pass",
        "recipient": "pass",
    }
    assert budget["amount"].actual == "50"
    assert budget["thresholds"].actual == "80, 100"


def test_another_amount_fails(documented: Values) -> None:
    expected = parameters(documented)
    state = with_budget(expected, replace(good_budget(expected), amount=Decimal(60)))

    report = build_check_report(expected, state, NOW)

    found = item(report, "budget", "amount")
    assert (found.status, found.expected, found.actual) == ("fail", "50", "60")
    assert report.exit_status == 1


def test_another_threshold_fails(documented: Values) -> None:
    expected = parameters(documented)
    wrong = replace(
        good_budget(expected),
        notifications=(
            BudgetNotification(70, (expected.budget.recipient,)),
            BudgetNotification(100, (expected.budget.recipient,)),
        ),
    )

    report = build_check_report(expected, with_budget(expected, wrong), NOW)

    found = item(report, "budget", "thresholds")
    assert (found.status, found.actual) == ("fail", "70, 100")


def test_a_missing_second_notification_fails(documented: Values) -> None:
    expected = parameters(documented)
    wrong = replace(
        good_budget(expected),
        notifications=good_budget(expected).notifications[:1],
    )

    report = build_check_report(expected, with_budget(expected, wrong), NOW)

    assert item(report, "budget", "thresholds").actual == "80"
    assert report.exit_status == 1


def test_another_recipient_fails_without_showing_either_address(
    documented: Values,
) -> None:
    expected = parameters(documented)
    wrong = replace(
        good_budget(expected),
        notifications=(
            BudgetNotification(80, ("someone@example.test",)),
            BudgetNotification(100, (expected.budget.recipient,)),
        ),
    )

    report = build_check_report(expected, with_budget(expected, wrong), NOW)

    assert item(report, "budget", "recipient").status == "fail"
    text = "\n".join(report.lines())
    assert "someone@" not in text
    assert "marker@" not in text


def test_a_missing_budget_fails_every_budget_item(documented: Values) -> None:
    expected = parameters(documented)

    report = build_check_report(expected, with_budget(expected, None), NOW)

    budget = [i for i in report.items if i.area == "budget"]
    assert len(budget) == 4
    assert {i.status for i in budget} == {"fail"}


def test_a_warning_equal_to_the_cap_expects_one_threshold(documented: Values) -> None:
    expected = parameters(
        documented,
        changes={("budget", "model_monthly_warn_at"): Decimal(50)},
    )
    state = with_budget(
        expected,
        replace(
            good_budget(expected),
            notifications=(
                BudgetNotification(100, (expected.budget.recipient,)),
                BudgetNotification(100, (expected.budget.recipient,)),
            ),
        ),
    )

    report = build_check_report(expected, state, NOW)

    assert item(report, "budget", "thresholds").status == "pass"
    assert report.exit_status == 0
