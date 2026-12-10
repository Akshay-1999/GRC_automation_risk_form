"""Reusable helpers for widgets that appear on many MetricStream screens."""

from __future__ import annotations

import logging
import re

from playwright.sync_api import Locator, Page

log = logging.getLogger(__name__)


def exact_text(text: str) -> re.Pattern[str]:
    """Regex matching an element whose whole text is ``text`` (case-insensitive)."""
    return re.compile(rf"^\s*{re.escape(text)}\s*$", re.IGNORECASE)


def pick_select2_option(page: Page, opener: Locator, option: str) -> None:
    """Choose ``option`` in a select2 dropdown (the app's searchable pickers).

    ``opener`` is what you click to open the list: the search input of a
    multi-select, or the ``a.select2-choice`` of a single select. Raises
    LookupError if no option with exactly that text is offered.
    """
    opener.click()
    # A multi-select types into the opener itself; a single select into its dropdown.
    is_input = opener.evaluate("e => e.tagName === 'INPUT'")
    search_box = opener if is_input else page.locator(".select2-drop-active input.select2-input")
    search_box.press_sequentially(option, delay=50)
    match = page.locator(".select2-drop-active .select2-result-selectable").filter(
        has_text=exact_text(option)
    )
    try:
        match.first.wait_for(state="visible", timeout=10_000)
    except Exception as exc:
        page.keyboard.press("Escape")
        raise LookupError(f"Option '{option}' is not offered in the dropdown") from exc
    match.first.click()
    log.info("Picked '%s' in dropdown", option)
