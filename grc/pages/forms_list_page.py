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
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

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
        self._clear_packages(package_filter)
        if package:
            pick_select2_option(page, package_filter.locator("input.select2-input"), package)

        before = self._results_snapshot()
        page.locator(self._APPLY).click()
        self._wait_for_results(previous=before)
        log.info("Filter applied: %s", page.locator(self._RESULT_COUNT).first.inner_text().strip())

    @staticmethod
    def _clear_packages(package_filter: Locator, attempts: int = 10) -> None:
        """Remove every chosen package from the filter.

        The filter panel re-draws while a chip is removed, so a click can land on a chip that is
        then replaced, or already gone: each round clicks briefly and then counts the chips again.
        """
        chips = package_filter.locator(".select2-search-choice-close")
        for _ in range(attempts):
            if chips.count() == 0:
                return
            try:
                chips.first.click(timeout=2_000)
            except PlaywrightTimeoutError:
                pass  # re-drawn or already removed: count again
        if chips.count():
            raise RuntimeError(f"Could not clear the package filter ({chips.count()} package(s) still chosen)")

    def row(self, name: str, package: str | None = None, prefer_configurable: bool = False) -> FormRow | None:
        """The form titled exactly ``name``, or None.

        ``package``: only a row in that package counts, so a list that still shows other
        packages (e.g. the original form in GRC) can never hand back the wrong form.
        ``prefer_configurable``: when several match, take one with a Configure button.
        """
        rows = self._page.locator(self._ROW).filter(
            has=self._page.locator(self._ROW_TITLE, has_text=exact_text(name))
        )
        matches = [FormRow(self._page, rows.nth(i), name) for i in range(rows.count())]
        if package:
            others = [m.package for m in matches if m.package.lower() != package.lower()]
            if others:
                log.info("Ignoring '%s' in other package(s): %s", name, ", ".join(others))
            matches = [m for m in matches if m.package.lower() == package.lower()]
        if not matches:
            log.info("No form named '%s'%s in the results", name, f" in package {package}" if package else "")
            return None
        if prefer_configurable:
            matches.sort(key=lambda m: not m.is_configurable())
        if len(matches) > 1:
            log.warning("%d forms named '%s'; using the one in package %s", len(matches), name, matches[0].package)
        return matches[0]

    def _results_snapshot(self) -> tuple[str, int] | None:
        count = self._page.locator(self._RESULT_COUNT).first
        if not count.is_visible():
            return None
        return count.inner_text(), self._page.locator(self._ROW).count()

    def _wait_for_results(
        self,
        previous: tuple[str, int] | None = None,
        settle_s: float = 1.5,
        change_timeout_s: float = 10,
        timeout_s: float = 30,
    ) -> None:
        """Wait until the list has changed from ``previous`` (the list before Apply), then
        until the 'N Forms found' text stops changing.

        If it does not change within ``change_timeout_s`` (a new filter can match the same
        number of forms), carry on: row(..., package=...) still refuses other packages.
        """
        page = self._page
        count = page.locator(self._RESULT_COUNT).first
        count.wait_for(state="visible", timeout=timeout_s * 1000)
        deadline = time.monotonic() + change_timeout_s
        if previous is not None:
            while self._results_snapshot() == previous and time.monotonic() < deadline:
                page.wait_for_timeout(250)
            if self._results_snapshot() == previous:
                log.info("Result list unchanged after Apply (%s); using it as shown", previous[0].strip())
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
        # An extended form's row can also hold a hidden link to its derived copy: click the visible one.
        self._row.locator("h5 a:visible").first.click()
