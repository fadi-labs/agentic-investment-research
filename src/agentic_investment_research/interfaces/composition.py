"""Connects the adapters in `infrastructure` to the interfaces."""

import logging
import os
from pathlib import Path

from agentic_investment_research.application.log_fields import Command
from agentic_investment_research.application.settings import LoadedSettings
from agentic_investment_research.application.settings_models import Settings
from agentic_investment_research.infrastructure.settings.loader import load
from agentic_investment_research.infrastructure.telemetry.logs import (
    CommandLog,
    silence,
)
from agentic_investment_research.infrastructure.telemetry.traces import CommandSpan


def load_settings() -> LoadedSettings[Settings]:
    """Load the settings from the current folder and the environment."""
    return load(Settings, Path.cwd(), os.environ)


def prepare_telemetry() -> None:
    """Keep libraries and Python itself from printing anything."""
    silence()


def start_command_log(
    loaded: LoadedSettings[Settings],
    run_id: str,
    logger: logging.Logger,
    command: Command,
) -> CommandLog:
    """Start logging, and write the first line of the command."""
    return CommandLog(loaded, run_id, logger, command)


def start_command_span(
    loaded: LoadedSettings[Settings], run_id: str, command: Command
) -> CommandSpan:
    """Open the span of the command. Call this after `prepare_telemetry()`."""
    return CommandSpan(loaded, run_id, command)
