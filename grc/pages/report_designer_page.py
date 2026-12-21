"""The report designer (Edit Report), opened from the Reports list.

Interface:
    designer = ReportDesigner(page)
    designer.wait_until_open("MS_GRX_RISK_INFORMATION_REPORT")
    designer.infolet()                         # the Data Source infolet, "" if none
    designer.choose_infolet("MS GRX Risk Infolet")   # True if it had to be changed
    designer.go_to_data_setup()                # Next (Data Source) > Next (Visualization)
    designer.unassigned_columns()              # infolet columns not in the report yet
    designer.add_all_columns()                 # Add Columns > move all (>>) > apply (check mark)
    designer.labels()                          # Label of each column in Data Setup
    designer.set_label("RISK_ID", "ID")        # edit a Label in the grid (kept on Publish)
    report_labels(page, base_url, "GRC", "MS_GRC_Risk Report")   # {column: label} as saved (API)
    messages = designer.publish()
    designer.cancel()                          # leave without publishing

The designer is one page of collapsible sections (Name & Description, Data Source,
Visualization, Data Setup, ...). Nothing is saved until Publish.
"""

from __future__ import annotations

import logging
import re
import time
from urllib.parse import quote

from playwright.sync_api import Page, expect

from grc.pages.widgets import click_modal_button, dialog_text, error_banner_details, newest_dialog, pick_select2_option

log = logging.getLogger(__name__)

_CONFIRM = re.compile(r"^\s*(ok|yes|publish|confirm|continue)\s*$", re.IGNORECASE)
# "Are you sure you want to leave this page? ..." > Discard and Leave (not Stay on this page).
_LEAVE = re.compile(r"^\s*(discard and leave|discard|leave|ok|yes)\s*$", re.IGNORECASE)


class ReportDesignerError(Exception):
    """The report designer did not behave as expected."""


def report_labels(page: Page, base_url: str, package: str, name: str) -> dict[str, str]:
    """{column name: label} of a report as saved on the server (read-only API call, same session).

    Only columns that are in the report are listed. Raises ReportDesignerError if the server refuses.
    """
    url = f"{base_url}/metricstream/api/7.0/reports/{quote(f'{package}-{name}')}?limited=false"
    response = page.request.get(url)
    if not response.ok:
        raise ReportDesignerError(f"Could not read report '{name}' ({package}): HTTP {response.status}")
    columns = response.json().get("columns") or []
    return {c["name"]: c["display_name"] for c in columns if c.get("name") and c.get("display_name")}


