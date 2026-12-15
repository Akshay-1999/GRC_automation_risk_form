"""Step 5c: save the infolet's columns and activate it.

Runs after update_infolet (its prerequisite), so the SQL is already checked:
1. If update_infolet only previewed the SQL (INFOLET_SAVE=false), stop: an unsaved SQL
   must not be activated.
2. If the infolet is already Active, there is nothing to do.
3. Open it > Columns page. Every new field must be listed as a column, under its alias
   (Unique Name without INFOLET_ALIAS_STRIP_PREFIX). Labels from INFOLET_COLUMN_LABELS are set.
4. Save Changes; every dialog is recorded word for word in infolet_columns_save.txt. If
   MetricStream refuses (the editor stays open with a message, e.g. the reserved label
   CREATED_BY), the LLM gets the message as shown and the columns, and proposes new labels;
   they are checked (existing columns only, only labels the message names, plain identifiers,
   no duplicates), typed in, and Save is tried again, up to INFOLET_FIX_ATTEMPTS times.
   Without an LLM, or if its answer fails the checks, a label the message names is renamed to
   INFOLET_LABEL_FIX_PREFIX + label instead. Otherwise the step stops with MetricStream's message.
5. Three-dot menu > Activate. Passes when the row shows the green Active label; otherwise
   fails with what MetricStream showed.

Evidence in the run folder: infolet_columns.json, infolet_columns_save.txt,
llm_label_fix_<n>_prompt/reply.txt.
"""

import json
import logging

from grc import infolet_sql
from grc.infolet_labels import LabelFixError, fix_labels, labels_named
from grc.flows.collect_field_attributes import STATE_KEY
from grc.flows.context import StepContext
from grc.flows.update_infolet import SQL_CHANGED, SQL_UP_TO_DATE, find_infolet
from grc.llm import LlmError, get_provider
from grc.model import FieldAttributes
from grc.pages.infolet_editor_page import InfoletEditor

log = logging.getLogger(__name__)


class InfoletColumnsError(Exception):
    """A new field is not on the infolet's Columns page, or its columns could not be saved."""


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
    was_active = row.is_active()
    if was_active and not ctx.state.get(SQL_CHANGED):
        log.info("Infolet is already active: nothing to do")
        return
    if was_active:
        # It stayed active while its SQL changed (deactivation was refused): its columns
        # still have to be saved so the new ones exist; no activation needed afterwards.
        log.info("Infolet is active but its SQL changed in this run: saving its columns")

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

    editor, messages = _save_columns(ctx, editor, columns)
    if editor.is_open() and editor.server_accepted:
        log.info("Columns saved (the server accepted the save); closing the editor MetricStream left open")
        editor.discard()
    elif editor.is_open():
        # Not necessarily a failure: the outcome is judged by Activate below, which
        # MetricStream refuses (with its reason, reported as shown) if columns were not saved.
        log.info("Editor still open after Save Changes (%s); closing it", " | ".join(messages) or "no message")
        editor.discard()
    else:
        log.info("Columns saved (%d columns)", len(columns))

    row = find_infolet(ctx)
    if row.is_active():
        log.info("Infolet is active (status: %s)", row.status())
        return
    row.activate()


def _save_columns(ctx: StepContext, editor: InfoletEditor, columns: dict[str, str]) -> tuple[InfoletEditor, list[str]]:
    """Set the labels, Save Changes; when MetricStream refuses, correct the labels it names and retry.

    Each retry starts from a freshly opened editor: after a refused save, MetricStream's
    editor ignores further Save clicks (no request is sent), so the corrected labels are
    typed into a new one. Returns the editor used last and the messages of its save.
    """
    settings = ctx.settings
    evidence = ctx.run_dir / "infolet_columns_save.txt"
    labels = dict(settings.infolet_column_labels)  # {column: label}, grows with each fix
    shown_all: list[str] = []
    for attempt in range(1, settings.infolet_fix_attempts + 2):
        if attempt > 1:
            editor = find_infolet(ctx).open()
            editor.go_to_columns()
            columns = editor.columns()
        _apply_labels(editor, columns, labels)
        messages = editor.save()
        shown_all += messages
        evidence.write_text("\n".join(shown_all) + "\n", encoding="utf-8")
        if not editor.is_open() or editor.server_accepted or not messages:
            return editor, messages  # saved, or nothing to go on: Activate judges the outcome
        shown = " | ".join(messages)
        if attempt > settings.infolet_fix_attempts:
            editor.discard()
            raise InfoletColumnsError(f"MetricStream did not save the columns: {shown}")
        changes = _label_changes(ctx, editor.columns(), shown, attempt)
        editor.discard()
        if not changes:
            raise InfoletColumnsError(
                f"MetricStream did not save the columns: {shown}. No automatic fix found: set "
                f"INFOLET_COLUMN_LABELS (COLUMN=NEW_LABEL) if it is about a column label"
            )
        labels.update({column.upper(): label for column, label in changes.items()})
        shown_all.append("Renamed: " + ", ".join(f"{c}: {columns.get(c)} -> {l}" for c, l in changes.items()))
        log.info("Reopening the infolet to save the corrected labels")
    return editor, shown_all


def _apply_labels(editor: InfoletEditor, columns: dict[str, str], labels: dict[str, str]) -> None:
    by_upper = {name.upper(): name for name in columns}
    for column, label in labels.items():
        name = by_upper.get(column.upper())
        if name is None:
            log.info("No column %s on this infolet; label %s not set", column, label)
        elif (columns.get(name) or "").upper() != label.upper():
            editor.set_column_label(name, label)


def _label_changes(ctx: StepContext, columns: dict[str, str], message: str, attempt: int) -> dict[str, str]:
    """New labels for the ones MetricStream rejected: the LLM's, else the prefix rule."""
    settings = ctx.settings
    prefix = settings.infolet_label_fix_prefix
    if settings.llm.provider:
        try:
            template = settings.llm.label_fix_prompt_file.read_text(encoding="utf-8")
            return fix_labels(
                get_provider(settings.llm), template, columns, message,
                label_prefix=prefix, evidence_dir=ctx.run_dir, attempt=attempt,
            )
        except (LlmError, LabelFixError) as exc:
            log.info("AI label fix not used (%s); trying INFOLET_LABEL_FIX_PREFIX", exc)
    if not prefix:
        return {}
    changes = {}
    for column, label in labels_named(message, columns).items():
        if label.upper().startswith(prefix.upper()):
            log.info("Label %s already has the prefix %s: not renamed again", label, prefix)
            continue
        log.info("MetricStream rejected label %s of column %s: renaming to %s%s", label, column, prefix, label)
        changes[column] = prefix + label
    return changes
