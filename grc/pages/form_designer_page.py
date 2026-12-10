"""The Form Designer (opened from the Forms list).

Interface:
    FormDesignerPage(page).wait_until_open("Risk", "GRX")
        Returns once the designer shows that form in that package; raises
        FormDesignerError otherwise. Later steps (add fields, save, validate,
        publish) will be added here.
"""

from __future__ import annotations

import logging

from playwright.sync_api import Page, expect
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from grc.pages.widgets import exact_text

log = logging.getLogger(__name__)


class FormDesignerError(Exception):
    """The Form Designer did not open the expected form."""


class FormDesignerPage:
    _URL = "**/ui/designer/form/**"
    _TOOLBAR = "#form-toolbar"
    _FORM_TITLE = "#form-toolbar .designer-brand-secondary"

    def __init__(self, page: Page) -> None:
        self._page = page

    def appears_within(self, timeout_ms: int) -> bool:
        """True if the browser reaches the Form Designer within ``timeout_ms``."""
        try:
            self._page.wait_for_url(self._URL, timeout=timeout_ms)
        except PlaywrightTimeoutError:
            return False
        return True

    def wait_until_open(self, form_name: str, package: str, timeout_ms: int = 60_000) -> None:
        page = self._page
        log.info("Waiting for the Form Designer to open '%s' in package %s", form_name, package)
        page.wait_for_url(self._URL, timeout=timeout_ms)
        title = page.locator(self._FORM_TITLE)
        # The title reads "UNTITLED FORM" until the form has loaded.
        try:
            expect(title).to_have_text(exact_text(form_name), timeout=timeout_ms)
        except AssertionError as exc:
            shown = title.inner_text().strip() if title.count() else "(no title)"
            raise FormDesignerError(f"Designer opened form '{shown}', expected '{form_name}'") from exc
        try:
            expect(page.locator(self._TOOLBAR).get_by_text(exact_text(package)).first).to_be_visible(
                timeout=timeout_ms
            )
        except AssertionError as exc:
            raise FormDesignerError(f"Designer is not showing package '{package}' for '{form_name}'") from exc
        log.info("Form Designer open: form '%s', package %s, %s", form_name, package, page.url)
