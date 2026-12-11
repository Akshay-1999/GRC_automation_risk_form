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
    search_box = opener if is_input else page.locator(".select2-drop-active:visible input.select2-input")
    search_box.press_sequentially(option, delay=50)
    match = page.locator(".select2-drop-active:visible .select2-result-selectable").filter(
        has_text=exact_text(option)
    )
    try:
        match.first.wait_for(state="visible", timeout=10_000)
    except Exception as exc:
        page.keyboard.press("Escape")
        raise LookupError(f"Option '{option}' is not offered in the dropdown") from exc
    match.first.click()
    log.info("Picked '%s' in dropdown", option)


def drag_and_drop(page: Page, source: Locator, target: Locator) -> None:
    """Drag ``source`` onto the bottom of ``target`` with real mouse moves.

    The designer uses jQuery UI drag-and-drop, which needs a gradual movement
    rather than Playwright's instant drag_to.
    """
    source.scroll_into_view_if_needed()
    box = source.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] / 2 + 5, box["y"] + box["height"] / 2 + 5, steps=5)
    target.scroll_into_view_if_needed()
    drop = target.bounding_box()
    x, y = drop["x"] + drop["width"] / 2, drop["y"] + drop["height"] - 5
    page.mouse.move(x, y, steps=25)
    page.wait_for_timeout(300)
    page.mouse.move(x, y + 2, steps=3)
    page.mouse.up()


def wait_for_modal(page: Page, containing: str | re.Pattern[str] | None = None, timeout_ms: int = 30_000) -> Locator:
    """The visible modal dialog, optionally the one whose text contains ``containing``."""
    modal = page.locator(".modal:visible")
    if containing is not None:
        modal = modal.filter(has_text=containing)
    modal.first.wait_for(state="visible", timeout=timeout_ms)
    return modal.first


def modal_text(modal: Locator) -> str:
    return " ".join(modal.inner_text().split())


def click_modal_button(modal: Locator, name: str | re.Pattern[str]) -> None:
    pattern = name if isinstance(name, re.Pattern) else exact_text(name)
    button = modal.get_by_role("button", name=pattern)
    if not button.count():
        button = modal.locator("button, a.btn").filter(has_text=pattern)
    button.first.click()
