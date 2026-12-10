"""Step 1: sign in to the application, then wait for the home page to settle."""

import logging

from playwright.sync_api import Page

from grc.config import Settings
from grc.pages.login_page import LoginPage

log = logging.getLogger(__name__)


def run(page: Page, settings: Settings) -> None:
    LoginPage(page, settings.signin_url).login(
        settings.username,
        settings.password,
        timeout_ms=settings.default_timeout_ms,
    )
    log.info("Waiting %s s after login", settings.post_login_wait_s)
    page.wait_for_timeout(settings.post_login_wait_s * 1000)
