"""What every step receives.

    ctx.page        the shared, signed-in browser page
    ctx.settings    run settings (grc/config.py)
    ctx.run_dir     this run's evidence folder: write files a person may want to review here
    ctx.state       values one step hands to a later one, e.g. ctx.state["field_attributes"]
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from playwright.sync_api import Page

from grc.config import Settings


@dataclass
class StepContext:
    page: Page
    settings: Settings
    run_dir: Path
    state: dict[str, Any] = field(default_factory=dict)
