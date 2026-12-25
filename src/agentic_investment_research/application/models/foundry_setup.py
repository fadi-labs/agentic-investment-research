"""Foundry setup as code: the pure parts (spec 022).

`render_parameters` turns the settings into the values of the Bicep template, and
`build_check_report` compares what the settings expect with what Azure reports. Neither
calls Azure, so the layering rules hold and both are tested without it. The az CLI
wrapper in `infra/foundry/setup.py` runs the commands and passes the data here.

Nothing here holds a secret, and no message contains a value from the environment: the
messages name the variable or the setting only.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from agentic_investment_research.application.settings.settings_models import Settings

# Azure's names of the deployment types. Only these two settings values exist
_SKU = {  # not a setting: Azure's name of each deployment type
    "global_standard": "GlobalStandard",
    "eu_data_zone": "DataZoneStandard",
}
# The OpenAI format covers these models. Others need their own format (research, 3)
_MODEL_PREFIX = "gpt-"  # not a setting: the models of the OpenAI format
_ALL_PERCENT = 100  # not a setting: the cap's own notification, in percent
_PROJECT_ROLE = "Azure AI User"  # not a setting: the role of the project, ADR-0015
# GitHub signs in with an OpenID Connect token, so no secret exists (ADR-0015, ADR-0019)
GITHUB_ISSUER = "https://token.actions.githubusercontent.com"  # not a setting: GitHub's
AZURE_AUDIENCE = "api://AzureADTokenExchange"  # not a setting: Entra's audience
EVALUATION_ENVIRONMENT = "live-evals"  # not a setting: the GitHub environment, ADR-0015
CREDENTIAL_NAME = "live-evals"  # not a setting: the name of the one credential
BUDGET_NAME = (
    "foundry-monthly"  # not a setting: the name of the budget, as in the template
)
_BUDGET_PERIOD = (
    "Monthly Cost"  # not a setting: the time grain and category of the budget
)
_BLOCK = "block"  # not a setting: the only mode of the shields
_PARAMETERS_SCHEMA = (  # not a setting: the ARM parameters file format
    "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#"
)
_CONTENT_VERSION = "1.0.0.0"  # not a setting: the ARM parameters file format
_VARIABLE_PREFIX = "AIR_"  # not a setting: the prefix of every variable

_NAME_PATTERNS = {
    "account": r"[A-Za-z0-9][A-Za-z0-9-]*",
    "group": r"[A-Za-z0-9_.()][A-Za-z0-9_.()-]*",
    "project": r"[A-Za-z0-9_][A-Za-z0-9_-]*",
    "repository": r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",
    "recipient": r"[^@\s]+@[^@\s]+[.][^@\s]+",
    "subscription": r"[A-Za-z0-9][A-Za-z0-9-]*",
}


class SetupError(Exception):
    """A step failed or a setting makes the setup unsafe.

    It names the step, the likely cause and what to do. It never holds a value from the
    environment, only the names of the variables or settings.
    """

    def __init__(self, step: str, cause: str, hint: str) -> None:
        super().__init__(f"{step}: {cause}. {hint}")
        self.step = step
        self.cause = cause
        self.hint = hint


class AzFailed(Exception):
    """An `az` command failed. The text of `az` may hold ids and names, so only the
    wrapper reads it, to find the cause, and never prints it."""

    def __init__(self, returncode: int, stderr: str = "") -> None:
        super().__init__(f"az failed with exit code {returncode}")
        self.returncode = returncode
        self.stderr = stderr


# What `az` says when it fails, and the cause and the hint for each. The first that
# matches wins, so the narrower texts come first
_CAUSES: tuple[tuple[tuple[str, ...], str, str], ...] = (  # not a setting: az texts
    (
        ("az login", "aadsts", "please run 'az login'", "not logged in"),
        "you are not signed in",
        "Run az login and run the setup again",
    ),
    (
        ("soft-delete", "softdeleted", "soft deleted", "flagmustbesetforrestore"),
        "the name is held by a soft-deleted resource",
        "Purge the deleted resource, or choose another resource name",
    ),
    (
        ("customsubdomainnameinuse", "subdomain", "already in use", "already taken"),
        "the resource name is already taken, because names are global",
        "Choose another resource name in AIR_MODELS__RESOURCE_NAME",
    ),
    (
        ("principalnotfound", "does not exist in the directory"),
        "a role assignment is still applying",
        "Wait up to 5 minutes and run the setup again",
    ),
    (
        ("quota", "insufficientquota", "skuquota", "capacity"),
        "there is no quota for {models} in this region and deployment type",
        "Lower models.deployment_capacity, or request quota, or change the region",
    ),
    (
        (
            "invalidlocation",
            "locationnotavailable",
            "not available in",
            "unsupportedlocation",
            "modelnotavailable",
        ),
        "{models}, or the service, is not offered in models.resource_region",
        "Change models.resource_region or the model",
    ),
    (
        (
            "authorizationfailed",
            "does not have authorization",
            "insufficient privileges",
            "authorization_requestdenied",
            "forbidden",
            "linkedauthorizationfailed",
        ),
        "the signed-in account lacks a permission this step needs{permission}",
        "See the permissions section of docs/guide/foundry-setup.md",
    ),
)
_TIMED_OUT = "timed out"  # not a setting: the wrapper's own text for a timeout


# The permission that a step most likely lacks, by step. The deployment also creates the
# role assignments, which need User Access Administrator (the guide lists them all)
_PERMISSIONS = {  # not a setting: Azure's names of the roles each step needs
    "resource group": "Contributor",
    "deployment": "Contributor, and User Access Administrator for the role assignments",
    "what-if": "Contributor, and User Access Administrator for the role assignments",
    "identity": "Application Developer",
    "budget": "Contributor on the resource group",
}


def _models_text(models: Sequence[str], text: str) -> str:
    """The models that the text of `az` names, else all of them. Only names that the
    settings gave are printed, never a word of `az`."""
    named = [model for model in models if model.lower() in text]
    if named:
        return "the model " + ", ".join(named)
    if models:
        return "one of the models " + ", ".join(models)
    return "a model"


def describe_failure(
    step: str, failure: AzFailed, models: Sequence[str] = ()
) -> SetupError:
    """Map a failed `az` command to the step, the likely cause and what to do.

    The text of `az` is read to find the cause and is never part of the message. The
    models are the ones the step deploys, named when the cause is quota or region.
    """
    text = failure.stderr.lower()
    permission = _PERMISSIONS.get(step)
    for words, cause, hint in _CAUSES:
        if any(word in text for word in words):
            cause = cause.replace("{models}", _models_text(models, text))
            cause = cause.replace(
                "{permission}", f": {permission}" if permission else ""
            )
            return SetupError(step, cause, hint)
    if _TIMED_OUT in text:
        return SetupError(step, "an az command timed out", "Run the setup again")
    return SetupError(
        step,
        f"an az command failed (exit code {failure.returncode})",
        "Run the same az command by hand to read its message, or follow the portal "
        "steps in docs/guide/foundry-setup.md",
    )


@dataclass(frozen=True)
class DeploymentSpec:
    name: str
    model: str
    sku: str
    capacity: int


@dataclass(frozen=True)
class GuardrailSpec:
    name: str
    severity: str  # Medium or Low
    user_prompt_attack: str
    document_attack: str


@dataclass(frozen=True)
class BudgetSpec:
    amount: Decimal
    warn_percent: int
    cap_percent: int
    recipient: str
    currency: str


@dataclass(frozen=True)
class SetupParameters:
    location: str
    resource_group: str
    account_name: str
    project_name: str
    subscription_id: str
    deployments: tuple[DeploymentSpec, ...]
    guardrail: GuardrailSpec
    budget: BudgetSpec
    github_repository: str
    account_role: str  # on the resource, for the maintainer and the evaluation identity
    project_role: str  # on the project, for the evaluation identity only


def _variable(area: str, key: str) -> str:
    return f"{_VARIABLE_PREFIX}{area}__{key}".upper()


def _personal(settings: Settings) -> dict[str, tuple[str | None, str]]:
    """Each personal value with its pattern name, by variable."""
    models, budget = settings.models, settings.budget
    evaluation = settings.evaluation
    return {
        _variable("models", "subscription_id"): (
            _reveal(models.subscription_id),
            "subscription",
        ),
        _variable("models", "resource_group"): (
            _reveal(models.resource_group),
            "group",
        ),
        _variable("models", "resource_name"): (
            _reveal(models.resource_name),
            "account",
        ),
        _variable("models", "project_name"): (_reveal(models.project_name), "project"),
        _variable("budget", "alert_recipient"): (
            _reveal(budget.alert_recipient),
            "recipient",
        ),
        _variable("evaluation", "github_repository"): (
            _reveal(evaluation.github_repository),
            "repository",
        ),
    }


def _reveal(value: Any) -> str | None:
    return None if value is None else str(value.get_secret_value())


def _check_personal_values(settings: Settings) -> dict[str, str]:
    values = _personal(settings)
    missing = [name for name, (value, _) in values.items() if not value]
    if missing:
        raise SetupError(
            "render",
            "a required value is not set: " + ", ".join(missing),
            "Set it in .env or the environment (see .env.example)",
        )
    wrong = [
        name
        for name, (value, kind) in values.items()
        if not re.fullmatch(_NAME_PATTERNS[kind], str(value))
    ]
    if wrong:
        raise SetupError(
            "render",
            "a value is not in the accepted form: " + ", ".join(wrong),
            "See .env.example and docs/guide/foundry-setup.md for the accepted form",
        )
    return {name: str(value) for name, (value, _) in values.items()}


def _check_safe_settings(settings: Settings) -> None:
    auth = settings.models.auth
    if auth.mode == "api_key":
        raise SetupError(
            "render",
            "models.auth.mode is api_key, and the setup turns key access off "
            "(ADR-0015)",
            "Set models.auth.mode to entra",
        )
    if not auth.disable_local_auth:
        raise SetupError(
            "render",
            "models.auth.disable_local_auth is false, and the setup cannot leave key "
            "access on (ADR-0015)",
            "Set models.auth.disable_local_auth to true",
        )
    if settings.guardrails.prompt_shields.spotlighting:
        raise SetupError(
            "render",
            "guardrails.prompt_shields.spotlighting is true, and the setup cannot turn "
            "it on: the template's API version has no property for it, and it is in "
            "preview (ADR-0012)",
            "Set guardrails.prompt_shields.spotlighting to false",
        )
    if settings.models.deployment_capacity < 1:
        raise SetupError(
            "render",
            "models.deployment_capacity must be a positive whole number",
            "Change models.deployment_capacity",
        )
    if settings.budget.model_monthly_cap <= 0:
        raise SetupError(
            "render",
            "budget.model_monthly_cap must be above 0 for a budget alert",
            "Change budget.model_monthly_cap",
        )


def _models_of(settings: Settings) -> dict[str, str]:
    """Each distinct model, with the first setting that names it."""
    named: dict[str, str] = {}
    for agent, agent_settings in settings.models.agents:
        named.setdefault(agent_settings.model, f"models.agents.{agent}.model")
    named.setdefault(settings.evaluation.judge.model, "evaluation.judge.model")
    return named


def _deployments(settings: Settings) -> tuple[DeploymentSpec, ...]:
    prices = settings.models.prices_per_million_tokens
    problems = []
    for model, setting in _models_of(settings).items():
        if model not in prices:
            problems.append(
                f"{model} ({setting}) has no price in models.prices_per_million_tokens"
            )
        elif not model.startswith(_MODEL_PREFIX):
            problems.append(
                f"{model} ({setting}) does not start with {_MODEL_PREFIX}, and the "
                "setup deploys only models of the OpenAI format"
            )
    if problems:
        raise SetupError(
            "render",
            "; ".join(problems),
            "Change the setting, or add the price",
        )
    sku = _SKU[settings.models.deployment_type]
    return tuple(
        DeploymentSpec(
            name=model,
            model=model,
            sku=sku,
            capacity=settings.models.deployment_capacity,
        )
        for model in sorted(_models_of(settings))
    )


def render_parameters(settings: Settings) -> SetupParameters:
    """Render the template parameters, or refuse with a message that names the cause."""
    _check_safe_settings(settings)
    personal = _check_personal_values(settings)
    deployments = _deployments(settings)
    guardrails, budget = settings.guardrails, settings.budget
    shields = guardrails.prompt_shields
    warn = int(
        (budget.model_monthly_warn_at * _ALL_PERCENT) // budget.model_monthly_cap
    )
    return SetupParameters(
        location=settings.models.resource_region,
        resource_group=personal[_variable("models", "resource_group")],
        account_name=personal[_variable("models", "resource_name")],
        project_name=personal[_variable("models", "project_name")],
        subscription_id=personal[_variable("models", "subscription_id")],
        deployments=deployments,
        guardrail=GuardrailSpec(
            name=guardrails.guardrail_name,
            severity=guardrails.content_filters.severity.capitalize(),
            user_prompt_attack=shields.user_prompt_attack,
            document_attack=shields.document_attack,
        ),
        budget=BudgetSpec(
            amount=budget.model_monthly_cap,
            warn_percent=warn,
            cap_percent=_ALL_PERCENT,
            recipient=personal[_variable("budget", "alert_recipient")],
            currency=budget.currency,
        ),
        github_repository=personal[_variable("evaluation", "github_repository")],
        account_role=settings.models.auth.role,
        project_role=_PROJECT_ROLE,
    )


def to_arm_parameters(
    parameters: SetupParameters,
    *,
    maintainer_object_id: str | None = None,
    evaluation_object_id: str | None = None,
    budget_start_date: str | None = None,
) -> dict[str, Any]:
    """The ARM parameters file of contracts/template.md.

    It holds only what the template needs: the subscription, the resource group and the
    repository stay with the wrapper. The ids that Azure supplies and the start date are
    added by the wrapper when it deploys.
    """
    budget = parameters.budget
    values: dict[str, Any] = {
        "location": parameters.location,
        "accountName": parameters.account_name,
        "projectName": parameters.project_name,
        "deployments": [
            {
                "name": d.name,
                "model": d.model,
                "sku": d.sku,
                "capacity": d.capacity,
            }
            for d in parameters.deployments
        ],
        "guardrailName": parameters.guardrail.name,
        "filterSeverity": parameters.guardrail.severity,
        "budgetAmount": format(budget.amount, "f"),
        "budgetWarnPercent": budget.warn_percent,
        "budgetRecipient": budget.recipient,
    }
    for name, value in (
        ("maintainerObjectId", maintainer_object_id),
        ("evaluationObjectId", evaluation_object_id),
        ("budgetStartDate", budget_start_date),
    ):
        if value is not None:
            values[name] = value
    return {
        "$schema": _PARAMETERS_SCHEMA,
        "contentVersion": _CONTENT_VERSION,
        "parameters": {name: {"value": value} for name, value in values.items()},
    }


# The check step

type Status = Literal["pass", "fail", "applying", "unexpected"]

# Azure's names of the guardrail filters and of its base policy (research, 2)
BASE_POLICY = "Microsoft.DefaultV2"  # not a setting: Microsoft's default policy
_HARM_FILTERS = ("Hate", "Sexual", "Violence", "Selfharm")  # not a setting: Azure names
_PROMPT = "Prompt"  # not a setting: the input source of a filter
_COMPLETION = "Completion"  # not a setting: the output source of a filter
_USER_PROMPT_ATTACK = "Jailbreak"  # not a setting: Azure's name of the shield
_DOCUMENT_ATTACK = "Indirect Attack"  # not a setting: Azure's name of the shield
_MISSING = "missing"  # not a setting: what the report shows for what is not there
_PRESENT = "present"  # not a setting: what the report shows for what is there


@dataclass(frozen=True)
class AccountFact:
    disable_local_auth: bool | None
    location: str | None = None


@dataclass(frozen=True)
class DeploymentFact:
    name: str
    model: str
    sku: str
    capacity: int
    policy_name: str


@dataclass(frozen=True)
class FilterFact:
    name: str
    source: str
    severity: str | None
    blocking: bool


@dataclass(frozen=True)
class PolicyFact:
    name: str
    base: str
    filters: tuple[FilterFact, ...]


@dataclass(frozen=True)
class CredentialFact:
    name: str
    issuer: str
    subject: str
    audience: str


@dataclass(frozen=True)
class IdentityFact:
    """The live-evaluation identity as read back: how many app registrations carry the
    name, whether it has a service principal, and its credentials."""

    app_count: int = 0
    service_principal: bool = False
    credentials: tuple[CredentialFact, ...] = ()
    # Passwords and certificates of the app registration and of its service principal,
    # which must both be 0 (ADR-0019)
    app_secret_count: int = 0
    principal_secret_count: int = 0


def expected_credential(parameters: SetupParameters) -> CredentialFact:
    """The one federated credential: GitHub, limited to one environment of one repository."""
    subject = (
        f"repo:{parameters.github_repository}:environment:{EVALUATION_ENVIRONMENT}"
    )
    return CredentialFact(CREDENTIAL_NAME, GITHUB_ISSUER, subject, AZURE_AUDIENCE)


@dataclass(frozen=True)
class BudgetNotification:
    percent: int
    recipients: tuple[str, ...]


@dataclass(frozen=True)
class BudgetFact:
    amount: Decimal
    period: str  # the time grain and the category, such as Monthly Cost
    notifications: tuple[BudgetNotification, ...] = ()


def first_of_month(day: datetime) -> str:
    """The first day of the month of `day`, which a monthly budget starts on."""
    return day.date().replace(day=1).isoformat()


type Principal = Literal["maintainer", "evaluation", "other"]
type Scope = Literal["account", "project"]


@dataclass(frozen=True)
class RoleFact:
    """A role assignment at the resource or the project, with no id."""

    principal: Principal
    role: str
    scope: Scope


@dataclass(frozen=True)
class ActualState:
    """What was read back from Azure. Nothing here is an id."""

    account: AccountFact | None = None
    project_present: bool = False
    deployments: tuple[DeploymentFact, ...] = ()
    policy: PolicyFact | None = None
    roles: tuple["RoleFact", ...] = ()
    identity: IdentityFact = field(default_factory=IdentityFact)
    budget: BudgetFact | None = None
    deployed_at: datetime | None = None


@dataclass(frozen=True)
class CheckItem:
    area: str
    subject: str
    expected: str
    actual: str
    status: Status
    property: str = ""  # what is compared, when the value alone is not clear


@dataclass(frozen=True)
class CheckReport:
    items: tuple[CheckItem, ...]
    read_at: datetime

    @property
    def exit_status(self) -> int:
        """1 when an item failed. `applying` and `unexpected` do not fail it."""
        return 1 if any(item.status == "fail" for item in self.items) else 0

    def lines(self) -> list[str]:
        """One line for each item: status, area, subject, then the values."""
        return [
            "  ".join(
                [
                    item.status.upper().ljust(_STATUS_WIDTH),
                    item.area.ljust(_AREA_WIDTH),
                    item.subject,
                    " ".join(
                        filter(
                            None,
                            [
                                item.property,
                                item.actual
                                if item.expected == item.actual
                                else f"{item.expected} -> {item.actual}",
                            ],
                        )
                    ),
                ]
            )
            for item in self.items
        ]


_RECIPIENT_TEXT = "every notification goes to the configured recipient"  # not a setting
_STATUS_WIDTH = len("UNEXPECTED")  # not a setting: the longest status
_AREA_WIDTH = len("key_access")  # not a setting: the longest area


def _severity_on(policy: PolicyFact, source: str) -> str:
    """The severity of the four harm filters on a source, as one word."""
    found = [
        f for f in policy.filters if f.name in _HARM_FILTERS and f.source == source
    ]
    if len(found) < len(_HARM_FILTERS):
        return "off"
    severities = {(f.severity or "").lower() for f in found}
    if len(severities) > 1:
        return "mixed"
    (severity,) = severities
    return severity if all(f.blocking for f in found) else f"{severity} not blocking"


def _shield(policy: PolicyFact, name: str) -> str:
    found = [f for f in policy.filters if f.name == name and f.source == _PROMPT]
    return "block" if any(f.blocking for f in found) else "off"


def _guardrail_text(
    name: str, input_severity: str, output_severity: str, prompt: str, document: str
) -> str:
    return (
        f"guardrail {name}, {input_severity}/{output_severity}, "
        f"prompt attack {prompt}, document attack {document}"
    )


def _describe_policy(policy: PolicyFact) -> str:
    return _guardrail_text(
        policy.name,
        _severity_on(policy, _PROMPT),
        _severity_on(policy, _COMPLETION),
        _shield(policy, _USER_PROMPT_ATTACK),
        _shield(policy, _DOCUMENT_ATTACK),
    )


def _expected_policy(expected: SetupParameters) -> str:
    guardrail = expected.guardrail
    severity = guardrail.severity.lower()
    return _guardrail_text(
        guardrail.name,
        severity,
        severity,
        guardrail.user_prompt_attack,
        guardrail.document_attack,
    )


def _status(passed: bool) -> Status:
    return "pass" if passed else "fail"


def _present(item: object | None) -> str:
    return _MISSING if item is None else _PRESENT


def _region_key(region: str) -> str:
    """Azure writes a region as swedencentral or Sweden Central: compare without spaces."""
    return region.replace(" ", "").lower()


def _resource_items(expected: SetupParameters, actual: ActualState) -> list[CheckItem]:
    account = _present(actual.account)
    project = _PRESENT if actual.project_present else _MISSING
    items = [
        CheckItem(
            "resource", "account", _PRESENT, account, _status(account == _PRESENT)
        ),
        CheckItem(
            "project", "project", _PRESENT, project, _status(project == _PRESENT)
        ),
    ]
    if actual.account is not None:
        seen = actual.account.location or "unknown"
        items.append(
            CheckItem(
                "resource",
                "region",
                expected.location,
                seen,
                _status(_region_key(seen) == _region_key(expected.location)),
            )
        )
    return items


def _key_access_items(actual: ActualState) -> list[CheckItem]:
    if actual.account is None:
        return []
    value = actual.account.disable_local_auth
    seen = "unknown" if value is None else str(value).lower()
    return [
        CheckItem(
            "key_access",
            "resource",
            "true",
            seen,
            _status(value is True),
            "disableLocalAuth",
        )
    ]


_ROLE_DELAY = timedelta(minutes=5)  # not a setting: how long Azure may take to apply


def _role_items(
    expected: SetupParameters, actual: ActualState, now: datetime
) -> list[CheckItem]:
    """Each principal has the roles that the setup assigns, and nothing broader."""
    wanted: dict[tuple[Principal, Scope], str] = {
        ("maintainer", "account"): expected.account_role,
        ("evaluation", "account"): expected.account_role,
        ("evaluation", "project"): expected.project_role,
    }
    young = actual.deployed_at is not None and now - actual.deployed_at < _ROLE_DELAY
    items = []
    for (principal, scope), role in wanted.items():
        held = sorted(
            {
                r.role
                for r in actual.roles
                if (r.principal, r.scope) == (principal, scope)
            }
        )
        text = ", ".join(held) if held else _MISSING
        if held == [role]:
            status: Status = "pass"
        elif not held and young:
            status = "applying"
        else:
            status = "fail"
        items.append(CheckItem("role", f"{principal} on {scope}", role, text, status))
    items += [
        CheckItem("role", f"{r.principal} on {r.scope}", "none", r.role, "unexpected")
        for r in actual.roles
        if r.principal == "other"
    ]
    return items


def _credential_text(
    credentials: tuple[CredentialFact, ...], wanted: CredentialFact | None
) -> str:
    """How many credentials, and whether the one matches. No subject is shown."""
    if not credentials:
        return "0 credentials"
    text = f"{len(credentials)} credential{'s' if len(credentials) != 1 else ''}"
    if wanted is None:
        return text
    first = credentials[0]
    parts = {
        "subject": first.subject == wanted.subject,
        "issuer": first.issuer == wanted.issuer,
        "audience": first.audience == wanted.audience,
    }
    return ", ".join(
        [text, *(f"{n} {'matches' if ok else 'differs'}" for n, ok in parts.items())]
    )


def _identity_items(expected: SetupParameters, actual: ActualState) -> list[CheckItem]:
    identity = actual.identity
    wanted = expected_credential(expected)
    want_text = _credential_text((wanted,), wanted)
    seen = _credential_text(identity.credentials, wanted)
    return [
        CheckItem(
            "identity",
            "app registration",
            "1",
            str(identity.app_count),
            _status(identity.app_count == 1),
        ),
        CheckItem(
            "identity",
            "service principal",
            _PRESENT,
            _PRESENT if identity.service_principal else _MISSING,
            _status(identity.service_principal),
        ),
        CheckItem(
            "credential",
            "federated credential",
            want_text,
            seen,
            _status(identity.credentials == (wanted,)),
        ),
        CheckItem(
            "credential",
            "app secrets and certificates",
            "0",
            str(identity.app_secret_count),
            _status(identity.app_secret_count == 0),
        ),
        CheckItem(
            "credential",
            "service principal secrets and certificates",
            "0",
            str(identity.principal_secret_count),
            _status(identity.principal_secret_count == 0),
        ),
    ]


def _budget_items(expected: SetupParameters, actual: ActualState) -> list[CheckItem]:
    wanted = expected.budget
    found = actual.budget
    percents = sorted({wanted.warn_percent, wanted.cap_percent})
    wanted_percents = ", ".join(map(str, percents))
    if found is None:
        return [
            CheckItem("budget", subject, text, _MISSING, "fail")
            for subject, text in (
                ("period", _BUDGET_PERIOD),
                ("amount", format(wanted.amount, "f")),
                ("thresholds", wanted_percents),
                ("recipient", _RECIPIENT_TEXT),
            )
        ]
    seen_percents = ", ".join(
        map(str, sorted({n.percent for n in found.notifications}))
    )
    recipient_ok = all(
        n.recipients == (wanted.recipient,)
        for n in found.notifications
        if n.percent in percents
    ) and {n.percent for n in found.notifications} >= set(percents)
    return [
        CheckItem(
            "budget",
            "period",
            _BUDGET_PERIOD,
            found.period,
            _status(found.period == _BUDGET_PERIOD),
        ),
        CheckItem(
            "budget",
            "amount",
            format(wanted.amount.normalize(), "f"),
            format(found.amount.normalize(), "f"),
            _status(found.amount == wanted.amount),
        ),
        CheckItem(
            "budget",
            "thresholds",
            wanted_percents,
            seen_percents or _MISSING,
            _status(seen_percents == wanted_percents),
        ),
        CheckItem(
            "budget",
            "recipient",
            _RECIPIENT_TEXT,
            _RECIPIENT_TEXT if recipient_ok else "differs",
            _status(recipient_ok),
        ),
    ]


def _guardrail_items(expected: SetupParameters, actual: ActualState) -> list[CheckItem]:
    wanted = _expected_policy(expected)
    seen = _MISSING if actual.policy is None else _describe_policy(actual.policy)
    items = [
        CheckItem(
            "guardrail", expected.guardrail.name, wanted, seen, _status(wanted == seen)
        )
    ]
    by_name = {d.name: d for d in actual.deployments}
    for spec in expected.deployments:
        deployment = by_name.get(spec.name)
        if deployment is None:
            items.append(CheckItem("deployment", spec.name, wanted, _MISSING, "fail"))
            continue
        if deployment.policy_name != expected.guardrail.name:
            text = f"guardrail {deployment.policy_name}"
        else:
            text = seen if actual.policy is not None else f"guardrail {_MISSING}"
        items.append(
            CheckItem("deployment", spec.name, wanted, text, _status(text == wanted))
        )
        items.append(
            CheckItem(
                "deployment",
                f"{spec.name} type",
                spec.sku,
                deployment.sku,
                _status(deployment.sku == spec.sku),
            )
        )
        items.append(
            CheckItem(
                "deployment",
                f"{spec.name} model",
                spec.model,
                deployment.model,
                _status(deployment.model == spec.model),
            )
        )
        items.append(
            CheckItem(
                "deployment",
                f"{spec.name} capacity",
                str(spec.capacity),
                str(deployment.capacity),
                _status(deployment.capacity == spec.capacity),
            )
        )
    wanted_names = {spec.name for spec in expected.deployments}
    items += [
        CheckItem("deployment", d.name, "none", _PRESENT, "unexpected")
        for d in actual.deployments
        if d.name not in wanted_names
    ]
    return items


def build_check_report(
    expected: SetupParameters, actual: ActualState, now: datetime
) -> CheckReport:
    """Compare what the settings expect with what Azure reports.

    Nothing is deleted or changed: a deployment that no setting names is reported as
    `unexpected`.
    """
    items = [
        *_resource_items(expected, actual),
        *_key_access_items(actual),
        *_guardrail_items(expected, actual),
        *_role_items(expected, actual, now),
        *_identity_items(expected, actual),
        *_budget_items(expected, actual),
    ]
    return CheckReport(items=tuple(items), read_at=now)
