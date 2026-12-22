"""Step 5b: add the new fields to the infolet's SQL expression, validate it, and save it.

1. Settings > Configuration > Infolets, search INFOLET_NAME in INFOLET_PACKAGE. If it exists,
   it is reused. Otherwise (the infolet is not extended yet) INFOLET_SOURCE_NAME in
   INFOLET_SOURCE_PACKAGE is copied: three-dot menu > Copy, Title INFOLET_NAME, Name
   INFOLET_SYSTEM_NAME, Package INFOLET_PACKAGE (MetricStream then sets the package's Infolet
   Group itself), Duplicate. The copy must then be found in the list. With INFOLET_SAVE=false nothing is
   copied (preview mode saves nothing): the step stops and says so.
   Either way the infolet must be in an Infolet Group (read from the server): a report's Data Source
   offers only infolets that are. MetricStream adds a copy to its group with a separate request that
   can fail without a message on screen; then the infolet is opened, the group is added on Basic
   Information (the one the copy asked for, else INFOLET_GROUP) and saved, and checked again. If no
   group is known or it still has none, the step stops with what MetricStream answered.
2. If it is Active, deactivate it (three-dot menu > Deactivate). If MetricStream refuses (e.g.
   a report uses the infolet), INFOLET_DEACTIVATE_REFUSED=continue (default) logs its reason
   and updates the SQL with the infolet active; "stop" fails the step.
3. Open it (Edit Infolet), Next to the Configuration page.
4. For each field from step 5a whose Mapping Attribute is not in the SQL yet, ask the LLM
   (LLM_PROVIDER) to add it. Fields already in the SQL are skipped, so reruns add nothing twice.
5. Put the updated SQL in the expression box and click Validate. If MetricStream rejects it,
   the LLM gets the message as shown and corrects the SQL (checked: binds, new columns and
   every existing alias kept), and Validate runs again, up to INFOLET_FIX_ATTEMPTS times.
   Then the step fails with the message MetricStream showed.
6. INFOLET_SAVE=true (default): Save Changes, then reopen the infolet and check every new column is
   in the saved SQL (the save is judged by that, not by any message's wording).
   INFOLET_SAVE=false: stop after Validate; nothing is saved.

Evidence in the run folder: infolet_sql_original.sql, infolet_sql_updated.sql,
llm_prompt.txt, llm_reply.txt, llm_sql_fix_<n>_prompt/reply.txt, infolet_validation.txt,
infolet_save.txt.
"""

import logging

from grc import infolet_sql
from grc.flows.collect_field_attributes import STATE_KEY
from grc.flows.context import StepContext
from grc.llm import LlmError, get_provider
from grc.model import FieldAttributes
from grc.pages.infolet_editor_page import InfoletEditor
from grc.pages.infolets_list_page import InfoletRow, InfoletsListPage, InfoletStateError, infolet_details
from grc.pages.settings_menu import open_configuration

log = logging.getLogger(__name__)

# ctx.state key: True when the infolet's saved SQL already has every field (nothing to add, or
# added and saved); False when the updated SQL was only validated (INFOLET_SAVE=false).
SQL_UP_TO_DATE = "infolet_sql_up_to_date"
# ctx.state key: True when this run saved a changed SQL (its columns must be saved again).
SQL_CHANGED = "infolet_sql_changed"


class InfoletNotFoundError(Exception):
    """An infolet that should exist is not in the Infolets list."""


class InfoletGroupError(Exception):
    """The infolet is in no Infolet Group, so reports cannot choose it as their Data Source."""


class InfoletValidationError(Exception):
    """MetricStream did not accept the updated SQL expression."""


class InfoletSaveError(Exception):
    """After Save Changes, the saved SQL does not contain the new columns."""


