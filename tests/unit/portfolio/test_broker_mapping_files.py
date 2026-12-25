"""Finding and validating the enabled mappings at start-up (User Stories 2 and 4)."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from agentic_investment_research.application.settings.settings import (
    LoadedMapping,
    Profile,
    SettingsError,
)
from agentic_investment_research.application.settings.settings_models import (
    BrokersSettings,
    Settings,
)
from agentic_investment_research.infrastructure.brokers.mapping_files import (
    load_mappings,
)
from agentic_investment_research.infrastructure.settings.loader import load
from tests.paths import TESTS
from tests.support.brokers import REMOVE, Values, changed, nordnet

SHIPPED = "config/brokers/nordnet.yaml"
# A header that the mapping planted below names, which no message may show
PLANTED = "Plantedheader Qx"


@pytest.fixture(autouse=True)
def configured_root(valid_settings_files: Path) -> Path:
    return valid_settings_files


def brokers(root: Path, *enabled: str) -> BrokersSettings:
    settings = load(Settings, root, {}).settings.brokers
    return settings.model_copy(update={"enabled": list(enabled) or ["nordnet"]})


def write(root: Path, path: str, text: str) -> None:
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


def dump(values: Values) -> str:
    return yaml.safe_dump(values, allow_unicode=True, sort_keys=False)


def problems(
    root: Path, settings: BrokersSettings | None = None, profile: Profile = "dev"
) -> list[str]:
    with pytest.raises(SettingsError) as error:
        load_mappings(root, settings or brokers(root), profile)
    first, *lines = str(error.value).splitlines()
    assert first == "Invalid settings:"
    return [line.removeprefix("- ") for line in lines]


def header_values() -> set[str]:
    """Every header name and pattern in the mapping, which no message may show."""
    found: set[str] = {PLANTED}

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, str) and not value.islower():
            found.add(value)

    for section in ("holdings", "transactions"):
        for key in ("detect", "columns", "cancellation", "sensitive"):
            walk(nordnet()[section].get(key))
    return found


def test_shipped_mapping_loads(root: Path) -> None:
    (loaded,) = load_mappings(root, brokers(root), "dev")

    assert isinstance(loaded, LoadedMapping)
    assert (loaded.broker, loaded.source) == ("nordnet", SHIPPED)
    assert loaded.mapping.version == 3
    assert loaded.mapping.transactions is not None


def test_shipped_file_is_the_contract_mapping(root: Path) -> None:
    from agentic_investment_research.infrastructure.settings.yaml_values import (
        parse_yaml,
    )

    assert parse_yaml((root / SHIPPED).read_text(encoding="utf-8")) == nordnet()


PLANTED_COLUMN = {"position": 31, "header": PLANTED}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (REMOVE, "markets: missing"),
        ({}, "markets: must have at least 1 entries"),
        (
            {PLANTED: "not a mic"},
            "markets: contains an entry that must be four capital letters or digits",
        ),
        (
            {PLANTED: "XCSE", PLANTED.upper() + " ": "XNAS"},
            "markets: must not hold two market texts that differ only in case or "
            "spaces",
        ),
    ],
)
def test_markets_mistake_names_the_file_and_the_key(
    root: Path, value: object, expected: str
) -> None:
    write(root, SHIPPED, dump(changed(nordnet(), "markets", value)))

    found = problems(root)

    assert found == [f"{SHIPPED}: {expected}"]
    assert PLANTED not in "\n".join(found)
    assert PLANTED.upper() not in "\n".join(found)


def test_every_mapping_in_the_repository_has_markets_of_mics(root: Path) -> None:
    (loaded,) = load_mappings(root, brokers(root), "dev")

    assert loaded.mapping.markets
    assert set(loaded.mapping.markets.values()) == {"XNAS", "XCSE", "XETR", "XASE"}


@pytest.mark.parametrize(
    ("path", "value", "expected"),
    [
        ("transactions.colums", {}, "transactions.colums: unknown key"),
        ("broker", "other", "broker: must equal the file name"),
        ("version", 0, "version: must be a whole number, 1 or more"),
        ("version", "1", "version: must be a whole number, 1 or more"),
        (
            "transactions.columns.trade_date",
            REMOVE,
            "transactions.columns: must bind trade_date",
        ),
        (
            "transactions.columns.foo",
            PLANTED,
            "transactions.columns: must contain only canonical fields of transactions",
        ),
        (
            "transactions.currency_of.fees",
            REMOVE,
            "transactions.currency_of: must give the currency of fees",
        ),
        (
            "transactions.currency_of.amount",
            "price_currency",
            "transactions.currency_of.amount: must name a currency field that is bound "
            "in columns",
        ),
        (
            "transactions.types.Købt",
            "purchase",
            "transactions.types.Købt: must be buy, sell, dividend, interest, fee, "
            "tax_withheld, deposit, withdrawal, transfer_in, transfer_out, split, "
            "corporate_action or unclassified",
        ),
        (
            "transactions.types.Købt",
            "unclassified",
            "transactions.types.Købt: must not be unclassified, which unlisted types "
            "become",
        ),
        (
            "transactions.types.KØBT",
            "buy",
            "transactions.types.KØBT: must not repeat another type in a different case",
        ),
        ("transactions.detect", {}, "transactions.detect.headers: missing"),
        (
            "holdings.detect.headers",
            ["Id", "Handelsdag"],
            f"holdings.detect.headers: must not be part of another signature "
            f"({SHIPPED}: transactions)",
        ),
        (
            "transactions.columns.fees",
            "Beløb",
            "transactions.columns.amount: must not bind the same column as fees",
        ),
        (
            "transactions.sensitive.drop",
            ["Saldo", "Kurs"],
            "transactions.sensitive.drop: must not list a column that the mapping "
            "reads",
        ),
        (
            "transactions.sensitive.hash",
            [],
            "transactions.sensitive.hash: must contain the column bound to account_ref",
        ),
        (
            "transactions.fx_direction",
            REMOVE,
            "transactions.fx_direction: must be set when fx_rate is bound",
        ),
        (
            "transactions.columns.broker_txn_id",
            REMOVE,
            "transactions.dedup: must be a fingerprint unless broker_txn_id is bound "
            "in columns",
        ),
        (
            "transactions.dedup",
            {"fingerprint": ["trade_date", "amount"]},
            "transactions.dedup.fingerprint: must include trade_date, type and amount",
        ),
        (
            "transactions.sensitive.hash",
            ["Depot", PLANTED],
            "transactions.sensitive.hash: must list only columns bound in columns",
        ),
        (
            "transactions.sensitive.drop",
            [PLANTED_COLUMN, "Notanummer"],
            "transactions.sensitive.drop: must not list a column that the mapping "
            "reads",
        ),
        (
            "transactions.detect.file_name",
            f"{PLANTED}/*.csv",
            "transactions.detect.file_name: must be a file name pattern with * and ?, "
            "without a folder",
        ),
    ],
)
def test_mistake_names_the_file_and_the_key(
    root: Path, path: str, value: object, expected: str
) -> None:
    write(root, SHIPPED, dump(changed(nordnet(), path, value)))

    found = problems(root)

    assert found == [f"{SHIPPED}: {expected}"]
    for name in header_values():
        assert name not in "\n".join(found)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("broker: nordnet\nbroker: other\n", "line 2: the same key appears twice"),
        ("broker: [nordnet\n", "line 2: not valid YAML"),
        ("broker: nordnet\nversion: !!int 1\n", "line 2: tags are not supported"),
        ("broker: nordnet\nversion: 1.5e+3\n", "line 2: numbers must be written"),
        ("- nordnet\n", "must be a map of mapping keys"),
        ("", "must be a map of mapping keys"),
    ],
)
def test_file_that_cannot_be_read(root: Path, text: str, expected: str) -> None:
    write(root, SHIPPED, text)

    (found,) = problems(root)

    assert found.startswith(f"{SHIPPED}: {expected}")


def test_empty_value_is_reported_once(root: Path) -> None:
    text = (root / SHIPPED).read_text(encoding="utf-8")
    write(
        root,
        SHIPPED,
        text.replace("  encoding: auto            # UTF-8", "  encoding:  # UTF-8"),
    )

    assert problems(root) == [f"{SHIPPED}: transactions.encoding: must have a value"]


def test_problems_in_two_mappings_are_listed_in_one_message(root: Path) -> None:
    write(root, SHIPPED, dump(changed(nordnet(), "version", 0)))
    other = changed(changed(nordnet(), "broker", "otherbroker"), "holdings", REMOVE)
    other = changed(
        other, "transactions.detect.headers", ["Synthetic A", "Synthetic B"]
    )
    write(
        root,
        "config/brokers/otherbroker.yaml",
        dump(changed(other, "transactions.encoding", "x")),
    )

    assert problems(root, brokers(root, "nordnet", "otherbroker")) == [
        f"{SHIPPED}: version: must be a whole number, 1 or more",
        "config/brokers/otherbroker.yaml: transactions.encoding: must be auto, utf-8 "
        "or utf-16",
    ]


@pytest.mark.parametrize(
    ("profile", "folders"),
    [
        ("dev", "config/brokers or config/local/brokers"),
        ("prod", "config/brokers or config/local/brokers"),
        ("demo", "config/brokers"),
        ("test", "config/brokers"),
    ],
)
def test_enabled_broker_without_a_mapping(
    root: Path, profile: Profile, folders: str
) -> None:
    (root / SHIPPED).unlink()

    assert problems(root, profile=profile) == [
        f"brokers.enabled: no mapping file for nordnet in {folders}"
    ]


def test_mapping_that_is_not_enabled_is_not_read(root: Path) -> None:
    write(root, "config/brokers/broken.yaml", "broker: [\n")
    write(root, "config/brokers/notes.txt", "anything")
    write(root, "config/brokers/old/nordnet.yaml", "broker: [\n")

    (loaded,) = load_mappings(root, brokers(root), "dev")

    assert loaded.source == SHIPPED


def test_yml_file_is_an_error(root: Path) -> None:
    write(root, "config/brokers/other.yml", "broker: other\n")

    assert problems(root) == [
        "config/brokers/other.yml: mapping files must end in .yaml"
    ]


def test_signature_equal_to_another_mapping_names_both_files(root: Path) -> None:
    other = changed(changed(nordnet(), "broker", "otherbroker"), "holdings", REMOVE)
    write(root, "config/brokers/otherbroker.yaml", dump(other))

    assert problems(root, brokers(root, "nordnet", "otherbroker")) == [
        f"{SHIPPED}: transactions.detect.headers: must not be part of another "
        "signature (config/brokers/otherbroker.yaml: transactions)",
        "config/brokers/otherbroker.yaml: transactions.detect.headers: must not be "
        f"part of another signature ({SHIPPED}: transactions)",
    ]


def test_mappings_folder_setting_is_used(root: Path) -> None:
    (root / "config/brokers").rename(root / "config/mappings")
    settings = brokers(root).model_copy(update={"mappings_folder": "config/mappings"})

    (loaded,) = load_mappings(root, settings, "dev")

    assert loaded.source == "config/mappings/nordnet.yaml"


# T021: mappings of the investor's own in config/local/brokers/

LOCAL = "config/local/brokers"
EXAMPLE = TESTS / "fixtures/synthetic/brokers/examplebroker"


def add_example(root: Path) -> None:
    (root / LOCAL).mkdir(parents=True, exist_ok=True)
    text = (EXAMPLE / "examplebroker.yaml").read_text(encoding="utf-8")
    write(root, f"{LOCAL}/examplebroker.yaml", text)


@pytest.mark.parametrize("profile", ["dev", "prod"])
def test_local_mapping_loads_under_dev_and_prod(root: Path, profile: Profile) -> None:
    add_example(root)

    loaded = load_mappings(root, brokers(root, "nordnet", "examplebroker"), profile)

    assert [(m.broker, m.source) for m in loaded] == [
        ("nordnet", SHIPPED),
        ("examplebroker", f"{LOCAL}/examplebroker.yaml"),
    ]


@pytest.mark.parametrize("profile", ["demo", "test"])
def test_local_folder_is_not_read_under_demo_and_test(
    root: Path, profile: Profile
) -> None:
    add_example(root)
    write(root, f"{LOCAL}/nordnet.yaml", "broker: [\n")
    write(root, f"{LOCAL}/other.yml", "")

    (loaded,) = load_mappings(root, brokers(root), profile)
    assert loaded.source == SHIPPED
    assert problems(root, brokers(root, "nordnet", "examplebroker"), profile) == [
        "brokers.enabled: no mapping file for examplebroker in config/brokers"
    ]


def test_local_mapping_replaces_the_shipped_one_whole(root: Path) -> None:
    write(root, f"{LOCAL}/nordnet.yaml", dump(nordnet()))

    (loaded,) = load_mappings(root, brokers(root), "dev")

    assert loaded.source == f"{LOCAL}/nordnet.yaml"

    # One key less is an error, so nothing comes from the shipped file
    write(
        root,
        f"{LOCAL}/nordnet.yaml",
        dump(changed(nordnet(), "transactions.encoding", REMOVE)),
    )
    assert problems(root) == [f"{LOCAL}/nordnet.yaml: transactions.encoding: missing"]


def test_yml_file_in_the_local_folder_is_an_error(root: Path) -> None:
    write(root, f"{LOCAL}/nordnet.yml", "")

    assert problems(root) == [f"{LOCAL}/nordnet.yml: mapping files must end in .yaml"]


def test_hash_changes_when_a_local_mapping_is_enabled(root: Path) -> None:
    from agentic_investment_research.application.settings.settings import settings_hash

    add_example(root)
    settings = load(Settings, root, {}).settings
    alone = load_mappings(root, brokers(root), "dev")
    both = load_mappings(root, brokers(root, "nordnet", "examplebroker"), "dev")
    # Not enabled, so it changes nothing
    write(root, f"{LOCAL}/unused.yaml", "broker: [\n")
    again = load_mappings(root, brokers(root), "dev")

    assert settings_hash(settings, alone) != settings_hash(settings, both)
    assert settings_hash(settings, alone) == settings_hash(settings, again)
