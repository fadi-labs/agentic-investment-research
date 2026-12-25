import json
import os
import re
import shutil
import sys
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

import pytest
from pydantic import Field, SecretStr, field_validator
from pydantic_core import PydanticCustomError

from agentic_investment_research.application.settings.settings import (
    SettingsError,
    masked,
    settings_hash,
)
from agentic_investment_research.application.settings.settings_models import (
    Settings,
    SettingsModel,
)
from agentic_investment_research.infrastructure.settings.loader import area_file, load
from agentic_investment_research.infrastructure.settings.yaml_values import (
    EMPTY,
    YamlError,
    parse_yaml,
)
from tests.unit.conftest import VALID_ACCOUNT, VALID_ACCOUNT_INLINE

LONG_DECIMAL = "0.123456789012345678901234567891"


@pytest.fixture(autouse=True)
def configured_root(valid_settings_files: Path) -> Path:
    """Start loader tests from a valid synthetic one-account installation."""
    return valid_settings_files


@pytest.mark.parametrize("written", ["0.07", "0.10", "-1.5", LONG_DECIMAL])
def test_yaml_number_becomes_exact_decimal(written: str) -> None:
    value = parse_yaml(f"key: {written}")

    assert isinstance(value, dict)
    assert isinstance(value["key"], Decimal)
    assert str(value["key"]) == written


def test_yaml_values_other_than_decimals() -> None:
    text = "{a: 50, b: true, c: null, d: DKK, e: [1, x], f: {g: '1'}, h: 2026-01-31}"

    assert parse_yaml(text) == {
        "a": 50,
        "b": True,
        "c": None,
        "d": "DKK",
        "e": [1, "x"],
        "f": {"g": "1"},
        "h": "2026-01-31",
    }


@pytest.mark.parametrize("text", ["", "# only a comment\n"])
def test_empty_yaml_has_no_value(text: str) -> None:
    assert parse_yaml(text) is EMPTY


@pytest.mark.parametrize(
    "written",
    ["050", "0x1F", "1:30", "1_000", "1.5e+3", ".nan", ".inf", "-.inf", "9" * 5000],
    ids=lambda written: written[:10],
)
def test_yaml_rejects_number_not_written_plainly(written: str) -> None:
    with pytest.raises(YamlError) as error:
        parse_yaml(f"first: 1\nkey: {written}\nlast: 1\n")

    assert str(error.value) == (
        "line 2: numbers must be written plainly, such as 50 or 0.07; text needs quotes"
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("first: 1\nprivate: 1\nprivate: 2\n", "line 3: the same key appears twice"),
        (
            "first: 1\nin: {private: 1, private: 2}\n",
            "line 2: the same key appears twice",
        ),
        ("first: 1\n2: private\n", "line 2: keys must be text"),
        ("first: 1\nyes: private\n", "line 2: keys must be text"),
        ("first: 1\n[private]: 1\n", "line 2: keys must be text"),
        ("first: 1\nkey: 'private' private\n", "line 2: not valid YAML"),
        ("first: 1\nkey: *private\n", "line 2: not valid YAML"),
        ("first: 1\nkey: &a [*a]\n", "line 2: not valid YAML"),
        ("first: 1\nkey: private\x07\n", "line 2: not valid YAML"),
        ('first: 1\nkey: "\\UFFFFFFFF"\n', "line 2: not valid YAML"),
        ("first: 1\nkey: !private 1\n", "line 2: tags are not supported"),
        ("first: 1\nkey: !!bool private\n", "line 2: tags are not supported"),
        ("first: 1\nkey: !!python/name:os.system\n", "line 2: tags are not supported"),
    ],
    ids=[
        "duplicate key",
        "nested duplicate key",
        "number as key",
        "boolean as key",
        "list as key",
        "malformed",
        "unknown alias",
        "recursive alias",
        "control character",
        "invalid escape",
        "custom tag",
        "wrong tag",
        "python tag",
    ],
)
def test_yaml_error_gives_line_without_quoting_it(text: str, message: str) -> None:
    with pytest.raises(YamlError) as error:
        parse_yaml(text)

    assert str(error.value) == message


def test_defaults_are_the_documented_ones(
    root: Path, documented: dict[str, dict[str, Any]]
) -> None:
    loaded = load(Settings, root, {})

    assert loaded.profile == "dev"
    # repr also compares types and trailing zeros: 50 is not Decimal("50")
    assert repr(loaded.settings.model_dump(by_alias=True)) == repr(documented)


def test_one_account_override_loads_a_matching_valid_installation(root: Path) -> None:
    settings = load(Settings, root, {}).settings

    (broker,) = settings.brokers.enabled
    (account,) = settings.portfolio.accounts
    assert account.broker == broker == "nordnet"
    assert account.id == "main"


@pytest.mark.parametrize(
    "enabled",
    ["[]", "[nordnet, examplebroker]", "[nordnet, nordnet]"],
    ids=["empty", "multiple", "duplicate"],
)
def test_enabled_broker_count_names_its_source_and_key(
    root: Path, enabled: str
) -> None:
    write(root, "config/local/brokers.yaml", f"enabled: {enabled}")

    assert problems(root) == [
        "config/local/brokers.yaml: enabled: must have exactly one broker"
    ]


def test_enabled_broker_count_names_an_environment_source(root: Path) -> None:
    assert problems(root, {"AIR_BROKERS__ENABLED": "[]"}) == [
        "AIR_BROKERS__ENABLED: must have exactly one broker"
    ]


@pytest.mark.parametrize(
    "accounts",
    [
        "[]",
        "[{id: main, broker: nordnet, type: regular, label: One},"
        " {id: second, broker: examplebroker, type: regular, label: Two}]",
    ],
    ids=["empty", "multiple"],
)
def test_account_count_names_its_source_and_key(root: Path, accounts: str) -> None:
    write(root, "config/local/portfolio.yaml", f"accounts: {accounts}")

    assert problems(root) == [
        "config/local/portfolio.yaml: accounts: must have exactly one account"
    ]


def test_shipped_empty_account_default_is_rejected(root: Path) -> None:
    unconfigure_accounts(root)

    assert problems(root) == [
        "config/portfolio.yaml: accounts: must have exactly one account"
    ]


def test_both_count_rules_are_reported_without_values(root: Path) -> None:
    unconfigure_accounts(root)
    write(root, "config/local/brokers.yaml", "enabled: [private, other]")

    assert problems(root) == [
        "config/portfolio.yaml: accounts: must have exactly one account",
        "config/local/brokers.yaml: enabled: must have exactly one broker",
    ]


def test_broker_mismatch_names_the_account_and_enabled_broker_sources(
    root: Path,
) -> None:
    write(root, "config/local/brokers.yaml", "enabled: [nordnet]")
    write(
        root,
        "config/local/portfolio.yaml",
        "accounts: [{id: main, broker: examplebroker, type: regular, label: Synthetic}]",
    )

    assert problems(root) == [
        "config/local/portfolio.yaml: accounts: must use the enabled broker "
        "(config/local/brokers.yaml)"
    ]


@pytest.mark.parametrize("case", ["broker_count", "account_count", "mismatch"])
def test_cardinality_and_mismatch_diagnostics_hide_all_account_values(
    root: Path, account_secrets: dict[str, str], case: str
) -> None:
    enabled = account_secrets["enabled_broker"]
    other_broker = account_secrets["account_broker"]
    account = (
        f"{{id: {account_secrets['account_id']}, broker: {other_broker}, "
        f"type: regular, label: {account_secrets['account_label']}}}"
    )
    second = "{id: SecondConfidentialId, broker: nordnet, type: regular, label: SecondConfidentialLabel}"
    brokers = {
        "broker_count": f"enabled: [{enabled}, {other_broker}]",
        "account_count": f"enabled: [{enabled}]",
        "mismatch": f"enabled: [{enabled}]",
    }[case]
    accounts = {
        "broker_count": f"accounts: [{account}]",
        "account_count": f"accounts: [{account}, {second}]",
        "mismatch": f"accounts: [{account}]",
    }[case]
    write(root, "config/local/brokers.yaml", brokers)
    write(root, "config/local/portfolio.yaml", accounts)

    diagnostics = "\n".join(problems(root))

    expected = {
        "broker_count": "enabled: must have exactly one broker",
        "account_count": "accounts: must have exactly one account",
        "mismatch": "accounts: must use the enabled broker",
    }[case]
    assert expected in diagnostics
    for value in account_secrets.values():
        assert value not in diagnostics


def write(root: Path, path: str, text: str, encoding: str = "utf-8") -> None:
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding=encoding)


def unconfigure_accounts(root: Path) -> None:
    """Restore the raw shipped empty account list in a copied configuration."""
    (root / "config/local/portfolio.yaml").unlink(missing_ok=True)
    path = root / "config/portfolio.yaml"
    text = path.read_text(encoding="utf-8")
    write(
        root,
        "config/portfolio.yaml",
        text.replace(f"accounts: {VALID_ACCOUNT_INLINE}", "accounts: []"),
    )


def test_profile_and_local_files_override_in_order(
    root: Path, documented: dict[str, dict[str, Any]]
) -> None:
    def weight_and_others() -> tuple[Decimal, dict[str, Any]]:
        values = load(Settings, root, {}).settings.model_dump(by_alias=True)
        return values["policy"].pop("max_single_stock_weight"), values

    del documented["policy"]["max_single_stock_weight"]
    assert weight_and_others() == (Decimal("0.07"), documented)

    profile = (
        "{database: {name: research_dev}, policy: {max_single_stock_weight: 0.06}}"
    )
    write(root, "config/profiles/dev.yaml", profile)
    assert weight_and_others() == (Decimal("0.06"), documented)

    write(root, "config/local/policy.yaml", "max_single_stock_weight: 0.05")
    assert weight_and_others() == (Decimal("0.05"), documented)


def test_maps_merge_and_lists_are_replaced(root: Path) -> None:
    write(root, "config/local/policy.yaml", "review_drop_basis: {core: recent_high}")
    write(root, "config/local/portfolio.yaml", "currencies: [DKK, EUR]")

    settings = load(Settings, root, {}).settings

    assert settings.policy.review_drop_basis.model_dump() == {
        "core": "recent_high",
        "core_stock": "purchase_price",
        "opportunity": "recent_high",
    }
    assert settings.portfolio.currencies == ["DKK", "EUR"]


@pytest.mark.parametrize("text", ["", "# only a comment"])
def test_empty_override_files_change_nothing(
    root: Path, documented: dict[str, dict[str, Any]], text: str
) -> None:
    write(root, "config/profiles/dev.yaml", text)
    write(root, "config/local/policy.yaml", text)
    documented["database"]["name"] = "research"  # the default without a profile's own

    assert load(Settings, root, {}).settings.model_dump(by_alias=True) == documented


def test_files_may_start_with_a_byte_order_mark(root: Path) -> None:
    for path in ("config/policy.yaml", "config/profiles/dev.yaml"):
        text = (root / path).read_text(encoding="utf-8")
        write(root, path, text, encoding="utf-8-sig")
    write(
        root,
        "config/local/policy.yaml",
        "max_single_stock_weight: 0.05",
        encoding="utf-8-sig",
    )

    settings = load(Settings, root, {}).settings

    assert settings.policy.max_single_stock_weight == Decimal("0.05")


WEIGHT = "AIR_POLICY__MAX_SINGLE_STOCK_WEIGHT"


def test_variables_override_files_and_the_process_overrides_env_file(
    root: Path, documented: dict[str, dict[str, Any]]
) -> None:
    write(root, "config/local/policy.yaml", "max_single_stock_weight: 0.05")
    write(root, ".env", f"{WEIGHT}=0.04", encoding="utf-8-sig")
    documented["policy"]["max_single_stock_weight"] = Decimal("0.04")
    assert load(Settings, root, {}).settings.model_dump(by_alias=True) == documented

    documented["policy"]["max_single_stock_weight"] = Decimal("0.03")
    settings = load(Settings, root, {WEIGHT: "0.03"}).settings
    assert settings.model_dump(by_alias=True) == documented


@pytest.mark.parametrize(
    ("written", "value"),
    [
        (LONG_DECIMAL, Decimal(LONG_DECIMAL)),
        ("0.10", Decimal("0.10")),
        ("1", Decimal(1)),
    ],
)
def test_variable_becomes_exact_decimal(
    root: Path, written: str, value: Decimal
) -> None:
    loaded = load(Settings, root, {WEIGHT: written}).settings

    assert repr(loaded.policy.max_single_stock_weight) == repr(value)


def test_variables_are_read_like_yaml(root: Path) -> None:
    write(root, "config/local/policy.yaml", "max_broad_etf_weight: 0.5")

    settings = load(
        Settings,
        root,
        {
            "AIR_POLICY__MAX_BROAD_ETF_WEIGHT": "null",
            "AIR_PORTFOLIO__CURRENCIES": "[DKK, EUR]",
            "AIR_POLICY__REVIEW_DROP_BASIS": "{core: recent_high}",
        },
    ).settings

    assert settings.policy.max_broad_etf_weight is None
    assert settings.portfolio.currencies == ["DKK", "EUR"]
    assert settings.policy.review_drop_basis.core == "recent_high"
    assert settings.policy.review_drop_basis.core_stock == "purchase_price"


@pytest.mark.parametrize("empty", ["", " "])
def test_empty_variable_counts_as_not_set(root: Path, empty: str) -> None:
    write(root, ".env", f"{WEIGHT}=0.04\nAIR_POLICY__LIMIT_SCOPE=\n")

    policy = load(Settings, root, {WEIGHT: empty}).settings.policy

    assert policy.max_single_stock_weight == Decimal("0.04")
    assert policy.limit_scope == "new_positions"


