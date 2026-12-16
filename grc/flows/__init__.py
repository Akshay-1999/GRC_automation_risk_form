"""Registry of runnable steps.

Every flow has the same shape: ``run(ctx: StepContext) -> None`` (see context.py:
page, settings, run folder, shared state). It receives a signed-in page (except
``login`` itself) and raises on failure. To add a step, write
``grc/flows/<name>.py`` with a ``run`` function and register it below, naming the
steps it needs first in ``requires``. Asking for a step runs its prerequisites
too, so ``python main.py publish_form`` runs the whole chain.
"""

from dataclasses import dataclass
from typing import Callable

from grc.flows import (
    activate_infolet,
    add_fields,
    collect_field_attributes,
    create_report,
    login,
    open_form,
    publish_form,
    update_infolet,
    view_report,
)
from grc.flows.context import StepContext

Flow = Callable[[StepContext], None]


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
    # Infolet steps need only the open form, so they also run alone on fields already published.
    "collect_field_attributes": Step(collect_field_attributes.run, requires=("open_form",)),
    "update_infolet": Step(update_infolet.run, requires=("collect_field_attributes",)),
    "activate_infolet": Step(activate_infolet.run, requires=("update_infolet",)),
    # Needs only sign-in, so it also runs alone on an infolet that is already active.
    "create_report": Step(create_report.run, requires=("login",)),
    # create_report ends by viewing the report; this runs the viewing alone. Changes nothing.
    "view_report": Step(view_report.run, requires=("login",)),
}


# Names for several steps at once. "full": the whole flow, form > infolet > report > view
# (each step reuses what is already extended and extends what is not).
GROUPS: dict[str, tuple[str, ...]] = {
    "full": ("publish_form", "activate_infolet", "create_report"),
}


def plan(names: list[str]) -> list[str]:
    """The requested steps (groups expanded) plus everything they require, in registry order."""
    needed: set[str] = set()
    pending = [step for name in (names or ["login"]) for step in GROUPS.get(name, (name,))]
    while pending:
        name = pending.pop()
        if name not in needed:
            needed.add(name)
            pending.extend(FLOWS[name].requires)
    return [name for name in FLOWS if name in needed]