class ReportDesigner:
    _URL = re.compile(r"/ui/designer/report/")
    _NAME = "#name"
    _PUBLISH = "#publishWizard"
    _CANCEL = "#cancelWizard"
    _NAV = "#{section}"                       # left navigation: dataSource, dataSetup, ...
    _DATA_SOURCE_HEADING = "#data-source"
    _DATA_SOURCE = "#dataSourcePanel"
    _VISUALIZATION = "#visualizationPanel"
    _DATA_SETUP = "#columnsPanel"
    _ADD_COLUMNS = "#columnsPanel button[name=addColumns]"
    _CHOOSER = "#add-columns-div"
    _UNASSIGNED = "#unAssignedColumns option"
    _ASSIGNED = "#assignedColumns option"

    def __init__(self, page: Page) -> None:
        self._page = page

    def wait_until_open(self, name: str, timeout_ms: int = 60_000) -> None:
        page = self._page
        try:
            page.wait_for_url(self._URL, timeout=timeout_ms)
            expect(page.locator(self._PUBLISH)).to_be_visible(timeout=timeout_ms)
            expect(page.locator(self._NAME)).to_have_value(re.compile(rf"^\s*{re.escape(name)}\s*$", re.I), timeout=timeout_ms)
        except AssertionError as exc:
            shown = page.locator(self._NAME).input_value() if page.locator(self._NAME).count() else "?"
            raise ReportDesignerError(f"The designer did not open report '{name}' (it shows '{shown}')") from exc
        log.info("Report designer open: %s", name)

    def infolet(self, timeout_ms: int = 30_000) -> str:
        """The infolet named in the Data Source heading ("Infolet: <name>"), "" if none is assigned.

        The heading is filled in after the designer appears: wait until it names something
        (an infolet, or "No Infolet assigned") so an empty heading is not read as "none".
        """
        heading = self._page.locator(self._DATA_SOURCE_HEADING)
        try:
            expect(heading).to_contain_text(re.compile(r"Infolet:\s*\S"), timeout=timeout_ms)
        except AssertionError:
            raise ReportDesignerError(
                f"The Data Source heading did not name an infolet: '{heading.inner_text().strip()}'"
            ) from None
        text = heading.inner_text()
        match = re.search(r"Infolet:\s*(.+)", text)
        name = match.group(1).splitlines()[0].strip() if match else ""
        return "" if not name or name.lower().startswith("no infolet") else name

    def choose_infolet(self, name: str, timeout_ms: int = 30_000) -> bool:
        """Make ``name`` the Data Source. Returns False if it already was.

        Changing it removes the current infolet (the X on its card) and picks the new one in
        Choose Infolet; MetricStream then clears the report's columns.
        """
        page = self._page
        self._open_section("dataSource", self._DATA_SOURCE)
        current = self.infolet()
        if current.lower() == name.lower():
            log.info("Data Source is already infolet '%s'", name)
            return False
        log.info("Changing Data Source from infolet '%s' to '%s'", current or "(none)", name)
        panel = page.locator(self._DATA_SOURCE)
        if current:
            panel.locator(".wizard-chip__close").first.click()
        opener = panel.locator(".select2-choice").first
        opener.wait_for(state="visible", timeout=timeout_ms)
        pick_select2_option(page, opener, name)
        try:
            expect(panel).to_contain_text(name, timeout=timeout_ms)
        except AssertionError:
            raise ReportDesignerError(f"Data Source did not take infolet '{name}'") from None
        log.info("Data Source infolet: %s (%s)", name, self._columns_available())
        return True

    def go_to_data_setup(self, timeout_ms: int = 30_000) -> None:
        """Next from Data Source, Next from Visualization: the Data Setup section."""
        page = self._page
        self._open_section("dataSource", self._DATA_SOURCE)
        page.locator(self._DATA_SOURCE).get_by_role("button", name="Next").click()
        page.locator(self._VISUALIZATION).wait_for(state="visible", timeout=timeout_ms)
        page.locator(self._VISUALIZATION).get_by_role("button", name="Next").click()
        page.locator(self._ADD_COLUMNS).wait_for(state="visible", timeout=timeout_ms)
        log.info("On Data Setup")

    # In a Data Setup row, the first editable cell shown is the Label (the Column Name cell is hidden).
    _LABEL_CELL = "td.string-cell.editable.renderable"

    def labels(self) -> list[str]:
        """The Label of every column in Data Setup, top to bottom ("" for rows without one)."""
        return self._page.evaluate(
            """([panel, cell]) => [...document.querySelectorAll(panel + ' tr')].map(r => {
                const c = r.querySelector(cell); return c ? c.innerText.trim() : ''; })""",
            [self._DATA_SETUP, self._LABEL_CELL],
        )

    def set_label(self, current: str, new: str) -> bool:
        """Change the Label of the column labelled ``current`` to ``new`` (Data Setup grid).

        Returns False, changing nothing, when no column or more than one column has that label.
        The change is kept only when the report is published.
        """
        page = self._page
        labels = self.labels()  # one entry per row of the panel, so the index is the row's
        if labels.count(current) != 1:
            log.info("Label '%s': %d columns have it; not changed", current, labels.count(current))
            return False
        row = page.locator(f"{self._DATA_SETUP} tr").nth(labels.index(current))
        cell = row.locator(self._LABEL_CELL).first
        cell.scroll_into_view_if_needed()
        cell.click()
        box = cell.locator("input")
        box.wait_for(state="visible")
        box.fill(new)
        box.press("Enter")
        try:
            expect(cell).to_have_text(new)
        except AssertionError:
            raise ReportDesignerError(f"Label '{current}' did not change to '{new}'") from None
        log.info("Label %s -> %s", current, new)
        return True

    def unassigned_columns(self) -> list[str]:
        """Infolet columns not in the report yet, as Add Columns lists them (the chooser is closed again)."""
        self._open_chooser()
        names = self._options(self._UNASSIGNED)
        self._page.locator(f"{self._CHOOSER} .btn-close").click()
        return names

    def add_all_columns(self, timeout_ms: int = 30_000) -> list[str]:
        """Add Columns > move every column across (>>) > apply. Returns the columns added."""
        page = self._page
        self._open_chooser()
        available = self._options(self._UNASSIGNED)
        if not available:
            log.info("Add Columns: every infolet column is already in the report")
            page.locator(f"{self._CHOOSER} .btn-close").click()
            return []
        page.locator(f"{self._CHOOSER} button.addAll").click()
        left = self._options(self._UNASSIGNED)
        if left:
            raise ReportDesignerError(f"Add Columns: not moved across: {', '.join(left)}")
        page.locator(f"{self._CHOOSER} button.apply").click()
        page.locator(self._CHOOSER).wait_for(state="hidden", timeout=timeout_ms)
        log.info("Added %d column(s): %s", len(available), ", ".join(available))
        return available

    def publish(self, timeout_ms: int = 120_000, settle_ms: int = 5_000) -> list[str]:
        """Click Publish and answer any dialog. Returns every message shown, as shown.

        Returns when the designer closes (MetricStream goes back to the list), or when it stays
        open ``settle_ms`` after a message; whether publishing worked is for the caller to check.
        """
        page = self._page
        seen: list[str] = []
        before = set(error_banner_details(page))
        log.info("Clicking Publish")
        page.locator(self._PUBLISH).click()
        deadline = time.monotonic() + timeout_ms / 1000
        handled, last_message = 0, 0.0
        while time.monotonic() < deadline:
            if not self._URL.search(page.url) or not page.locator(self._PUBLISH).is_visible():
                log.info("Designer closed after Publish")
                return seen
            dialog = newest_dialog(page)
            if dialog is not None:
                text = dialog_text(dialog)
                if not text:
                    continue  # it closed before it could be read
                seen.append(text)
                log.info("Publish dialog: %s", text)
                if handled >= 3:
                    raise ReportDesignerError(f"Publish: too many dialogs; last one: {text}")
                click_modal_button(dialog, _CONFIRM)
                dialog.wait_for(state="hidden")
                handled += 1
                last_message = time.monotonic()
                continue
            for line in error_banner_details(page):
                if line not in before:
                    before.add(line)
                    seen.append(line)
                    log.info("Publish message: %s", line)
                    last_message = time.monotonic()
            if seen and time.monotonic() - last_message > settle_ms / 1000:
                log.info("Designer still open after Publish")
                return seen
            page.wait_for_timeout(500)
        log.info("Designer still open %d s after Publish", timeout_ms // 1000)
        return seen

    def is_open(self) -> bool:
        return bool(self._URL.search(self._page.url)) and self._page.locator(self._PUBLISH).is_visible()

    def cancel(self) -> None:
        """Leave the designer without publishing (confirms a "discard changes" question)."""
        page = self._page
        page.locator(self._CANCEL).click()
        dialog = newest_dialog(page, timeout_ms=3_000)
        if dialog is not None:
            log.info("Cancel: %s", dialog_text(dialog))
            click_modal_button(dialog, _LEAVE)
        log.info("Left the designer without publishing")

    def _open_section(self, nav_id: str, panel: str) -> None:
        page = self._page
        if not page.locator(panel).is_visible():
            page.locator(self._NAV.format(section=nav_id)).click()
            page.locator(panel).wait_for(state="visible")

    def _open_chooser(self) -> None:
        page = self._page
        if not page.locator(self._ADD_COLUMNS).is_visible():
            self._open_section("dataSetup", self._DATA_SETUP)
        page.locator(self._ADD_COLUMNS).click()
        page.locator(self._CHOOSER).wait_for(state="visible")

    def _options(self, selector: str) -> list[str]:
        return [text.strip() for text in self._page.locator(selector).all_inner_texts() if text.strip()]

    def _columns_available(self) -> str:
        text = self._page.locator(self._DATA_SOURCE).inner_text()
        match = re.search(r"(\d+)\s+Columns", text)
        return f"{match.group(1)} columns" if match else "column count not shown"
