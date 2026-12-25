"""Synthetic settings and a fake `az` for the Foundry setup tests (spec 022).

Every personal value is a recognisable marker, so a test can assert that none of them
reaches a message, an output line or a rendered file that does not need it.
"""

import importlib.util
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

from agentic_investment_research.application.models.foundry_setup import AzFailed
from agentic_investment_research.application.settings.settings_models import Settings
from tests.paths import ROOT

WRAPPER = ROOT / "infra/foundry/setup.py"

# Environment-only values of the setup, as the loader would hold them
PERSONAL: dict[str, tuple[str, str, str]] = {
    "AIR_MODELS__SUBSCRIPTION_ID": ("models", "subscription_id", "marker-subscription"),
    "AIR_MODELS__RESOURCE_GROUP": ("models", "resource_group", "marker-group"),
    "AIR_MODELS__RESOURCE_NAME": ("models", "resource_name", "marker-account"),
    "AIR_MODELS__PROJECT_NAME": ("models", "project_name", "marker-project"),
    "AIR_BUDGET__ALERT_RECIPIENT": ("budget", "alert_recipient", "marker@example.test"),
    "AIR_EVALUATION__GITHUB_REPOSITORY": (
        "evaluation",
        "github_repository",
        "marker-owner/marker-repo",
    ),
}
MARKERS = [value for _, _, value in PERSONAL.values()]


def foundry_settings(
    documented: dict[str, dict[str, Any]],
    *,
    without: tuple[str, ...] = (),
    changes: dict[tuple[str, ...], object] | None = None,
) -> Settings:
    """Settings with every personal value set, except the variables in `without`.

    `changes` maps a path such as ("models", "deployment_capacity") to a value.
    """
    values = {area: dict(items) for area, items in documented.items()}
    for variable, (area, key, marker) in PERSONAL.items():
        values[area][key] = None if variable in without else marker
    for path, value in (changes or {}).items():
        target: Any = values
        for part in path[:-1]:
            target[part] = dict(target[part])
            target = target[part]
        target[path[-1]] = value
    return Settings.model_validate(values)


def load_wrapper() -> ModuleType:
    """Import `infra/foundry/setup.py`, which is a script and not a package."""
    name = "foundry_wrapper"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, WRAPPER)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# The commands that read and never change Azure. Everything else is a change
READ_ONLY: tuple[tuple[str, ...], ...] = (
    ("account", "show"),
    ("group", "exists"),
    ("cognitiveservices", "account", "show"),
    ("cognitiveservices", "account", "list-deleted"),
    ("deployment", "group", "what-if"),
    ("deployment", "group", "show"),
    ("cognitiveservices", "account", "deployment", "list"),
    ("rest", "--method", "get"),
    ("ad", "signed-in-user", "show"),
    ("role", "assignment", "list"),
    ("ad", "app", "list"),
    ("ad", "sp", "list"),
    ("ad", "app", "federated-credential", "list"),
    ("ad", "app", "show"),
    ("ad", "sp", "show"),
)

KEY_VALUE = "marker-secret-key-value"
MAINTAINER_ID = "marker-maintainer-object"
APP_ID = "marker-client-id"
APP_OBJECT_ID = "marker-app-object"
SP_ID = "marker-evaluation-object"
START = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)


