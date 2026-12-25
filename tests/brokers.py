"""Mappings as Python values, for unit tests that change one key at a time.

The base is the shipped Nordnet mapping as the contract gives it. All values are
synthetic.
"""

import copy
from pathlib import Path
from typing import Any

from agentic_investment_research.application.settings.broker_mapping import (
    BrokerMapping,
)
from agentic_investment_research.application.settings.settings import LoadedMapping
from agentic_investment_research.infrastructure.settings.yaml_values import parse_yaml

HASH_KEY = "synthetic-hash-key-for-tests-only-0001"

ROOT = Path(__file__).parents[1]
SAMPLES = ROOT / "tests/fixtures/synthetic/brokers"
MAPPING_FILES = {
    "nordnet": "config/brokers/nordnet.yaml",
    # Made up, so that it can never be enabled: only in the fixtures
    "examplebroker": "tests/fixtures/synthetic/brokers/examplebroker/examplebroker.yaml",
}

type Values = dict[str, Any]


def nordnet() -> Values:
    """The shipped Nordnet mapping, with synthetic-only test values."""
    return {
        "broker": "nordnet",
        "version": 3,
        "markets": {
            "Nasdaq": "XNAS",
            "Nasdaq Copenhagen A/S": "XCSE",
            "Xetra": "XETR",
            "American Stock Exchange": "XASE",
        },
        "reconciliation": {"accept_fee_excluded_cost": True},
        "holdings": {
            "detect": {
                "headers": [
                    "Navn",
                    "GAK/gns. kurs",
                    "Seneste kurs",
                    "Belåningsværdi DKK",
                    "Market",
                ]
            },
            "encoding": "auto",
            "separator": "\t",
            "decimal": ",",
            "thousands": ".",
            "date_format": "iso",
            "header_row": 1,
            "columns": {
                "name": "Navn",
                "currency": "Valuta",
                "quantity": "Antal",
                "avg_cost": "GAK/gns. kurs",
                "last_price": "Seneste kurs",
                "isin": "ISIN",
                "exchange": "Market",
            },
            "currency_of": {"avg_cost": "currency", "last_price": "currency"},
        },
        "transactions": {
            "detect": {
                "headers": [
                    "Id",
                    "Bogføringsdag",
                    "Handelsdag",
                    "Valørdag",
                    "Transaktionstype",
                    "Makuleringsdato",
                ]
            },
            "encoding": "auto",
            "separator": "\t",
            "decimal": ",",
            "thousands": ".",
            "date_format": "iso",
            "header_row": 1,
            "columns": {
                "broker_txn_id": "Id",
                "booking_date": "Bogføringsdag",
                "trade_date": "Handelsdag",
                "settle_date": "Valørdag",
                "account_ref": "Depot",
                "type": "Transaktionstype",
                "ticker": "Værdipapirer",
                "isin": "ISIN",
                "quantity": "Antal",
                "price": "Kurs",
                "fees": "Samlede afgifter",
                "fees_currency": {"position": 13, "header": "Valuta"},
                "amount": "Beløb",
                "amount_currency": {"position": 15, "header": "Valuta"},
                "cost_basis": "Indkøbsværdi",
                "cost_basis_currency": {"position": 17, "header": "Valuta"},
                "realised_result": "Resultat",
                "realised_result_currency": {"position": 19, "header": "Valuta"},
                "fx_rate": "Vekslingskurs",
                "text": "Transaktionstekst",
                "cancelled_on": "Makuleringsdato",
                "brokerage": "Kurtage",
                "brokerage_currency": {"position": 28, "header": "Valuta"},
            },
            "currency_of": {
                "fees": "fees_currency",
                "amount": "amount_currency",
                "cost_basis": "cost_basis_currency",
                "realised_result": "realised_result_currency",
                "price": ["realised_result_currency", "cost_basis_currency"],
                "brokerage": "brokerage_currency",
            },
            "drop_without_currency": ["price"],
            "types": {
                "Indsættelse": "deposit",
                "Indbetaling": "deposit",
                "Hævning": "withdrawal",
                "Købt": "buy",
                "Solgt": "sell",
                "Annulleret køb": {"type": "buy", "reversal": True},
                "Depotrente": "interest",
                "Overbelåningsrente": "interest",
                "Udbytte": "dividend",
                "Udbytteskat": "tax_withheld",
                "Fission indlæg": "corporate_action",
                "Bytte indlæg  VP": "transfer_in",
                "Bytte overf. VP": "transfer_out",
                "Split indlæg  VP": "transfer_in",
                "Split overf.  VP": "transfer_out",
                "Indløsning overf. VP": "transfer_out",
                "Indløsning værdipapir likvid": "corporate_action",
                "Annulering af udbytte": {"type": "dividend", "reversal": True},
                "Annullering udbytteskat": {"type": "tax_withheld", "reversal": True},
            },
            "signs": {
                "sell": {"quantity": "negative"},
                "transfer_out": {"quantity": "negative"},
            },
            "fx_direction": "amount_per_price",
            "dedup": "broker_txn_id",
            "cancellation": {"pair_on": ["Notanummer", "Verifikationsnummer"]},
            "sensitive": {"hash": ["Depot"], "drop": ["Saldo"]},
        },
    }