def test_variables_without_the_prefix_are_ignored(
    root: Path, documented: dict[str, dict[str, Any]]
) -> None:
    write(root, ".env", "POLICY__LIMIT_SCOPE=all_positions\nOTHER=1\n")
    environ = {"POLICY__MAX_CRITIC_ROUNDS": "5", "AIRPORT": "CPH"}

    assert (
        load(Settings, root, environ).settings.model_dump(by_alias=True) == documented
    )


class MailSettings(SettingsModel):
    host: str
    password: SecretStr | None = None


class SecretSettings(Settings):
    """A test-only model, because the real settings have no secret yet."""

    mail: MailSettings


@pytest.mark.parametrize("secret", ["*12: $x", "12345", "null", "${HOME}", "#fake 1"])
@pytest.mark.parametrize("source", ["process", ".env"])
def test_secret_is_kept_as_plain_text(root: Path, secret: str, source: str) -> None:
    write(root, "config/mail.yaml", "host: localhost")
    environ = {"AIR_MAIL__PASSWORD": secret}
    if source == ".env":
        write(root, ".env", f"AIR_MAIL__PASSWORD={secret}")
        environ = {}

    password = load(SecretSettings, root, environ).settings.mail.password

    assert password is not None
    assert password.get_secret_value() == secret


@pytest.mark.parametrize("profile", ["dev", "test", "demo", "prod"])
@pytest.mark.parametrize("source", ["process", ".env"])
def test_profile_is_selected(root: Path, profile: str, source: str) -> None:
    for number, name in enumerate(["dev", "test", "demo", "prod"]):
        write(
            root,
            f"config/profiles/{name}.yaml",
            # The demo profile needs its own database
            f"policy: {{max_critic_rounds: {number}}}\n"
            f"database: {{name: research_{name}}}\n",
        )
    write(root, ".env", f"AIR_PROFILE={profile if source == '.env' else 'dev'}\n")
    environ = {"AIR_PROFILE": profile} if source == "process" else {}

    loaded = load(Settings, root, environ)

    assert loaded.profile == profile
    rounds = loaded.settings.policy.max_critic_rounds
    assert rounds == ["dev", "test", "demo", "prod"].index(profile)


@pytest.mark.parametrize(
    ("profile", "weight"),
    [("dev", "0.20"), ("prod", "0.20"), ("demo", "0.15"), ("test", "0.15")],
)
def test_demo_and_test_ignore_local_files(
    root: Path, profile: str, weight: str
) -> None:
    write(root, "config/local/policy.yaml", "max_narrow_etf_weight: 0.20")

    settings = load(Settings, root, {"AIR_PROFILE": profile}).settings

    assert settings.policy.max_narrow_etf_weight == Decimal(weight)


def problems(
    root: Path, environ: dict[str, str] | None = None, model: type[Settings] = Settings
) -> list[str]:
    """Return the reported problems, after checking that they contain no value."""
    with pytest.raises(SettingsError) as error:
        load(model, root, environ or {})

    title, *lines = str(error.value).split("\n")
    assert title == "Invalid settings:"
    assert "private" not in str(error.value)
    return [line.removeprefix("- ") for line in lines]


@pytest.mark.parametrize(
    ("path", "text", "reason"),
    [
        ("config/policy.yaml", "\nkey: 'private' private", "line 2: not valid YAML"),
        ("config/profiles/dev.yaml", "- private", "must be a map of settings"),
        ("config/local/policy.yaml", "private", "must be a map of settings"),
        (
            "config/local/budget.yaml",
            "a: 1\na: 2",
            "line 2: the same key appears twice",
        ),
        ("config/local/budget.yaml", "a: " + "[" * 5000, "line 1: not valid YAML"),
        (".env", "A=1\n\n\n'private\nB=2\n", "line 4: must be written as NAME=value"),
    ],
)
def test_malformed_file_is_the_only_problem(
    root: Path, path: str, text: str, reason: str
) -> None:
    write(root, path, text)

    assert problems(root) == [f"{path}: {reason}"]


@pytest.mark.parametrize(
    "path", ["config/policy.yaml", "config/local/policy.yaml", ".env"]
)
def test_file_that_is_not_utf8(root: Path, path: str) -> None:
    write(root, path, "# privateø", encoding="cp1252")

    assert problems(root) == [f"{path}: must be UTF-8 text"]


def test_missing_config_folder(root: Path) -> None:
    shutil.rmtree(root / "config")

    assert problems(root) == ["config: missing folder"]


@pytest.mark.parametrize(
    "path", ["config/policy.yaml", "config/budget.yaml", "config/profiles/dev.yaml"]
)
def test_missing_file(root: Path, path: str) -> None:
    (root / path).unlink()

    assert problems(root) == [f"{path}: missing file"]


def test_folder_in_place_of_a_file(root: Path) -> None:
    (root / "config/local/policy.yaml").mkdir(parents=True)

    assert problems(root) == ["config/local/policy.yaml: cannot be read"]


@pytest.mark.parametrize("folder", ["config", "config/local"])
@pytest.mark.parametrize("name", ["polcy.yaml", "policy.yml", "POLCY.YAML"])
def test_misnamed_file(root: Path, folder: str, name: str) -> None:
    write(root, f"{folder}/{name}", "")

    assert problems(root) == [f"{folder}/{name}: unknown settings file"]


def test_subfolders_and_other_files_are_not_checked(root: Path) -> None:
    write(root, "config/brokers/other.yaml", "")
    write(root, "config/local/brokers/other.yaml", "")
    write(root, "config/local/notes.txt", "")

    load(Settings, root, {})


def test_demo_does_not_check_local_file_names(root: Path) -> None:
    write(root, "config/local/polcy.yaml", "")

    load(Settings, root, {"AIR_PROFILE": "demo"})


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("[private", "not valid YAML"),
        (
            "050",
            "numbers must be written plainly, such as 50 or 0.07; text needs quotes",
        ),
    ],
)
def test_unparsable_variable(root: Path, value: str, reason: str) -> None:
    assert problems(root, {WEIGHT: value}) == [f"{WEIGHT}: {reason}"]

    write(root, ".env", f"{WEIGHT}={value}")
    assert problems(root) == [f"{WEIGHT} (.env): {reason}"]


def test_unknown_variable(root: Path) -> None:
    name = "AIR_POLICY__MAX_SINGLE_STOCK_WIEGHT"
    assert problems(root, {name: "private"}) == [f"{name}: unknown setting"]

    write(root, ".env", f"{name}=private")
    assert problems(root) == [f"{name} (.env): unknown setting"]


HIDDEN_VARIABLE = "environment: contains an unknown AIR_ variable"


@pytest.mark.parametrize("name", ["AIR_PROFIL", "AIR_POLICY", "AIR_POLCY__X", "AIR_"])
def test_unknown_variable_outside_an_area_is_hidden(root: Path, name: str) -> None:
    assert problems(root, {name: "private"}) == [HIDDEN_VARIABLE]

    write(root, ".env", f"{name}=private")
    assert problems(root) == [".env: line 1: unknown AIR_ variable"]


def test_unknown_profile_in_env_file_names_its_source(root: Path) -> None:
    write(root, ".env", "AIR_PROFILE=private")

    expected = "must be dev, test, demo or prod"
    assert problems(root) == [f"AIR_PROFILE (.env): {expected}"]


def test_empty_variable_replaces_an_earlier_one_in_env_file(root: Path) -> None:
    write(root, ".env", f"{WEIGHT}=0.04\n{WEIGHT}=\n")

    settings = load(Settings, root, {}).settings
    assert settings.policy.max_single_stock_weight == Decimal("0.07")


def test_file_and_variable_problems_are_reported_together(root: Path) -> None:
    (root / "config/policy.yaml").unlink()
    write(root, "config/local/budget.yaml", "a: [")
    write(root, "config/local/polcy.yaml", "")
    write(root, ".env", "'private")

    assert sorted(problems(root, {"AIR_OTHER": "1", WEIGHT: "["})) == [
        ".env: line 1: must be written as NAME=value",
        f"{WEIGHT}: not valid YAML",
        "config/local/budget.yaml: line 1: not valid YAML",
        "config/local/polcy.yaml: unknown settings file",
        "config/policy.yaml: missing file",
        HIDDEN_VARIABLE,
    ]


RANGE = "must be a number from 0 to 1"


@pytest.mark.parametrize(
    ("path", "text", "key"),
    [
        ("config/local/policy.yaml", "wieght: private", "wieght"),
        ("config/profiles/dev.yaml", "policy: {wieght: {a: private}}", "policy.wieght"),
        (
            "config/local/policy.yaml",
            "review_drop_basis: {cor: private}",
            "review_drop_basis.cor",
        ),
    ],
)
def test_unknown_key_in_override(root: Path, path: str, text: str, key: str) -> None:
    write(root, path, text)

    assert problems(root) == [f"{path}: {key}: unknown setting"]


def test_unknown_key_in_default_file(root: Path) -> None:
    with (root / "config/policy.yaml").open("a", encoding="utf-8") as file:
        file.write("wieght: private\n")

    assert problems(root) == ["config/policy.yaml: wieght: unknown setting"]


# The variables are AIR_PROVIDERS__TWELVEDATA_API_KEY and so on
ENVIRONMENT_ONLY = [
    "providers.twelvedata_api_key",
    "providers.eodhd_api_key",
    "providers.massive_api_key",
    "providers.finnhub_api_key",
    "providers.sec_edgar_contact",
    "models.endpoint",
    "models.client_id",
    "models.tenant_id",
    "models.certificate_path",
    "models.subscription_id",
    "models.resource_group",
    "models.resource_name",
    "models.project_name",
    "budget.alert_recipient",
    "evaluation.github_repository",
    "database.user",
    "database.password",
    "brokers.account_hash_key",
]


FREE_MAPS = [
    "portfolio.sleeve_rules",
    "markets.exchange_calendars",
    "markets.benchmark_per_market",
    "providers.prices.routing",
    "models.prices_per_million_tokens",
]


def test_every_removed_default_is_reported(
    root: Path, documented: dict[str, dict[str, Any]]
) -> None:
    # Exercise the default files themselves, without the valid local list override.
    (root / "config/local/portfolio.yaml").unlink()
    removed = 0
    # Its database name would replace the removed default
    write(root, "config/profiles/dev.yaml", "")

    def remove_each(area: str, values: dict[str, Any], path: str) -> None:
        nonlocal removed
        for key in list(values):
            setting = f"{path}{key}"
            if f"{area}.{setting}" in ENVIRONMENT_ONLY:
                continue
            value = values.pop(key)
            # JSON is YAML too, and `float` keeps these short numbers as written
            write(root, f"config/{area}.yaml", json.dumps(whole, default=float))
            expected = f"{setting}: missing"
            if path and not values:
                # The only key of a map: an empty map is reported as such
                expected = f"{path.removesuffix('.')}: {NOT_A_MAP}"
            assert problems(root) == [f"config/{area}.yaml: {expected}"]
            removed += 1
            values[key] = value
            if isinstance(value, dict) and f"{area}.{setting}" not in FREE_MAPS:
                remove_each(area, value, f"{setting}.")

    for area, settings in documented.items():
        original = (root / f"config/{area}.yaml").read_text(encoding="utf-8")
        whole = {
            key: value
            for key, value in settings.items()
            if f"{area}.{key}" not in ENVIRONMENT_ONLY
        }
        remove_each(area, whole, "")
        write(root, f"config/{area}.yaml", original)
    # 121 top-level settings and 129 below them, 17 of `technicals.structure` and the 5
    # of spec 032 under `technicals.structure.zones.strong`
    assert removed == 284


def test_empty_default_file_reports_each_setting(root: Path) -> None:
    write(root, "config/budget.yaml", "")
    write(root, "config/profiles/dev.yaml", "budget: {currency: DKK}")

    assert problems(root) == [
        f"config/budget.yaml: {key}: missing"
        for key in (
            "model_monthly_cap",
            "model_monthly_warn_at",
            "data_monthly_cap",
            "live_eval_monthly_runs",
            "on_cap_reached",
        )
    ]


def test_invalid_secret_is_not_shown(root: Path) -> None:
    class ShortMail(SettingsModel):
        password: Annotated[SecretStr, Field(max_length=5)] | None = None

    class ShortSecretSettings(Settings):
        mail: ShortMail

    write(root, "config/mail.yaml", "")
    environ = {"AIR_MAIL__PASSWORD": "private-secret"}

    (problem,) = problems(root, environ, ShortSecretSettings)

    assert problem.startswith("AIR_MAIL__PASSWORD: ")


def test_conflict_names_both_settings_and_sources(root: Path) -> None:
    write(root, "config/local/budget.yaml", "model_monthly_cap: 30")
    expected = "config/budget.yaml: model_monthly_warn_at: must not be above"
    assert problems(root) == [
        f"{expected} model_monthly_cap (config/local/budget.yaml)"
    ]

    name = "AIR_BUDGET__MODEL_MONTHLY_CAP"
    assert problems(root, {name: "20"}) == [f"{expected} model_monthly_cap ({name})"]


def test_invalid_value_names_the_source_that_set_it(root: Path) -> None:
    write(root, "config/profiles/dev.yaml", "policy: {max_single_stock_weight: 7}")
    path = "config/profiles/dev.yaml: policy.max_single_stock_weight"
    assert problems(root) == [f"{path}: {RANGE}"]

    write(root, "config/local/policy.yaml", "max_single_stock_weight: 7")
    path = "config/local/policy.yaml: max_single_stock_weight"
    assert problems(root) == [f"{path}: {RANGE}"]

    write(root, ".env", f"{WEIGHT}=7")
    assert problems(root) == [f"{WEIGHT} (.env): {RANGE}"]

    assert problems(root, {WEIGHT: "private"}) == [f"{WEIGHT}: {RANGE}"]


