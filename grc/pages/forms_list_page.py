"""Settings > Configuration > Forms: the list of forms with its filter panel.

Interface:
    forms = FormsListPage(page)          # page must already be on the Forms list
    forms.search("Risk", package="GRX")  # package=None clears the package filter
    row = forms.row("Risk")              # exact title match, or None
    row.is_configurable()                # True if the Configure (gear) button shows
    row.configure_into("GRX")            # Configure dialog: pick package, confirm
    row.open()                           # opens the form in the Form Designer
"""

from __future__ import annotations

import logging
import time

from playwright.sync_api import Locator, Page

from grc.pages.widgets import exact_text, pick_select2_option

log = logging.getLogger(__name__)


class FormsListPage:
    _SEARCH = "#configparams_config_param_type"
    _PACKAGE_FILTER = ".packageFild .select2-container"
    _APPLY = "button.btn__apply"
    _ROW = ".asset-body"
    _ROW_TITLE = "h5 a"
    _RESULT_COUNT = "text=/\\d+ Forms? found/"

    def __init__(self, page: Page) -> None:
        self._page = page
        page.locator(self._SEARCH).wait_for(state="visible")

    def search(self, text: str, package: str | None = None) -> None:
        page = self._page
        log.info("Filtering forms: search='%s', package=%s", text, package or "(any)")
        page.locator(self._SEARCH).fill(text)

        package_filter = page.locator(self._PACKAGE_FILTER)
        while package_filter.locator(".select2-search-choice-close").count():
            package_filter.locator(".select2-search-choice-close").first.click()
        if package:
            pick_select2_option(page, package_filter.locator("input.select2-input"), package)

        page.locator(self._APPLY).click()
        self._wait_for_results()
        log.info("Filter applied: %s", page.locator(self._RESULT_COUNT).first.inner_text().strip())

    def row(self, name: str) -> FormRow | None:
        rows = self._page.locator(self._ROW).filter(
            has=self._page.locator(self._ROW_TITLE, has_text=exact_text(name))
        )
        count = rows.count()
        if count == 0:
            log.info("No form named '%s' in the results", name)
            return None
        if count > 1:
            log.warning("%d forms named '%s'; using the first", count, name)
        return FormRow(self._page, rows.first, name)

    def _wait_for_results(self, settle_s: float = 1.5, timeout_s: float = 30) -> None:
        """Wait until the 'N Forms found' text exists and stops changing."""
        page = self._page
        count = page.locator(self._RESULT_COUNT).first
        count.wait_for(state="visible", timeout=timeout_s * 1000)
        deadline = time.monotonic() + timeout_s
        last, stable_since = None, time.monotonic()
        while time.monotonic() < deadline:
            current = (count.inner_text(), page.locator(self._ROW).count())
            if current != last:
                last, stable_since = current, time.monotonic()
            elif time.monotonic() - stable_since >= settle_s:
                return
            page.wait_for_timeout(250)


class FormRow:
    _CONFIGURE = "button.up_configureModal"
    _DIALOG = "#basec"
    _DIALOG_PACKAGE = "#s2id_packagelist a.select2-choice"
    _DIALOG_CONFIRM = "button.configchange"

    def __init__(self, page: Page, row: Locator, name: str) -> None:
        self._page = page
        self._row = row
        self.name = name

    @property
    def package(self) -> str:
        return self._row.locator(".more-info .overflow-ellipsis").last.inner_text().strip()

    def is_configurable(self) -> bool:
        return self._row.locator(self._CONFIGURE).is_visible()

    def configure_into(self, package: str) -> None:
        page = self._page
        log.info("Configuring form '%s' (package %s) into package %s", self.name, self.package, package)
        self._row.locator(self._CONFIGURE).click()
        dialog = page.locator(self._DIALOG)
        dialog.wait_for(state="visible")
        pick_select2_option(page, dialog.locator(self._DIALOG_PACKAGE), package)
        chosen = dialog.locator("#packagelist").input_value()
        if chosen != package:
            raise RuntimeError(f"Configure dialog shows package '{chosen}', expected '{package}'")
        log.info("Clicking Configure")
        dialog.locator(self._DIALOG_CONFIRM).click()
        dialog.wait_for(state="hidden")
        log.info("Configure dialog closed")

    def open(self) -> None:
        log.info("Opening form '%s' (package %s)", self.name, self.package)
        self._row.locator("h5 a").first.click()
