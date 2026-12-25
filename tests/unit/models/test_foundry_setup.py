"""The az CLI wrapper `infra/foundry/setup.py`, with a fake `az` (spec 022).

Nothing here signs in to Azure or runs `az`.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from agentic_investment_research.application.settings.settings_models import Settings
from tests.paths import ROOT
from tests.support.foundry_fakes import (
    APP_ID,
    APP_OBJECT_ID,
    KEY_VALUE,
    MAINTAINER_ID,
    MARKERS,
    SP_ID,
    FakeAz,
    foundry_settings,
    load_wrapper,
)

Values = dict[str, dict[str, Any]]
REPOSITORY = ROOT
SUMMARY = "Set these GitHub variables for the live-evals environment:"


@dataclass
class Result:
    code: int
    out: list[str] = field(default_factory=list)
    err: list[str] = field(default_factory=list)
    az: FakeAz = field(default_factory=FakeAz)
    sleeps: list[float] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join([*self.out, *self.err])


def run(
    documented: Values,
    tmp_path: Path,
    *args: str,
    az: FakeAz | None = None,
    environ: Mapping[str, str] | None = None,
    settings: Settings | None = None,
) -> Result:
    wrapper = load_wrapper()
    fake = az or FakeAz()
    result = Result(code=-1, az=fake)
    chosen = settings or foundry_settings(documented)
    result.code = wrapper.main(
        list(args),
        az=fake,
        environ=environ or {},
        load=lambda: chosen,
        out=result.out.append,
        err=result.err.append,
        temp_dir=tmp_path,
        now=lambda: fake.now,
        sleep=result.sleeps.append,
    )
    return result


def apply(documented: Values, tmp_path: Path, *args: str, **kwargs: Any) -> Result:
    return run(
        documented, tmp_path, "apply", "--billing-currency", "DKK", *args, **kwargs
    )


# T005: the refusals, the failure mapping and render


@pytest.mark.parametrize("variable", ["CI", "GITHUB_ACTIONS"])
@pytest.mark.parametrize("command", ["render", "check", "apply"])
def test_it_refuses_in_ci_and_runs_no_az_command(
    documented: Values, tmp_path: Path, variable: str, command: str
) -> None:
    result = run(documented, tmp_path, command, environ={variable: "true"})

    assert result.code == 2
    assert result.az.commands == []
    assert "CI" in result.text
    assert list(tmp_path.iterdir()) == []


def test_signed_out_says_to_run_az_login_and_changes_nothing(
    documented: Values, tmp_path: Path
) -> None:
    result = apply(documented, tmp_path, az=FakeAz(signed_in=False))

    assert result.code == 2
    assert "az login" in result.text
    assert result.az.changes == []


def test_another_subscription_stops_before_any_change(
    documented: Values, tmp_path: Path
) -> None:
    result = apply(documented, tmp_path, az=FakeAz(subscription="other-subscription"))

    assert result.code == 2
    assert "AIR_MODELS__SUBSCRIPTION_ID" in result.text
    assert "other-subscription" not in result.text
    assert result.az.changes == []


def test_invalid_settings_stop_before_any_az_command(
    documented: Values, tmp_path: Path
) -> None:
    auth = {**documented["models"]["auth"], "disable_local_auth": False}
    settings = foundry_settings(documented, changes={("models", "auth"): auth})

    result = apply(documented, tmp_path, settings=settings)

    assert result.code == 2
    assert result.az.commands == []
    assert "models.auth.disable_local_auth" in result.text


def test_a_missing_variable_is_named_and_nothing_runs(
    documented: Values, tmp_path: Path
) -> None:
    settings = foundry_settings(documented, without=("AIR_MODELS__PROJECT_NAME",))

    result = apply(documented, tmp_path, settings=settings)

    assert result.code == 2
    assert "AIR_MODELS__PROJECT_NAME" in result.text
    assert result.az.commands == []


def test_a_permission_error_names_the_step_and_not_the_value(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    az.failures[("group", "create")] = (
        "(AuthorizationFailed) The client marker-user with object id marker-object "
        "does not have authorization to perform action over scope "
        "/subscriptions/marker-subscription"
    )

    result = apply(documented, tmp_path, az=az)

    assert result.code == 2
    assert "resource group" in result.text
    assert "permission" in result.text
    assert "docs/guide/foundry-setup.md" in result.text
    assert "marker" not in result.text


@pytest.mark.parametrize(
    ("stderr", "words"),
    [
        ("(QuotaExceeded) no quota", "quota"),
        ("(InvalidLocation) not available in swedencentral", "models.resource_region"),
        (
            "(CustomDomainNameInUse) subdomain is already in use",
            "name is already taken",
        ),
        ("account is soft-deleted", "soft-deleted"),
        ("PrincipalNotFound", "still applying"),
        ("something marker-unknown", "exit code"),
    ],
)
def test_az_failures_map_to_a_cause_without_the_az_text(
    documented: Values, tmp_path: Path, stderr: str, words: str
) -> None:
    az = FakeAz()
    az.failures[("deployment", "group", "create")] = stderr

    result = apply(documented, tmp_path, az=az)

    assert result.code == 2
    assert "deployment" in result.text
    assert words in result.text
    assert "marker" not in result.text


@pytest.mark.parametrize(
    "stderr", ["(QuotaExceeded) no quota for gpt-5-mini", "(QuotaExceeded) no quota"]
)
def test_a_quota_failure_at_the_deployment_names_the_models(
    documented: Values, tmp_path: Path, stderr: str
) -> None:
    az = FakeAz()
    az.failures[("deployment", "group", "create")] = stderr

    result = apply(documented, tmp_path, az=az)

    assert result.code == 2
    assert "gpt-5-mini" in result.text
    if "gpt-5-mini" in stderr:
        # Only the model that az names, and not the others
        assert "gpt-5-nano" not in result.text
    else:
        assert "gpt-5-nano" in result.text


def test_a_region_failure_at_the_deployment_names_the_model(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    az.failures[("deployment", "group", "create")] = (
        "(ModelNotAvailable) gpt-5-nano is not available in marker-region"
    )

    result = apply(documented, tmp_path, az=az)

    assert "gpt-5-nano" in result.text
    assert "gpt-5-mini" not in result.text
    assert "models.resource_region" in result.text
    assert "marker" not in result.text


@pytest.mark.parametrize(
    ("command", "permission"),
    [
        (("deployment", "group", "create"), "User Access Administrator"),
        (("ad", "app", "create"), "Application Developer"),
        (("group", "create"), "Contributor"),
    ],
)
def test_a_permission_failure_names_the_permission_of_the_step(
    documented: Values, tmp_path: Path, command: tuple[str, ...], permission: str
) -> None:
    az = FakeAz()
    az.failures[command] = (
        "(AuthorizationFailed) marker-user does not have authorization"
    )

    result = apply(documented, tmp_path, az=az)

    assert result.code == 2
    assert permission in result.text
    assert "marker" not in result.text


def test_a_timeout_is_a_cause_of_its_own(documented: Values, tmp_path: Path) -> None:
    az = FakeAz()
    az.failures[("group", "create")] = "az timed out after 600 seconds"

    result = apply(documented, tmp_path, az=az)

    assert result.code == 2
    assert "timed out" in result.text


def test_a_soft_deleted_name_stops_before_the_deployment(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    az.deleted_accounts = ["marker-account"]

    result = apply(documented, tmp_path, az=az)

    assert result.code == 2
    assert "soft-deleted" in result.text
    assert az.with_prefix("deployment", "group", "create") == []
    assert "marker-account" not in result.text


def test_render_writes_the_parameters_outside_the_repository(
    documented: Values, tmp_path: Path
) -> None:
    result = run(documented, tmp_path, "render")

    assert result.code == 0
    assert result.az.commands == []
    (path,) = (Path(line) for line in result.out)
    assert path.is_file()
    assert REPOSITORY not in path.resolve().parents
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["parameters"]["accountName"]["value"] == "marker-account"
    assert "marker-subscription" not in path.read_text(encoding="utf-8")


def test_render_to_a_file_inside_the_repository_is_refused(
    documented: Values, tmp_path: Path
) -> None:
    inside = REPOSITORY / "parameters-that-must-not-exist.json"

    result = run(documented, tmp_path, "render", "--output", str(inside))

    assert result.code == 2
    assert not inside.exists()
    assert "repository" in result.text


def test_render_to_a_chosen_file(documented: Values, tmp_path: Path) -> None:
    target = tmp_path / "chosen.json"

    result = run(documented, tmp_path, "render", "--output", str(target))

    assert result.code == 0
    assert target.is_file()


def test_no_output_holds_a_personal_value_or_a_key_before_the_summary(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    result = apply(documented, tmp_path, az=az)

    assert result.code == 0
    steps = result.out[: result.out.index(SUMMARY)]
    for marker in (*MARKERS, "marker-tenant", KEY_VALUE, MAINTAINER_ID):
        assert marker not in "\n".join(steps)
    assert KEY_VALUE not in result.text


# T006: apply


def verbs(az: FakeAz) -> list[tuple[str, ...]]:
    """The first words of each command, in order."""
    return [tuple(c[:3]) for c in az.commands]


def test_apply_runs_the_steps_in_order(documented: Values, tmp_path: Path) -> None:
    az = FakeAz()

    result = apply(documented, tmp_path, az=az)

    assert result.code == 0
    changing = [tuple(c[:3]) for c in az.changes]
    assert changing == [
        ("group", "create", "--name"),
        ("ad", "app", "create"),
        ("ad", "sp", "create"),
        ("ad", "app", "federated-credential"),
        # A new account is created with key access on, because Azure refuses to create
        # one with it off, then a second deployment turns key access off
        ("deployment", "group", "create"),
        ("deployment", "group", "create"),
    ]
    sequence = verbs(az)
    assert sequence.index(("account", "show", "--output")) < sequence.index(
        ("group", "create", "--name")
    )
    assert sequence.index(("group", "create", "--name")) < sequence.index(
        ("deployment", "group", "create")
    )


def test_the_deployment_uses_the_template_and_the_rendered_parameters(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()

    apply(documented, tmp_path, az=az)

    first, command = az.with_prefix("deployment", "group", "create")
    assert command[command.index("--template-file") + 1].endswith("main.bicep")
    assert "disableLocalAuth=false" in first
    assert "disableLocalAuth=true" in command
    values = az.parameters_seen[-1]
    assert values["accountName"] == "marker-account"
    assert [d["name"] for d in values["deployments"]] == [
        "gpt-4.1-mini",
        "gpt-5-mini",
        "gpt-5-nano",
    ]
    # The rendered file holds names, so it does not stay behind
    assert list(tmp_path.iterdir()) == []


def test_a_second_run_creates_nothing_that_exists(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    apply(documented, tmp_path, az=az)
    first = len(az.commands)

    result = apply(documented, tmp_path, az=az)

    assert result.code == 0
    assert len(az.with_prefix("group", "create")) == 1
    second = az.commands[first:]
    assert [c for c in second if c[:2] == ["group", "create"]] == []
    assert az.parameters_seen[0] == az.parameters_seen[1]


def test_a_new_model_adds_one_deployment_and_nothing_else(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    apply(documented, tmp_path, az=az)
    prices = {
        **documented["models"]["prices_per_million_tokens"],
        "gpt-5-extra": {"input": 1, "output": 2},
    }
    agent = {**documented["models"]["agents"]["critic"], "model": "gpt-5-extra"}
    agents = {**documented["models"]["agents"], "critic": agent}
    settings = foundry_settings(
        documented,
        changes={
            ("models", "prices_per_million_tokens"): prices,
            ("models", "agents"): agents,
        },
    )

    apply(documented, tmp_path, az=az, settings=settings)

    before, after = az.parameters_seen[-2:]
    assert {k: v for k, v in after.items() if k != "deployments"} == {
        k: v for k, v in before.items() if k != "deployments"
    }
    added = [d for d in after["deployments"] if d not in before["deployments"]]
    assert [d["name"] for d in added] == ["gpt-5-extra"]
    assert len(after["deployments"]) == len(before["deployments"]) + 1


def test_a_dry_run_changes_nothing(documented: Values, tmp_path: Path) -> None:
    az = FakeAz()
    az.groups.add("marker-group")

    result = apply(documented, tmp_path, "--dry-run", az=az)

    assert result.code == 0
    assert az.changes == []
    assert len(az.with_prefix("deployment", "group", "what-if")) == 1
    assert "nothing was changed" in result.text
    assert list(tmp_path.iterdir()) == []


def test_a_dry_run_asks_what_if_with_key_access_on_when_the_account_is_absent(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    az.groups.add("marker-group")

    apply(documented, tmp_path, "--dry-run", az=az)

    (what_if,) = az.with_prefix("deployment", "group", "what-if")
    assert "disableLocalAuth=false" in what_if
    assert "disableLocalAuth=true" not in what_if


def test_a_dry_run_asks_what_if_with_key_access_off_when_the_account_exists(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)
    before = len(az.commands)

    apply(documented, tmp_path, "--dry-run", az=az)

    (what_if,) = [
        c for c in az.commands[before:] if c[:3] == ["deployment", "group", "what-if"]
    ]
    assert "disableLocalAuth=true" in what_if
    assert "disableLocalAuth=false" not in what_if


def test_a_dry_run_without_the_group_says_it_would_be_created(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()

    result = apply(documented, tmp_path, "--dry-run", az=az)

    assert result.code == 0
    assert az.changes == []
    assert "would be created" in result.text


def test_an_interrupted_run_finishes_on_the_next_run(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    az.failures[("deployment", "group", "create")] = "network went away"

    first = apply(documented, tmp_path, az=az)
    del az.failures[("deployment", "group", "create")]
    second = apply(documented, tmp_path, az=az)

    assert first.code == 2
    assert second.code == 0
    assert len(az.with_prefix("group", "create")) == 1
    assert az.account is not None
    assert list(tmp_path.iterdir()) == []


def test_the_what_if_prints_the_type_and_hides_the_personal_names(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    az.groups.add("marker-group")
    original = az._answer

    def answer(command: list[str]) -> str:
        if command[:3] == ["deployment", "group", "what-if"]:
            return json.dumps(
                {
                    "changes": [
                        {
                            "changeType": "Create",
                            "resourceId": "/subscriptions/marker-subscription/"
                            "resourceGroups/marker-group/providers/"
                            "Microsoft.CognitiveServices/accounts/marker-account",
                        }
                    ]
                }
            )
        return original(command)

    az._answer = answer  # type: ignore[method-assign]

    result = apply(documented, tmp_path, "--dry-run", az=az)

    assert "Create Microsoft.CognitiveServices/accounts/<resource>" in result.text
    assert not any(marker in result.text for marker in MARKERS)


# T009: the check command


def after_apply(documented: Values, tmp_path: Path) -> FakeAz:
    az = FakeAz()
    assert apply(documented, tmp_path, az=az).code == 0
    return az


def test_check_lists_each_deployment_with_its_guardrail(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)

    result = run(documented, tmp_path, "check", az=az)

    assert result.code == 0
    for model in ("gpt-4.1-mini", "gpt-5-mini", "gpt-5-nano"):
        assert any(
            line.startswith("PASS")
            and model in line
            and "research-guardrail" in line
            and "medium/medium" in line
            and "document attack block" in line
            for line in result.out
        )


def test_check_runs_only_read_commands(documented: Values, tmp_path: Path) -> None:
    az = after_apply(documented, tmp_path)
    before = len(az.commands)

    run(documented, tmp_path, "check", az=az)

    assert [c for c in az.commands[before:] if c in az.changes] == []
    assert len(az.commands) > before


def test_a_deployment_moved_to_the_default_policy_fails_the_check(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)
    az.model_deployments["gpt-5-mini"]["properties"]["raiPolicyName"] = (
        "Microsoft.DefaultV2"
    )

    result = run(documented, tmp_path, "check", az=az)

    assert result.code == 1
    assert any(
        line.startswith("FAIL")
        and "gpt-5-mini" in line
        and "Microsoft.DefaultV2" in line
        for line in result.out
    )


def test_a_missing_deployment_fails_the_check(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)
    del az.model_deployments["gpt-5-nano"]

    result = run(documented, tmp_path, "check", az=az)

    assert result.code == 1
    assert any(
        line.startswith("FAIL") and "gpt-5-nano" in line and "missing" in line
        for line in result.out
    )


def test_a_changed_severity_fails_the_check(documented: Values, tmp_path: Path) -> None:
    az = after_apply(documented, tmp_path)
    assert az.policy is not None
    for filter_ in az.policy["properties"]["contentFilters"]:
        if "severityThreshold" in filter_:
            filter_["severityThreshold"] = "High"

    result = run(documented, tmp_path, "check", az=az)

    assert result.code == 1


def test_an_unrequested_deployment_is_reported_and_never_deleted(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)
    az.model_deployments["gpt-9-extra"] = {
        "name": "gpt-9-extra",
        "sku": {"name": "GlobalStandard", "capacity": 1},
        "properties": {"model": {"name": "gpt-9-extra"}, "raiPolicyName": "x"},
    }

    result = run(documented, tmp_path, "check", az=az)

    assert result.code == 0
    assert any(
        line.startswith("UNEXPECTED") and "gpt-9-extra" in line for line in result.out
    )
    assert "gpt-9-extra" in az.model_deployments
    assert all("delete" not in c for c in az.commands)


def test_check_before_any_setup_fails_every_item_without_an_error(
    documented: Values, tmp_path: Path
) -> None:
    result = run(documented, tmp_path, "check", az=FakeAz())

    assert result.code == 1
    assert any(line.startswith("FAIL") and "resource" in line for line in result.out)


def test_check_prints_no_personal_value(documented: Values, tmp_path: Path) -> None:
    az = after_apply(documented, tmp_path)

    result = run(documented, tmp_path, "check", az=az)

    assert not any(marker in result.text for marker in MARKERS)


# T010: key access


def existing_account(az: FakeAz, *, local_auth_disabled: bool | None) -> None:
    properties = (
        {} if local_auth_disabled is None else {"disableLocalAuth": local_auth_disabled}
    )
    az.account = {"name": "marker-account", "properties": properties}
    az.groups.add("marker-group")


@pytest.mark.parametrize("state", [False, None, True])
def test_an_existing_account_gets_one_deployment_with_key_access_off_and_no_key_call(
    documented: Values, tmp_path: Path, state: bool | None
) -> None:
    az = FakeAz()
    existing_account(az, local_auth_disabled=state)

    result = apply(documented, tmp_path, az=az)

    assert result.code == 0
    (command,) = az.with_prefix("deployment", "group", "create")
    assert "disableLocalAuth=true" in command
    assert az.with_prefix("cognitiveservices", "account", "keys") == []
    assert az.account is not None
    assert az.account["properties"]["disableLocalAuth"] is True


def test_a_new_account_is_created_with_key_access_on_then_turned_off(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()

    result = apply(documented, tmp_path, az=az)

    first, last = az.with_prefix("deployment", "group", "create")
    assert "disableLocalAuth=false" in first
    assert "disableLocalAuth=true" in last
    assert az.with_prefix("cognitiveservices", "account", "keys") == []
    assert az.account is not None
    assert az.account["properties"]["disableLocalAuth"] is True
    assert "key access: new resource" in result.text
    assert KEY_VALUE not in result.text


def test_the_second_deployment_waits_until_the_account_is_not_busy(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    az.busy_polls = 3

    result = apply(documented, tmp_path, az=az)

    assert result.code == 0
    assert len(result.sleeps) == 3
    assert len(az.with_prefix("deployment", "group", "create")) == 2
    assert "account state: Updating, waiting" in result.text


def test_an_account_that_ends_failed_stops_before_the_second_deployment(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    existing_account(az, local_auth_disabled=False)
    az.final_state = True

    result = apply(documented, tmp_path, az=az)

    assert result.code == 2
    assert "Failed" in result.text
    assert az.with_prefix("deployment", "group", "create") == []


def test_the_second_run_deploys_once_with_key_access_off(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    apply(documented, tmp_path, az=az)
    before = len(az.with_prefix("deployment", "group", "create"))

    apply(documented, tmp_path, az=az)

    after = az.with_prefix("deployment", "group", "create")
    assert len(after) == before + 1
    assert "disableLocalAuth=true" in after[-1]


def test_the_check_fails_when_key_access_is_on(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)
    assert az.account is not None
    az.account["properties"]["disableLocalAuth"] = False

    result = run(documented, tmp_path, "check", az=az)

    assert result.code == 1
    assert any(
        line.startswith("FAIL")
        and "key_access" in line
        and "disableLocalAuth true -> false" in line
        for line in result.out
    )


def test_the_check_passes_when_key_access_is_off(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)

    result = run(documented, tmp_path, "check", az=az)

    assert any(
        line.startswith("PASS")
        and "key_access" in line
        and "disableLocalAuth true" in line
        for line in result.out
    )


# T011: roles


def test_the_maintainers_object_id_goes_to_the_template_and_not_to_the_output(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()

    result = apply(documented, tmp_path, az=az)

    assert az.parameters_seen[0]["maintainerObjectId"] == MAINTAINER_ID
    assert MAINTAINER_ID not in result.text
    sequence = [tuple(c[:3]) for c in az.commands]
    assert sequence.index(("ad", "signed-in-user", "show")) < sequence.index(
        ("deployment", "group", "create")
    )


def test_the_maintainer_is_given_cognitive_services_user_on_the_resource_only(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)

    mine = [r for r in az.roles if r["principalId"] == MAINTAINER_ID]

    assert [r["roleDefinitionName"] for r in mine] == ["Cognitive Services User"]
    assert mine[0]["scope"].endswith("/accounts/marker-account")


def test_the_check_lists_the_maintainers_role(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)

    result = run(documented, tmp_path, "check", az=az)

    assert any(
        line.startswith("PASS")
        and "maintainer on account" in line
        and "Cognitive Services User" in line
        for line in result.out
    )


def test_a_renamed_role_is_still_recognised_by_its_definition_id(
    documented: Values, tmp_path: Path
) -> None:
    """Azure now shows Azure AI User as Foundry User; the id is what stays."""
    az = after_apply(documented, tmp_path)
    for entry in az.roles:
        if entry["roleDefinitionName"] == "Azure AI User":
            entry["roleDefinitionName"] = "Foundry User"
            entry["roleDefinitionId"] = (
                "/subscriptions/x/providers/Microsoft.Authorization/roleDefinitions/"
                "53ca6127-db72-4b80-b1b0-d745d6d5456d"
            )

    result = run(documented, tmp_path, "check", az=az)

    assert result.code == 0
    assert not any(line.startswith("FAIL") for line in result.out)


def test_a_broader_role_found_by_the_check_fails_it(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)
    scope = az.roles[0]["scope"]
    az.roles.append(
        {
            "principalId": MAINTAINER_ID,
            "roleDefinitionName": "Cognitive Services Contributor",
            "scope": scope,
        }
    )

    result = run(documented, tmp_path, "check", az=az)

    assert result.code == 1
    assert any(
        line.startswith("FAIL")
        and "maintainer on account" in line
        and "Contributor" in line
        for line in result.out
    )


def test_a_role_inherited_from_above_is_not_counted(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)
    az.roles.append(
        {
            "principalId": MAINTAINER_ID,
            "roleDefinitionName": "Owner",
            "scope": f"/subscriptions/{az.subscription}",
        }
    )

    result = run(documented, tmp_path, "check", az=az)

    assert not any("Owner" in line for line in result.out)


def test_a_role_that_has_not_applied_yet_is_applying_within_five_minutes(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)
    az.roles.clear()
    az.now = az.now + timedelta(minutes=4)

    young = run(documented, tmp_path, "check", az=az)
    az.now = az.now + timedelta(minutes=2)
    old = run(documented, tmp_path, "check", az=az)

    assert any(
        line.startswith("APPLYING") and "maintainer on account" in line
        for line in young.out
    )
    assert not any(
        line.startswith("FAIL") and "maintainer on account" in line
        for line in young.out
    )
    assert any(
        line.startswith("FAIL") and "maintainer on account" in line for line in old.out
    )
    assert old.code == 1


# T012: the live-evaluation identity


def test_the_identity_is_created_once_before_the_deployment(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()

    result = apply(documented, tmp_path, az=az)

    assert result.code == 0
    assert len(az.apps) == 1
    assert az.apps[0]["displayName"] == "marker-account-live-evals"
    assert [sp["appId"] for sp in az.service_principals] == [APP_ID]
    (credential,) = az.federated
    assert credential == {
        "name": "live-evals",
        "issuer": "https://token.actions.githubusercontent.com",
        "subject": "repo:marker-owner/marker-repo:environment:live-evals",
        "audiences": ["api://AzureADTokenExchange"],
    }
    assert az.parameters_seen[0]["evaluationObjectId"] == SP_ID
    sequence = [tuple(c[:3]) for c in az.commands]
    assert sequence.index(("ad", "sp", "create")) < sequence.index(
        ("deployment", "group", "create")
    )


def test_the_evaluation_identity_has_exactly_its_two_roles(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)

    mine = [
        (r["roleDefinitionName"], r["scope"])
        for r in az.roles
        if r["principalId"] == SP_ID
    ]

    assert [name for name, _ in mine] == ["Cognitive Services User", "Azure AI User"]
    assert mine[0][1].endswith("/accounts/marker-account")
    assert mine[1][1].endswith("/projects/marker-project")


def test_a_second_run_creates_no_identity_and_no_credential(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    apply(documented, tmp_path, az=az)
    first = len(az.commands)

    result = apply(documented, tmp_path, az=az)

    assert result.code == 0
    second = az.commands[first:]
    assert [
        c for c in second if c[:3] in (["ad", "app", "create"], ["ad", "sp", "create"])
    ] == []
    assert [
        c for c in second if c[3:4] == ["federated-credential"] and c[4] != "list"
    ] == []
    assert len(az.apps) == 1
    assert len(az.federated) == 1


def test_a_wrong_subject_is_corrected_and_the_check_reports_it_before(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)
    az.federated[0]["subject"] = "repo:other/other:environment:live-evals"

    before = run(documented, tmp_path, "check", az=az)
    fixed = apply(documented, tmp_path, az=az)
    after = run(documented, tmp_path, "check", az=az)

    assert before.code == 1
    assert any(
        line.startswith("FAIL") and "subject differs" in line for line in before.out
    )
    assert fixed.code == 0
    assert "federated credential: corrected" in fixed.out
    assert (
        az.federated[0]["subject"]
        == "repo:marker-owner/marker-repo:environment:live-evals"
    )
    assert after.code == 0
    assert len(az.federated) == 1


def assert_no_credential_is_written(az: FakeAz) -> None:
    """Nothing creates a password or a certificate. Reading them is allowed."""
    for command in az.commands:
        if command[:3] in (["ad", "app", "credential"], ["ad", "sp", "credential"]):
            assert command[3] not in ("reset", "create", "delete")
            assert command[3] == "list"
        assert "--password" not in command
        assert "--create-cert" not in command
        assert "--cert" not in command
        assert "--append" not in command


@pytest.mark.parametrize("kind", ["app_secrets", "app_certificates"])
def test_a_secret_or_certificate_on_the_app_fails_the_check_and_is_never_changed(
    documented: Values, tmp_path: Path, kind: str
) -> None:
    az = after_apply(documented, tmp_path)
    getattr(az, kind).append({"keyId": "marker-secret-id"})

    result = run(documented, tmp_path, "check", az=az)
    apply(documented, tmp_path, az=az)

    assert result.code == 1
    assert any(
        line.startswith("FAIL") and "app secrets and certificates" in line
        for line in result.out
    )
    assert getattr(az, kind) == [{"keyId": "marker-secret-id"}]
    assert_no_credential_is_written(az)


@pytest.mark.parametrize("kind", ["sp_secrets", "sp_certificates"])
def test_a_secret_or_certificate_on_the_service_principal_fails_the_check(
    documented: Values, tmp_path: Path, kind: str
) -> None:
    az = after_apply(documented, tmp_path)
    getattr(az, kind).append({"keyId": "marker-secret-id"})

    result = run(documented, tmp_path, "check", az=az)
    apply(documented, tmp_path, az=az)

    assert result.code == 1
    assert any(
        line.startswith("FAIL") and "service principal secrets and certificates" in line
        for line in result.out
    )
    assert not any(
        line.startswith("FAIL") and "app secrets" in line for line in result.out
    )
    assert getattr(az, kind) == [{"keyId": "marker-secret-id"}]
    assert_no_credential_is_written(az)
    assert "marker-secret-id" not in result.text


def test_the_check_passes_when_the_app_and_the_service_principal_hold_nothing(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)

    result = run(documented, tmp_path, "check", az=az)

    assert result.code == 0
    shown = [
        c for c in az.commands if c[:3] in (["ad", "app", "show"], ["ad", "sp", "show"])
    ]
    assert {c[1] for c in shown} == {"app", "sp"}


def test_two_apps_with_the_name_stop_the_setup_before_the_deployment(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    az.apps = [{"appId": "a", "id": "b"}, {"appId": "c", "id": "d"}]

    result = apply(documented, tmp_path, az=az)

    assert result.code == 2
    assert "more than one app registration" in result.text
    assert az.with_prefix("deployment", "group", "create") == []


def test_the_summary_names_the_three_variables_and_prints_the_ids_only_there(
    documented: Values, tmp_path: Path
) -> None:
    result = apply(documented, tmp_path, az=FakeAz())

    index = result.out.index(SUMMARY)
    summary = result.out[index:]
    assert summary == [
        SUMMARY,
        f"  AZURE_CLIENT_ID = {APP_ID}",
        "  AZURE_TENANT_ID = marker-tenant",
        "  AZURE_SUBSCRIPTION_ID = marker-subscription",
        "No secret is needed.",
    ]
    assert not any(
        APP_ID in line or APP_OBJECT_ID in line for line in result.out[:index]
    )


def test_a_dry_run_reads_the_identity_and_creates_nothing(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    az.groups.add("marker-group")

    result = apply(documented, tmp_path, "--dry-run", az=az)

    assert result.code == 0
    assert az.changes == []
    assert SUMMARY not in result.out
    assert az.apps == []


def test_the_check_lists_the_identity(documented: Values, tmp_path: Path) -> None:
    az = after_apply(documented, tmp_path)

    result = run(documented, tmp_path, "check", az=az)

    assert result.code == 0
    assert any(
        line.startswith("PASS") and "federated credential" in line
        for line in result.out
    )
    assert any(
        line.startswith("PASS")
        and "evaluation on project" in line
        and "Azure AI User" in line
        for line in result.out
    )
    assert not any(APP_ID in line for line in result.out)


# T013: the budget


def test_a_missing_billing_currency_stops_before_any_az_command(
    documented: Values, tmp_path: Path
) -> None:
    result = run(documented, tmp_path, "apply")

    assert result.code == 2
    assert "--billing-currency" in result.text
    assert result.az.commands == []


@pytest.mark.parametrize("given", ["EUR", "usd", "DKKK"])
def test_a_different_billing_currency_stops_before_any_az_command(
    documented: Values, tmp_path: Path, given: str
) -> None:
    result = run(documented, tmp_path, "apply", "--billing-currency", given)

    assert result.code == 2
    assert "budget.currency" in result.text
    assert given not in result.text
    assert result.az.commands == []


def test_the_billing_currency_is_also_needed_for_a_dry_run(
    documented: Values, tmp_path: Path
) -> None:
    result = run(documented, tmp_path, "apply", "--dry-run")

    assert result.code == 2
    assert result.az.commands == []


def test_the_billing_currency_may_be_written_in_lower_case(
    documented: Values, tmp_path: Path
) -> None:
    result = run(documented, tmp_path, "apply", "--billing-currency", "dkk")

    assert result.code == 0


def test_the_budget_starts_on_the_first_day_of_this_month(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()

    apply(documented, tmp_path, az=az)

    values = az.parameters_seen[0]
    assert values["budgetStartDate"] == "2026-12-01"
    assert values["budgetAmount"] == "50"
    assert values["budgetWarnPercent"] == 80
    assert values["budgetRecipient"] == "marker@example.test"


def test_a_rerun_in_a_later_month_reuses_the_existing_start_date(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    apply(documented, tmp_path, az=az)
    az.now = az.now + timedelta(days=45)

    result = apply(documented, tmp_path, az=az)

    assert result.code == 0
    assert az.parameters_seen[-1]["budgetStartDate"] == "2026-12-01"


def test_a_changed_cap_and_warning_change_the_next_runs_parameters(
    documented: Values, tmp_path: Path
) -> None:
    az = FakeAz()
    apply(documented, tmp_path, az=az)
    settings = foundry_settings(
        documented,
        changes={
            ("budget", "model_monthly_cap"): Decimal(100),
            ("budget", "model_monthly_warn_at"): Decimal(25),
        },
    )

    apply(documented, tmp_path, az=az, settings=settings)

    assert az.parameters_seen[-1]["budgetAmount"] == "100"
    assert az.parameters_seen[-1]["budgetWarnPercent"] == 25
    assert az.budget is not None
    assert az.budget["properties"]["amount"] == 100


def test_the_check_reads_the_budget_back(documented: Values, tmp_path: Path) -> None:
    az = after_apply(documented, tmp_path)

    result = run(documented, tmp_path, "check", az=az)

    assert result.code == 0
    lines = [line for line in result.out if " budget " in f" {line} "]
    assert len(lines) == 4
    assert all(line.startswith("PASS") for line in lines)
    assert any("thresholds" in line and "80, 100" in line for line in lines)
    assert not any("marker@" in line for line in lines)


def test_the_check_fails_on_another_amount_or_threshold(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)
    assert az.budget is not None
    az.budget["properties"]["amount"] = 75.0
    az.budget["properties"]["notifications"]["warning"]["threshold"] = 60

    result = run(documented, tmp_path, "check", az=az)

    assert result.code == 1
    assert any(
        line.startswith("FAIL") and "amount" in line and "50 -> 75" in line
        for line in result.out
    )
    assert any(line.startswith("FAIL") and "thresholds" in line for line in result.out)


def test_the_check_fails_when_the_budget_is_missing(
    documented: Values, tmp_path: Path
) -> None:
    az = after_apply(documented, tmp_path)
    az.budget = None

    result = run(documented, tmp_path, "check", az=az)

    assert result.code == 1
    assert sum(line.startswith("FAIL") and "budget" in line for line in result.out) == 4