def run(ctx: StepContext) -> None:
    settings = ctx.settings
    attributes: list[FieldAttributes] = ctx.state.get(STATE_KEY)
    if not attributes:
        raise RuntimeError("No field attributes: the collect_field_attributes step must run first")

    row = find_or_copy_infolet(ctx)
    log.info("Infolet '%s' status: %s", row.name, row.status())
    if row.is_active():
        try:
            row.deactivate()
        except InfoletStateError as exc:
            if settings.infolet_deactivate_refused == "stop":
                raise
            log.warning("Updating the SQL with the infolet active (INFOLET_DEACTIVATE_REFUSED=continue): %s", exc)
            row = find_infolet(ctx)
    else:
        log.info("Infolet is not active: no need to deactivate")

    editor = open_infolet_configuration(row)
    original = editor.sql()
    (ctx.run_dir / "infolet_sql_original.sql").write_text(original, encoding="utf-8")

    missing = infolet_sql.missing_columns(original, attributes)
    for attr in attributes:
        if attr not in missing:
            log.info("'%s' (%s) is already in the SQL: skipping", attr.label, attr.mapping_attribute)

    current = original
    if missing:
        template = settings.llm.prompt_file.read_text(encoding="utf-8")
        current = infolet_sql.add_columns(
            get_provider(settings.llm), template, original, missing,
            hints=settings.infolet_sql_hints, evidence_dir=ctx.run_dir,
            alias_strip_prefix=settings.infolet_alias_strip_prefix,
        )
        (ctx.run_dir / "infolet_sql_updated.sql").write_text(current, encoding="utf-8")
        editor.set_sql(current)
    else:
        log.info("All fields are already in the SQL: no LLM call needed")

    current = _validate_and_fix(ctx, editor, original, current, missing)

    if current == original:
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
    ctx.state[SQL_CHANGED] = True


def _validate_and_fix(
    ctx: StepContext, editor: InfoletEditor, original: str, current: str, added: list[FieldAttributes]
) -> str:
    """Validate; on rejection let the LLM correct the SQL and retry. Returns the accepted SQL."""
    settings = ctx.settings
    evidence = ctx.run_dir / "infolet_validation.txt"
    log_lines: list[str] = []
    for attempt in range(settings.infolet_fix_attempts + 1):
        result = editor.validate()
        log_lines.append(f"{'VALID' if result.valid else 'INVALID'}: {result.message}")
        evidence.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        if result.valid:
            log.info("Infolet SQL is valid: %s", result.message)
            return current
        if attempt == settings.infolet_fix_attempts:
            break
        try:
            template = settings.llm.sql_fix_prompt_file.read_text(encoding="utf-8")
            current = infolet_sql.fix_sql(
                get_provider(settings.llm), template, original, current, result.message, added,
                hints=settings.infolet_sql_hints, evidence_dir=ctx.run_dir, attempt=attempt + 1,
                alias_strip_prefix=settings.infolet_alias_strip_prefix,
            )
        except (LlmError, infolet_sql.SqlBuildError) as exc:
            log_lines.append(f"AI fix not used: {exc}")
            evidence.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
            raise InfoletValidationError(
                f"MetricStream rejected the SQL expression: {result.message} (AI fix not used: {exc})"
            ) from exc
        (ctx.run_dir / f"infolet_sql_fix_{attempt + 1}.sql").write_text(current, encoding="utf-8")
        editor.set_sql(current)
    raise InfoletValidationError(f"MetricStream rejected the SQL expression: {result.message}")


def find_infolet(ctx: StepContext, name: str | None = None, package: str | None = None) -> InfoletRow:
    """The infolet ``name`` in ``package`` (default: INFOLET_NAME in INFOLET_PACKAGE)."""
    row = _search(ctx, name or ctx.settings.infolet_name, package or ctx.settings.infolet_package)
    if row is None:
        raise InfoletNotFoundError(
            f"No infolet named '{name or ctx.settings.infolet_name}' in package {package or ctx.settings.infolet_package}"
        )
    return row