def test_invalid_nested_value_names_the_source_that_set_it(root: Path) -> None:
    write(root, "config/local/policy.yaml", "review_drop_basis: {core: private}")
    expected = "Input should be 'purchase_price' or 'recent_high'"
    local = f"config/local/policy.yaml: review_drop_basis.core: {expected}"
    assert problems(root) == [local]

    environ = {"AIR_POLICY__REVIEW_DROP_BASIS": "{opportunity: private}"}
    variable = f"AIR_POLICY__REVIEW_DROP_BASIS: opportunity: {expected}"
    assert problems(root, environ) == [local, variable]


def test_invalid_list_item_names_its_place(root: Path) -> None:
    write(root, "config/local/portfolio.yaml", "accounts: [{id: private}]")

    assert problems(root) == [
        f"config/local/portfolio.yaml: accounts.0.{key}: missing"
        for key in ("broker", "type", "label")
    ]


NOT_A_MAP = "must be a map with at least one entry"
NO_ENTRIES = pytest.mark.parametrize(
    "empty", ["", "null", "{}", "private", "[private]"]
)


@NO_ENTRIES
def test_area_without_entries_in_profile_file(root: Path, empty: str) -> None:
    write(root, "config/profiles/dev.yaml", f"policy: {empty}")
    expected = [f"config/profiles/dev.yaml: policy: {NOT_A_MAP}"]
    assert problems(root) == expected

    write(root, "config/local/policy.yaml", "max_critic_rounds: 2")
    assert problems(root) == expected


@NO_ENTRIES
@pytest.mark.parametrize(
    ("area", "key", "entry"),
    [
        ("portfolio", "sleeve_rules", "{x: core}"),
        ("policy", "review_drop_basis", "{core: recent_high}"),
    ],
)
def test_map_setting_without_entries(
    root: Path, area: str, key: str, entry: str, empty: str
) -> None:
    name = f"AIR_{area}__{key}".upper()
    environ = {name: entry}

    write(root, "config/profiles/dev.yaml", f"{area}: {{{key}: {empty}}}")
    write(root, f"config/local/{area}.yaml", f"{key}: {entry}")
    profile = f"config/profiles/dev.yaml: {area}.{key}: {NOT_A_MAP}"
    assert problems(root, environ) == [profile]

    write(root, f"config/local/{area}.yaml", f"{key}: {empty}")
    local = f"config/local/{area}.yaml: {key}: {NOT_A_MAP}"
    assert problems(root, environ) == [profile, local]

    if empty:  # an empty variable counts as not set
        write(root, ".env", f"{name}={empty}")
        assert problems(root) == [profile, local, f"{name} (.env): {NOT_A_MAP}"]


def test_unknown_names_do_not_hide_invalid_values(root: Path) -> None:
    write(root, "config/local/polcy.yaml", "")
    write(root, "config/local/policy.yaml", "max_single_stock_weight: 7")

    assert problems(root, {"AIR_OTHER": "private"}) == [
        "config/local/polcy.yaml: unknown settings file",
        HIDDEN_VARIABLE,
        f"config/local/policy.yaml: max_single_stock_weight: {RANGE}",
    ]


def test_hash_does_not_depend_on_the_source_or_profile(root: Path) -> None:
    def hash_of(profile: str, **environ: str) -> str:
        # Demo and test ignore config/local, so give every profile the same account.
        environ.setdefault("AIR_PORTFOLIO__ACCOUNTS", json.dumps([VALID_ACCOUNT]))
        environ["AIR_PROFILE"] = profile
        return settings_hash(load(Settings, root, environ).settings)

    # Each profile has its own database name
    assert len({hash_of(profile) for profile in ("dev", "test", "demo", "prod")}) == 4

    same_name = {"AIR_DATABASE__NAME": "research"}
    hashes = {hash_of(profile, **same_name) for profile in ("dev", "test", "prod")}
    assert len(hashes) == 1

    changed = {hash_of("dev", **same_name, **{WEIGHT: "0.050"})}
    write(root, "config/profiles/prod.yaml", "policy: {max_single_stock_weight: 0.05}")
    changed.add(hash_of("prod"))
    write(root, "config/local/policy.yaml", "max_single_stock_weight: 0.0500")
    changed.add(hash_of("dev", **same_name))
    assert len(changed) == 1
    assert changed != hashes


@pytest.mark.parametrize(
    "line",
    [
        "AIR_POLICY__MAX_SINGLE_STOCK_WEIGHT:0.04",
        "AIR_PROFILE:demo",
        "AIR_MAIL__PASSWORD:ZmFrZQ==",
        "AIR_MAIL__PASSWORD: ZmFrZQ==",
        "AIR_MAIL__PASSWORD",
        "OTHER:private",
        "OTHER-NAME=private",
        "'OTHER'=private",
        "export OTHER",
    ],
)
def test_env_line_that_is_not_name_and_value(root: Path, line: str) -> None:
    write(root, "config/mail.yaml", "host: localhost")
    write(root, ".env", f"# comment\n\nexport GOOD_1 = x\n{line}\nLAST=1\n")

    reported = problems(root, model=SecretSettings)

    assert reported == [".env: line 4: must be written as NAME=value"]


def test_unclosed_quote_in_env_file_does_not_hide_the_next_line(root: Path) -> None:
    write(root, ".env", "\nOTHER='private\nAIR_PROFILE=demo'\n")

    assert problems(root) == [".env: line 2: must be written as NAME=value"]


CAP = "AIR_POLICY__MAX_BROAD_ETF_WEIGHT"


@pytest.mark.parametrize("comment", ["# 0.3", "#0.3", " \t# 0.3", "# null\n\n # 0.3"])
def test_comment_only_variable_counts_as_not_set(root: Path, comment: str) -> None:
    def cap(environ: dict[str, str]) -> Decimal | None:
        return load(Settings, root, environ).settings.policy.max_broad_etf_weight

    write(root, "config/local/policy.yaml", "max_broad_etf_weight: 0.5")
    assert cap({CAP: comment}) == Decimal("0.5")

    write(root, ".env", f"{CAP}=# 0.3\nAIR_PROFILE=# demo\n")
    assert cap({}) == Decimal("0.5")

    # The next lower source is .env, not the files
    write(root, ".env", f"{CAP}=0.4 # 0.3\n")
    assert cap({CAP: comment}) == Decimal("0.4")

    assert cap({CAP: "null # 0.3"}) is None


@pytest.mark.parametrize(
    ("path", "text", "place"),
    [
        (
            "config/local/policy.yaml",
            "review_drop_basis: {core:private}",
            "config/local/policy.yaml: review_drop_basis",
        ),
        (
            "config/profiles/dev.yaml",
            "policy: {review_drop_basis: {core:private, 'a private': 1}}",
            "config/profiles/dev.yaml: policy.review_drop_basis",
        ),
        (
            "config/local/policy.yaml",
            "{max_critic_rounds:private}",
            "config/local/policy.yaml",
        ),
        (
            "config/profiles/dev.yaml",
            "policy: {max_critic_rounds:private}",
            "config/profiles/dev.yaml: policy",
        ),
        ("config/profiles/dev.yaml", "{policy:private}", "config/profiles/dev.yaml"),
        (
            "config/local/portfolio.yaml",
            "accounts: [{id: a, broker: b, type: c, label: d, x:private}]",
            "config/local/portfolio.yaml: accounts.0",
        ),
        (
            ".env",
            "AIR_POLICY__REVIEW_DROP_BASIS={core:private}",
            "AIR_POLICY__REVIEW_DROP_BASIS (.env)",
        ),
    ],
)
def test_unknown_key_that_is_not_a_plain_name_is_hidden(
    root: Path, path: str, text: str, place: str
) -> None:
    write(root, path, text)

    assert problems(root) == [f"{place}: contains an unknown setting"]


@pytest.mark.parametrize("area", ["models", "budget", "evaluation"])
def test_an_unknown_key_in_an_area_with_an_environment_only_value_is_not_named(
    root: Path, area: str
) -> None:
    # Spec 022: these areas hold an environment-only value, so a typo that a secret
    # made part of a name cannot be shown (like `database` and `providers`)
    write(root, f"config/local/{area}.yaml", "typo: private")

    assert problems(root) == [f"config/local/{area}.yaml: contains an unknown setting"]


def test_unknown_variable_that_is_not_a_plain_name_is_hidden(root: Path) -> None:
    environ = {"AIR_POLICY__LIMIT_SCOPE:private": "1", "AIR_private private": "1"}

    assert problems(root, environ) == ["environment: contains an unknown AIR_ variable"]


def test_invalid_sleeve_rules_are_reported_without_their_names(root: Path) -> None:
    expected = "each entry must be core, core_stock or opportunity"
    rules = "{private: growth, private_2: [core], 'private 3': null, stock: {a: core}}"

    write(root, "config/profiles/dev.yaml", f"portfolio: {{sleeve_rules: {rules}}}")
    profile = f"config/profiles/dev.yaml: portfolio.sleeve_rules: {expected}"
    assert problems(root) == [profile]

    write(root, "config/local/portfolio.yaml", "sleeve_rules: {private_4: 1}")
    local = f"config/local/portfolio.yaml: sleeve_rules: {expected}"
    assert problems(root) == [profile, local]

    name = "AIR_PORTFOLIO__SLEEVE_RULES"
    environ = {name: "{private_5: x}"}
    assert problems(root, environ) == [profile, local, f"{name}: {expected}"]


@NO_ENTRIES
@pytest.mark.parametrize("local", ["", "review_drop_basis: {core: recent_high}"])
def test_map_without_entries_is_not_also_missing(
    root: Path, empty: str, local: str
) -> None:
    text = (root / "config/policy.yaml").read_text(encoding="utf-8")
    before, after = text.split("review_drop_basis:")
    after = after[after.index("max_data_age") :].replace("limit_scope", "limit_scop")
    write(root, "config/policy.yaml", f"{before}review_drop_basis: {empty}\n{after}")
    write(root, "config/local/policy.yaml", local)
    write(root, "config/local/budget.yaml", "data_monthly_cap: private")

    assert problems(root) == [
        f"config/policy.yaml: review_drop_basis: {NOT_A_MAP}",
        "config/policy.yaml: limit_scope: missing",
        "config/policy.yaml: limit_scop: unknown setting",
        "config/local/budget.yaml: data_monthly_cap: must be a number, 0 or more",
    ]


@pytest.mark.parametrize("empty", ["null", "{}", "private"])
def test_map_without_entries_in_env_file_is_reported_below_the_process(
    root: Path, empty: str
) -> None:
    name = "AIR_PORTFOLIO__SLEEVE_RULES"
    write(root, ".env", f"{name}={empty}\n{WEIGHT}=7\n{CAP}=[private\n")

    # A replaced value of another kind is not validated
    environ = {name: "{x: core}", WEIGHT: "0.05", CAP: "0.5"}
    assert problems(root, environ) == [f"{name} (.env): {NOT_A_MAP}"]


NO_VALUE = "must have a value"


@pytest.mark.parametrize("empty", ["", "# 0.3", "&a"])
def test_setting_without_a_value_in_a_file(root: Path, empty: str) -> None:
    key = "max_broad_etf_weight"
    environ = {CAP: "0.5"}
    default = (root / "config/policy.yaml").read_text(encoding="utf-8")
    assert f"{key}: null # no cap" in default

    write(root, "config/policy.yaml", default.replace("null # no cap", empty))
    write(root, "config/local/budget.yaml", "data_monthly_cap: private")
    reported = [
        f"config/policy.yaml: {key}: {NO_VALUE}",
        "config/local/budget.yaml: data_monthly_cap: must be a number, 0 or more",
    ]
    assert problems(root) == reported  # and not also as missing

    write(root, "config/profiles/dev.yaml", f"policy:\n  {key}: {empty}\n")
    reported.insert(1, f"config/profiles/dev.yaml: policy.{key}: {NO_VALUE}")
    assert problems(root, environ) == reported

    write(root, "config/local/policy.yaml", f"{key}: {empty}")
    reported.insert(2, f"config/local/policy.yaml: {key}: {NO_VALUE}")
    assert problems(root, environ) == reported


@pytest.mark.parametrize("null", ["null", "~"])
def test_written_null_clears_the_cap(root: Path, null: str) -> None:
    write(root, "config/profiles/dev.yaml", "policy: {max_broad_etf_weight: 0.5}")
    assert (
        load(Settings, root, {CAP: null}).settings.policy.max_broad_etf_weight is None
    )

    write(root, "config/local/policy.yaml", f"max_broad_etf_weight: {null}")
    assert load(Settings, root, {}).settings.policy.max_broad_etf_weight is None


@pytest.mark.parametrize(
    "text", ["---", "--- # comment", "&a", "# comment\n---", "\ufeff"]
)
def test_variable_without_a_value(root: Path, text: str) -> None:
    write(root, "config/local/budget.yaml", "data_monthly_cap: private")
    other = "config/local/budget.yaml: data_monthly_cap: must be a number, 0 or more"
    assert problems(root, {CAP: text}) == [f"{CAP}: {NO_VALUE}", other]

    if "\n" not in text:  # a .env value is one line
        write(root, ".env", f"{CAP}={text}")
        assert problems(root) == [f"{CAP} (.env): {NO_VALUE}", other]
        # Also when the process replaces it
        assert problems(root, {CAP: "0.5"}) == [f"{CAP} (.env): {NO_VALUE}", other]


