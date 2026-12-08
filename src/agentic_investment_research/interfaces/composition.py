"""Connects the adapters in `infrastructure` to the interfaces."""

import os
from pathlib import Path

from agentic_investment_research.application.settings import LoadedSettings
from agentic_investment_research.application.settings_models import Settings
from agentic_investment_research.infrastructure.settings.loader import load


def load_settings() -> LoadedSettings[Settings]:
    """Load the settings from the current folder and the environment."""
    return load(Settings, Path.cwd(), os.environ)
