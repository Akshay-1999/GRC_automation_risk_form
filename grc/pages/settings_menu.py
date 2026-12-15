"""The Application Settings menu (wrench icon in the top bar).

Interface: ``open_configuration(page, item)``, where ``item`` is a link under the
Configuration tab exactly as shown, e.g. "Forms", "Infolets", "Reports".
Returns once the link has been clicked; the target page's own object should
wait for its content.
"""

from __future__ import annotations

import logging

from playwright.sync_api import Page

log = logging.getLogger(__name__)

_SETTINGS_ICON = 'a[aria-label^="Application Settings"]'
_CONFIGURATION_TAB = '#settings a[href="#Configurations"]'


def open_configuration(page: Page, item: str) -> None:
    log.info("Opening Settings > Configuration > %s", item)
    tab = page.locator(_CONFIGURATION_TAB)
    for attempt in range(2):
        page.locator(_SETTINGS_ICON).click()
        try:
            tab.wait_for(state="visible", timeout=5_000)
            break
        except Exception:
            # The first click can be spent closing something on the page (e.g. a focused
            # dropdown) instead of opening the menu: close it and try once more.
            if attempt:
                raise
            log.info("Settings menu did not open; trying again")
            page.keyboard.press("Escape")
    tab.click()
    page.locator(f'#settings a[title="{item}"]').click()
