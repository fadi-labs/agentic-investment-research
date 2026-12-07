"""Command-line entry point."""

import argparse


def main() -> int:
    parser = argparse.ArgumentParser(prog="agentic-investment-research")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("health", help="check that the app starts")
    parser.parse_args()

    # Skeleton only: the real checks (FR-093) arrive in Phase 1.
    print("ok")
    return 0
