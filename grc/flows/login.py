"""Step 1: sign in to the application, then wait for the home page to settle."""

import logging

from grc.flows.context import StepContext
from grc.pages.login_page import LoginPage

log = logging.getLogger(__name__)


def run(ctx: StepContext) -> None:
    page, settings = ctx.page, ctx.settings
    LoginPage(page, settings.signin_url).login(
        settings.username,
        settings.password,
        timeout_ms=settings.default_timeout_ms,
    )
    log.info("Waiting %s s after login", settings.post_login_wait_s)
    page.wait_for_timeout(settings.post_login_wait_s * 1000)
