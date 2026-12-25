"""Scans of the Bicep template and the guide, and a build when `bicep` exists (spec 022).

The template has no behaviour of its own, so CI builds and lints it (job `bicep`). These
tests catch the mistakes that the build cannot: a value that a setting should provide.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from agentic_investment_research.infrastructure.settings.yaml_values import parse_yaml
from tests.unit.foundry_fakes import load_wrapper

ROOT = Path(__file__).parents[2]
TEMPLATE = ROOT / "infra/foundry/main.bicep"
CONTRACT = ROOT / "specs/022-foundry-setup-as-code/contracts/template.md"
SETTINGS_CONTRACT = ROOT / "specs/022-foundry-setup-as-code/contracts/settings.md"
BICEP = shutil.which("bicep")


def code() -> str:
    """The template without its comments."""
    text = TEMPLATE.read_text(encoding="utf-8")
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return "\n".join(line.split("//")[0] for line in text.splitlines())


def config(area: str) -> dict[str, Any]:
    values = parse_yaml((ROOT / f"config/{area}.yaml").read_text(encoding="utf-8"))
    assert isinstance(values, dict)
    return values


def words(text: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]*", text)}


def provided_by_settings() -> set[str]:
    models, budget = config("models"), config("budget")
    guardrails = config("guardrails")
    values = {
        *models["prices_per_million_tokens"],
        *(agent["model"] for agent in models["agents"].values()),
        config("evaluation")["judge"]["model"],
        models["resource_region"],
        "francecentral",
        models["deployment_type"],
        "eu_data_zone",
        guardrails["content_filters"]["severity"],
        guardrails["guardrail_name"],
        budget["currency"],
        str(budget["model_monthly_cap"]),
        str(budget["model_monthly_warn_at"]),
        str(models["deployment_capacity"]),
        "globalstandard",
        "datazonestandard",
    }
    return {value.lower() for value in values}


def literals_in(text: str) -> set[str]:
    return words(text) & provided_by_settings()


def test_the_template_has_no_value_that_a_setting_provides() -> None:
    assert literals_in(code()) == set()


@pytest.mark.parametrize(
    "planted",
    [
        "param model string = 'gpt-5-mini'",
        "var region = 'swedencentral'",
        "var type = 'GlobalStandard'",
        "var severity = 'medium'",
        "var amount = 50",
        "var name = 'research-guardrail'",
    ],
)
def test_the_scan_finds_a_planted_literal(planted: str) -> None:
    assert literals_in(planted)


def declared_parameters() -> dict[str, bool]:
    """Each `param` of the template, and whether it has a default."""
    return {
        match.group(1): "=" in match.group(0)
        for match in re.finditer(r"^param (\w+) [^\n]*", code(), flags=re.MULTILINE)
    }


def contract_parameters() -> set[str]:
    text = CONTRACT.read_text(encoding="utf-8")
    return set(re.findall(r"^\| `(\w+)` \|", text, flags=re.MULTILINE))


def test_every_parameter_without_a_default_is_in_the_contract() -> None:
    without_default = {name for name, has in declared_parameters().items() if not has}

    assert without_default
    assert without_default <= contract_parameters()


def test_the_template_has_no_parameter_that_holds_a_default_business_value() -> None:
    assert not any(declared_parameters().values())


def test_the_role_ids_of_the_template_and_the_wrapper_agree() -> None:
    wrapper = load_wrapper()
    text = code()
    template_ids = {
        match.group(1): match.group(2)
        for match in re.finditer(r"^var (\w+Role) = '([0-9a-f-]{36})'", text, re.M)
    }

    assert set(template_ids.values()) == set(wrapper.KNOWN_ROLES)
    assert wrapper.KNOWN_ROLES[template_ids["azureAiUserRole"]] == "Azure AI User"
    assert (
        wrapper.KNOWN_ROLES[template_ids["cognitiveServicesUserRole"]]
        == "Cognitive Services User"
    )


def test_the_project_waits_for_the_model_deployments() -> None:
    """Azure refuses two operations at once on an account (RequestConflict)."""
    text = code()
    start = text.index("resource project ")
    block = text[start : text.index("\n}\n", start)]

    assert "dependsOn: [" in block
    assert "modelDeployments" in block


def test_the_template_assigns_exactly_the_three_least_privilege_roles() -> None:
    text = code()

    assert text.count("Microsoft.Authorization/roleAssignments@") == 3
    ids = set(re.findall(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", text))
    # Cognitive Services User and Azure AI User, and no other role definition
    assert ids == {
        "a97b65f3-24c7-4388-baec-2e87135dc908",
        "53ca6127-db72-4b80-b1b0-d745d6d5456d",
    }
    assert re.findall(r"principalType: '(\w+)'", text) == [
        "User",
        "ServicePrincipal",
        "ServicePrincipal",
    ]
    for broad in ("Owner", "Contributor", "Administrator"):
        assert broad not in text


def test_the_role_assignment_names_come_from_the_scope_the_principal_and_the_role() -> (
    None
):
    names = re.findall(r"^  name: (guid\(.*\))$", code(), flags=re.MULTILINE)

    assert len(names) == 3
    assert all(len(name.split(",")) == 3 for name in names)


@pytest.mark.skipif(BICEP is None, reason="no bicep binary; CI has its own job")
def test_the_built_template_gives_every_deployment_the_guardrail() -> None:
    assert BICEP is not None
    built = subprocess.run(  # noqa: S603 - the binary found on the path
        [BICEP, "build", str(TEMPLATE), "--stdout"],
        capture_output=True,
        text=True,
        check=True,
    )
    template = json.loads(built.stdout)

    # Language version 2.0 keys the resources by their symbolic name
    assert template["languageVersion"] == "2.0"
    resources = template["resources"]
    assert isinstance(resources, dict)
    loops = {
        name: r for name, r in resources.items() if r["type"].endswith("/deployments")
    }
    assert list(loops) == ["modelDeployments"]
    deployments = loops["modelDeployments"]
    assert deployments["copy"]["count"] == "[length(parameters('deployments'))]"
    policies = {
        name: r for name, r in resources.items() if r["type"].endswith("/raiPolicies")
    }
    assert list(policies) == ["guardrail"]
    # Each deployment of the loop names the policy that the template creates, and
    # waits for it
    last = re.search(r", (parameters\('\w+'\))\)\]$", policies["guardrail"]["name"])
    assert last is not None
    assert deployments["properties"]["raiPolicyName"] == f"[{last.group(1)}]"
    assert "guardrail" in deployments["dependsOn"]


def test_the_budget_has_two_actual_spend_notifications_to_the_recipient() -> None:
    text = code()

    assert text.count("thresholdType: 'Actual'") == 2
    assert "threshold: budgetWarnPercent" in text
    assert text.count("budgetRecipient\n") >= 2
    assert "Microsoft.Consumption/budgets@" in text


def test_the_budget_name_is_the_one_the_wrapper_reads() -> None:
    from agentic_investment_research.application.models.foundry_setup import BUDGET_NAME

    assert f"var budgetName = '{BUDGET_NAME}'" in code()


# The CI job `bicep` (spec 022, REQ-016)


def ci_job() -> tuple[dict[str, Any], str]:
    text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    job = workflow["jobs"]["bicep"]
    return job, json.dumps(job)


def test_the_bicep_job_builds_and_lints_with_a_pinned_checked_binary() -> None:
    job, text = ci_job()

    assert job["permissions"] == {"contents": "read"}
    assert re.fullmatch(r"v\d+\.\d+\.\d+", job["env"]["BICEP_VERSION"])
    assert re.fullmatch(r"[0-9a-f]{64}", job["env"]["BICEP_SHA256"])
    assert "sha256sum --check" in text
    assert 'bicep\\" build infra/foundry/main.bicep' in text
    assert 'bicep\\" lint infra/foundry/main.bicep' in text


@pytest.mark.parametrize(
    "forbidden",
    [
        "az login",
        "azure/login",
        "deployment group create",
        "secrets.",
        "id-token",
        "az deployment",
    ],
)
def test_the_bicep_job_neither_signs_in_nor_deploys(forbidden: str) -> None:
    _, text = ci_job()

    assert forbidden not in text


def test_the_actions_of_the_bicep_job_are_pinned_by_commit() -> None:
    job, _ = ci_job()

    uses = [step["uses"] for step in job["steps"] if "uses" in step]
    assert uses
    assert all(re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", u) for u in uses)


# The guide (spec 022, REQ-018)

GUIDE = ROOT / "docs/guide/foundry-setup.md"


def guide() -> str:
    return GUIDE.read_text(encoding="utf-8")


def test_the_guide_names_the_three_github_variables_and_the_role_delay() -> None:
    text = guide()

    for name in ("AZURE_CLIENT_ID", "AZURE_TENANT_ID", "AZURE_SUBSCRIPTION_ID"):
        assert name in text
    assert "5 minutes" in text
    assert "--billing-currency" in text


def test_the_guide_names_every_variable_of_the_settings_contract() -> None:
    contract = SETTINGS_CONTRACT.read_text(encoding="utf-8")
    variables = set(re.findall(r"`(AIR_[A-Z_]+)`", contract))

    assert len(variables) == 6
    assert all(variable in guide() for variable in variables)


def test_the_guide_gives_each_command_and_the_portal_steps() -> None:
    text = guide()

    for command in ("setup.py render", "apply", "--dry-run", "setup.py check"):
        assert command in text
    assert "## The same steps in the portal" in text
    for part in ("Guardrail", "Roles", "Keys", "Budget", "federated"):
        assert part.lower() in text.lower()


def test_the_guide_is_linked_from_the_readme_and_getting_started() -> None:
    assert "docs/guide/foundry-setup.md" in (ROOT / "README.md").read_text("utf-8")
    started = (ROOT / "docs/guide/getting-started.md").read_text("utf-8")
    assert "(foundry-setup.md)" in started
