"""MetricStream sign-in page.

Interface: ``LoginPage(page, signin_url).login(username, password)``.
Returns once the browser has left the sign-in page and the home page has finished
loading (network idle); raises LoginError with the application's own message otherwise. Selectors and wait logic stay in here.
"""

from __future__ import annotations

import logging
import time

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

SIGNIN_PATH_MARKER = "signin.jsp"

log = logging.getLogger(__name__)


class LoginError(Exception):
    """Sign-in did not succeed."""


class LoginPage:
    _USERNAME = "#username"
    _PASSWORD = "#passwordHolder"
    _SUBMIT = "#passwordLoginBtn"
    _ERROR = "#errorMsgBox, label.errorTextBg"

    def __init__(self, page: Page, signin_url: str) -> None:
        self._page = page
        self._signin_url = signin_url

    def login(self, username: str, password: str, timeout_ms: int = 30_000) -> None:
        page = self._page
        log.info("Opening sign-in page %s", self._signin_url)
        page.goto(self._signin_url)
        log.info("Entering username '%s'", username)
        page.locator(self._USERNAME).fill(username)
        log.info("Entering password")
        page.locator(self._PASSWORD).fill(password)
        log.info("Clicking Sign In")
        page.locator(self._SUBMIT).click()
        self._wait_for_outcome(timeout_ms)
        log.info("Signed in; landed on %s", page.url)
        log.info("Waiting for the home page to finish loading")
        page.wait_for_load_state("networkidle", timeout=timeout_ms)
        log.info("Home page loaded")

    def _wait_for_outcome(self, timeout_ms: int) -> None:
        """Wait until we leave the sign-in page, or the page shows an error."""
        page = self._page
        deadline = time.monotonic() + timeout_ms / 1000
        while time.monotonic() < deadline:
            if SIGNIN_PATH_MARKER not in page.url:
                page.wait_for_load_state("domcontentloaded")
                return
            message = self._visible_error()
            if message:
                raise LoginError(f"Sign-in rejected: {message}")
            page.wait_for_timeout(250)
        raise LoginError(f"Still on the sign-in page after {timeout_ms} ms")

    def _visible_error(self) -> str | None:
        try:
            for error in self._page.locator(self._ERROR).all():
                if error.is_visible():
                    text = error.inner_text().strip()
                    if text:
                        return text
        except PlaywrightError:
            # The page is navigating; check again on the next tick.
            return None
        return None
