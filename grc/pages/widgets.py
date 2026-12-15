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


_APP_DIALOG = "#modal-util:visible"


def app_dialog(page: Page, timeout_ms: int = 0) -> Locator | None:
    """MetricStream's shared message dialog (errors, confirmations), if it is showing.

    With ``timeout_ms`` > 0, waits up to that long for it to appear.
    """
    dialog = page.locator(_APP_DIALOG)
    if timeout_ms > 0:
        try:
            dialog.first.wait_for(state="visible", timeout=timeout_ms)
        except Exception:
            return None
    return dialog.first if dialog.count() else None


def app_dialog_message(dialog: Locator) -> str:
    """The dialog's message exactly as shown, without its buttons."""
    body = dialog.locator("#dialogSubTitle, #dialogBodyText, .modal-sub-title")
    text = " ".join(body.all_inner_texts()) if body.count() else dialog.inner_text()
    return " ".join(text.split())


def newest_dialog(page: Page, timeout_ms: int = 0) -> Locator | None:
    """The most recently opened visible dialog of any kind, if one is showing.

    Use this after an action that may answer with a dialog whose look is not known in
    advance; read it with dialog_text() so the message is reported as shown.
    """
    dialogs = page.locator(".modal:visible")
    if timeout_ms > 0:
        try:
            dialogs.first.wait_for(state="visible", timeout=timeout_ms)
        except Exception:
            return None
    # Pin the locator to this one element: ".modal:visible >> last" would move to the dialog
    # underneath (e.g. the editor) once this one closes, so waiting for it to close would
    # wait for the wrong window. Finding and marking happen in one call in the page, so a
    # dialog that closes in between cannot leave the marking waiting for nothing.
    global _dialog_seq
    _dialog_seq += 1
    tag = str(_dialog_seq)
    found = page.evaluate(
        """tag => {
             const shown = [...document.querySelectorAll('.modal')].filter(e =>
               e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden');
             if (!shown.length) return false;
             shown[shown.length - 1].setAttribute('data-grc-dialog', tag);
             return true;
           }""",
        tag,
    )
    return page.locator(f'.modal[data-grc-dialog="{tag}"]') if found else None


_dialog_seq = 0


def dialog_text(dialog: Locator, timeout_ms: int = 2_000) -> str:
    """All text a dialog shows (title, message, any table), without its button captions.

    "" if the dialog is gone (it can close between being found and being read).
    """
    try:
        return dialog.evaluate(
            """d => {
                 const buttons = new Set([...d.querySelectorAll('button, .btn')].map(b => b.innerText.trim()));
                 return d.innerText.split('\\n').map(s => s.trim())
                         .filter(s => s && !buttons.has(s)).join(' | ');
               }""",
            timeout=timeout_ms,
        )
    except Exception:
        return ""


def click_modal_button(modal: Locator, name: str | re.Pattern[str]) -> None:
    pattern = name if isinstance(name, re.Pattern) else exact_text(name)
    button = modal.get_by_role("button", name=pattern)
    if not button.count():
        button = modal.locator("button, a.btn").filter(has_text=pattern)
    button.first.click()


def error_banner_details(page: Page) -> list[str]:
    """The individual errors listed in MetricStream's visible error banners.

    The banner (``.ms-error``) shows only a summary ("There are 1 errors in this page"); the
    errors themselves sit in its collapsed ``.ms-error__content``, hidden until expanded.
    They are read from the page as they are, whatever they say, without expanding anything.
    """
    return page.evaluate(
        """() => {
             const out = [];
             for (const banner of document.querySelectorAll('.ms-error')) {
               if (!banner.offsetParent) continue;  // not on screen
               const content = banner.querySelector('.ms-error__content');
               if (!content) continue;
               const items = content.querySelectorAll('.error');
               for (const item of (items.length ? items : [content])) {
                 const text = (item.textContent || '').replace(/\\s+/g, ' ').trim();
                 if (text) out.push(text);
               }
             }
             return out;
           }"""
    )
