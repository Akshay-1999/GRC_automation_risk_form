"""Registry of runnable steps.

Every flow has the same shape: ``run(page, settings) -> None``. It receives a
signed-in page (except ``login`` itself) and raises on failure. To add a step,
write ``grc/flows/<name>.py`` with a ``run`` function and register it below.
"""

from typing import Callable

from playwright.sync_api import Page

from grc.config import Settings
from grc.flows import login, open_form

Flow = Callable[[Page, Settings], None]

# Order here is the order steps run in when several are requested.
FLOWS: dict[str, Flow] = {
    "login": login.run,
    "open_form": open_form.run,
}