class FakeAz:
    """A fake `az` that records each command and answers from a small Azure state.

    A second run can be asserted to issue no create, because a `deployment group
    create` writes what the parameters ask for into the state. Nothing is signed in to
    or called, and every answer is synthetic.
    """

    def __init__(
        self,
        *,
        subscription: str = "marker-subscription",
        tenant: str = "marker-tenant",
        signed_in: bool = True,
    ) -> None:
        self.commands: list[list[str]] = []
        self.signed_in = signed_in
        self.subscription = subscription
        self.tenant = tenant
        self.groups: set[str] = set()
        self.account: dict[str, Any] | None = None
        self.deleted_accounts: list[str] = []
        self.parameters_seen: list[dict[str, Any]] = []
        # A command that starts with the key fails with the text
        self.failures: dict[tuple[str, ...], str] = {}
        self.now = START
        self.project: str | None = None
        self.policy: dict[str, Any] | None = None
        self.model_deployments: dict[str, dict[str, Any]] = {}
        # The next answers of `account show` that say the account is still updating
        self.busy_polls = 0
        # True: the account ends in the Failed state
        self.final_state = False
        self.deployed_at: datetime | None = None
        self.roles: list[dict[str, str]] = []
        self.budget: dict[str, Any] | None = None
        self.apps: list[dict[str, str]] = []
        self.service_principals: list[dict[str, str]] = []
        self.federated: list[dict[str, Any]] = []
        # passwordCredentials and keyCredentials of the app and of its service principal
        self.app_secrets: list[dict[str, str]] = []
        self.app_certificates: list[dict[str, str]] = []
        self.sp_secrets: list[dict[str, str]] = []
        self.sp_certificates: list[dict[str, str]] = []

    def run(self, args: Sequence[str]) -> str:
        command = list(args)
        self.commands.append(command)
        for prefix, stderr in self.failures.items():
            if tuple(command[: len(prefix)]) == prefix:
                raise AzFailed(1, stderr)
        if not self.signed_in:
            raise AzFailed(1, "Please run 'az login' to setup account.")
        return self._answer(command)

    @property
    def changes(self) -> list[list[str]]:
        """The commands that may change Azure."""
        return [c for c in self.commands if not self._is_read_only(c)]

    def with_prefix(self, *prefix: str) -> list[list[str]]:
        return [c for c in self.commands if tuple(c[: len(prefix)]) == prefix]

    @staticmethod
    def _is_read_only(command: list[str]) -> bool:
        return any(tuple(command[: len(p)]) == p for p in READ_ONLY)

    def _answer(self, command: list[str]) -> str:
        head = tuple(command[:3])
        if head[:2] == ("account", "show"):
            return json.dumps({"id": self.subscription, "tenantId": self.tenant})
        if head[:2] == ("group", "exists"):
            return json.dumps(command[command.index("--name") + 1] in self.groups)
        if head[:2] == ("group", "create"):
            self.groups.add(command[command.index("--name") + 1])
            return ""
        if head == ("cognitiveservices", "account", "show"):
            if self.account is None:
                raise AzFailed(3, "(ResourceNotFound) The resource could not be found.")
            if self.busy_polls > 0:
                self.busy_polls -= 1
                busy = {**self.account["properties"], "provisioningState": "Updating"}
                return json.dumps({**self.account, "properties": busy})
            if self.final_state:
                failed = {**self.account["properties"], "provisioningState": "Failed"}
                return json.dumps({**self.account, "properties": failed})
            return json.dumps(self.account)
        if head == ("cognitiveservices", "account", "list-deleted"):
            return json.dumps([{"name": name} for name in self.deleted_accounts])
        if head[:2] == ("ad", "app") or head[:2] == ("ad", "sp"):
            return self._directory(command)
        if head[:3] == ("ad", "signed-in-user", "show"):
            return json.dumps({"id": MAINTAINER_ID})
        if head[:3] == ("role", "assignment", "list"):
            scope = command[command.index("--scope") + 1]
            below = [
                r for r in self.roles if r["scope"].lower().startswith(scope.lower())
            ]
            return json.dumps(below)
        if head == ("cognitiveservices", "account", "deployment"):
            return json.dumps(list(self.model_deployments.values()))
        if head == ("rest", "--method", "get"):
            return self._rest(command[command.index("--url") + 1])
        if head == ("deployment", "group", "show"):
            if self.deployed_at is None:
                raise AzFailed(3, "(DeploymentNotFound) not found")
            stamp = self.deployed_at.isoformat()
            return json.dumps({"properties": {"timestamp": stamp}})
        if head == ("deployment", "group", "what-if"):
            return json.dumps({"changes": []})
        if head == ("deployment", "group", "create"):
            return self._deploy(command)
        raise AssertionError(f"unexpected az command: {command[:4]}")

    def _directory(self, command: list[str]) -> str:
        """The app registration, its service principal and its credentials."""
        verb = tuple(command[:3])
        if verb == ("ad", "app", "list"):
            return json.dumps(self.apps)
        if verb == ("ad", "app", "create"):
            app = {"appId": APP_ID, "id": APP_OBJECT_ID}
            app["displayName"] = command[command.index("--display-name") + 1]
            self.apps.append(app)
            return json.dumps(app)
        if verb == ("ad", "sp", "list"):
            return json.dumps(self.service_principals)
        if verb == ("ad", "sp", "create"):
            sp = {"id": SP_ID, "appId": command[command.index("--id") + 1]}
            self.service_principals.append(sp)
            return json.dumps(sp)
        if tuple(command[:4]) == ("ad", "app", "federated-credential", "list"):
            return json.dumps(self.federated)
        if tuple(command[:4]) == ("ad", "app", "federated-credential", "create"):
            self.federated.append(self._credential_document(command))
            return json.dumps(self.federated[-1])
        if tuple(command[:4]) == ("ad", "app", "federated-credential", "update"):
            document = self._credential_document(command)
            wanted = command[command.index("--federated-credential-id") + 1]
            index = next(i for i, c in enumerate(self.federated) if c["name"] == wanted)
            self.federated[index] = {**self.federated[index], **document}
            return ""
        if verb == ("ad", "app", "show"):
            wanted = command[command.index("--id") + 1]
            if not any(a["appId"] == wanted for a in self.apps):
                raise AzFailed(3, "(Request_ResourceNotFound) not found")
            return json.dumps(
                {
                    "appId": wanted,
                    "passwordCredentials": self.app_secrets,
                    "keyCredentials": self.app_certificates,
                }
            )
        if verb == ("ad", "sp", "show"):
            wanted = command[command.index("--id") + 1]
            if not any(sp["id"] == wanted for sp in self.service_principals):
                raise AzFailed(3, "(Request_ResourceNotFound) not found")
            return json.dumps(
                {
                    "id": wanted,
                    "passwordCredentials": self.sp_secrets,
                    "keyCredentials": self.sp_certificates,
                }
            )
        raise AssertionError(f"unexpected az command: {command[:5]}")

    @staticmethod
    def _credential_document(command: list[str]) -> dict[str, Any]:
        reference = command[command.index("--parameters") + 1]
        document: dict[str, Any] = json.loads(
            Path(reference.removeprefix("@")).read_text("utf-8")
        )
        return document

    def _read_parameters(self, command: list[str]) -> dict[str, Any]:
        reference = command[command.index("--parameters") + 1]
        document = json.loads(Path(reference.removeprefix("@")).read_text("utf-8"))
        return {n: item["value"] for n, item in document["parameters"].items()}

    def _deploy(self, command: list[str]) -> str:
        values = self._read_parameters(command)
        self.parameters_seen.append(values)
        self.account = {
            "name": values["accountName"],
            "location": values["location"],
            "properties": {"disableLocalAuth": "disableLocalAuth=false" not in command},
        }
        self.project = values["projectName"]
        self.policy = self._policy(values)
        for item in values["deployments"]:
            self.model_deployments[item["name"]] = {
                "name": item["name"],
                "sku": {"name": item["sku"], "capacity": item["capacity"]},
                "properties": {
                    "model": {"name": item["model"], "format": "OpenAI"},
                    "raiPolicyName": values["guardrailName"],
                },
            }
        self._assign_roles(values)
        self._set_budget(values)
        self.deployed_at = self.now
        return json.dumps({"properties": {"provisioningState": "Succeeded"}})

    def _set_budget(self, values: dict[str, Any]) -> None:
        """Azure refuses a start date in a past month for a budget it does not have."""
        start = values["budgetStartDate"]
        existing = None
        if self.budget:
            existing = self.budget["properties"]["timePeriod"]["startDate"][:10]
        if start != existing and start < self.now.date().replace(day=1).isoformat():
            raise AzFailed(1, "(InvalidStartDate) The start date is in the past.")
        notice = {
            "enabled": True,
            "operator": "GreaterThan",
            "thresholdType": "Actual",
            "contactEmails": [values["budgetRecipient"]],
        }
        self.budget = {
            "name": "foundry-monthly",
            "properties": {
                "category": "Cost",
                "timeGrain": "Monthly",
                "amount": float(values["budgetAmount"]),
                "timePeriod": {"startDate": f"{start}T00:00:00Z"},
                "notifications": {
                    "warning": {**notice, "threshold": values["budgetWarnPercent"]},
                    "cap": {**notice, "threshold": 100},
                },
            },
        }

    def _assign_roles(self, values: dict[str, Any]) -> None:
        """Create the assignments of the template once: the same name is the same one."""
        account = (
            f"/subscriptions/{self.subscription}/resourceGroups/marker-group"
            f"/providers/Microsoft.CognitiveServices/accounts/{values['accountName']}"
        )
        wanted = [
            (values.get("maintainerObjectId"), "Cognitive Services User", account),
            (values.get("evaluationObjectId"), "Cognitive Services User", account),
            (
                values.get("evaluationObjectId"),
                "Azure AI User",
                f"{account}/projects/{values['projectName']}",
            ),
        ]
        for principal, role, scope in wanted:
            entry = {
                "principalId": principal,
                "roleDefinitionName": role,
                "scope": scope,
            }
            if principal and entry not in self.roles:
                self.roles.append(entry)

    @staticmethod
    def _policy(values: dict[str, Any]) -> dict[str, Any]:
        """The policy that the template creates, as the API returns it."""
        filters = [
            {
                "name": name,
                "source": source,
                "severityThreshold": values["filterSeverity"],
                "blocking": True,
                "enabled": True,
            }
            for name in ("Hate", "Sexual", "Violence", "Selfharm")
            for source in ("Prompt", "Completion")
        ]
        filters += [
            {"name": name, "source": "Prompt", "blocking": True, "enabled": True}
            for name in ("Jailbreak", "Indirect Attack")
        ]
        return {
            "name": values["guardrailName"],
            "properties": {
                "basePolicyName": "Microsoft.DefaultV2",
                "contentFilters": filters,
            },
        }

    def _rest(self, url: str) -> str:
        if "/providers/Microsoft.Consumption/budgets/" in url:
            if self.budget is None:
                raise AzFailed(3, "(NotFound) The budget could not be found.")
            return json.dumps(self.budget)
        tail = url.split("/providers/Microsoft.CognitiveServices/accounts/")[1]
        path = tail.split("?")[0].split("/")
        if len(path) == 3 and path[1] == "projects" and self.project == path[2]:
            return json.dumps({"name": self.project})
        if len(path) == 3 and path[1] == "raiPolicies" and self.policy:
            if self.policy["name"] == path[2]:
                return json.dumps(self.policy)
        raise AzFailed(3, "(ResourceNotFound) The resource could not be found.")
