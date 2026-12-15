"""Step 5c: save the infolet's columns and activate it.

Runs after update_infolet (its prerequisite), so the SQL is already checked:
1. If update_infolet only previewed the SQL (INFOLET_SAVE=false), stop: an unsaved SQL
   must not be activated.
2. If the infolet is already Active, there is nothing to do.
3. Open it > Columns page. Every new field must be listed as a column, under its alias
   (Unique Name without INFOLET_ALIAS_STRIP_PREFIX). Save Changes; any dialog is recorded
   word for word in infolet_columns_save.txt (e.g. a reserved column label like CREATED_BY).
4. Three-dot menu > Activate. Passes when the row shows the green Active label; otherwise
   fails with what MetricStream showed.

Evidence in the run folder: infolet_columns.json, infolet_columns_save.txt.
"""

import json
import logging

from grc import infolet_sql
from grc.flows.collect_field_attributes import STATE_KEY
from grc.flows.context import StepContext
from grc.flows.update_infolet import SQL_UP_TO_DATE, find_infolet
from grc.model import FieldAttributes

log = logging.getLogger(__name__)


class InfoletColumnsError(Exception):
    """A new field is not on the infolet's Columns page."""


def run(ctx: StepContext) -> None:
    settings = ctx.settings
    if ctx.state.get(SQL_UP_TO_DATE) is False:
        raise RuntimeError(
            "The updated SQL was only validated, not saved (INFOLET_SAVE=false): "
            "set INFOLET_SAVE=true before activating the infolet"
        )
    attributes: list[FieldAttributes] = ctx.state.get(STATE_KEY) or []

    row = find_infolet(ctx)
    log.info("Infolet '%s' status: %s", row.name, row.status())
    if row.is_active():
        log.info("Infolet is already active: nothing to do")
        return

    editor = row.open()
    editor.go_to_columns()
    columns = editor.columns()
    (ctx.run_dir / "infolet_columns.json").write_text(json.dumps(columns, indent=2), encoding="utf-8")

    expected = [infolet_sql.column_alias(a, settings.infolet_alias_strip_prefix) for a in attributes]
    listed = {name.upper() for name in columns}
    absent = [alias for alias in expected if alias.upper() not in listed]
    if absent:
        editor.discard()
        raise InfoletColumnsError(
            f"Not on the Columns page: {', '.join(absent)} "
            f"(the SQL's column aliases may differ; see infolet_columns.json)"
        )
    for alias in expected:
        log.info("Column %s is listed (label: %s)", alias, columns.get(alias) or columns.get(alias.upper()))

    messages = editor.save()
    (ctx.run_dir / "infolet_columns_save.txt").write_text("\n".join(messages) + "\n", encoding="utf-8")
    if editor.is_open():
        # Not necessarily a failure: the outcome is judged by Activate below, which
        # MetricStream refuses (with its reason, reported as shown) if columns were not saved.
        log.info("Editor still open after Save Changes (%s); closing it", " | ".join(messages) or "no message")
        editor.discard()
    else:
        log.info("Columns saved (%d columns)", len(columns))

    find_infolet(ctx).activate()
