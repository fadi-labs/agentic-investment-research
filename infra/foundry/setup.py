"""Create, update and check the Azure side of the app: Microsoft Foundry (spec 022).

Run only by the maintainer, from the repository root, after `az login`:

    uv run python infra/foundry/setup.py render [--output FILE]
    uv run python infra/foundry/setup.py apply --billing-currency CODE [--dry-run]
    uv run python infra/foundry/setup.py check

It renders the template parameters from the settings, runs `az`, and reads the result
back. Exit codes: 0 done or every item passed, 1 a check item failed, 2 refused or
stopped on an error. It refuses to run in CI, never prints a token, a key or the
text of `az`, and creates no secret. The steps and their reasons are in
specs/022-foundry-setup-as-code/research.md (section 5) and the guide in
docs/guide/foundry-setup.md.

The logic that can be tested without Azure is in
`agentic_investment_research.application.models.foundry_setup`.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from agentic_investment_research.application.models.foundry_setup import (
    BUDGET_NAME,
    EVALUATION_ENVIRONMENT,
    AccountFact,
    ActualState,
    AzFailed,
    BudgetFact,
    BudgetNotification,
    CheckReport,
    CredentialFact,
    DeploymentFact,
    FilterFact,
    IdentityFact,
    PolicyFact,
    Principal,
    RoleFact,
    Scope,
    SetupError,
    SetupParameters,
    build_check_report,
    describe_failure,
    expected_credential,
    first_of_month,
    render_parameters,
    to_arm_parameters,
)
from agentic_investment_research.application.settings.settings import SettingsError
from agentic_investment_research.application.settings.settings_models import Settings

REPOSITORY = Path(__file__).resolve().parents[2]
TEMPLATE = Path(__file__).with_name("main.bicep")
DEPLOYMENT_NAME = "foundry-setup"  # not a setting: the name of the Azure deployment
TIMEOUT_SECONDS = 900  # not a setting: the longest an az command may take
CI_VARIABLES = ("CI", "GITHUB_ACTIONS")  # not a setting: set by the CI services
BUDGET_API_VERSION = "2026-06-01"  # not a setting: the Consumption API version
REST_API_VERSION = "2026-11-01"  # not a setting: the Cognitive Services API version
IDENTITY_SUFFIX = "-live-evals"  # not a setting: ends the name of the app registration
NIL_ID = "00000000-0000-0000-0000-000000000000"  # not a setting: a dry run's stand-in
SETTLE_POLL_SECONDS = 10  # not a setting: how often a busy account is asked again
SETTLE_ATTEMPTS = 60  # not a setting: with the poll, the longest wait is 10 minutes
# not a setting: Azure's own role ids, whose display names Azure may change
KNOWN_ROLES = {
    "53ca6127-db72-4b80-b1b0-d745d6d5456d": "Azure AI User",
    "a97b65f3-24c7-4388-baec-2e87135dc908": "Cognitive Services User",
}
EXIT_FAILED_CHECK = 1
EXIT_STOPPED = 2


class AzRunner(Protocol):
    def run(self, args: Sequence[str]) -> str: ...


class Az:
    """Runs `az`, never through a shell, with a timeout. Its text is for the wrapper."""

    def __init__(self, timeout: int = TIMEOUT_SECONDS) -> None:
        self._timeout = timeout
        # On Windows `az` is a batch file, which `which` finds by its extension
        self._program = shutil.which("az") or "az"

    def run(self, args: Sequence[str]) -> str:
        try:
            done = subprocess.run(  # noqa: S603 - a list of arguments, no shell
                [self._program, *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=self._timeout,
                check=False,
                shell=False,
            )
        except subprocess.TimeoutExpired as error:
            raise AzFailed(
                EXIT_STOPPED, f"az timed out after {self._timeout} seconds"
            ) from error
        except OSError as error:
            raise AzFailed(
                EXIT_STOPPED, "the az command is not installed or not on the path"
            ) from error
        if done.returncode != 0:
            raise AzFailed(done.returncode, done.stderr)
        return done.stdout


def read_json(az: AzRunner, args: Sequence[str]) -> Any:
    """Run an `az` command that prints JSON, and return what it printed."""
    text = az.run([*args, "--output", "json"])
    return json.loads(text) if text.strip() else None


@contextmanager
def step(name: str, models: Sequence[str] = ()) -> Iterator[None]:
    """Turn a failed `az` command into an error that names the step, and the models
    that the step deploys."""
    try:
        yield
    except AzFailed as failure:
        raise describe_failure(name, failure, models) from None


@dataclass
class Context:
    """What each step of a command needs."""

    az: AzRunner
    parameters: SetupParameters
    out: Callable[[str], None]
    now: Callable[[], datetime]
    temp_dir: Path | None
    sleep: Callable[[float], None] = time.sleep
    # The ids that Azure supplies, which the steps find
    maintainer_object_id: str | None = None
    evaluation_object_id: str | None = None
    client_id: str | None = None
    tenant_id: str | None = None
    budget_start_date: str | None = None


def _parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="setup.py", description="Foundry setup as code (maintainer only)"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    render = commands.add_parser("render", help="write the template parameters")
    render.add_argument("--output", help="the file to write, outside the repository")
    apply = commands.add_parser("apply", help="create or update the Azure side")
    apply.add_argument(
        "--billing-currency", help="the currency of the subscription's billing"
    )
    apply.add_argument(
        "--dry-run", action="store_true", help="show what would change, change nothing"
    )
    commands.add_parser("check", help="read everything back and report")
    return parser.parse_args(argv)


def _outside_repository(path: Path) -> Path:
    resolved = path.resolve()
    if resolved == REPOSITORY or REPOSITORY in resolved.parents:
        raise SetupError(
            "render",
            "the file would be inside the repository, where it could be committed",
            "Choose a path outside the repository, or leave out --output",
        )
    return resolved


def write_parameters(context: Context, output: str | None = None) -> Path:
    """Write the ARM parameters file outside the repository, and return its path."""
    document = to_arm_parameters(
        context.parameters,
        maintainer_object_id=context.maintainer_object_id,
        evaluation_object_id=context.evaluation_object_id,
        budget_start_date=context.budget_start_date,
    )
    text = json.dumps(document, indent=2) + "\n"
    if output:
        path = _outside_repository(Path(output))
        path.write_text(text, encoding="utf-8")
        return path
    handle, name = tempfile.mkstemp(
        prefix="foundry-parameters-", suffix=".json", dir=context.temp_dir
    )
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        file.write(text)
    return _outside_repository(Path(name))


def _check_sign_in(context: Context) -> None:
    with step("sign-in check"):
        try:
            account = read_json(context.az, ["account", "show"])
        except AzFailed:
            raise SetupError(
                "sign-in check",
                "you are not signed in to Azure",
                "Run az login and run the setup again",
            ) from None
    if not isinstance(account, dict) or (
        account.get("id") != context.parameters.subscription_id
    ):
        raise SetupError(
            "sign-in check",
            "the signed-in subscription is not the one in AIR_MODELS__SUBSCRIPTION_ID",
            "Run az account set for that subscription, or correct the variable",
        )
    context.tenant_id = str(account.get("tenantId", ""))


def _exists(az: AzRunner, args: Sequence[str]) -> dict[str, Any] | None:
    """The answer of an `az show` command, or None when the resource is not there."""
    try:
        answer = read_json(az, args)
    except AzFailed as failure:
        if _not_found(failure):
            return None
        raise
    return answer if isinstance(answer, dict) else None


def _account_arguments(context: Context) -> list[str]:
    parameters = context.parameters
    return [
        "cognitiveservices",
        "account",
        "show",
        "--name",
        parameters.account_name,
        "--resource-group",
        parameters.resource_group,
    ]


def _wait_until_settled(context: Context) -> None:
    """Wait until the account has finished its last operation.

    A deployment can return while the account still updates, and Azure refuses another
    operation on it meanwhile (RequestConflict).
    """
    for attempt in range(SETTLE_ATTEMPTS):
        with step("account state"):
            account = _exists(context.az, _account_arguments(context))
        state = (account or {}).get("properties", {}).get("provisioningState")
        if state in (None, "Succeeded"):
            return
        if state in ("Failed", "Canceled"):
            raise SetupError(
                "account state",
                f"the resource ended in the state {state}",
                "Read the resource's activity log in the portal, then run the setup again",
            )
        if attempt == 0:
            context.out(f"account state: {state}, waiting")
        context.sleep(SETTLE_POLL_SECONDS)
    raise SetupError(
        "account state",
        "the resource is still busy after 10 minutes",
        "Run the setup again in a few minutes",
    )


def _refuse_soft_deleted_name(context: Context) -> None:
    with step("name check"):
        deleted = read_json(
            context.az, ["cognitiveservices", "account", "list-deleted"]
        )
    names = {item.get("name") for item in deleted or [] if isinstance(item, dict)}
    if context.parameters.account_name in names:
        raise SetupError(
            "name check",
            "the resource name is held by a soft-deleted resource",
            "Purge the deleted resource, or choose another AIR_MODELS__RESOURCE_NAME",
        )


def _group_exists(context: Context) -> bool:
    with step("resource group"):
        answer = read_json(
            context.az, ["group", "exists", "--name", context.parameters.resource_group]
        )
    return answer is True


def _find_maintainer(context: Context) -> None:
    """The object id of the signed-in user, who gets the role on the resource."""
    with step("maintainer identity"):
        user = read_json(context.az, ["ad", "signed-in-user", "show"])
    identifier = user.get("id") if isinstance(user, dict) else None
    if not identifier:
        raise SetupError(
            "maintainer identity",
            "the signed-in user has no object id, so it is not a person's sign-in",
            "Sign in with az login as yourself, not as a service principal",
        )
    context.maintainer_object_id = str(identifier)


def _identity_name(parameters: SetupParameters) -> str:
    return f"{parameters.account_name}{IDENTITY_SUFFIX}"


def _find_apps(context: Context) -> list[dict[str, Any]]:
    with step("identity"):
        found = read_json(
            context.az,
            ["ad", "app", "list", "--display-name", _identity_name(context.parameters)],
        )
    apps = [a for a in found or [] if isinstance(a, dict)]
    if len(apps) > 1:
        raise SetupError(
            "identity",
            "more than one app registration has the name of the live-evaluation identity",
            "Remove the extra ones in the portal, and run the setup again",
        )
    return apps


def _find_service_principal(context: Context, app_id: str) -> dict[str, Any] | None:
    with step("identity"):
        found = read_json(
            context.az, ["ad", "sp", "list", "--filter", f"appId eq '{app_id}'"]
        )
    return next((sp for sp in found or [] if isinstance(sp, dict)), None)


def _credentials_of(context: Context, app_object_id: str) -> list[dict[str, Any]]:
    with step("identity"):
        found = read_json(
            context.az,
            ["ad", "app", "federated-credential", "list", "--id", app_object_id],
        )
    return [c for c in found or [] if isinstance(c, dict)]


def _credential_fact(document: dict[str, Any]) -> CredentialFact:
    audiences = document.get("audiences") or [""]
    return CredentialFact(
        name=str(document.get("name", "")),
        issuer=str(document.get("issuer", "")),
        subject=str(document.get("subject", "")),
        audience=str(audiences[0]),
    )


def _write_credential(context: Context, wanted: CredentialFact) -> Path:
    """The credential document for `az`, outside the repository."""
    document = {
        "name": wanted.name,
        "issuer": wanted.issuer,
        "subject": wanted.subject,
        "audiences": [wanted.audience],
    }
    handle, name = tempfile.mkstemp(
        prefix="foundry-credential-", suffix=".json", dir=context.temp_dir
    )
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        json.dump(document, file)
    return Path(name)


def _write_credential_and_run(
    context: Context, verb: str, app_object_id: str, wanted: CredentialFact
) -> None:
    path = _write_credential(context, wanted)
    arguments = ["ad", "app", "federated-credential", verb, "--id", app_object_id]
    if verb == "update":
        arguments += ["--federated-credential-id", wanted.name]
    try:
        with step("identity"):
            context.az.run([*arguments, "--parameters", f"@{path}"])
    finally:
        path.unlink(missing_ok=True)


def _ensure_identity(context: Context) -> None:
    """The app registration, its service principal and its one federated credential.

    Each is created only when it is absent, and the credential is corrected when it
    differs. No password or certificate is created, so no secret exists (ADR-0019).
    """
    parameters = context.parameters
    apps = _find_apps(context)
    if apps:
        app = apps[0]
        context.out("identity: app registration exists")
    else:
        with step("identity"):
            created = read_json(
                context.az,
                [
                    "ad",
                    "app",
                    "create",
                    "--display-name",
                    _identity_name(parameters),
                    "--sign-in-audience",
                    "AzureADMyOrg",
                ],
            )
        app = created
        context.out("identity: app registration created")
    app_id, app_object_id = str(app["appId"]), str(app["id"])
    principal = _find_service_principal(context, app_id)
    if principal is None:
        with step("identity"):
            principal = read_json(context.az, ["ad", "sp", "create", "--id", app_id])
        context.out("identity: service principal created")
    wanted = expected_credential(parameters)
    existing = {c.get("name"): c for c in _credentials_of(context, app_object_id)}
    if wanted.name not in existing:
        _write_credential_and_run(context, "create", app_object_id, wanted)
        context.out("federated credential: created")
    elif _credential_fact(existing[wanted.name]) != wanted:
        _write_credential_and_run(context, "update", app_object_id, wanted)
        context.out("federated credential: corrected")
    else:
        context.out("federated credential: unchanged")
    context.client_id = app_id
    context.evaluation_object_id = str(principal["id"])


def _secret_count(context: Context, arguments: Sequence[str]) -> int:
    """The passwords and certificates of an app registration or service principal.

    `az ad app credential list` shows passwords only, so both lists are read from the
    object itself: `passwordCredentials` and `keyCredentials` (a certificate is a key).
    """
    with step("identity"):
        shown = read_json(context.az, arguments)
    if not isinstance(shown, dict):
        return 0
    return len(shown.get("passwordCredentials") or []) + len(
        shown.get("keyCredentials") or []
    )


def _read_identity(context: Context) -> IdentityFact:
    """Read the identity without changing anything, and remember its ids."""
    apps = _find_apps(context)
    if not apps:
        return IdentityFact(app_count=0)
    app_id, app_object_id = str(apps[0]["appId"]), str(apps[0]["id"])
    principal = _find_service_principal(context, app_id)
    context.client_id = app_id
    if principal is not None:
        context.evaluation_object_id = str(principal["id"])
    return IdentityFact(
        app_count=len(apps),
        service_principal=principal is not None,
        credentials=tuple(
            _credential_fact(c) for c in _credentials_of(context, app_object_id)
        ),
        app_secret_count=_secret_count(context, ["ad", "app", "show", "--id", app_id]),
        principal_secret_count=(
            0
            if principal is None
            else _secret_count(
                context, ["ad", "sp", "show", "--id", str(principal["id"])]
            )
        ),
    )


def _ensure_group(context: Context) -> None:
    parameters = context.parameters
    if _group_exists(context):
        context.out("resource group: exists")
        return
    with step("resource group"):
        context.az.run(
            [
                "group",
                "create",
                "--name",
                parameters.resource_group,
                "--location",
                parameters.location,
                "--output",
                "none",
            ]
        )
    context.out("resource group: created")


def _deployment_arguments(
    context: Context, verb: str, parameters_file: Path, *, key_access_off: bool = True
) -> list[str]:
    arguments = [
        "deployment",
        "group",
        verb,
        "--resource-group",
        context.parameters.resource_group,
        "--name",
        DEPLOYMENT_NAME,
        "--template-file",
        str(TEMPLATE),
        "--parameters",
        f"@{parameters_file}",
    ]
    # Passed here and not in the file: only this wrapper knows which deployment it is
    return [*arguments, f"disableLocalAuth={'true' if key_access_off else 'false'}"]


def _models(context: Context) -> list[str]:
    return [spec.model for spec in context.parameters.deployments]


def _deploy(context: Context, *, key_access_off: bool = True) -> None:
    parameters_file = write_parameters(context)
    try:
        with step("deployment", _models(context)):
            read_json(
                context.az,
                _deployment_arguments(
                    context, "create", parameters_file, key_access_off=key_access_off
                ),
            )
    finally:
        parameters_file.unlink(missing_ok=True)
    context.out("deployment: done")


def _personal_names(parameters: SetupParameters) -> list[tuple[str, str]]:
    """The names that the output hides, longest first, with what replaces each."""
    names = [
        (parameters.account_name, "<resource>"),
        (parameters.project_name, "<project>"),
        (parameters.resource_group, "<group>"),
        (parameters.subscription_id, "<subscription>"),
    ]
    return sorted(names, key=lambda pair: len(pair[0]), reverse=True)


def _what_if(context: Context, *, key_access_off: bool) -> None:
    parameters_file = write_parameters(context)
    try:
        with step("what-if", _models(context)):
            answer = read_json(
                context.az,
                [
                    *_deployment_arguments(
                        context,
                        "what-if",
                        parameters_file,
                        key_access_off=key_access_off,
                    ),
                    "--no-pretty-print",
                ],
            )
    finally:
        parameters_file.unlink(missing_ok=True)
    changes = answer.get("changes", []) if isinstance(answer, dict) else []
    if not changes:
        context.out("what-if: no change")
    for change in changes:
        # The type and name only: the resource id holds the subscription
        resource = str(change.get("resourceId", "")).split("/providers/")[-1]
        for personal, placeholder in _personal_names(context.parameters):
            resource = resource.replace(personal, placeholder)
        context.out(f"what-if: {change.get('changeType', 'change')} {resource}")


def _not_found(failure: AzFailed) -> bool:
    text = failure.stderr.lower()
    return "notfound" in text.replace(" ", "") or "could not be found" in text


def _rest_get(context: Context, path: str) -> dict[str, Any] | None:
    """Read one Cognitive Services resource of the account, or None if absent."""
    parameters = context.parameters
    url = (
        f"https://management.azure.com/subscriptions/{parameters.subscription_id}"
        f"/resourceGroups/{parameters.resource_group}"
        f"/providers/Microsoft.CognitiveServices/accounts/{parameters.account_name}"
        f"/{path}?api-version={REST_API_VERSION}"
    )
    try:
        answer = read_json(context.az, ["rest", "--method", "get", "--url", url])
    except AzFailed as failure:
        if _not_found(failure):
            return None
        raise
    return answer if isinstance(answer, dict) else None


def _policy_fact(document: dict[str, Any] | None) -> PolicyFact | None:
    if document is None:
        return None
    properties = document.get("properties", {})
    filters = tuple(
        FilterFact(
            name=str(f.get("name", "")),
            source=str(f.get("source", "")),
            severity=f.get("severityThreshold"),
            blocking=bool(f.get("blocking")) and f.get("enabled", True) is not False,
        )
        for f in properties.get("contentFilters", [])
    )
    return PolicyFact(
        name=str(document.get("name", "")),
        base=str(properties.get("basePolicyName", "")),
        filters=filters,
    )


def _deployment_facts(listed: Any) -> tuple[DeploymentFact, ...]:
    facts = []
    for item in listed or []:
        properties = item.get("properties", {})
        sku = item.get("sku", {})
        facts.append(
            DeploymentFact(
                name=str(item.get("name", "")),
                model=str(properties.get("model", {}).get("name", "")),
                sku=str(sku.get("name", "")),
                capacity=int(sku.get("capacity", 0)),
                policy_name=str(properties.get("raiPolicyName", "")),
            )
        )
    return tuple(facts)


def _deployed_at(context: Context) -> datetime | None:
    try:
        shown = read_json(
            context.az,
            [
                "deployment",
                "group",
                "show",
                "--resource-group",
                context.parameters.resource_group,
                "--name",
                DEPLOYMENT_NAME,
            ],
        )
    except AzFailed as failure:
        if _not_found(failure):
            return None
        raise
    stamp = (shown or {}).get("properties", {}).get("timestamp")
    return datetime.fromisoformat(stamp) if stamp else None


def _scopes(parameters: SetupParameters) -> dict[Scope, str]:
    account = (
        f"/subscriptions/{parameters.subscription_id}"
        f"/resourceGroups/{parameters.resource_group}"
        "/providers/Microsoft.CognitiveServices"
        f"/accounts/{parameters.account_name}"
    )
    return {
        "account": account,
        "project": f"{account}/projects/{parameters.project_name}",
    }


def _role_facts(context: Context) -> tuple[RoleFact, ...]:
    """The roles at the resource and at the project, by who holds them."""
    facts = []
    for name, scope in _scopes(context.parameters).items():
        listed = read_json(context.az, ["role", "assignment", "list", "--scope", scope])
        for assignment in listed or []:
            if str(assignment.get("scope", "")).lower() != scope.lower():
                continue  # inherited from above, or held at a project below
            holder = assignment.get("principalId")
            principal: Principal = "other"
            if holder and holder == context.maintainer_object_id:
                principal = "maintainer"
            elif holder and holder == context.evaluation_object_id:
                principal = "evaluation"
            role = _role_name(assignment)
            facts.append(RoleFact(principal, role, name))
    return tuple(facts)


def _role_name(assignment: dict[str, Any]) -> str:
    """The role's name, from its definition id when Azure has renamed it.

    Azure shows Azure AI User as Foundry User now. The id never changes.
    """
    definition = str(assignment.get("roleDefinitionId", "")).rsplit("/", 1)[-1].lower()
    return KNOWN_ROLES.get(definition) or str(assignment.get("roleDefinitionName", ""))


def read_state(context: Context) -> ActualState:
    """Read the facts of the check with read-only commands."""
    parameters = context.parameters
    identity = _read_identity(context)
    account = _exists(context.az, _account_arguments(context))
    if account is None:
        return ActualState(identity=identity)
    properties = account.get("properties", {})
    listed = read_json(
        context.az,
        [
            "cognitiveservices",
            "account",
            "deployment",
            "list",
            "--name",
            parameters.account_name,
            "--resource-group",
            parameters.resource_group,
        ],
    )
    return ActualState(
        account=AccountFact(
            disable_local_auth=properties.get("disableLocalAuth"),
            location=account.get("location"),
        ),
        project_present=_rest_get(context, f"projects/{parameters.project_name}")
        is not None,
        deployments=_deployment_facts(listed),
        policy=_policy_fact(
            _rest_get(context, f"raiPolicies/{parameters.guardrail.name}")
        ),
        identity=identity,
        budget=_budget_fact(_read_budget(context)),
        roles=_role_facts(context),
        deployed_at=_deployed_at(context),
    )


def check(context: Context) -> int:
    """Sign-in check, then the report."""
    _check_sign_in(context)
    return report(context)


def report(context: Context) -> int:
    """Read everything back, print one line for each item and return the status."""
    if context.maintainer_object_id is None:
        _find_maintainer(context)
    with step("check"):
        state = read_state(context)
    result = build_check_report(context.parameters, state, context.now())
    _print_report(context, result)
    return result.exit_status


def _print_variables(context: Context) -> None:
    """The only place that prints ids: the three values for the GitHub environment."""
    context.out(
        f"Set these GitHub variables for the {EVALUATION_ENVIRONMENT} environment:"
    )
    context.out(f"  AZURE_CLIENT_ID = {context.client_id}")
    context.out(f"  AZURE_TENANT_ID = {context.tenant_id}")
    context.out(f"  AZURE_SUBSCRIPTION_ID = {context.parameters.subscription_id}")
    context.out("No secret is needed.")


def _print_report(context: Context, result: CheckReport) -> None:
    context.out(f"check: read at {result.read_at.isoformat(timespec='seconds')}")
    for line in result.lines():
        context.out(line)


def _check_billing_currency(context: Context, billing_currency: str | None) -> None:
    """Budgets are in the billing currency, which Azure cannot report before the first
    spend. The setup does not convert, so the maintainer confirms it."""
    if not billing_currency:
        raise SetupError(
            "billing currency",
            "--billing-currency is missing",
            "Give the currency of your subscription's billing, which must equal "
            "budget.currency",
        )
    if billing_currency.upper() != context.parameters.budget.currency:
        raise SetupError(
            "billing currency",
            "--billing-currency differs from budget.currency",
            "Change budget.currency, or the option; the setup does not convert money",
        )


def _budget_url(context: Context) -> str:
    parameters = context.parameters
    return (
        f"https://management.azure.com/subscriptions/{parameters.subscription_id}"
        f"/resourceGroups/{parameters.resource_group}"
        f"/providers/Microsoft.Consumption/budgets/{BUDGET_NAME}"
        f"?api-version={BUDGET_API_VERSION}"
    )


def _read_budget(context: Context) -> dict[str, Any] | None:
    try:
        answer = read_json(
            context.az, ["rest", "--method", "get", "--url", _budget_url(context)]
        )
    except AzFailed as failure:
        if _not_found(failure):
            return None
        raise
    return answer if isinstance(answer, dict) else None


def _budget_fact(document: dict[str, Any] | None) -> BudgetFact | None:
    if document is None:
        return None
    properties = document.get("properties", {})
    notifications = tuple(
        BudgetNotification(
            percent=int(Decimal(str(n.get("threshold", 0)))),
            recipients=tuple(n.get("contactEmails", [])),
        )
        for n in properties.get("notifications", {}).values()
    )
    return BudgetFact(
        amount=Decimal(str(properties.get("amount", 0))),
        period=f"{properties.get('timeGrain', '')} {properties.get('category', '')}",
        notifications=notifications,
    )


def _choose_budget_start(context: Context, started: datetime) -> None:
    """Keep the budget's own start date on a rerun: Azure refuses a start date in a
    past month for a new budget, so the first day of this month is for a new one."""
    with step("budget"):
        existing = _read_budget(context)
    stamp = (
        (existing or {}).get("properties", {}).get("timePeriod", {}).get("startDate")
    )
    context.budget_start_date = str(stamp)[:10] if stamp else first_of_month(started)


def apply(
    context: Context, *, dry_run: bool, billing_currency: str | None = None
) -> int:
    started = context.now()
    _check_billing_currency(context, billing_currency)
    _check_sign_in(context)
    if dry_run:
        _find_maintainer(context)
        _choose_budget_start(context, started)
        _read_identity(context)
        # A dry run creates nothing, so a new identity is stood in for
        context.evaluation_object_id = context.evaluation_object_id or NIL_ID
        if _group_exists(context):
            # As apply does: a new account is created with key access on
            with step("name check"):
                present = _exists(context.az, _account_arguments(context)) is not None
            _what_if(context, key_access_off=present)
        else:
            context.out("resource group: would be created")
        context.out("dry run: nothing was changed")
        return 0
    with step("name check"):
        existing = _exists(context.az, _account_arguments(context))
    if existing is None:
        _refuse_soft_deleted_name(context)
    _find_maintainer(context)
    _ensure_group(context)
    _choose_budget_start(context, started)
    _ensure_identity(context)
    if existing is None:
        # Azure refuses to create an account with key access off, so a new one is created
        # with it on and the second deployment turns it off. No key is read in between,
        # and Entra ID sign-in is the only access once the run is done.
        _deploy(context, key_access_off=False)
        context.out(
            "key access: new resource, created on, turned off by the deployment"
        )
    # An existing account may still be busy with an earlier, interrupted run
    _wait_until_settled(context)
    _deploy(context)
    result = report(context)
    _print_variables(context)
    return result


def render(context: Context, output: str | None) -> int:
    path = write_parameters(context, output)
    context.out(str(path))
    return 0


def _default_settings() -> Settings:
    from agentic_investment_research.interfaces.composition import load_settings

    return load_settings().settings


def main(
    argv: Sequence[str] | None = None,
    *,
    az: AzRunner | None = None,
    environ: Mapping[str, str] | None = None,
    load: Callable[[], Settings] = _default_settings,
    out: Callable[[str], None] = print,
    err: Callable[[str], None] | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    temp_dir: Path | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    args = _parse(argv)
    environment = os.environ if environ is None else environ
    report_error = err or (lambda text: print(text, file=sys.stderr))
    try:
        if any(environment.get(name) for name in CI_VARIABLES):
            raise SetupError(
                "start",
                "this is a CI run, and the setup is for the maintainer's own machine",
                "Run it after az login on your computer (ADR-0009)",
            )
        context = Context(
            az=az or Az(),
            parameters=render_parameters(load()),
            out=out,
            now=now,
            temp_dir=temp_dir,
            sleep=sleep,
        )
        if args.command == "render":
            return render(context, args.output)
        if args.command == "apply":
            return apply(
                context,
                dry_run=args.dry_run,
                billing_currency=args.billing_currency,
            )
        return check(context)
    except SettingsError as error:
        report_error(str(error))
        return EXIT_STOPPED
    except SetupError as error:
        report_error(f"Stopped at {error}")
        return EXIT_STOPPED


if __name__ == "__main__":
    sys.exit(main())
