"""Runs named flows in one browser session.

Interface: ``run_flows(names, settings) -> None``.
- Opens one browser and runs the steps in registry order, sharing the page.
- Runs each requested step's prerequisites first (see ``FLOWS``), so sign-in always runs.
- Records every run (log, screenshots, HTML report) under artifacts/runs/<timestamp>/.
- If a step fails, the remaining steps are marked skipped and the error is re-raised.
- Keeps the browser open CLOSE_DELAY_SECONDS after the last step, then closes it.
"""

from __future__ import annotations

import logging

from playwright.sync_api import sync_playwright

from grc.config import Settings
from grc.flows import FLOWS, plan as plan_steps
from grc.flows.context import StepContext
from grc.reporting import recorded_run

log = logging.getLogger(__name__)


class UnknownFlowError(Exception):
    """A requested flow name is not registered."""


def run_flows(names: list[str], settings: Settings) -> None:
    unknown = [name for name in names if name not in FLOWS]
    if unknown:
        raise UnknownFlowError(
            f"Unknown flow(s): {', '.join(unknown)}. Available: {', '.join(FLOWS)}"
        )

    plan = plan_steps(names)

    with recorded_run(settings.artifacts_dir) as run:
        log.info("Steps to run: %s", ", ".join(plan))
        log.info("Settings: %s", settings)  # password is excluded from the repr
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=settings.headless,
                slow_mo=settings.slow_mo_ms,
                args=["--start-maximized"],
            )
            # The server uses a self-signed certificate. A visible browser fills the
            # screen; a headless one gets a fixed desktop size so screenshots are readable.
            size = {"viewport": {"width": 1600, "height": 900}} if settings.headless else {"no_viewport": True}
            context = browser.new_context(ignore_https_errors=True, **size)
            context.set_default_timeout(settings.default_timeout_ms)
            page = context.new_page()
            log.info("Browser started (headless=%s)", settings.headless)
            ctx = StepContext(page=page, settings=settings, run_dir=run.dir)
            try:
                for index, name in enumerate(plan):
                    try:
                        with run.step(name, page):
                            FLOWS[name].run(ctx)
                    except Exception:
                        for remaining in plan[index + 1:]:
                            run.skip(remaining)
                        raise
            finally:
                if settings.close_delay_s > 0:
                    log.info("Keeping the browser open %s s before closing", settings.close_delay_s)
                    try:
                        page.wait_for_timeout(settings.close_delay_s * 1000)
                    except Exception:  # browser already gone; nothing to wait for
                        pass
                context.close()
                browser.close()
                log.info("Browser closed")