def test_map_variable_without_a_value(root: Path) -> None:
    name = "AIR_PORTFOLIO__SLEEVE_RULES"

    assert problems(root, {name: "---"}) == [f"{name}: {NOT_A_MAP}"]


@pytest.mark.parametrize(
    ("area", "text", "expected"),
    [
        ("policy", "review_drop_basis: {core: }", "review_drop_basis.core"),
        ("portfolio", "currencies: [DKK, &a ]", "currencies.1"),
        (
            "portfolio",
            "accounts: [{id: a, broker: , type: c, label: d}]",
            "accounts.0.broker",
        ),
        ("portfolio", "sleeve_rules: {private: }", "sleeve_rules: each entry"),
        ("portfolio", "sleeve_rules: {private:core, b: }", "sleeve_rules: each entry"),
    ],
)
def test_empty_value_inside_a_setting(
    root: Path, area: str, text: str, expected: str
) -> None:
    key, value = text.split(": ", 1)
    separator = " " if "each" in expected else ": "
    problem = f"{expected}{separator}{NO_VALUE}"
    name = f"AIR_{area}__{key}".upper()
    inside = problem.removeprefix(key).lstrip(".: ")

    write(root, f"config/local/{area}.yaml", text)
    local = f"config/local/{area}.yaml: {problem}"
    assert problems(root) == [local]

    write(root, "config/profiles/dev.yaml", f"{area}: {{{text}}}")
    files = [f"config/profiles/dev.yaml: {area}.{problem}", local]
    assert problems(root) == files

    # Also when a later source replaces it
    good = {
        "review_drop_basis": "{core: recent_high}",
        "currencies": "[DKK]",
        "accounts": VALID_ACCOUNT_INLINE,
        "sleeve_rules": "{x: core}",
    }[key]
    assert problems(root, {name: good}) == files
    assert problems(root, {name: value}) == [*files, f"{name}: {inside}"]

    write(root, ".env", f"{name}={value}")
    assert sorted(problems(root, {name: good})) == sorted(
        [*files, f"{name} (.env): {inside}"]
    )


def test_empty_value_does_not_hide_a_missing_one_in_a_later_list(root: Path) -> None:
    text = "portfolio: {accounts: [{id: a, broker: , type: c, label: d}]}"
    write(root, "config/profiles/dev.yaml", text)
    local = "accounts: [{id: a, type: c, label: d}]"
    write(root, "config/local/portfolio.yaml", local)

    assert problems(root) == [
        f"config/profiles/dev.yaml: portfolio.accounts.0.broker: {NO_VALUE}",
        "config/local/portfolio.yaml: accounts.0.broker: missing",
    ]


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("wieght:", "wieght: unknown setting"),
        ("{wieght:private}", "contains an unknown setting"),
        ("review_drop_basis: {cor: }", "review_drop_basis.cor: unknown setting"),
    ],
)
def test_unknown_key_without_a_value_is_only_unknown(
    root: Path, text: str, problem: str
) -> None:
    write(root, "config/local/policy.yaml", text)

    assert problems(root) == [f"config/local/policy.yaml: {problem}"]


def test_empty_value_below_a_replaced_single_value(root: Path) -> None:
    text = "policy: {max_critic_rounds: {a: }, limit_scope: {b:private}}"
    write(root, "config/profiles/dev.yaml", text)
    write(
        root,
        "config/local/policy.yaml",
        "{max_critic_rounds: 1, limit_scope: new_positions}",
    )

    path = "config/profiles/dev.yaml: policy"
    assert problems(root) == [
        f"{path}.max_critic_rounds.a: unknown setting",
        f"{path}.limit_scope: contains an unknown setting",
    ]


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("air_policy__max_single_stock_weight", "names must be in capitals"),
        ("AIR_POLICY__max_single_stock_weight", "names must be in capitals"),
        ("air_profile", "names must be in capitals"),
        ("Air_Mail__Password", "names must be in capitals"),
        ("air_policy__wieght", "unknown setting"),
    ],
)
def test_variable_name_not_in_capitals(root: Path, name: str, reason: str) -> None:
    write(root, "config/mail.yaml", "host: localhost")
    # A secret may start with "#"
    value = "#private" if "Mail" in name else "demo"
    # The same name in capitals does not hide it
    environ = {WEIGHT: "0.05", "AIR_PROFILE": "dev"}

    reported = problems(root, {**environ, name: value}, SecretSettings)
    assert reported == [f"{name}: {reason}"]

    write(root, ".env", f"{name}={value}")
    reported = problems(root, environ, SecretSettings)
    assert reported == [f"{name} (.env): {reason}"]


def test_hidden_variable_name_not_in_capitals(root: Path) -> None:
    assert problems(root, {"air_profile:private": "1"}) == [
        "environment: contains an unknown AIR_ variable"
    ]


class Window(SettingsModel):
    from_: Annotated[int, Field(alias="from", ge=0)]
    to: int


class Price(SettingsModel):
    input: Annotated[int, Field(ge=0)]
    output: int


class Outer(SettingsModel):
    window: Window
    quiet: Window | None
    prices: dict[Annotated[str, Field(max_length=8)], Price]


class NestedArea(SettingsModel):
    outer: Outer
    limit: int

    @field_validator("limit")
    @classmethod
    def _limit(cls, value: int) -> int:
        if value < 0:
            raise PydanticCustomError(
                "conflict",
                "must fit {other}",
                {
                    "at": ["outer.window.from", "outer.window.to"],
                    "other": "outer.quiet",
                },
            )
        return value


class NestedSettings(Settings):
    """A test-only model with settings below the second level."""

    nested: NestedArea


OUTER = "AIR_NESTED__OUTER"


@pytest.fixture
def nested(root: Path) -> Path:
    text = "outer:\n  window: {from: 1, to: 2}\n  quiet: null\n"
    prices = "  prices: {a: {input: 1, output: 2}}\nlimit: 1\n"
    write(root, "config/nested.yaml", text + prices)
    return root


@pytest.mark.parametrize("empty", ["", "{}", "null", "private"])
def test_nested_map_without_entries(nested: Path, empty: str) -> None:
    write(nested, "config/profiles/dev.yaml", f"nested: {{outer: {{window: {empty}}}}}")
    write(nested, "config/local/nested.yaml", "outer: {window: {to: 5}}")
    profile = f"config/profiles/dev.yaml: nested.outer.window: {NOT_A_MAP}"
    assert problems(nested, model=NestedSettings) == [profile]

    write(nested, ".env", f"{OUTER}={{window: {empty}}}")
    variable = f"{OUTER} (.env): window: {NOT_A_MAP}"
    assert problems(nested, model=NestedSettings) == [profile, variable]
    # Also when the process replaces it
    environ = {OUTER: "{window: {to: 6}}"}
    assert problems(nested, environ, NestedSettings) == [profile, variable]


def test_empty_value_in_a_nested_map(nested: Path) -> None:
    write(nested, "config/local/nested.yaml", "outer: {window: {from: }}")

    environ = {OUTER: "{window: {from: 3}}"}
    assert problems(nested, environ, NestedSettings) == [
        f"config/local/nested.yaml: outer.window.from: {NO_VALUE}"
    ]


def test_map_that_may_be_null(nested: Path) -> None:
    def quiet(text: str) -> object:
        loaded = load(NestedSettings, nested, {OUTER: f"{{quiet: {text}}}"})
        return loaded.settings.nested.outer.quiet

    assert quiet("null") is None
    assert quiet("{from: 1, to: 2}") == Window.model_validate({"from": 1, "to": 2})

    write(nested, "config/local/nested.yaml", "outer: {quiet: {from: 1, to: 2}}")
    assert quiet("{to: 3}") == Window.model_validate({"from": 1, "to": 3})
    assert quiet("null") is None


@pytest.mark.parametrize("empty", ["", "{}", "private"])
def test_map_that_may_be_null_without_entries(nested: Path, empty: str) -> None:
    write(nested, "config/local/nested.yaml", f"outer: {{quiet: {empty}}}")

    assert problems(nested, model=NestedSettings) == [
        f"config/local/nested.yaml: outer.quiet: {NOT_A_MAP}, or null"
    ]


def test_map_after_null_starts_again(nested: Path) -> None:
    write(
        nested,
        "config/profiles/dev.yaml",
        "nested: {outer: {quiet: {from: 1, to: 2}}}",
    )
    write(nested, "config/local/nested.yaml", "outer: {quiet: null}")

    environ = {OUTER: "{quiet: {from: 3}}"}
    assert problems(nested, environ, NestedSettings) == [f"{OUTER}: quiet.to: missing"]


@pytest.mark.parametrize(
    ("entry", "reason"),
    [
        ("private_long: {input: 1, output: 2}", "contains an invalid name"),
        (
            "private: {input: -1, output: 2}",
            "each input must be greater than or equal to 0",
        ),
        ("private: {input: 1}", "contains an incomplete entry"),
        ("private: {input: 1, output: 2, x: 3}", "contains an unknown setting"),
        ("private: {input: 1, output: 2, x: }", "contains an unknown setting"),
        ("private: {input: 1, output: }", "each output must have a value"),
        ("private: ", f"each entry {NOT_A_MAP}"),
        ("private: {}", f"each entry {NOT_A_MAP}"),
        ("private: 1", f"each entry {NOT_A_MAP}"),
    ],
)
def test_entry_of_a_nested_free_map_is_not_named(
    nested: Path, entry: str, reason: str
) -> None:
    write(nested, "config/local/nested.yaml", f"outer: {{prices: {{{entry}}}}}")

    assert problems(nested, model=NestedSettings) == [
        f"config/local/nested.yaml: outer.prices: {reason}"
    ]


def test_alias_is_used_in_messages(nested: Path) -> None:
    write(nested, "config/local/nested.yaml", "outer: {window: {from: -1}}")
    (problem,) = problems(nested, model=NestedSettings)
    assert problem.startswith("config/local/nested.yaml: outer.window.from: ")

    write(nested, "config/local/nested.yaml", "outer: {window: {from_: 1}}")
    (problem,) = problems(nested, model=NestedSettings)
    path = "config/local/nested.yaml: outer.window.from_"
    assert problem == f"{path}: unknown setting"


def test_conflict_with_two_nested_paths_gives_two_problems(nested: Path) -> None:
    write(nested, "config/local/nested.yaml", "outer: {window: {to: 5}}\nlimit: -1\n")
    environ = {OUTER: "{quiet: {from: 1, to: 2}}"}

    reason = f"must fit outer.quiet ({OUTER})"
    assert problems(nested, environ, NestedSettings) == [
        f"config/nested.yaml: outer.window.from: {reason}",
        f"config/local/nested.yaml: outer.window.to: {reason}",
    ]


@pytest.mark.parametrize(
    "setting",
    ["markets.exchange_calendars", "markets.benchmark_per_market", "providers.prices"],
)
def test_invalid_market_is_not_named(root: Path, setting: str) -> None:
    area, key = setting.split(".")
    value = "{private: null}" if key == "benchmark_per_market" else "{private: eodhd}"
    inside = ""
    if key == "prices":
        value, inside = "{routing: {private: [eodhd]}}", ".routing"
    write(root, f"config/local/{area}.yaml", f"{key}: {value}")

    assert problems(root) == [
        f"config/local/{area}.yaml: {key}{inside}: contains an invalid market"
    ]


def test_every_agent_without_a_price_is_reported(root: Path) -> None:
    write(
        root,
        "config/local/models.yaml",
        "agents: {research: {model: private}, critic: {model: private}}",
    )

    reason = "must have a price in prices_per_million_tokens (config/models.yaml)"
    assert problems(root) == [
        f"config/local/models.yaml: agents.{agent}.model: {reason}"
        for agent in ("research", "critic")
    ]


def test_nested_rule_names_both_settings(root: Path) -> None:
    name = "AIR_TECHNICALS__INDICATORS"

    assert problems(root, {name: "{macd: {fast: 26}, sma: [50]}"}) == [
        f"config/technicals.yaml: indicators.macd.slow: "
        f"must be above indicators.macd.fast ({name})"
    ]
    assert problems(root, {name: "{sma: [50]}"}) == [
        f"config/technicals.yaml: triggers.close_below_sma.period: "
        f"must be one of indicators.sma ({name})"
    ]


def test_a_history_too_short_for_an_indicator_names_both_settings_and_no_value(
    root: Path,
) -> None:
    # Spec 013, REQ-019: the message names `history_days` and the indicator setting
    name = "AIR_TECHNICALS__HISTORY_DAYS"

    assert problems(root, {name: "100"}) == [
        f"{name}: too short for indicators.sma (config/technicals.yaml)"
    ]


def test_nested_overrides_change_only_what_they_name(
    root: Path, documented: dict[str, dict[str, Any]]
) -> None:
    write(root, "config/local/models.yaml", "agents: {research: {model: gpt-4.1-mini}}")
    environ = {"AIR_MODELS__RUN": "{max_research_items: 5}"}

    settings = load(Settings, root, environ).settings

    documented["models"]["agents"]["research"]["model"] = "gpt-4.1-mini"
    documented["models"]["run"]["max_research_items"] = 5
    assert settings.model_dump(by_alias=True) == documented


def test_the_model_retry_settings_come_from_the_environment(
    root: Path, documented: dict[str, dict[str, Any]]
) -> None:
    # Spec 023, REQ-021
    environ = {
        "AIR_MODELS__MAX_RETRIES": "4",
        "AIR_MODELS__RETRY_BACKOFF_SECONDS": "0.5",
        "AIR_MODELS__TOKEN_CHECK_TIMEOUT_SECONDS": "3",
    }

    settings = load(Settings, root, environ).settings

    assert settings.models.max_retries == 4
    assert settings.models.retry_backoff_seconds == Decimal("0.5")
    assert settings.models.token_check_timeout_seconds == 3