def find_or_copy_infolet(ctx: StepContext) -> InfoletRow:
    """The extended infolet: reused if it exists, otherwise copied from the source infolet."""
    settings = ctx.settings
    name, package = settings.infolet_name, settings.infolet_package
    row = _search(ctx, name, package)
    if row is not None:
        log.info("Infolet '%s' already exists in package %s: using it", name, package)
        return _ensure_group(ctx, row, [], [])
    source_name, source_package = settings.infolet_source_name, settings.infolet_source_package
    if not settings.infolet_save:
        raise InfoletNotFoundError(
            f"No infolet named '{name}' in package {package}. It would be copied from '{source_name}' "
            f"({source_package}), but INFOLET_SAVE=false saves nothing: set INFOLET_SAVE=true to create it"
        )
    log.info("Infolet '%s' is not in package %s: copying '%s' (%s)", name, package, source_name, source_package)
    source = _search(ctx, source_name, source_package)
    if source is None:
        raise InfoletNotFoundError(f"Infolet to copy not found: '{source_name}' in package {source_package}")
    messages = source.copy(name, settings.infolet_system_name, package)
    (ctx.run_dir / "infolet_copy.txt").write_text("\n".join(messages) + "\n", encoding="utf-8")
    row = _search(ctx, name, package)
    if row is None:
        raise InfoletNotFoundError(
            f"Copy did not create '{name}' in package {package}. "
            f"MetricStream showed: {' | '.join(messages) or 'no message'}"
        )
    log.info("Created infolet '%s' in package %s (status: %s)", name, package, row.status())
    return _ensure_group(ctx, row, messages, source.copy_groups)


def _group_of(ctx: StepContext) -> str | None:
    """The infolet's Infolet Group as saved ("" if none), or None if its details cannot be found."""
    details = infolet_details(ctx.page, ctx.settings.base_url, ctx.settings.infolet_system_name)
    return None if details is None else (details.get("infolet_group_name") or "").strip()


def _ensure_group(ctx: StepContext, row: InfoletRow, messages: list[str], copy_groups: list[str]) -> InfoletRow:
    """The infolet must be in an Infolet Group, or reports cannot use it: add it when it is in none."""
    settings = ctx.settings
    group = _group_of(ctx)
    if group is None:
        log.info("Infolet details not found by Name '%s'; Infolet Group not checked", settings.infolet_system_name)
        return row
    if group:
        log.info("Infolet Group: %s", group)
        return row
    shown = " | ".join(m for m in messages if m) or "no message"
    wanted = settings.infolet_group or (copy_groups[0] if copy_groups else "")
    if not wanted:
        raise InfoletGroupError(
            f"Infolet '{settings.infolet_name}' is in no Infolet Group, so a report cannot choose it as its "
            f"Data Source. MetricStream showed: {shown}. Set INFOLET_GROUP (e.g. the group other infolets "
            f"of package {settings.infolet_package} are in) and run again, or add it in Edit Infolet"
        )
    log.info("Infolet '%s' is in no Infolet Group (%s): adding it to %s", settings.infolet_name, shown, wanted)
    editor = row.open()
    editor.add_group(wanted)
    saved = editor.save()
    (ctx.run_dir / "infolet_group_save.txt").write_text("\n".join(saved) + "\n", encoding="utf-8")
    if editor.is_open():
        editor.discard()
    group = _group_of(ctx)
    if not group:
        raise InfoletGroupError(
            f"Infolet '{settings.infolet_name}' is still in no Infolet Group after adding {wanted} and "
            f"saving. MetricStream showed: {' | '.join(saved) or 'no message'}"
        )
    log.info("Infolet Group: %s (added)", group)
    return find_infolet(ctx)


def _search(ctx: StepContext, name: str, package: str) -> InfoletRow | None:
    open_configuration(ctx.page, "Infolets")
    infolets = InfoletsListPage(ctx.page)
    infolets.search(name, package=package)
    return infolets.row(name, package)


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
