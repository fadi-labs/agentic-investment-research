"""Command-line entry point."""

import argparse
import sys
from decimal import Decimal

import yaml
from pydantic import BaseModel

from agentic_investment_research.application.settings import (
    SETTINGS_VERSION,
    LoadedSettings,
    SettingsError,
    masked,
    settings_hash,
)
from agentic_investment_research.interfaces.composition import load_settings


class _Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data: object) -> bool:
        return True


def _represent_decimal(dumper: _Dumper, value: Decimal) -> yaml.ScalarNode:
    """Print the number as written, so 0.10 stays 0.10."""
    text = f"{value:f}"
    kind = "float" if "." in text else "int"
    return dumper.represent_scalar(f"tag:yaml.org,2002:{kind}", text)


_Dumper.add_representer(Decimal, _represent_decimal)


def _show_config(loaded: LoadedSettings[BaseModel]) -> None:
    values = yaml.dump(
        masked(loaded.settings), Dumper=_Dumper, allow_unicode=True, sort_keys=False
    )
    text = (
        f"# profile: {loaded.profile}\n"
        f"# settings version: {SETTINGS_VERSION}\n"
        f"# settings hash: {settings_hash(loaded.settings)}\n"
        f"{values}"
    )
    # Escape characters the terminal cannot show
    encoding = sys.stdout.encoding or "utf-8"
    print(text.encode(encoding, "backslashreplace").decode(encoding), end="")


def main() -> int:
    parser = argparse.ArgumentParser(prog="agentic-investment-research")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("health", help="check that the app starts")
    config = commands.add_parser("config", help="work with the settings")
    config_commands = config.add_subparsers(dest="config_command", required=True)
    config_commands.add_parser("show", help="print the effective settings")
    arguments = parser.parse_args()

    try:
        loaded = load_settings()
    except SettingsError as error:
        print(error, file=sys.stderr)
        return 1
    if arguments.command == "config":
        _show_config(loaded)
    else:
        # Skeleton only: the real checks (FR-093) arrive in Phase 1.
        print("ok")
    return 0