def variable_of(setting: str) -> str:
    return "AIR_" + setting.replace(".", "__").upper()


FAKE_ENDPOINT = "https://fake-resource.openai.azure.com/openai/v1/"
# Starts with "#" and holds a space, "#" and a backslash, which .env could change
FAKE_SECRET = "#fake " + "\\" + "new #123"
# The account hash key must have at least 32 characters
FAKE_HASH_KEY = FAKE_SECRET * 3


@pytest.mark.parametrize("source", ["process", ".env"])
def test_environment_only_settings_are_loaded_masked_and_not_hashed(
    root: Path, source: str
) -> None:
    before = settings_hash(load(Settings, root, {}).settings)
    secrets = {
        setting: {
            "models.endpoint": FAKE_ENDPOINT,
            "brokers.account_hash_key": FAKE_HASH_KEY,
        }.get(setting, FAKE_SECRET)
        for setting in ENVIRONMENT_ONLY
    }
    environ = {variable_of(setting): secret for setting, secret in secrets.items()}
    if source == ".env":
        write(root, ".env", "\n".join(f"{n}='{s}'" for n, s in environ.items()))
        environ = {}

    settings = load(Settings, root, environ).settings

    shown: Any = masked(settings)
    for setting, secret in secrets.items():
        area, key = setting.split(".")
        assert getattr(getattr(settings, area), key).get_secret_value() == secret
        assert shown[area][key] == "********"
    assert "fake" not in f"{shown} {settings!r}"
    assert settings_hash(settings) == before


@pytest.mark.parametrize(
    "written", ["private", "null", "", "{a: private, b: }", "[private]", "12345"]
)
@pytest.mark.parametrize("setting", ENVIRONMENT_ONLY)
def test_environment_only_setting_in_a_file(
    root: Path, setting: str, written: str
) -> None:
    area, key = setting.split(".")
    reason = f"must be set with {variable_of(setting)}, not in a file"

    def expect(path: str, place: str) -> None:
        # Also when the variable is set
        for environ in ({}, {variable_of(setting): FAKE_ENDPOINT}):
            assert problems(root, environ) == [f"{path}: {place}: {reason}"]

    path = f"config/local/{area}.yaml"
    write(root, path, f"{key}: {written}")
    expect(path, key)
    write(root, path, "")

    path = "config/profiles/dev.yaml"
    write(root, path, f"{area}:\n  {key}: {written}\n")
    expect(path, setting)
    write(root, path, "")

    path = f"config/{area}.yaml"
    text = (root / path).read_text(encoding="utf-8")
    write(root, path, f"{text}{key}: {written}\n")
    expect(path, key)


def test_default_file_with_only_a_secret_reports_the_missing_settings(
    root: Path,
) -> None:
    write(root, "config/providers.yaml", "eodhd_api_key: private")

    first, *others = problems(root)

    assert first.startswith("config/providers.yaml: eodhd_api_key: must be set with")
    assert len(others) == 14
    assert all(problem.endswith(": missing") for problem in others)


ENDPOINT = "AIR_MODELS__ENDPOINT"


def test_valid_endpoint_is_accepted(root: Path) -> None:
    endpoint = load(Settings, root, {ENDPOINT: FAKE_ENDPOINT}).settings.models.endpoint

    assert endpoint is not None
    assert endpoint.get_secret_value() == FAKE_ENDPOINT


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://api.openai.com/v1/",
        "http://x.openai.azure.com/openai/v1/",
        "https://x.openai.azure.com.example.com/openai/v1/",
        "https://x@y.openai.azure.com/openai/v1/",
        "https://x.openai.azure.com:8443/openai/v1/",
        "https://x.openai.azure.com/openai/v1/?a=b",
        "https://x.openai.azure.com/openai/v1",
        "https://x.openai.azure.com/openai/v1/\n",
        "https://example.com/x.openai.azure.com/openai/v1/",
        "https://.openai.azure.com/openai/v1/",
    ],
)
def test_endpoint_outside_azure_is_refused_without_showing_it(
    root: Path, endpoint: str
) -> None:
    reason = "must be https://<resource>.openai.azure.com/openai/v1/"
    assert problems(root, {ENDPOINT: endpoint}) == [f"{ENDPOINT}: {reason}"]

    # In double quotes, .env turns \n into a line break
    written = endpoint.replace("\n", "\\" + "n")
    write(root, ".env", f'{ENDPOINT}="{written}"')
    assert problems(root) == [f"{ENDPOINT} (.env): {reason}"]


def test_privacy_accepts_no_other_key(root: Path) -> None:
    key = "share_with_models.quantity"
    nested = "share_with_models: {quantity: true}"

    original = (root / "config/privacy.yaml").read_text(encoding="utf-8")
    write(root, "config/privacy.yaml", f"{original}  quantity: true\n")
    assert problems(root) == [f"config/privacy.yaml: {key}: unknown setting"]
    write(root, "config/privacy.yaml", f"{original}quantity: true\n")
    assert problems(root) == ["config/privacy.yaml: quantity: unknown setting"]
    write(root, "config/privacy.yaml", original)

    path = "config/profiles/dev.yaml"
    write(root, path, f"privacy: {{quantity: true, {nested}}}")
    assert sorted(problems(root)) == [
        f"{path}: privacy.quantity: unknown setting",
        f"{path}: privacy.{key}: unknown setting",
    ]
    write(root, path, "")

    path = "config/local/privacy.yaml"
    write(root, path, f"{{quantity: true, {nested}}}")
    assert sorted(problems(root)) == [
        f"{path}: quantity: unknown setting",
        f"{path}: {key}: unknown setting",
    ]
    write(root, path, "")

    environ = {
        "AIR_PRIVACY__QUANTITY": "true",
        "AIR_PRIVACY__SHARE_WITH_MODELS": "{quantity: true}",
    }
    assert problems(root, environ) == [
        "AIR_PRIVACY__QUANTITY: unknown setting",
        "AIR_PRIVACY__SHARE_WITH_MODELS: quantity: unknown setting",
    ]
    write(root, ".env", "\n".join(f"{n}={value}" for n, value in environ.items()))
    assert problems(root) == [
        "AIR_PRIVACY__QUANTITY (.env): unknown setting",
        "AIR_PRIVACY__SHARE_WITH_MODELS (.env): quantity: unknown setting",
    ]


@pytest.mark.parametrize(
    "key", ["purchase_price_per_share", "unrealised_gain_pct", "days_held", "weights"]
)
def test_privacy_can_be_narrowed(
    root: Path, documented: dict[str, dict[str, Any]], key: str
) -> None:
    write(root, "config/local/privacy.yaml", f"share_with_models: {{{key}: false}}")

    documented["privacy"]["share_with_models"][key] = False
    assert load(Settings, root, {}).settings.model_dump(by_alias=True) == documented


LOG_FIELDS = (
    "timestamp, level, logger, event, run_id, correlation_id, command, profile, "
    "settings_hash, settings_version, duration_ms, outcome, instruments, "
    "instruments_new, instruments_completed, instruments_unresolved, links_changed, "
    "skipped, isin_gaps, provider, reason, attempt, requests, waited_ms, fetched, unchanged, "
    "not_fetched, failed, backfilled, extended, pending, split_lists, splits_signalled, computed, unavailable, already_stored, accounts, transactions, not_applied, flagged, matched, holdings, stale, companies_matched, filings_stored, filings_unchanged, stored, unmatched, ambiguous, other_market, malformed, changed_upstream, gaps, tool, shortened, periods, refused_path, error_type, agent, model, input_tokens, output_tokens, cost_micro, round, verdict, item_result, category, items, model_calls, tool_calls"
)
REQUIRED_LOG_FIELDS = [
    "timestamp",
    "event",
    "run_id",
    "correlation_id",
    "settings_hash",
    "settings_version",
]


@pytest.mark.parametrize("name", ["quantity", "account_number", "api_key", "qty"])
def test_log_field_outside_the_table_is_refused_without_showing_it(
    root: Path, name: str
) -> None:
    fields = f"[{', '.join(REQUIRED_LOG_FIELDS)}, {name}]"
    reason = f"allowed_fields.6: must contain only {LOG_FIELDS} or error_location"
    write(root, "config/local/logging.yaml", f"allowed_fields: {fields}")
    (problem,) = problems(root)
    assert problem == f"config/local/logging.yaml: {reason}"
    assert name not in problem

    (problem,) = problems(root, {"AIR_LOGGING__ALLOWED_FIELDS": fields})
    reason = reason.removeprefix("allowed_fields.")
    assert problem == f"AIR_LOGGING__ALLOWED_FIELDS: {reason}"
    assert name not in problem


@pytest.mark.parametrize(
    "missing", [*[[field] for field in REQUIRED_LOG_FIELDS], ["event", "run_id"]]
)
def test_missing_required_log_fields_are_named(root: Path, missing: list[str]) -> None:
    kept = [field for field in REQUIRED_LOG_FIELDS if field not in missing]
    write(root, "config/local/logging.yaml", f"allowed_fields: [{', '.join(kept)}]")

    assert problems(root) == [
        "config/local/logging.yaml: allowed_fields: "
        f"must contain {' and '.join(missing)}"
    ]


def test_invalid_otlp_endpoint_is_not_shown(root: Path) -> None:
    value = "{otlp_endpoint: 'http://user:private@localhost'}"

    assert problems(root, {"AIR_LOGGING__TRACING": value}) == [
        "AIR_LOGGING__TRACING: otlp_endpoint: must be an http or https address "
        "without user name, password, query or fragment"
    ]


@pytest.mark.parametrize(
    ("area", "text", "setting"),
    [
        ("models", "store_responses: true", "store_responses"),
        ("models", "deployment_type: us_data_zone", "deployment_type"),
        (
            "guardrails",
            "prompt_shields: {document_attack: annotate}",
            "prompt_shields.document_attack",
        ),
        ("guardrails", "evidence_as_documents: false", "evidence_as_documents"),
        ("guardrails", "retry_on_block: true", "retry_on_block"),
    ],
)
def test_unsafe_value_is_refused(
    root: Path, area: str, text: str, setting: str
) -> None:
    write(root, f"config/local/{area}.yaml", text)

    (problem,) = problems(root)

    assert problem.startswith(f"config/local/{area}.yaml: {setting}: ")


def assert_hidden(text: str, secret: str) -> None:
    """Check that no part of the secret with four or more characters appears."""
    parts = {secret[start : start + 4] for start in range(len(secret) - 3)}
    assert parts
    assert not [part for part in parts if part in text]


JOINED = [
    "AIR_PROVIDERS__EODHD_API_KEYZmFrZQ",  # the "=" is missing
    "AIR_PROVIDER__EODHD_API_KYEZmFrZQ",  # and the name is mistyped
]


@pytest.mark.parametrize("name", JOINED)
def test_secret_joined_to_a_variable_name_is_hidden(root: Path, name: str) -> None:
    assert problems(root, {name: "="}) == [HIDDEN_VARIABLE]

    write(
        root,
        ".env",
        f"OTHER=1\n\n# comment\n{name}==\nLAST=1\n",
    )
    reported = problems(root)
    assert reported == [".env: line 4: unknown AIR_ variable"]
    assert_hidden(str(reported), "ZmFrZQ")


@pytest.mark.parametrize("value", ["#fake123", "# fake123", "fake123"])
def test_mistyped_secret_name_is_never_ignored(root: Path, value: str) -> None:
    name = "AIR_PROVIDERS__EODHD_API_KYE"
    reported = problems(root, {name: value})
    assert reported == [HIDDEN_VARIABLE]

    write(root, ".env", f"{name}={value}")
    reported += problems(root)
    assert reported[1:] == [".env: line 1: unknown AIR_ variable"]
    assert_hidden(str(reported), "fake123")


@pytest.mark.parametrize("blank", ["", " ", "\t"])
def test_blank_unknown_variable_is_an_error(root: Path, blank: str) -> None:
    shown = "AIR_POLICY__OTHER"
    assert problems(root, {"AIR_OTHER": blank, shown: blank}) == [
        HIDDEN_VARIABLE,
        f"{shown}: unknown setting",
    ]

    write(root, ".env", f"AIR_OTHER={blank}\n{shown}='{blank}'\n")
    assert problems(root) == [
        ".env: line 1: unknown AIR_ variable",
        f"{shown} (.env): unknown setting",
    ]


def test_secret_with_one_equals_sign_joined_to_a_name_is_hidden(root: Path) -> None:
    name = "AIR_PROVIDERS__EODHD_API_KEYZmFrZTE"
    reported = problems(root, {name: ""})
    assert reported == [HIDDEN_VARIABLE]

    write(root, ".env", f"\n{name}=\n")
    reported += problems(root)
    assert reported[1:] == [".env: line 2: unknown AIR_ variable"]
    assert_hidden(str(reported), "ZmFrZTE")


def test_every_occurrence_of_an_unknown_variable_is_reported(root: Path) -> None:
    write(root, ".env", "AIR_OTHER=private\nAIR_OTHER=\nAIR_OTHER=private\n")
    lines = [f".env: line {line}: unknown AIR_ variable" for line in (1, 2, 3)]
    assert problems(root) == lines

    # The process does not hide the ones in .env
    assert problems(root, {"AIR_OTHER": ""}) == [*lines, HIDDEN_VARIABLE]


def test_blank_known_variables_count_as_not_set(
    root: Path, documented: dict[str, dict[str, Any]]
) -> None:
    names = ["AIR_PROFILE", WEIGHT, *map(variable_of, ENVIRONMENT_ONLY)]
    write(root, ".env", "\n".join(f"{name}=" for name in names))

    settings = load(Settings, root, dict.fromkeys(names, " ")).settings

    assert settings.model_dump(by_alias=True) == documented


