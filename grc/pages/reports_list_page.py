"""Settings > Configuration > Reports: the list of reports.

Interface:
    reports = ReportsListPage(page)              # page must already be on the Reports list
    reports.search("MS_GRC_Risk Report", package="GRC")
    row = reports.row("MS_GRC_Risk Report", "GRC")   # by Name and package, or None
    row.duplicate(title="Risk Information Report", name="MS_GRX_RISK_INFORMATION_REPORT", package="GRX")
    designer = row.open()                        # the report designer (Edit Report)
    viewer = row.view()                          # play button: the report with its data

A row is identified by the report's Name and package, read from its link
(``/designer/report/<PACKAGE>-<Name>``), not by its title: titles are not unique
(the GRC and GRX packages both have a "PERMIT / LICENSE REPORT").
"""

from __future__ import annotations

import logging
import re
from urllib.parse import unquote

from playwright.sync_api import Locator, Page, expect

from grc.pages.report_designer_page import ReportDesigner
from grc.pages.report_viewer_page import ReportViewer, ReportViewError
from grc.pages.duplicate_dialog import DuplicateDialog, DuplicateError
from grc.pages.widgets import pick_select2_option

log = logging.getLogger(__name__)

_LINK = re.compile(r"/designer/report/([^-/]+)-(.+?)\s*$")


class ReportsListError(Exception):
    """The Reports list did not behave as expected."""


class ReportDuplicateError(Exception):
    """MetricStream did not duplicate the report."""


class ReportsListPage:
    _URL = "**/ui/admin/reports**"
    _SEARCH = "#reports_reports"
    _PACKAGE = "#s2id_packages_packages"  # the filter panel's Package picker
    _APPLY = 'button[data-action="apply"]'
    _ROW = ".asset-body"
    _ROW_TITLE = "a.asset-item-title"

    def __init__(self, page: Page) -> None:
        self._page = page
        page.wait_for_url(self._URL)
        page.locator(self._SEARCH).wait_for(state="visible")

    @classmethod
    def is_showing(cls, page: Page) -> bool:
        """True if the page is on the Reports list already (no need to go through the menu)."""
        return "/ui/admin/reports" in page.url and page.locator(cls._SEARCH).is_visible()

    def search(self, text: str, package: str | None = None, timeout_ms: int = 30_000) -> None:
        """Filter by ``text`` and, if given, exactly one package; returns once the results are drawn.

        Rows on screen are marked first and only rows drawn after Apply Filters are accepted,
        so a list left over from an earlier search is never read as the result.
        """
        page = self._page
        log.info("Searching reports for '%s'%s", text, f" in package {package}" if package else "")
        picker = page.locator(self._PACKAGE)
        # Packages chosen earlier stay in the filter between visits: Reset Filters clears them
        # (removing one by one makes MetricStream redraw the panel under the next click).
        self._close_pickers()
        if picker.locator(".select2-search-choice").count():
            page.get_by_text("Reset Filters", exact=True).click()
            expect(picker.locator(".select2-search-choice")).to_have_count(0, timeout=timeout_ms)
            page.wait_for_load_state("networkidle", timeout=timeout_ms)
        page.locator(self._SEARCH).fill(text)
        if package:
            pick_select2_option(page, picker.locator("input.select2-input"), package)
            self._close_pickers()  # the picker stays open after a choice and covers Apply
        page.evaluate(
            "sel => document.querySelectorAll(sel).forEach(e => e.setAttribute('data-grc-stale', '1'))",
            self._ROW,
        )
        page.locator(self._APPLY).click()
        try:
            page.wait_for_function(
                "row => !document.querySelector(row + '[data-grc-stale]')", arg=self._ROW, timeout=timeout_ms
            )
            page.wait_for_load_state("networkidle", timeout=timeout_ms)
        except Exception:
            raise ReportsListError(f"The Reports list did not show the results for '{text}'") from None
        log.info("%d report(s) listed", page.locator(self._ROW).count())

    def _close_pickers(self) -> None:
        """Close an open dropdown list: its invisible overlay would take the next click."""
        page = self._page
        mask = page.locator("#select2-drop-mask")
        if mask.count() and mask.is_visible():
            page.keyboard.press("Escape")
            mask.wait_for(state="hidden", timeout=5_000)

    def rows(self) -> list[ReportRow]:
        found = []
        for element in self._page.locator(self._ROW).all():
            link = element.locator(self._ROW_TITLE).first
            match = _LINK.search(unquote(link.get_attribute("href") or ""))
            if match:
                found.append(ReportRow(self._page, element, link.inner_text().strip(), match.group(2), match.group(1)))
        return found

    def row(self, name: str, package: str) -> ReportRow | None:
        matches = [r for r in self.rows() if r.name.lower() == name.lower() and r.package.lower() == package.lower()]
        if not matches:
            log.info("No report named '%s' in package %s", name, package)
            return None
        return matches[0]


class ReportRow:
    _MENU_BUTTON = "button.dropdown-toggle"
    _DUPLICATE = 'a[data-action="duplicateReport"]'

    def __init__(self, page: Page, element: Locator, title: str, name: str, package: str) -> None:
        self._page = page
        self._row = element
        self.title, self.name, self.package = title, name, package

    def __repr__(self) -> str:
        return f"ReportRow({self.title!r}, name={self.name!r}, package={self.package!r})"

    def open(self) -> ReportDesigner:
        log.info("Opening report '%s' (%s, package %s)", self.title, self.name, self.package)
        self._row.locator("a.asset-item-title").first.click()
        designer = ReportDesigner(self._page)
        designer.wait_until_open(self.name)
        return designer

    def view(self, timeout_ms: int = 120_000) -> ReportViewer:
        """Play button (right of the row): open the report and wait for its data."""
        page = self._page
        log.info("Viewing report '%s' (%s, package %s)", self.title, self.name, self.package)
        play = self._row.locator('a.btn[href^="/report/"]').or_(self._row.locator("a:has(.icn-play)")).first
        try:
            with page.expect_response(
                lambda r: r.request.method == "POST" and re.search(r"/reports/\d+/data$", r.url) is not None,
                timeout=timeout_ms,
            ) as data:
                play.click()
        except Exception:
            raise ReportViewError(f"Report '{self.title}' did not load its data") from None
        if not data.value.ok:
            raise ReportViewError(f"Report '{self.title}': loading its data failed (HTTP {data.value.status})")
        viewer = ReportViewer(page)
        viewer.wait_until_open(self.title)
        return viewer

    def duplicate(self, title: str, name: str, package: str, timeout_ms: int = 60_000) -> list[str]:
        """Three-dot menu > Duplicate, fill Title, Name and Package, click Duplicate.

        Returns the messages MetricStream showed. Whether the copy exists is for the caller
        to check (search for it); a dialog that stays open is reported with its errors.
        """
        log.info("Duplicating '%s' as '%s' (%s) in package %s", self.title, title, name, package)
        self._row.locator(self._MENU_BUTTON).click()
        self._row.locator(self._DUPLICATE).click()
        dialog = DuplicateDialog.wait_for(self._page, "Duplicate Report")
        try:
            dialog.fill(title, name)
            dialog.set_package(package)
            return dialog.submit(timeout_ms)
        except DuplicateError as exc:
            raise ReportDuplicateError(str(exc)) from None
