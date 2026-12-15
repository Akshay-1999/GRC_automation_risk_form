"""Settings > Configuration > Infolets: the list of infolets.

Interface:
    infolets = InfoletsListPage(page)      # page must already be on the Infolets list
    infolets.search("MS GRX Risk Infolet")
    row = infolets.row("MS GRX Risk Infolet")   # exact title match, or None
    row.is_active()                        # True if the row shows the green "Active" label
    row.status()                           # "Active", "Inactive", or the info icon's tooltip
    row.deactivate()                       # three-dot menu > Deactivate (confirms if asked)
    row.activate()                         # three-dot menu > Activate (confirms if asked)
    editor = row.open()                    # opens the Edit Infolet dialog
"""

from __future__ import annotations

import logging
import re
import time

from playwright.sync_api import Locator, Page, expect

from grc.pages.infolet_editor_page import InfoletEditor
from grc.pages.widgets import click_modal_button, dialog_text, exact_text, newest_dialog

log = logging.getLogger(__name__)


class InfoletStateError(Exception):
    """MetricStream did not change the infolet's status as asked."""


class InfoletListError(Exception):
    """The Infolets list did not show the search results."""

# Buttons that confirm a MetricStream dialog.
_CONFIRM = re.compile(r"^\s*(ok|yes|deactivate|confirm|continue)\s*$", re.IGNORECASE)


class InfoletsListPage:
    _URL = "**/ui/admin/infolets**"
    _SEARCH = "#infolets_search_text"
    _ROW = ".asset-body"
    _ROW_TITLE = "a.asset-item-title"

    def __init__(self, page: Page) -> None:
        self._page = page
        page.wait_for_url(self._URL)
        page.locator(self._SEARCH).wait_for(state="visible")

    def search(self, text: str, timeout_ms: int = 30_000) -> None:
        """Filter the list by ``text``; returns once the server's results are on screen.

        The rows already showing are marked first and only rows drawn after the server's
        reply are accepted: the old list can contain the same infolet with an out-of-date
        status (e.g. right after its columns were saved), so matching titles is not enough.
        """
        page = self._page
        log.info("Searching infolets for '%s'", text)
        page.evaluate(
            "sel => document.querySelectorAll(sel).forEach(e => e.setAttribute('data-grc-stale', '1'))",
            self._ROW,
        )
        box = page.locator(self._SEARCH)
        box.fill(text)
        with page.expect_response(
            lambda r: r.request.method == "GET" and "search_text=" in r.url, timeout=timeout_ms
        ):
            box.press("Enter")  # the list filters on Enter; Apply Filters ignores the search box
        try:
            # Old rows gone, and every new row matches (true for an empty list too).
            page.wait_for_function(
                """([row, title, text]) => !document.querySelector(row + '[data-grc-stale]')
                     && [...document.querySelectorAll(row + ' ' + title)]
                          .every(e => e.textContent.toLowerCase().includes(text.toLowerCase()))""",
                arg=[self._ROW, self._ROW_TITLE, text],
                timeout=10_000,
            )
        except Exception:
            raise InfoletListError(f"The Infolets list did not show the results for '{text}'") from None
        log.info("%d infolet(s) listed", page.locator(f"{self._ROW} {self._ROW_TITLE}").count())

    def row(self, name: str) -> InfoletRow | None:
        rows = self._page.locator(self._ROW).filter(
            has=self._page.locator(self._ROW_TITLE, has_text=exact_text(name))
        )
        count = rows.count()
        if count == 0:
            log.info("No infolet named '%s' in the results", name)
            return None
        if count > 1:
            log.warning("%d infolets named '%s'; using the first", count, name)
        return InfoletRow(self._page, rows.first, name)


