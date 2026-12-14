"""Settings > Configuration > Infolets: the list of infolets.

Interface:
    infolets = InfoletsListPage(page)      # page must already be on the Infolets list
    infolets.search("MS GRX Risk Infolet")
    row = infolets.row("MS GRX Risk Infolet")   # exact title match, or None
    row.is_active()                        # True if the row shows the green "Active" label
    row.deactivate()                       # three-dot menu > Deactivate (confirms if asked)
    editor = row.open()                    # opens the Edit Infolet dialog
"""

from __future__ import annotations

import logging
import re

from playwright.sync_api import Locator, Page, expect

from grc.pages.infolet_editor_page import InfoletEditor
from grc.pages.widgets import click_modal_button, dialog_text, exact_text, newest_dialog

log = logging.getLogger(__name__)


class InfoletStateError(Exception):
    """MetricStream did not change the infolet's status as asked."""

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

    def search(self, text: str) -> None:
        """Filter the list by ``text``; returns once the rows match it."""
        page = self._page
        log.info("Searching infolets for '%s'", text)
        box = page.locator(self._SEARCH)
        box.fill(text)
        box.press("Enter")  # the list filters on Enter; Apply Filters ignores the search box
        # Done when every listed row contains the search text (true for an empty list too).
        titles = page.locator(f"{self._ROW} {self._ROW_TITLE}")
        page.wait_for_function(
            """([sel, text]) => [...document.querySelectorAll(sel)]
                 .every(e => e.textContent.toLowerCase().includes(text.toLowerCase()))""",
            arg=[f"{self._ROW} {self._ROW_TITLE}", text],
        )
        log.info("%d infolet(s) listed", titles.count())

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
    _DEACTIVATE = 'a[data-action="deactivateInfolet"]'
    _TITLE = "a.asset-item-title"

    def __init__(self, page: Page, row: Locator, name: str) -> None:
        self._page = page
        self._row = row
        self.name = name

    def status(self) -> str:
        """The row's status as shown: "Active", or the inactive icon's tooltip."""
        active = self._row.locator(self._ACTIVE)
        if active.count():
            return active.inner_text().strip()
        icon = self._row.locator(f"{self._STATUS} [data-original-title]")
        return (icon.first.get_attribute("data-original-title") or "Inactive") if icon.count() else "Inactive"

    def is_active(self) -> bool:
        return self._row.locator(self._ACTIVE).count() > 0

    def deactivate(self, timeout_ms: int = 15_000) -> None:
        """Three-dot menu > Deactivate, answering any dialog MetricStream shows.

        Success is judged by the outcome (the Active label is gone), not by the dialog's
        wording. If the infolet stays Active, raises InfoletStateError with the dialog's
        text as shown, e.g. the reports that depend on the infolet.
        """
        page = self._page
        log.info("Deactivating infolet '%s'", self.name)
        self._row.locator(self._MENU_BUTTON).click()
        self._row.locator(self._DEACTIVATE).click()

        shown = ""
        dialog = newest_dialog(page, timeout_ms=5_000)
        if dialog is not None:
            shown = dialog_text(dialog)
            log.info("Deactivate dialog: %s", shown)
            click_modal_button(dialog, _CONFIRM)
            dialog.wait_for(state="hidden")
        try:
            expect(self._row.locator(self._ACTIVE)).to_have_count(0, timeout=timeout_ms)
        except AssertionError as exc:
            reason = shown or "no message shown"
            raise InfoletStateError(f"MetricStream did not deactivate '{self.name}': {reason}") from exc
        log.info("Infolet '%s' deactivated (status: %s)", self.name, self.status())

    def open(self) -> InfoletEditor:
        log.info("Opening infolet '%s'", self.name)
        self._row.locator(self._TITLE).first.click()
        editor = InfoletEditor(self._page)
        editor.wait_until_open(self.name)
        return editor

