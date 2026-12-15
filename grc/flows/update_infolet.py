"""Step 5b: add the new fields to the infolet's SQL expression, validate it, and save it.

1. Settings > Configuration > Infolets, search INFOLET_NAME.
2. If it is Active, deactivate it (three-dot menu > Deactivate); otherwise carry on.
3. Open it (Edit Infolet), Next to the Configuration page.
4. For each field from step 5a whose Mapping Attribute is not in the SQL yet, ask the LLM
   (LLM_PROVIDER) to add it. Fields already in the SQL are skipped, so reruns add nothing twice.
5. Put the updated SQL in the expression box and click Validate. Fails with the message
   MetricStream showed unless it says "Valid Infolet".
6. INFOLET_SAVE=true: Save Changes, then reopen the infolet and check every new column is
   in the saved SQL (the save is judged by that, not by any message's wording).
   INFOLET_SAVE=false (default): stop after Validate; nothing is saved.

Evidence in the run folder: infolet_sql_original.sql, infolet_sql_updated.sql,
llm_prompt.txt, llm_reply.txt, infolet_validation.txt, infolet_save.txt.
"""

import logging

from grc import infolet_sql
from grc.flows.collect_field_attributes import STATE_KEY
from grc.flows.context import StepContext
from grc.llm import get_provider
from grc.model import FieldAttributes
from grc.pages.infolet_editor_page import InfoletEditor
from grc.pages.infolets_list_page import InfoletRow, InfoletsListPage
from grc.pages.settings_menu import open_configuration

log = logging.getLogger(__name__)

# ctx.state key: True when the infolet's saved SQL already has every field (nothing to add, or
# added and saved); False when the updated SQL was only validated (INFOLET_SAVE=false).
SQL_UP_TO_DATE = "infolet_sql_up_to_date"


class InfoletNotFoundError(Exception):
    """INFOLET_NAME is not in the Infolets list."""


class InfoletValidationError(Exception):
    """MetricStream did not accept the updated SQL expression."""


class InfoletSaveError(Exception):
    """After Save Changes, the saved SQL does not contain the new columns."""


def run(ctx: StepContext) -> None:
    settings = ctx.settings
    attributes: list[FieldAttributes] = ctx.state.get(STATE_KEY)
    if not attributes:
        raise RuntimeError("No field attributes: the collect_field_attributes step must run first")

    row = find_infolet(ctx)
    log.info("Infolet '%s' status: %s", row.name, row.status())
    if row.is_active():
        row.deactivate()
    else:
        log.info("Infolet is not active: no need to deactivate")

    editor = open_infolet_configuration(row)
    original = editor.sql()
    (ctx.run_dir / "infolet_sql_original.sql").write_text(original, encoding="utf-8")

    missing = infolet_sql.missing_columns(original, attributes)
    for attr in attributes:
        if attr not in missing:
            log.info("'%s' (%s) is already in the SQL: skipping", attr.label, attr.mapping_attribute)

    if missing:
        template = settings.llm.prompt_file.read_text(encoding="utf-8")
        updated = infolet_sql.add_columns(
            get_provider(settings.llm), template, original, missing,
            hints=settings.infolet_sql_hints, evidence_dir=ctx.run_dir,
            alias_strip_prefix=settings.infolet_alias_strip_prefix,
        )
        (ctx.run_dir / "infolet_sql_updated.sql").write_text(updated, encoding="utf-8")
        editor.set_sql(updated)
    else:
        log.info("All fields are already in the SQL: no LLM call needed")

    result = editor.validate()
    (ctx.run_dir / "infolet_validation.txt").write_text(
        f"{'VALID' if result.valid else 'INVALID'}\n{result.message}\n", encoding="utf-8"
    )
    if not result.valid:
        raise InfoletValidationError(f"MetricStream rejected the SQL expression: {result.message}")
    log.info("Infolet SQL is valid: %s", result.message)

    if not missing:
        ctx.state[SQL_UP_TO_DATE] = True
        editor.discard()
        log.info("Nothing to save: the SQL already has every field")
        return
    if not settings.infolet_save:
        ctx.state[SQL_UP_TO_DATE] = False
        log.info("Not saved (INFOLET_SAVE=false): set INFOLET_SAVE=true to save the updated SQL")
        return

    messages = editor.save()
    (ctx.run_dir / "infolet_save.txt").write_text("\n".join(messages) + "\n", encoding="utf-8")
    if editor.is_open():
        editor.discard()
    _verify_saved(ctx, missing, messages)
    ctx.state[SQL_UP_TO_DATE] = True


def find_infolet(ctx: StepContext) -> InfoletRow:
    name = ctx.settings.infolet_name
    open_configuration(ctx.page, "Infolets")
    infolets = InfoletsListPage(ctx.page)
    infolets.search(name)
    row = infolets.row(name)
    if row is None:
        raise InfoletNotFoundError(f"No infolet named '{name}'")
    return row


def open_infolet_configuration(row: InfoletRow) -> InfoletEditor:
    editor = row.open()
    editor.go_to_configuration()
    return editor


def _verify_saved(ctx: StepContext, added: list[FieldAttributes], messages: list[str]) -> None:
    """Reopen the infolet and check the saved SQL has every column that was added."""
    log.info("Reopening the infolet to check the saved SQL")
    editor = open_infolet_configuration(find_infolet(ctx))
    saved = editor.sql()
    editor.discard()
    (ctx.run_dir / "infolet_sql_saved.sql").write_text(saved, encoding="utf-8")
    absent = infolet_sql.missing_columns(saved, added)
    if absent:
        shown = " | ".join(messages) or "no message shown"
        raise InfoletSaveError(
            f"Saved SQL is missing {', '.join(a.mapping_attribute for a in absent)}. "
            f"MetricStream showed: {shown}"
        )
    log.info("Saved: the infolet SQL now includes %s", ", ".join(a.mapping_attribute for a in added))