_REMOVE = object()
REMOVE: Any = _REMOVE


def changed(values: Values, path: str, value: object) -> Values:
    """Return a copy with the key at a dotted path set, or removed with `REMOVE`."""
    result = copy.deepcopy(values)
    *parents, last = path.split(".")
    here: Any = result
    for key in parents:
        here = here[int(key)] if isinstance(here, list) else here[key]
    if value is _REMOVE:
        del here[last]
    elif isinstance(here, list):
        here[int(last)] = value
    else:
        here[last] = value
    return result


# The full Nordnet transactions header: 30 columns, five `Valuta`
TRANSACTION_HEADER = [
    "Id",
    "Bogføringsdag",
    "Handelsdag",
    "Valørdag",
    "Depot",
    "Transaktionstype",
    "Værdipapirer",
    "ISIN",
    "Antal",
    "Kurs",
    "Rente",
    "Samlede afgifter",
    "Valuta",
    "Beløb",
    "Valuta",
    "Indkøbsværdi",
    "Valuta",
    "Resultat",
    "Valuta",
    "Totalt antal",
    "Saldo",
    "Vekslingskurs",
    "Transaktionstekst",
    "Makuleringsdato",
    "Notanummer",
    "Verifikationsnummer",
    "Kurtage",
    "Valuta",
    "Middelkurs",
    "Oprindelig rente",
]
HOLDING_HEADER = [
    "Navn",
    "Valuta",
    "Antal",
    "GAK/gns. kurs",
    "I dag %",
    "Seneste kurs",
    "Belåningsværdi DKK",
    "Værdi DKK",
    "Afkast",
    "Afkast DKK",
    "ISIN",
    "Market",
]


def loaded_mapping(broker: str) -> LoadedMapping:
    """The shipped Nordnet mapping, or the examplebroker mapping of the fixtures."""
    source = MAPPING_FILES[broker]
    values = parse_yaml((ROOT / source).read_text(encoding="utf-8"))
    return LoadedMapping(broker, source, BrokerMapping.model_validate(values))


# The overrides that close the planted ISIN gaps of the shared Nordnet samples (the US
# stock without an ISIN, the SYNSP corporate action) and give their instruments a type
# (spec 010, SC-001). Every ISIN is made up, with a valid check digit
SC001_OVERRIDES = """instruments:
  - {match: {name: Synthetic Tech Inc}, isin: US0000000010, exchange: XNAS, type: stock}
  - {match: {ticker: SYNSP}, isin: US0000000036, exchange: XNYS, currency: USD, type: stock}
  - {match: {isin: DK0000000019}, type: stock}
  - {match: {isin: IE0000000012}, type: etf, etf_kind: broad}
  - {match: {isin: DK0000000027}, type: etf, etf_kind: broad}
"""

# Those of Nordnet, and the gaps of the example broker samples: the holdings without
# an ISIN (SYNS), with an invalid one (SYNX) and with two ISINs that fit (SYND, two
# purchases with different ISINs), spec 011, REQ-009. Tests that import the shared
# samples for other behaviour write this file, so that the samples import
SAMPLE_OVERRIDES = (
    SC001_OVERRIDES
    + """  - {match: {ticker: SYNM}, isin: US0000000036, exchange: XNYS, currency: USD}
  - {match: {name: Synthetic Small Cap}, isin: SE0000000010, exchange: XSTO, type: stock}
  - {match: {name: Synthetic Bad Check Fund}, isin: LU0000000058, exchange: XPAR, type: etf}
  - {match: {name: Synthetic Dual Corp}, isin: US0000000044, exchange: XNYS, currency: USD}
"""
)


def write_overrides(root: Path, text: str = SAMPLE_OVERRIDES) -> None:
    """Write the overrides file of a test settings copy (`config/` of `root`)."""
    (root / "config/instrument_overrides.yaml").write_text(text, encoding="utf-8")