def test_comment_in_an_unknown_variable_of_an_open_area(root: Path) -> None:
    name = "AIR_POLICY__WIEGHT"

    assert problems(root, {name: "# 1"}) == [f"{name}: unknown setting"]


@pytest.mark.parametrize("empty", ["1", ""])
@pytest.mark.parametrize(
    ("area", "key", "nested", "place"),
    [
        (
            "portfolio",
            "accounts",
            "[{id: a, broker: b, type: c, label: d, NOVO_B: 1}]",
            "accounts.0",
        ),
        (
            "watchlist",
            "instruments",
            "[{name: a, isin: XX0000000002, exchange: XCSE, currency: DKK,"
            " tags: [], NOVO_B: 1}]",
            "instruments.0",
        ),
        ("providers", "cache_ttl", "{NOVO_B: 1}", "cache_ttl"),
        ("models", "agents", "{research: {NOVO_B: 1}}", "agents.research"),
    ],
)
def test_unknown_name_in_an_area_with_secrets_or_instruments_is_hidden(
    root: Path, area: str, key: str, nested: str, place: str, empty: str
) -> None:
    unknown = "contains an unknown setting"
    nested = nested.replace("NOVO_B: 1", f"NOVO_B: {empty}")
    seen: list[str] = []

    def expect(expected: list[str], environ: dict[str, str] | None = None) -> None:
        reported = problems(root, environ)
        assert sorted(reported) == sorted(expected)
        seen.extend(reported)

    path = f"config/local/{area}.yaml"
    write(root, path, f"{{NOVO_B: {empty}, {key}: {nested}}}")
    expect([f"{path}: {unknown}", f"{path}: {place}: {unknown}"])
    write(root, path, "")

    path = "config/profiles/dev.yaml"
    write(root, path, f"{area}: {{NOVO_B: {empty}, {key}: {nested}}}")
    expect([f"{path}: {area}: {unknown}", f"{path}: {area}.{place}: {unknown}"])
    write(root, path, "")

    path = f"config/{area}.yaml"
    original = (root / path).read_text(encoding="utf-8")
    write(
        root,
        path,
        f"{original}\nNOVO_B: {empty}\n",
    )
    expect([f"{path}: {unknown}"])
    write(root, path, original)

    name = f"AIR_{area}__{key}".upper()
    inside = place.removeprefix(key).lstrip(".")
    place_in_variable = f": {inside}" if inside else ""
    environ = {f"AIR_{area}__NOVO_B".upper(): "1", name: nested}
    expect([HIDDEN_VARIABLE, f"{name}{place_in_variable}: {unknown}"], environ)

    write(
        root,
        ".env",
        "\n".join(f"{n}={value}" for n, value in environ.items()),
    )
    line = ".env: line 1: unknown AIR_ variable"
    expect([line, f"{name} (.env){place_in_variable}: {unknown}"])

    assert_hidden(str(seen), "NOVO_B")


def test_lost_indentation_does_not_show_an_instrument(root: Path) -> None:
    write(
        root,
        "config/local/portfolio.yaml",
        "sleeve_rules:\n  stock: core_stock\nNOVO_B: opportunity\n",
    )

    reported = problems(root)

    assert reported == ["config/local/portfolio.yaml: contains an unknown setting"]


@pytest.mark.parametrize("value", ["1", "", "{a: 1}", "{a: }"])
def test_unknown_area_is_hidden(root: Path, value: str) -> None:
    write(root, "config/profiles/dev.yaml", f"NOVO_B: {value}")

    assert problems(root) == ["config/profiles/dev.yaml: contains an unknown setting"]


FILES = [
    "config/policy.yaml",
    "config/profiles/dev.yaml",
    "config/local/policy.yaml",
    ".env",
]
FOLDERS = ["config", "config/profiles", "config/local"]


@pytest.fixture
def full(root: Path) -> Path:
    """A folder with every kind of settings file."""
    write(root, "config/local/policy.yaml", "")
    write(root, ".env", "")
    return root


def remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()


@pytest.mark.parametrize("path", FILES)
def test_folder_where_a_file_belongs(full: Path, path: str) -> None:
    (full / path).unlink()
    (full / path).mkdir()

    assert problems(full) == [f"{path}: cannot be read"]


@pytest.mark.parametrize("path", FOLDERS)
def test_file_where_a_folder_belongs(full: Path, path: str) -> None:
    shutil.rmtree(full / path)
    write(full, path, "")

    assert problems(full) == [f"{path}: cannot be read"]


def deny(
    monkeypatch: pytest.MonkeyPatch,
    function: str,
    denied: Callable[[str], bool],
) -> None:
    """Make an `os` function fail for some paths, as without permission."""
    original = getattr(os, function)

    def patched(path: Any = ".", *args: Any, **kwargs: Any) -> Any:
        if not isinstance(path, int) and denied(os.fspath(path)):
            raise PermissionError
        return original(path, *args, **kwargs)

    monkeypatch.setattr(os, function, patched)


