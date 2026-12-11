"""Registry of runnable steps.

Every flow has the same shape: ``run(page, settings) -> None``. It receives a
signed-in page (except ``login`` itself) and raises on failure. To add a step,
write ``grc/flows/<name>.py`` with a ``run`` function and register it below,
naming the steps it needs first in ``requires``. Asking for a step runs its
prerequisites too, so ``python main.py publish_form`` runs the whole chain.
"""

from dataclasses import dataclass
from typing import Callable

from playwright.sync_api import Page

from grc.config import Settings
from grc.flows import add_fields, login, open_form, publish_form

Flow = Callable[[Page, Settings], None]


@dataclass(frozen=True)
class Step:
    run: Flow
    requires: tuple[str, ...] = ()


# Order here is the order steps run in when several are requested.
FLOWS: dict[str, Step] = {
    "login": Step(login.run),
    "open_form": Step(open_form.run, requires=("login",)),
    "add_fields": Step(add_fields.run, requires=("open_form",)),
    "publish_form": Step(publish_form.run, requires=("add_fields",)),
}


def plan(names: list[str]) -> list[str]:
    """The requested steps plus everything they require, in registry order."""
    needed: set[str] = set()
    pending = list(names) or ["login"]
    while pending:
        name = pending.pop()
        if name not in needed:
            needed.add(name)
            pending.extend(FLOWS[name].requires)
    return [name for name in FLOWS if name in needed]