class InfoletRow:
    _STATUS = "#infoletStatus"
    _ACTIVE = "#infoletStatus .label-success"
    _MENU_BUTTON = ".btn-group button.dropdown-toggle"
    _MENU_ACTION = 'a[data-action="{action}"]'
    _TITLE = "a.asset-item-title"

    def __init__(self, page: Page, row: Locator, name: str) -> None:
        self._page = page
        self._row = row
        self.name = name

    def status(self) -> str:
        """The row's status as shown: the green "Active" / red "Inactive" label, or the
        tooltip of the info icon shown instead (e.g. "Add Columns to Activate")."""
        label = self._row.locator(f"{self._STATUS} .label")
        if label.count():
            return label.first.inner_text().strip()
        icon = self._row.locator(f"{self._STATUS} [data-original-title]")
        return (icon.first.get_attribute("data-original-title") or "Inactive") if icon.count() else "Inactive"

    def is_active(self) -> bool:
        return self._row.locator(self._ACTIVE).count() > 0

    def deactivate(self, timeout_ms: int = 15_000) -> None:
        """Three-dot menu > Deactivate. If it stays Active, raises InfoletStateError with
        MetricStream's dialog as shown, e.g. the reports that depend on the infolet."""
        self._change_status("deactivateInfolet", "deactivate", want_active=False, timeout_ms=timeout_ms)

    def activate(self, timeout_ms: int = 30_000) -> None:
        """Three-dot menu > Activate. Passes when the green Active label shows; otherwise
        raises InfoletStateError with MetricStream's dialog as shown."""
        self._change_status("activateInfolet", "activate", want_active=True, timeout_ms=timeout_ms)

    def _change_status(self, action: str, verb: str, want_active: bool, timeout_ms: int) -> None:
        """Run a three-dot menu action and answer any dialog MetricStream shows.

        Success is judged by the outcome (the Active label appears / goes), not by the
        dialog's wording, so unknown messages need no code change: they are reported.
        """
        page = self._page
        log.info("%s infolet '%s'", verb.capitalize(), self.name)
        menu_item = self._row.locator(self._MENU_ACTION.format(action=action))
        menu_button = self._row.locator(self._MENU_BUTTON)
        if menu_button.is_disabled():
            # e.g. an infolet with no columns: its menu is disabled ("Add Columns to Activate")
            raise InfoletStateError(f"'{self.name}' cannot be {verb}d now: {self.status()}")
        menu_button.click()
        if menu_item.count() == 0:
            page.keyboard.press("Escape")
            raise InfoletStateError(
                f"'{self.name}' has no {verb.capitalize()} option (status: {self.status()})"
            )
        menu_item.click()

        shown = ""
        dialog = newest_dialog(page, timeout_ms=5_000)
        if dialog is not None:
            shown = dialog_text(dialog)
            log.info("%s dialog: %s", verb.capitalize(), shown)
            click_modal_button(dialog, _CONFIRM)
            dialog.wait_for(state="hidden")
        if self._wait_for_status(want_active, timeout_ms):
            log.info("Infolet '%s' %sd (status: %s)", self.name, verb, self.status())
            return
        reason = shown or "no message shown"
        raise InfoletStateError(
            f"MetricStream did not {verb} '{self.name}' (status after reloading the list: "
            f"{self.status()}): {reason}"
        )

    def _wait_for_status(self, want_active: bool, timeout_ms: int, refresh_every_ms: int = 5_000) -> bool:
        """True once the infolet's status is ``want_active``.

        The list does not always redraw a row after a menu action (the change is saved but
        the old label stays), so the list is reloaded and searched again between checks.
        """
        page = self._page
        deadline = time.monotonic() + timeout_ms / 1000
        while True:
            try:
                expect(self._row.locator(self._ACTIVE)).to_have_count(
                    1 if want_active else 0, timeout=refresh_every_ms
                )
                return True
            except AssertionError:
                if time.monotonic() >= deadline:
                    return False
            log.info("Status still shows '%s'; reloading the list to read it again", self.status())
            page.reload()
            infolets = InfoletsListPage(page)
            infolets.search(self.name)
            fresh = infolets.row(self.name)
            if fresh is None:
                raise InfoletStateError(f"'{self.name}' is no longer in the Infolets list")
            self._row = fresh._row

    def open(self) -> InfoletEditor:
        log.info("Opening infolet '%s'", self.name)
        self._row.locator(self._TITLE).first.click()
        editor = InfoletEditor(self._page)
        editor.wait_until_open(self.name)
        return editor

