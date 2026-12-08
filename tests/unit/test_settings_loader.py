import json
import shutil
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

import pytest
from pydantic import Field, SecretStr

from agentic_investment_research.application.settings import (
    Settings,
    SettingsError,
    SettingsModel,
    settings_hash,
)
from agentic_investment_research.infrastructure.settings.loader import load
from agentic_investment_research.infrastructure.settings.yaml_values import (
    EMPTY,
    YamlError,
    parse_yaml,
)

LONG_DECIMAL = "0.123456789012345678901234567891"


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
    assert repr(loaded.settings.model_dump()) == repr(documented)


def write(root: Path, path: str, text: str, encoding: str = "utf-8") -> None:
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding=encoding)


def test_profile_and_local_files_override_in_order(
    root: Path, documented: dict[str, dict[str, Any]]
) -> None:
    def weight_and_others() -> tuple[Decimal, dict[str, Any]]:
        values = load(Settings, root, {}).settings.model_dump()
        return values["policy"].pop("max_single_stock_weight"), values

    del documented["policy"]["max_single_stock_weight"]
    assert weight_and_others() == (Decimal("0.07"), documented)

    write(root, "config/profiles/dev.yaml", "policy: {max_single_stock_weight: 0.06}")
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

    assert load(Settings, root, {}).settings.model_dump() == documented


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
    assert load(Settings, root, {}).settings.model_dump() == documented

    documented["policy"]["max_single_stock_weight"] = Decimal("0.03")
    settings = load(Settings, root, {WEIGHT: "0.03"}).settings
    assert settings.model_dump() == documented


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

    assert load(Settings, root, environ).settings.model_dump() == documented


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
            f"policy: {{max_critic_rounds: {number}}}",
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


@pytest.mark.parametrize(
    "name", ["AIR_POLICY__MAX_SINGLE_STOCK_WIEGHT", "AIR_PROFIL", "AIR_POLICY"]
)
def test_unknown_variable(root: Path, name: str) -> None:
    assert problems(root, {name: "private"}) == [f"{name}: unknown setting"]

    write(root, ".env", f"{name}=private")
    assert problems(root) == [f"{name} (.env): unknown setting"]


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
        "AIR_OTHER: unknown setting",
        f"{WEIGHT}: not valid YAML",
        "config/local/budget.yaml: line 1: not valid YAML",
        "config/local/polcy.yaml: unknown settings file",
        "config/policy.yaml: missing file",
    ]


RANGE = "must be a number from 0 to 1"


@pytest.mark.parametrize(
    ("path", "text", "key"),
    [
        ("config/local/policy.yaml", "wieght: private", "wieght"),
        ("config/profiles/dev.yaml", "policy: {wieght: {a: private}}", "policy.wieght"),
        ("config/profiles/dev.yaml", "polcy: {limit_scope: private}", "polcy"),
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


def test_every_removed_default_is_reported(
    root: Path, documented: dict[str, dict[str, Any]]
) -> None:
    removed = 0
    for area, settings in documented.items():
        path = f"config/{area}.yaml"
        original = (root / path).read_text(encoding="utf-8")
        for key in settings:
            values = parse_yaml(original)
            assert isinstance(values, dict)
            del values[key]
            # JSON is YAML too, and `float` keeps these short numbers as written
            write(root, path, json.dumps(values, default=float))
            assert problems(root) == [f"{path}: {key}: missing"]
            removed += 1
        write(root, path, original)
    assert removed == 21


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
        "AIR_OTHER: unknown setting",
        f"config/local/policy.yaml: max_single_stock_weight: {RANGE}",
    ]


def test_hash_does_not_depend_on_the_source_or_profile(root: Path) -> None:
    hashes = {
        settings_hash(load(Settings, root, {"AIR_PROFILE": profile}).settings)
        for profile in ("dev", "test", "demo", "prod")
    }
    assert len(hashes) == 1

    changed = {settings_hash(load(Settings, root, {WEIGHT: "0.050"}).settings)}
    write(root, "config/profiles/prod.yaml", "policy: {max_single_stock_weight: 0.05}")
    changed.add(settings_hash(load(Settings, root, {"AIR_PROFILE": "prod"}).settings))
    write(root, "config/local/policy.yaml", "max_single_stock_weight: 0.0500")
    changed.add(settings_hash(load(Settings, root, {}).settings))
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
        "accounts": "[]",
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
