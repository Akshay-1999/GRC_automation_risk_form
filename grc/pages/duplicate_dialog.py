"""The "Duplicate ..." dialog shared by the Reports and Infolets lists.

Both lists open the same kind of dialog from a row's three-dot menu (Reports: Duplicate,
Infolets: Copy): Title, Name, a Package picker with a "+" button that opens SELECT PACKAGE,
and Duplicate / Cancel buttons. The Infolets one also has an Infolet Group, which MetricStream sets from the package.

Interface:
    dialog = DuplicateDialog.wait_for(page, "Duplicate Infolet")
    dialog.fill(title="...", name="...")
    dialog.set_package("GRX")
    dialog.groups()                            # Infolet Group(s) shown (Infolets only)
    messages = dialog.submit()                 # returns what MetricStream showed
"""

from __future__ import annotations

import logging
import time

from playwright.sync_api import Locator, Page

from grc.pages.widgets import dialog_text, error_banner_details, exact_text, newest_dialog

log = logging.getLogger(__name__)


class DuplicateError(Exception):
    """MetricStream did not take a value or did not make the copy."""


class DuplicateDialog:
    _PACKAGE = "[id^=s2id_package]"       # #s2id_packageList (infolets) or the report's package picker
    _GROUP = "#s2id_infoletGroup"

    def __init__(self, page: Page, dialog: Locator, heading: str) -> None:
        self._page = page
        self._dialog = dialog
        self.heading = heading

    @classmethod
    def wait_for(cls, page: Page, heading: str) -> DuplicateDialog:
        dialog = page.locator(".modal:visible").filter(has_text=heading).last
        dialog.wait_for(state="visible")
        return cls(page, dialog, heading)

    def fill(self, title: str, name: str) -> None:
        self._dialog.locator("#title").fill(title)
        self._dialog.locator("#name").fill(name)

    # ---- package -------------------------------------------------------------------------

    def chosen_package(self) -> str:
        dialog = self._dialog
        chosen = dialog.locator(f"{self._PACKAGE} .select2-chosen")
        if chosen.count() == 0:
            chosen = dialog.locator(".select2-chosen")
        if chosen.count():
            return chosen.first.inner_text().strip()
        return dialog.locator("select").first.evaluate("s => s.options[s.selectedIndex]?.text || ''").strip()

    def set_package(self, package: str) -> None:
        if self.chosen_package().lower() != package.lower():
            self._pick_package(package)
        chosen = self.chosen_package()
        if chosen.lower() != package.lower():
            raise DuplicateError(f"Package {package} was not taken (the dialog shows '{chosen}')")

    def _pick_package(self, package: str) -> None:
        page = self._page
        self._dialog.locator(".icn-plus").first.click()
        picker = page.locator(".modal:visible").filter(has=page.locator("input[name=lovSelect]")).last
        picker.wait_for(state="visible")
        search = picker.locator("input.popupSearchbox")
        rows = picker.locator("tr:has(input[name=lovSelect])")
        # Type only once the first page of packages has loaded: loading clears the box.
        rows.first.wait_for(state="visible", timeout=30_000)
        row = rows.filter(has=page.locator("td", has_text=exact_text(package)))
        for attempt in range(1, 4):
            search.fill(package)
            search.press("Enter")
            try:
                row.first.wait_for(state="visible", timeout=5_000)
                break
            except Exception:
                shown = search.input_value()
                log.info("Select Package: %s not listed yet (search box shows '%s'); attempt %d", package, shown, attempt)
        else:
            raise DuplicateError(f"Package {package} is not offered in Select Package") from None
        row.first.locator("input[name=lovSelect]").check()
        picker.locator("#done").click()
        picker.wait_for(state="hidden")
        log.info("Package %s selected", package)

    # ---- infolet group -------------------------------------------------------------------

    def groups(self) -> list[str]:
        return [t.strip() for t in self._dialog.locator(f"{self._GROUP} .select2-search-choice").all_inner_texts()]

    # ---- submit / cancel -----------------------------------------------------------------

    def submit(self, timeout_ms: int = 60_000) -> list[str]:
        """Click Duplicate. Returns the messages shown once the dialog closes; raises
        DuplicateError with MetricStream's messages if it stays open."""
        page, dialog = self._page, self._dialog
        before = set(error_banner_details(page))
        dialog.locator("button#done").click()
        seen: list[str] = []
        deadline = time.monotonic() + timeout_ms / 1000
        while time.monotonic() < deadline:
            if not dialog.is_visible():
                log.info("%s dialog closed", self.heading)
                return seen
            for line in error_banner_details(page) + self._field_errors():
                if line not in before:
                    before.add(line)
                    seen.append(line)
                    log.info("Duplicate message: %s", line)
            other = newest_dialog(page)
            if other is not None and other.filter(has_text=self.heading).count() == 0:
                text = dialog_text(other)
                if text and text not in seen:
                    seen.append(text)
                    log.info("Duplicate dialog: %s", text)
            if seen:
                break
            page.wait_for_timeout(500)
        raise DuplicateError(
            f"MetricStream did not make the copy: {' | '.join(seen) or 'the dialog stayed open with no message'}"
        )

    def cancel(self) -> None:
        self._dialog.locator("#cancel").click()
        self._dialog.wait_for(state="hidden")

    def _field_errors(self) -> list[str]:
        """Inline field errors in the dialog (e.g. a name that is taken), as shown."""
        try:
            return self._dialog.evaluate(
                """d => [...d.querySelectorAll('.error, .help-block, .text-danger, [class*=error-msg]')]
                     .filter(e => e.offsetParent && e.textContent.trim())
                     .map(e => e.textContent.replace(/\\s+/g, ' ').trim())"""
            )
        except Exception:
            return []  # the dialog closed meanwhile
