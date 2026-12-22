"""The Edit Infolet dialog (opened from the Infolets list).

Interface:
    editor = InfoletEditor(page)
    editor.wait_until_open("MS GRX Risk Infolet")
    editor.groups()                   # Basic Information: the Infolet Group(s) chosen
    editor.add_group("MS_GRX_INFOLET_GROUP")   # Basic Information: add a group (kept on Save)
    editor.go_to_configuration()      # Next, from Basic Information to the SQL expression
    editor.go_to_columns()            # Next again, to the Columns page
    editor.columns()                  # {column name: column label}
    editor.set_column_label("CREATED_BY", "RISK_CREATED_BY")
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
    error_banner_details,
    newest_dialog,
    pick_select2_option,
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
        # After save(): True if the server accepted the save request, False if it refused it,
        # None if no save request was seen. MetricStream's editor sometimes stays open after a
        # successful save (a script error on its side), so the dialog alone is not the answer.
        self.server_accepted: bool | None = None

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

    def set_column_label(self, column: str, label: str) -> None:
        """Type a new label for one column on the Columns page (kept until Save Changes)."""
        rows = self._page.locator(self._COLUMN_ROWS)
        row = rows.filter(has=self._page.locator(f'td.textbox-noneditable[title="{column}" i]')).first
        if row.count() == 0:
            raise InfoletEditorError(f"Column {column} is not on the Columns page")
        cell = row.locator("td.textbox.editable")
        cell.click()
        box = cell.locator("input")
        box.wait_for(state="visible", timeout=5_000)
        box.fill(label)
        box.press("Enter")
        expect(cell).to_have_text(label, timeout=5_000)
        log.info("Column %s label set to %s", column, label)

    _GROUP = "#s2id_infoletGroup"  # Basic Information > Infolet Group (multi-select)

    def groups(self) -> list[str]:
        """The Infolet Groups chosen on Basic Information (the page the editor opens on)."""
        chips = self._page.locator(f"{self._GROUP} .select2-search-choice")
        return [text.strip() for text in chips.all_inner_texts() if text.strip()]

    def add_group(self, group: str) -> None:
        """Add ``group`` to Infolet Group on Basic Information. Saved only by save()."""
        if group in self.groups():
            log.info("Infolet Group %s already chosen", group)
            return
        pick_select2_option(self._page, self._page.locator(f"{self._GROUP} input.select2-input"), group)
        if group not in self.groups():
            raise InfoletEditorError(f"Infolet Group '{group}' was not taken (shown: {', '.join(self.groups()) or 'none'})")
        log.info("Infolet Group set to %s", group)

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

    def save(self, timeout_ms: int = 60_000, settle_ms: int = 5_000) -> list[str]:
        """Click Save Changes and answer any dialog MetricStream shows.

        Returns every message shown because of this click, as shown: dialogs, and any text that
        appears anywhere on the page after the click (status bar, inline errors, notices), so
        no message wording or location is assumed and text already on screen is not taken for
        a result. Whether the save really worked is checked by the caller (reopening the
        infolet, or its status), not by interpreting these messages. If the editor is still
        open ``settle_ms`` after the last new message, MetricStream has answered: return then.
        """
        page = self._page
        editor = page.locator(self._DIALOG).filter(has_text=self._TITLE_TEXT)
        seen: list[str] = []
        before = set(self._screen_lines()) | set(error_banner_details(page))
        saves: list[tuple[int, float]] = []  # (HTTP status, when) of each save request (PUT)

        def on_response(response) -> None:
            if response.request.method == "PUT" and "/api/" in response.url and "/infolets/" in response.url:
                saves.append((response.status, time.monotonic()))

        self.server_accepted = None
        page.on("response", on_response)
        try:
            return self._save(editor, seen, before, saves, timeout_ms, settle_ms)
        finally:
            page.remove_listener("response", on_response)
            if saves:
                self.server_accepted = 200 <= saves[-1][0] < 300
                log.info("Server answer to the save: HTTP %s", saves[-1][0])

    def _save(self, editor, seen, before, saves, timeout_ms, settle_ms) -> list[str]:
        page = self._page
        log.info("Clicking Save Changes")
        page.locator(self._SAVE).click()

        deadline = time.monotonic() + timeout_ms / 1000
        handled = 0
        last_message = 0.0
        while time.monotonic() < deadline:
            dialog = newest_dialog(page)
            if dialog is not None and not dialog.filter(has_text=self._TITLE_TEXT).count():
                text = dialog_text(dialog)
                if not text:
                    continue  # it closed before it could be read
                seen.append(text)
                log.info("Save dialog: %s", text)
                if handled >= 3:
                    raise InfoletEditorError(f"Save: too many dialogs; last one: {text}")
                click_modal_button(dialog, _CONFIRM)
                dialog.wait_for(state="hidden")
                handled += 1
                before.update(text.split(" | "))
                last_message = time.monotonic()
                continue
            if editor.count() == 0:
                log.info("Edit Infolet closed after Save")
                return seen
            # Error details first: the banner shows only a summary and keeps them collapsed.
            for line in [*error_banner_details(page), *self._screen_lines()]:
                if line not in before:
                    before.add(line)
                    seen.append(line)
                    log.info("Save message: %s", line)
                    last_message = time.monotonic()
            if saves and 200 <= saves[-1][0] < 300 and time.monotonic() - saves[-1][1] > settle_ms / 1000:
                log.info("Server accepted the save but the editor is still open")
                return seen
            if seen and time.monotonic() - last_message > settle_ms / 1000:
                log.info("Edit Infolet still open after Save")
                return seen
            page.wait_for_timeout(500)
        log.info("Edit Infolet still open %d s after Save", timeout_ms // 1000)
        return seen

    def _screen_lines(self) -> list[str]:
        """Every visible line of text on the page, trimmed (progress text left out)."""
        lines = self._page.evaluate("() => (document.body.innerText || '').split('\\n')")
        out = []
        for line in lines:
            line = " ".join(line.split())
            if 2 < len(line) <= 500 and line.lower().rstrip(".") not in {"loading", "saving", "please wait"}:
                out.append(line)
        return out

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