@pytest.mark.parametrize("path", FILES)
def test_file_without_read_permission(
    full: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    original = Path.read_text

    def read_text(file: Path, *args: Any, **kwargs: Any) -> str:
        if file == full / path:
            raise PermissionError
        return original(file, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)

    assert problems(full) == [f"{path}: cannot be read"]


@pytest.mark.parametrize("path", FOLDERS)
def test_folder_that_cannot_be_listed(
    full: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    for function in ("listdir", "scandir"):
        deny(monkeypatch, function, lambda p: Path(p) == full / path)

    assert problems(full) == [f"{path}: cannot be read"]


@pytest.mark.parametrize("path", FOLDERS)
def test_folder_that_can_be_listed_but_not_entered(
    full: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    for function in ("stat", "lstat"):
        deny(monkeypatch, function, lambda p: p.startswith(f"{full / path}{os.sep}"))

    assert problems(full) == [f"{path}: cannot be read"]


def test_settings_path_that_may_not_be_looked_at(
    full: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (full / ".env").unlink()
    deny(monkeypatch, "lstat", lambda p: Path(p) == full / ".env")

    assert problems(full) == [".env: cannot be read"]


@pytest.mark.parametrize("path", [*FILES, *FOLDERS])
def test_broken_link(full: Path, monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    remove(full / path)
    original = os.lstat

    def lstat(looked_at: Any, **kwargs: Any) -> os.stat_result:
        # The link itself exists, although its target does not
        return original(full if Path(looked_at) == full / path else looked_at, **kwargs)

    monkeypatch.setattr(os, "lstat", lstat)

    assert problems(full) == [f"{path}: cannot be read"]


@pytest.mark.parametrize("profile", ["demo", "test"])
def test_demo_and_test_never_look_at_local_files(
    full: Path, monkeypatch: pytest.MonkeyPatch, profile: str
) -> None:
    for function in ("stat", "lstat", "listdir", "scandir"):
        deny(
            monkeypatch,
            function,
            lambda p: Path(p).is_relative_to(full / "config/local"),
        )

    load(Settings, full, {"AIR_PROFILE": profile})


def test_missing_optional_paths_are_fine(full: Path) -> None:
    for path in (".env", "config/local/policy.yaml", "config/local"):
        remove(full / path)
        load(Settings, full, {})


def test_missing_profiles_folder(full: Path) -> None:
    shutil.rmtree(full / "config/profiles")

    assert problems(full) == ["config/profiles/dev.yaml: missing file"]


real_permissions = pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0,
    reason="Windows needs extra rights for links, and root can read everything",
)


@real_permissions
@pytest.mark.parametrize(
    ("path", "mode"),
    [
        *[(path, 0o000) for path in FILES],
        # Not at all, only entered, only listed
        *[(path, mode) for path in FOLDERS for mode in (0o000, 0o300, 0o600)],
    ],
)
def test_real_path_without_permission(full: Path, path: str, mode: int) -> None:
    before = (full / path).stat().st_mode
    (full / path).chmod(mode)
    try:
        assert problems(full) == [f"{path}: cannot be read"]
        if path == "config/local":
            load(Settings, full, {"AIR_PROFILE": "demo"})
    finally:
        (full / path).chmod(before)


@real_permissions
@pytest.mark.parametrize("path", [*FILES, *FOLDERS])
def test_real_broken_link(full: Path, path: str) -> None:
    remove(full / path)
    (full / path).symlink_to(full / "missing")

    assert problems(full) == [f"{path}: cannot be read"]


@real_permissions
def test_real_broken_link_with_an_unknown_name(full: Path) -> None:
    (full / "config/local/policy.yml").symlink_to(full / "missing")

    assert problems(full) == ["config/local/policy.yml: unknown settings file"]


@real_permissions
def test_real_working_links_are_followed(full: Path) -> None:
    for path in ("config/local/policy.yaml", "config/local", ".env"):
        (full / path).rename(full / "target")
        (full / path).symlink_to(full / "target")
        load(Settings, full, {})
        (full / path).unlink()
        (full / "target").rename(full / path)


@pytest.mark.parametrize(
    "keyed",
    [
        "{NOVO_B: }",
        "{NOVO_B: private}",
        "{NOVO_B: [private]}",
        "{NOVO_B: {isin: XX0000000002, tags: }}",
    ],
)
@pytest.mark.parametrize(
    ("area", "key", "value", "place"),
    [
        ("watchlist", "instruments", "KEYED", "instruments"),
        (
            "watchlist",
            "instruments",
            "[{name: a, isin: XX0000000002, exchange: XCSE, currency: DKK,"
            " tags: KEYED}]",
            "instruments.0.tags",
        ),
        ("portfolio", "accounts", "KEYED", "accounts"),
        ("models", "auth", "{credential_chain: KEYED}", "auth.credential_chain"),
        # Also in an area where other unknown names are shown
        ("technicals", "indicators", "{sma: KEYED}", "indicators.sma"),
    ],
)
def test_map_where_a_list_belongs_does_not_show_its_keys(
    root: Path, area: str, key: str, value: str, place: str, keyed: str
) -> None:
    if area == "portfolio":
        # Let the malformed raw default list be validated instead of replaced.
        unconfigure_accounts(root)
    value = value.replace("KEYED", keyed)

    def expect(start: str, environ: dict[str, str] | None = None) -> None:
        expected = [f"{start}: Input should be a valid list"]
        if ": }" in keyed:
            expected.insert(0, f"{start}: contains an unknown setting")
        assert problems(root, environ) == expected

    path = f"config/{area}.yaml"
    original = (root / path).read_text(encoding="utf-8")
    values = parse_yaml(original)
    assert isinstance(values, dict)
    if isinstance(values[key], list):
        assert f"\n{key}: []" in original
        changed = original.replace(f"\n{key}: []", f"\n{key}: {value}")
    else:
        # The only place of this list in the file
        name = place.rsplit(".", 1)[1]
        changed = re.sub(rf"(\n  {name}:) \[.*\]", rf"\1 {keyed}", original)
    assert changed != original
    write(root, path, changed)
    expect(f"{path}: {place}")
    write(root, path, original)

    write(root, "config/profiles/dev.yaml", f"{area}: {{{key}: {value}}}")
    expect(f"config/profiles/dev.yaml: {area}.{place}")
    write(root, "config/profiles/dev.yaml", "")

    write(root, f"config/local/{area}.yaml", f"{key}: {value}")
    expect(f"config/local/{area}.yaml: {place}")
    write(root, f"config/local/{area}.yaml", "")

    name = f"AIR_{area}__{key}".upper()
    inside = place.removeprefix(key).replace(".", ": ", 1)
    expect(f"{name}{inside}", {name: value})
    write(root, ".env", f"{name}={value}")
    expect(f"{name} (.env){inside}")


DATABASE_NAME = "AIR_DATABASE__NAME"
IN_DEMO = "must end in _demo in the demo profile"
OUTSIDE_DEMO = "must not end in _demo outside the demo profile"


def test_each_profile_has_its_own_database_by_default(root: Path) -> None:
    names = {
        profile: load(Settings, root, {"AIR_PROFILE": profile}).settings.database.name
        for profile in ("dev", "test", "demo", "prod")
    }

    assert names == {
        "dev": "research_dev",
        "test": "research_test",
        "demo": "research_demo",
        "prod": "research",
    }


def test_demo_refuses_a_name_without_demo_from_every_source(root: Path) -> None:
    demo = {"AIR_PROFILE": "demo"}

    assert problems(root, {**demo, DATABASE_NAME: "research"}) == [
        f"{DATABASE_NAME}: {IN_DEMO}"
    ]

    write(root, ".env", f"{DATABASE_NAME}=research")
    assert problems(root, demo) == [f"{DATABASE_NAME} (.env): {IN_DEMO}"]
    (root / ".env").unlink()

    write(root, "config/profiles/demo.yaml", "database: {name: research}")
    assert problems(root, demo) == [
        f"config/profiles/demo.yaml: database.name: {IN_DEMO}"
    ]


@pytest.mark.parametrize("profile", ["dev", "test", "prod"])
def test_other_profiles_refuse_a_demo_name_from_every_source(
    root: Path, profile: str
) -> None:
    chosen = {"AIR_PROFILE": profile}
    profile_file = f"config/profiles/{profile}.yaml"
    # So that the default file sets the name
    write(root, profile_file, "")
    default = (root / "config/database.yaml").read_text(encoding="utf-8")
    sources = [
        (
            "config/database.yaml",
            default.replace("\nname: research\n", "\nname: research_demo\n"),
            "name",
        ),
        (profile_file, "database: {name: research_demo}", "database.name"),
    ]
    if profile != "test":  # it ignores config/local/
        sources.append(("config/local/database.yaml", "name: a_demo", "name"))
    for path, text, place in sources:
        file = root / path
        original = file.read_text(encoding="utf-8") if file.exists() else ""
        assert text != original
        write(root, path, text)
        assert problems(root, chosen) == [f"{path}: {place}: {OUTSIDE_DEMO}"]
        write(root, path, original)

    write(root, ".env", f"{DATABASE_NAME}=research_demo")
    assert problems(root, chosen) == [f"{DATABASE_NAME} (.env): {OUTSIDE_DEMO}"]

    environ = {**chosen, DATABASE_NAME: "a_demo"}
    assert problems(root, environ) == [f"{DATABASE_NAME}: {OUTSIDE_DEMO}"]


def test_name_alone_is_checked_without_a_profile(
    documented: dict[str, dict[str, Any]],
) -> None:
    documented["database"]["name"] = "research_demo"

    Settings.model_validate(documented)


def test_two_accounts_of_one_broker_fail_naming_the_setting(root: Path) -> None:
    """Spec 018, REQ-002: one account per installation."""
    accounts = (
        "accounts: [{id: depot-9182736455, broker: nordnet, type: regular, label: a},"
        " {id: pension, broker: nordnet, type: pension, label: b}]"
    )
    write(root, "config/local/portfolio.yaml", accounts)

    assert problems(root) == [
        "config/local/portfolio.yaml: accounts: must have exactly one account"
    ]


# Instrument overrides (spec 010, User Story 3)

OVERRIDES = "config/local/instrument_overrides.yaml"
PLANTED_OVERRIDE = "Plantedname Qx"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "instruments: [{match: {name: Plantedname Qx}, isin: US0000000010,"
            " other: 1}]",
            f"{OVERRIDES}: instruments.0: contains an unknown setting",
        ),
        (
            "instruments: [{match: {name: Plantedname Qx}, isin: US0000000011}]",
            f"{OVERRIDES}: instruments.0.isin: must be an ISIN with a valid check digit",
        ),
        (
            "instruments: [{match: {name: Plantedname Qx}, exchange: Xnas}]",
            f"{OVERRIDES}: instruments.0.exchange: must be four capital letters or "
            "digits",
        ),
        (
            "instruments: [{match: {name: Plantedname Qx}, type: bond}]",
            f"{OVERRIDES}: instruments.0.type: Input should be 'stock' or 'etf'",
        ),
        (
            "instruments: [{match: {name: Plantedname Qx}, type: stock,"
            " etf_kind: broad}]",
            f"{OVERRIDES}: instruments.0.etf_kind: must not be set with type stock",
        ),
        (
            "instruments: [{match: {name: Plantedname Qx}}]",
            f"{OVERRIDES}: instruments.0: must set at least one of isin, exchange, "
            "currency, type, etf_kind, sector, country, tags and symbols",
        ),
        (
            "instruments: [{match: {name: Plantedname Qx}, currency: usd}]",
            f"{OVERRIDES}: instruments.0.currency: must be three capital letters",
        ),
        (
            "instruments: [{match: {}, sector: Energy}]",
            f"{OVERRIDES}: instruments.0.match: must have exactly one of name, "
            "ticker and isin",
        ),
        (
            "instruments: [{match: {name: Plantedname Qx, ticker: PQX}, sector: E}]",
            f"{OVERRIDES}: instruments.0.match: must have exactly one of name, "
            "ticker and isin",
        ),
        (
            "instruments: [{match: {name: Plantedname Qx}, sector: E},"
            " {match: {name: plantedname  qx}, sector: F}]",
            f"{OVERRIDES}: instruments: must not repeat a match",
        ),
    ],
)
def test_invalid_overrides_name_the_file_and_the_key(
    root: Path, text: str, expected: str
) -> None:
    write(root, OVERRIDES, text)

    found = problems(root)

    assert found == [expected]
    assert PLANTED_OVERRIDE not in "\n".join(found)
    assert "US0000000010" not in "\n".join(found)
    assert "PQX" not in "\n".join(found)


def test_an_unknown_name_in_overrides_and_markets_is_not_shown(root: Path) -> None:
    write(root, OVERRIDES, "NOVO_B: 1\ninstruments: [{match: {NOVO_B: 1}, sector: E}]")
    write(root, "config/local/markets.yaml", "NOVO_C: 1")

    found = problems(root)

    assert sorted(found) == sorted(
        [
            f"{OVERRIDES}: contains an unknown setting",
            f"{OVERRIDES}: instruments.0.match: contains an unknown setting",
            "config/local/markets.yaml: contains an unknown setting",
        ]
    )
    assert "NOVO" not in "\n".join(found)


@pytest.mark.parametrize("profile", ["test", "demo"])
def test_local_overrides_are_ignored_in_the_test_and_demo_profiles(
    root: Path, profile: str
) -> None:
    write(root, OVERRIDES, "instruments: [{match: {name: Plantedname Qx}, bad: 1}]")

    settings = load(Settings, root, {"AIR_PROFILE": profile}).settings

    # The demo profile file has entries of its own: the planted one was not read
    assert all(
        e.match.name != "Plantedname Qx"
        for e in settings.instrument_overrides.instruments
    )


@pytest.mark.parametrize("profile", ["dev", "prod"])
def test_local_overrides_are_read_in_the_dev_and_prod_profiles(
    root: Path, profile: str
) -> None:
    write(
        root,
        OVERRIDES,
        "instruments: [{match: {name: Synthetic Tech Inc}, isin: US0000000010,"
        " exchange: XNAS}]",
    )

    settings = load(Settings, root, {"AIR_PROFILE": profile}).settings

    (override,) = settings.instrument_overrides.instruments
    assert override.match.name == "Synthetic Tech Inc"
    assert (override.isin, override.exchange) == ("US0000000010", "XNAS")


PROFILE_FILE = "config/profiles/{}.yaml"
ENTRY = "{match: {name: Synthetic Tech Inc}, sector: E}"


def edit(root: Path, path: str) -> None:
    """Put one override in the file, as that kind of file is written."""
    if path.startswith("config/profiles/"):
        name = Path(path).stem  # the profile's own database name stays
        write(
            root,
            path,
            f"database: {{name: research_{name}}}\n"
            f"instrument_overrides: {{instruments: [{ENTRY}]}}",
        )
    else:
        write(root, path, f"instruments: [{ENTRY}]")


@pytest.mark.parametrize(
    ("profile", "expected"),
    [
        ("dev", "config/local/instrument_overrides.yaml"),
        ("prod", "config/local/instrument_overrides.yaml"),
        ("demo", "config/profiles/demo.yaml"),
        ("test", "config/instrument_overrides.yaml"),
    ],
)
def test_the_area_file_to_edit_is_the_one_that_supplies_the_area(
    root: Path, profile: Any, expected: str
) -> None:
    # The shipped demo profile file sets the overrides; the other profiles' do not
    path = area_file("instrument_overrides", profile, root)

    assert path == expected
    edit(root, path)
    settings = load(Settings, root, {"AIR_PROFILE": profile}).settings
    (override,) = settings.instrument_overrides.instruments
    assert override.match.name == "Synthetic Tech Inc"


@pytest.mark.parametrize("profile", ["dev", "prod", "demo", "test"])
def test_the_area_file_follows_the_profile_file_that_sets_the_area(
    root: Path, profile: Any
) -> None:
    profile_file = PROFILE_FILE.format(profile)
    write(root, profile_file, "instrument_overrides: {instruments: []}")
    write(root, "config/instrument_overrides.yaml", "instruments: []")

    path = area_file("instrument_overrides", profile, root)

    # The local file comes after the profile's, so under dev and prod it supplies
    local = profile in ("dev", "prod")
    assert path == (OVERRIDES if local else profile_file)
    edit(root, path)
    (override,) = load(
        Settings, root, {"AIR_PROFILE": profile}
    ).settings.instrument_overrides.instruments
    assert override.match.name == "Synthetic Tech Inc"


def test_the_area_file_is_the_shipped_one_when_the_profile_file_sets_other_areas(
    root: Path,
) -> None:
    write(root, "config/profiles/demo.yaml", "database: {name: research_demo}")

    assert area_file("instrument_overrides", "demo", root) == (
        "config/instrument_overrides.yaml"
    )


def test_a_profile_file_replaces_the_list_of_overrides(root: Path) -> None:
    write(root, OVERRIDES, "instruments: [{match: {name: A}, sector: E}]")
    write(
        root,
        "config/profiles/dev.yaml",
        "instrument_overrides: {instruments: [{match: {name: B}, sector: F}]}",
    )

    settings = load(Settings, root, {}).settings

    (override,) = settings.instrument_overrides.instruments
    assert override.match.name == "A"  # the local file comes after the profile's


def test_the_overrides_count_in_the_settings_hash(root: Path) -> None:
    before = settings_hash(load(Settings, root, {}).settings)
    write(root, OVERRIDES, "instruments: [{match: {name: A}, sector: E}]")

    after = settings_hash(load(Settings, root, {}).settings)

    assert before != after


def test_the_overrides_are_in_the_shipped_defaults(root: Path) -> None:
    text = (root / "config/instrument_overrides.yaml").read_text(encoding="utf-8")

    assert parse_yaml(text) == {"instruments": []}
    assert "config/local/instrument_overrides.yaml" in text


# Benchmarks, reference fields and types across areas (spec 010, User Story 4)

MARKETS = "config/local/markets.yaml"
WATCHLIST = "config/local/watchlist.yaml"
PLANTED_BENCHMARK = "Plantedbench Qx"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (  # the old form, as text
            "benchmark_per_market: {XCSE: Plantedbench Qx, XNYS: null, XNAS: null}",
            f"{MARKETS}: benchmark_per_market: each entry must be a map with at "
            "least one entry, or null",
        ),
        (
            "benchmark_per_market: {XCSE: {name: Plantedbench Qx}, XNYS: null,"
            " XNAS: null}",
            f"{MARKETS}: benchmark_per_market: contains an incomplete entry",
        ),
        (
            "benchmark_per_market: {XCSE: {name: Plantedbench Qx, isin: DK0000000036,"
            " exchange: XCSE, currency: DKK}, XNYS: null, XNAS: null}",
            f"{MARKETS}: benchmark_per_market: each isin must be an ISIN with a "
            "valid check digit",
        ),
        (
            "benchmark_per_market: {XCSE: {name: Plantedbench Qx, isin: DK0000000035,"
            " exchange: XCSE, currency: DKK, other: 1}, XNYS: null, XNAS: null}",
            f"{MARKETS}: benchmark_per_market: contains an unknown setting",
        ),
    ],
)
def test_an_invalid_benchmark_names_the_setting_and_never_the_entry(
    root: Path, text: str, expected: str
) -> None:
    write(root, MARKETS, text)

    found = problems(root)

    assert found == [expected]
    assert PLANTED_BENCHMARK not in "\n".join(found)
    assert "DK0000000035" not in "\n".join(found)


def test_a_type_outside_instrument_types_names_both_settings(root: Path) -> None:
    write(root, MARKETS, "instrument_types: [etf]")
    write(
        root,
        WATCHLIST,
        "instruments: [{name: Plantedname Qx, isin: DK0000000019, exchange: XCSE,"
        " currency: DKK, tags: [], type: stock}]",
    )
    write(
        root,
        OVERRIDES,
        "instruments: [{match: {name: Plantedname Qx}, type: stock}]",
    )

    found = problems(root)

    assert found == [
        f"{WATCHLIST}: instruments.0.type: must be one of markets.instrument_types "
        f"({MARKETS})",
        f"{OVERRIDES}: instruments.0.type: must be one of markets.instrument_types "
        f"({MARKETS})",
    ]
    assert "Plantedname" not in "\n".join(found)


def test_the_type_of_a_benchmark_is_checked_against_the_list_too(root: Path) -> None:
    write(
        root,
        MARKETS,
        "instrument_types: [etf]\nbenchmark_per_market: {XCSE: {name: Plantedbench Qx,"
        " isin: DK0000000035, exchange: XCSE, currency: DKK, type: stock},"
        " XNYS: null, XNAS: null}",
    )

    found = problems(root)

    assert found == [
        f"{MARKETS}: benchmark_per_market.XCSE.type: must be one of "
        f"markets.instrument_types ({MARKETS})"
    ]
    assert PLANTED_BENCHMARK not in found[0]


def test_a_reserved_tag_in_the_watchlist_names_the_file_and_the_key(
    root: Path,
) -> None:
    write(
        root,
        WATCHLIST,
        "instruments: [{name: Plantedname Qx, isin: DK0000000019, exchange: XCSE,"
        " currency: DKK, tags: [stock]}]",
    )

    assert problems(root) == [
        f"{WATCHLIST}: instruments.0.tags: must not use the names stock, broad_etf "
        "or narrow_etf"
    ]


def test_a_sleeve_rule_key_with_a_wrong_check_digit_is_not_shown(root: Path) -> None:
    write(root, "config/local/portfolio.yaml", "sleeve_rules: {US0000000011: core}")

    # A map belongs to the first file that has it
    assert problems(root) == [
        "config/portfolio.yaml: sleeve_rules: must not hold a key that looks "
        "like an ISIN with a wrong check digit"
    ]


def test_the_shipped_defaults_keep_null_benchmarks_and_explain_the_form(
    root: Path,
) -> None:
    markets = (root / "config/markets.yaml").read_text(encoding="utf-8")
    watchlist = (root / "config/watchlist.yaml").read_text(encoding="utf-8")

    values = parse_yaml(markets)
    assert isinstance(values, dict)
    assert values["benchmark_per_market"] == {
        "XCSE": None,
        "XNAS": None,
    }
    assert values["research_markets"] == ["XCSE", "XNAS"]
    assert values["tracked_only_markets"] == ["XETR"]
    assert "name, isin, exchange and currency" in markets
    for text in (markets, watchlist):
        assert "type, etf_kind, sector" in text


