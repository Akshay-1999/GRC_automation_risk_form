"""The Edit Infolet dialog (opened from the Infolets list).

Interface:
    editor = InfoletEditor(page)
    editor.wait_until_open("MS GRX Risk Infolet")
    editor.go_to_configuration()      # Next, from Basic Information to the SQL expression
    editor.go_to_columns()            # Next again, to the Columns page
    editor.columns()                  # {column name: column label}
    sql = editor.sql()
    editor.set_sql(new_sql)
    result = editor.validate()        # ValidationResult(valid, message as shown on screen)
    messages = editor.save()          # Save Changes; returns every message shown
    editor.discard()                  # Cancel > confirm, nothing saved
"""

from __future__ import annotations

import logging
import re
import time

from playwright.sync_api import Page, expect

from grc.model import ValidationResult
from grc.pages.widgets import (
    app_dialog,
    app_dialog_message,
    click_modal_button,
    dialog_text,
    newest_dialog,
)

log = logging.getLogger(__name__)

# Buttons that confirm a MetricStream dialog.
_CONFIRM = re.compile(r"^\s*(ok|yes|save|confirm|continue)\s*$", re.IGNORECASE)


class InfoletEditorError(Exception):
    """The Edit Infolet dialog did not behave as expected."""


class InfoletEditor:
    _DIALOG = ".modal:visible"
    _TITLE_TEXT = re.compile(r"EDIT INFOLET:\s*(.+)", re.IGNORECASE)
    # The page holds hidden copies of some buttons with the same id: always use the visible one.
    _NEXT = "#next:visible"
    _SQL = "#sql"
    _VALIDATE = "#validate:visible"
    _RESULT = "#validExp"
    _CANCEL = "#cancel:visible"
    _SAVE = "#saveInfolet:visible"
    _COLUMN_ROWS = ".modal:visible table.backgrid tbody tr:has(td)"

    def __init__(self, page: Page) -> None:
        self._page = page

    def wait_until_open(self, name: str, timeout_ms: int = 60_000) -> None:
        heading = self._page.locator(self._DIALOG).get_by_text(self._TITLE_TEXT).first
        try:
            expect(heading).to_be_visible(timeout=timeout_ms)
        except AssertionError as exc:
            raise InfoletEditorError(f"The Edit Infolet dialog did not open for '{name}'") from exc
        shown = self._TITLE_TEXT.search(heading.inner_text()).group(1).strip()
        if shown.lower() != name.lower():
            raise InfoletEditorError(f"Edit Infolet opened '{shown}', expected '{name}'")
        log.info("Edit Infolet open: %s", shown)

    def is_open(self) -> bool:
        return self._page.locator(self._DIALOG).filter(has_text=self._TITLE_TEXT).count() > 0

    def go_to_configuration(self, max_pages: int = 5) -> None:
        """Click Next until the SQL expression is showing (Basic Information comes first)."""
        page = self._page
        sql = page.locator(self._SQL)
        for _ in range(max_pages):
            if sql.is_visible():
                log.info("On the Configuration page (SQL expression)")
                return
            page.locator(self._NEXT).click()
            try:
                sql.wait_for(state="visible", timeout=5_000)
            except Exception:
                self._raise_if_app_dialog("Next")
        if not sql.is_visible():
            raise InfoletEditorError("SQL expression not found after clicking Next")

    def go_to_columns(self, timeout_ms: int = 30_000) -> None:
        """From the Configuration page, Next to the Columns page (the column grid)."""
        self.go_to_configuration()
        page = self._page
        page.locator(self._NEXT).click()
        grid = page.locator(self._COLUMN_ROWS).first
        try:
            grid.wait_for(state="visible", timeout=timeout_ms)
        except Exception:
            self._raise_if_app_dialog("Next to Columns")
            raise InfoletEditorError("The Columns page did not show its column list") from None
        log.info("On the Columns page (%d columns)", page.locator(self._COLUMN_ROWS).count())

    def columns(self) -> dict[str, str]:
        """The Columns page as {column name: column label}, in sequence order."""
        rows = self._page.locator(self._COLUMN_ROWS)
        names = rows.evaluate_all(
            """trs => trs.map(tr => {
                 const fixed = tr.querySelectorAll('td.textbox-noneditable');  // sequence, column
                 const label = tr.querySelector('td.textbox.editable');
                 return [fixed.length > 1 ? fixed[1].textContent.trim() : '',
                         label ? label.textContent.trim() : ''];
               })"""
        )
        return {name: label for name, label in names if name}

    def sql(self) -> str:
        return self._page.locator(self._SQL).input_value()

    def set_sql(self, sql: str) -> None:
        box = self._page.locator(self._SQL)
        box.fill(sql)
        box.dispatch_event("change")  # let the dialog notice the edit
        if box.input_value() != sql:
            raise InfoletEditorError("The SQL expression box did not accept the new SQL")
        log.info("SQL expression replaced (%d characters)", len(sql))

    def validate(self, timeout_ms: int = 120_000) -> ValidationResult:
        """Click Validate and return what the application reported.

        Valid: the label next to Validate reads "Valid Infolet". Anything else is invalid,
        and the message is MetricStream's own text (its dialog, else the label), whatever it says.
        """
        page = self._page
        result = page.locator(self._RESULT)
        # Blank the label first so a result from an earlier Validate is not read as this one.
        page.evaluate("sel => { const e = document.querySelector(sel); if (e) e.textContent = ''; }", self._RESULT)
        log.info("Clicking Validate")
        page.locator(self._VALIDATE).click()
        try:
            page.wait_for_function(
                "sel => (document.querySelector(sel)?.textContent || '').trim() !== ''"
                " || document.querySelector('#modal-util.in, #modal-util[style*=\"block\"]')",
                arg=self._RESULT,
                timeout=timeout_ms,
            )
        except Exception as exc:
            raise InfoletEditorError(f"Validate gave no result within {timeout_ms // 1000} s") from exc

        label = (result.text_content() or "").strip() if result.count() else ""
        label_ok = result.count() > 0 and "success" in (result.get_attribute("class") or "")
        dialog = app_dialog(page, timeout_ms=2_000)  # the reason, when there is one
        message = app_dialog_message(dialog) if dialog is not None else ""
        if dialog is not None:
            click_modal_button(dialog, "OK")
            dialog.wait_for(state="hidden")

        valid = label_ok and not message
        shown = " - ".join(part for part in (label, message) if part) or "(no message shown)"
        log.info("Validate result: %s (%s)", "VALID" if valid else "INVALID", shown)
        return ValidationResult(valid=valid, message=shown)

    def save(self, timeout_ms: int = 60_000) -> list[str]:
        """Click Save Changes and answer any dialog MetricStream shows.

        Returns the text of every dialog and status message shown, as shown. Whether the
        save really worked is checked by the caller by reopening the infolet, not by
        interpreting these messages.
        """
        page = self._page
        editor = page.locator(self._DIALOG).filter(has_text=self._TITLE_TEXT)
        seen: list[str] = []
        log.info("Clicking Save Changes")
        page.locator(self._SAVE).click()

        deadline = time.monotonic() + timeout_ms / 1000
        handled = 0
        while time.monotonic() < deadline:
            dialog = newest_dialog(page)
            if dialog is not None and not dialog.filter(has_text=self._TITLE_TEXT).count():
                text = dialog_text(dialog)
                seen.append(text)
                log.info("Save dialog: %s", text)
                if handled >= 3:
                    raise InfoletEditorError(f"Save: too many dialogs; last one: {text}")
                click_modal_button(dialog, _CONFIRM)
                dialog.wait_for(state="hidden")
                handled += 1
                continue
            status = self._status()
            if status and status not in seen:
                seen.append(status)
                log.info("Save status: %s", status)
            if editor.count() == 0:
                log.info("Edit Infolet closed after Save")
                return seen
            page.wait_for_timeout(500)
        log.info("Edit Infolet still open %d s after Save", timeout_ms // 1000)
        return seen

    def _status(self) -> str:
        status = self._page.locator("#announcerPlaceholder")
        text = (status.text_content() or "") if status.count() else ""
        text = " ".join(text.split())
        return "" if text.lower() in {"", "loading..."} else text

    def discard(self) -> None:
        """Close the dialog without saving."""
        page = self._page
        page.locator(self._CANCEL).click()
        dialog = app_dialog(page, timeout_ms=5_000)
        if dialog is not None:
            log.info("Cancel: %s", app_dialog_message(dialog))
            click_modal_button(dialog, "OK")
        log.info("Edit Infolet closed without saving")

    def _raise_if_app_dialog(self, action: str) -> None:
        dialog = app_dialog(self._page)
        if dialog is not None:
            raise InfoletEditorError(f"{action}: MetricStream says: {app_dialog_message(dialog)}")