def test_the_demo_profile_file_holds_the_synthetic_overrides(root: Path) -> None:
    text = (root / "config/profiles/demo.yaml").read_text(encoding="utf-8")

    entries = parse_yaml(text)["instrument_overrides"]["instruments"]

    matched = [e["match"].get("isin") or e["match"]["name"] for e in entries]
    assert matched == [
        "DK0000000118",
        "DK0000000126",
        "US0000000119",
        "IE0000000111",
        "DK0000000134",
        "DK0000000142",
        "DK0000000159",
        "DK0000000167",
        "DK0000000175",
        "DK0000000183",
        "US0000000036",
        "LU0000000041",
        "Synthetic Motors Inc",
    ]


# Lookup links (spec 011, User Story 3)

BROKERS = "config/local/brokers.yaml"


def test_the_shipped_defaults_hold_the_five_lookup_links(root: Path) -> None:
    links = load(Settings, root, {}).settings.brokers.lookup_links

    assert [link.label for link in links] == [
        "Nasdaq-listed US symbols (no ISINs)",
        "Other US-listed symbols (no ISINs)",
        "ESMA register of instruments (ISINs, EU and Denmark)",
        "Nasdaq Nordic shares",
        "Xetra instrument lists",
    ]
    assert all(link.url.startswith("https://") for link in links)
    assert "lookup_links" in (root / "config/brokers.yaml").read_text(encoding="utf-8")


def test_a_local_list_of_links_replaces_the_shipped_one(root: Path) -> None:
    write(
        root,
        BROKERS,
        "lookup_links: [{label: Mine, url: 'https://example.com/isin'}]",
    )

    links = load(Settings, root, {}).settings.brokers.lookup_links

    assert [(link.label, link.url) for link in links] == [
        ("Mine", "https://example.com/isin")
    ]


def test_an_empty_local_list_shows_no_links(root: Path) -> None:
    write(root, BROKERS, "lookup_links: []")

    assert load(Settings, root, {}).settings.brokers.lookup_links == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "lookup_links: [{label: A, url: 'https://a.example'},"
            " {label: B, url: 'http://b.example'}]",
            f"{BROKERS}: lookup_links.1.url: must be an absolute https address",
        ),
        (
            "lookup_links: [{label: '', url: 'https://a.example'}]",
            f"{BROKERS}: lookup_links.0.label: must be 1 to 80 characters of plain text",
        ),
        (
            "lookup_links: [{label: A, url: '/relative'}]",
            f"{BROKERS}: lookup_links.0.url: must be an absolute https address",
        ),
        (
            "lookup_links: [{label: A, url: 'https://a.example', note: x}]",
            f"{BROKERS}: lookup_links.0: contains an unknown setting",
        ),
        (
            "lookup_links: ["
            + ", ".join("{label: A, url: 'https://a.example'}" for _ in range(21))
            + "]",
            f"{BROKERS}: lookup_links: must have at most 20 entries",
        ),
    ],
)
def test_an_invalid_link_names_the_file_and_the_key(
    root: Path, text: str, expected: str
) -> None:
    write(root, BROKERS, text)

    assert problems(root) == [expected]


# Spec 012: symbols on overrides, routing and the FX calendar


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "instruments: [{match: {name: Plantedname Qx}, symbols: {finnhub: SYN}}]",
            f"{OVERRIDES}: instruments.0.symbols: contains an invalid name",
        ),
        (
            "instruments: [{match: {name: Plantedname Qx}, symbols: {eodhd: ''}}]",
            f"{OVERRIDES}: instruments.0.symbols: each entry must be 1 to 40 letters, "
            "digits or . - _ : /",
        ),
        (
            "instruments: [{match: {name: Plantedname Qx}, symbols: {}}]",
            f"{OVERRIDES}: instruments.0.symbols: must have at least one entry",
        ),
    ],
)
def test_bad_symbols_name_the_file_and_key_but_not_the_entry(
    root: Path, text: str, expected: str
) -> None:
    write(root, OVERRIDES, text)

    assert problems(root) == [expected]


def test_symbols_alone_are_a_valid_override(root: Path) -> None:
    write(
        root,
        OVERRIDES,
        "instruments: [{match: {isin: DK0000000001}, symbols: {eodhd: SYN.CO}}]",
    )

    loaded = load(Settings, root, {})

    (entry,) = loaded.settings.instrument_overrides.instruments
    assert entry.symbols == {"eodhd": "SYN.CO"}


def test_a_routing_list_with_an_unknown_provider_names_the_setting_and_the_market(
    root: Path,
) -> None:
    write(root, "config/local/providers.yaml", "prices: {routing: {XCSE: [private]}}")

    (problem,) = problems(root)

    assert problem == (
        "config/local/providers.yaml: prices.routing: each XCSE must list only "
        "twelvedata, eodhd, massive, holdings_export"
    )
    assert "private" not in problem


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("eodhd", "must be a list such as [eodhd], not a single name"),
        ("[]", "must have at least one entry"),
        ("[massive, massive]", "must not repeat a provider"),
        (
            "[holdings_export, massive]",
            "must have holdings_export only as its last entry",
        ),
    ],
)
def test_a_routing_list_that_breaks_a_rule_names_the_setting_and_the_market(
    root: Path, value: str, reason: str
) -> None:
    write(
        root, "config/local/providers.yaml", f"prices: {{routing: {{XNYS: {value}}}}}"
    )

    assert problems(root) == [
        f"config/local/providers.yaml: prices.routing: each XNYS {reason}"
    ]


def test_the_old_routing_form_from_an_environment_variable_is_refused(
    root: Path,
) -> None:
    environ = {"AIR_PROVIDERS__PRICES": "{routing: {XNYS: eodhd}}"}

    (problem,) = problems(root, environ)

    assert "routing: each XNYS must be a list such as [eodhd]" in problem


def test_the_default_routing_sends_us_markets_to_massive_and_copenhagen_to_eodhd(
    root: Path,
) -> None:
    prices = load(Settings, root, {}).settings.providers.prices

    assert prices.routing["XCSE"] == ["eodhd"]
    assert prices.routing["XETR"] == ["eodhd"]
    assert prices.routing["XSTO"] == ["eodhd"]
    assert {prices.routing[m][0] for m in ("XNYS", "XNAS", "ARCX", "XASE")} == {
        "massive"
    }
    assert prices.routing["fallback"] == ["holdings_export"]
    assert prices.max_wait_seconds == 300
    assert prices.split_list_max_age_days == 1


def test_the_fx_calendar_comes_from_the_shipped_file(root: Path) -> None:
    assert load(Settings, root, {}).settings.providers.fx_calendar == "ECB"


# Cost allocations (spec 015, research R13)

ALLOCATIONS = "config/local/cost_allocations.yaml"
ALLOCATION_ENTRY = (
    "{isin: DK0000000035, original_isin: DK0000000019, date: 2026-04-20,"
    " cost_fraction: 0.10}"
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "entries: [{isin: DK0000000035, original_isin: DK0000000019,"
            " date: 2026-04-20, cost_fraction: 1.5}]",
            f"{ALLOCATIONS}: entries.0.cost_fraction: must be a number above 0 and "
            "below 1",
        ),
        (
            "entries: [{isin: DK0000000035, original_isin: DK0000000019,"
            " date: 2026-04-20, cost_fraction: 0}]",
            f"{ALLOCATIONS}: entries.0.cost_fraction: must be a number above 0 and "
            "below 1",
        ),
        (
            "entries: [{isin: DK0000000036, original_isin: DK0000000019,"
            " date: 2026-04-20, cost_fraction: 0.1}]",
            f"{ALLOCATIONS}: entries.0.isin: must be an ISIN with a valid check digit",
        ),
        (
            "entries: [{isin: DK0000000035, original_isin: DK0000000035,"
            " date: 2026-04-20, cost_fraction: 0.1}]",
            f"{ALLOCATIONS}: entries.0.original_isin: must differ from isin",
        ),
        (
            "entries: [{isin: DK0000000035, original_isin: DK0000000019,"
            " date: 2026-31-04, cost_fraction: 0.1}]",
            f"{ALLOCATIONS}: entries.0.date: must be a date as YYYY-MM-DD",
        ),
        (
            "entries: [{isin: DK0000000035, original_isin: DK0000000019,"
            " date: 2026-04-20, cost_fraction: 0.1, other: 1}]",
            f"{ALLOCATIONS}: entries.0: contains an unknown setting",
        ),
        (
            f"entries: [{ALLOCATION_ENTRY}, {ALLOCATION_ENTRY}]",
            f"{ALLOCATIONS}: entries: must not repeat an event",
        ),
    ],
)
def test_cost_allocations_errors_name_the_file_and_the_key(
    root: Path, text: str, expected: str
) -> None:
    write(root, ALLOCATIONS, text)

    messages = problems(root)

    assert expected in messages
    for line in messages:
        for value in ("DK0000000035", "DK0000000019", "2026-04-20", "0.10"):
            assert value not in line


def test_cost_allocations_an_unknown_area_name_is_not_shown(root: Path) -> None:
    write(root, ALLOCATIONS, "entries: []\nPlantedname: 1")

    (message,) = problems(root)

    assert "Plantedname" not in message
    assert message.startswith(f"{ALLOCATIONS}:")


def test_cost_allocations_the_shipped_file_loads_empty(root: Path) -> None:
    text = (root / "config/cost_allocations.yaml").read_text(encoding="utf-8")

    assert parse_yaml(text) == {"entries": []}
    assert "config/local/cost_allocations.yaml" in text
    assert load(Settings, root, {}).settings.cost_allocations.entries == []


@pytest.mark.parametrize(
    ("profile", "expected"),
    [
        ("dev", ALLOCATIONS),
        ("prod", ALLOCATIONS),
        ("test", "config/cost_allocations.yaml"),
        ("demo", "config/cost_allocations.yaml"),  # the demo profile sets no entries
    ],
)
def test_cost_allocations_file_to_edit_follows_the_profile(
    root: Path, profile: Any, expected: str
) -> None:
    assert area_file("cost_allocations", profile, root) == expected


@pytest.mark.parametrize("profile", ["dev", "prod"])
def test_cost_allocations_come_from_the_local_file_under_dev_and_prod(
    root: Path, profile: Any
) -> None:
    write(root, ALLOCATIONS, f"entries: [{ALLOCATION_ENTRY}]")

    settings = load(Settings, root, {"AIR_PROFILE": profile}).settings

    (entry,) = settings.cost_allocations.entries
    assert entry.isin == "DK0000000035"
    assert entry.cost_fraction == Decimal("0.10")


def test_cost_allocations_local_file_is_not_read_under_test(root: Path) -> None:
    write(root, ALLOCATIONS, f"entries: [{ALLOCATION_ENTRY}]")

    settings = load(Settings, root, {"AIR_PROFILE": "test"}).settings

    assert settings.cost_allocations.entries == []


def test_cost_allocations_count_in_the_loaded_settings_hash(root: Path) -> None:
    before = settings_hash(load(Settings, root, {}).settings)
    write(root, ALLOCATIONS, f"entries: [{ALLOCATION_ENTRY}]")

    after = settings_hash(load(Settings, root, {}).settings)

    assert before != after


def test_the_shipped_evidence_file_turns_both_feed_adapters_off(root: Path) -> None:
    # Spec 025, REQ-020 and REQ-021: off until the terms check, and the two limits
    evidence = load(Settings, root, {}).settings.evidence

    assert evidence.enabled_providers == []
    assert evidence.feed_max_response_bytes == 1048576
    assert evidence.feed_title_limit_chars == 300


@pytest.mark.parametrize(
    ("written", "message"),
    [
        ("enabled_providers: [other]", "enabled_providers"),
        ("enabled_providers: [finnhub, finnhub]", "enabled_providers"),
        ("feed_max_response_bytes: 0", "feed_max_response_bytes"),
        ("feed_title_limit_chars: -1", "feed_title_limit_chars"),
    ],
)
def test_a_bad_evidence_feed_setting_is_refused_by_name(
    root: Path, written: str, message: str
) -> None:
    path = root / "config/evidence.yaml"
    key = written.split(":")[0]
    lines = [
        written if line.startswith(f"{key}:") else line
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(SettingsError) as error:
        load(Settings, root, {})

    assert f"evidence.{message}" in str(error.value) or message in str(error.value)


def test_the_shipped_research_tools_file_holds_the_documented_limits(
    root: Path,
) -> None:
    # Spec 026, contracts/settings.md
    limits = load(Settings, root, {}).settings.research_tools

    assert limits.max_price_bars == 120
    assert limits.max_documents == 10
    assert limits.max_fundamental_periods == 8
    assert limits.max_document_chars == 4000
    assert limits.default_period_days == 30
    assert limits.max_period_days == 90


@pytest.mark.parametrize(
    ("key", "written"),
    [
        ("max_price_bars", "max_price_bars: 0"),
        ("max_documents", "max_documents: -1"),
        ("max_fundamental_periods", "max_fundamental_periods: 0"),
        ("max_document_chars", "max_document_chars: 0"),
        ("max_period_days", "max_period_days: 0"),
        ("default_period_days", "default_period_days: 91"),
    ],
)
def test_a_bad_research_tools_setting_is_refused_by_name(
    root: Path, key: str, written: str
) -> None:
    path = root / "config/research_tools.yaml"
    lines = [
        written if line.startswith(f"{key}:") else line
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(SettingsError) as error:
        load(Settings, root, {})

    assert f"research_tools.{key}" in str(error.value) or key in str(error.value)
