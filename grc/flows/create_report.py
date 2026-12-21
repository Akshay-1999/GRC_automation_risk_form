"""Step 6: the report on the extended infolet, copied from the out-of-the-box report.

1. Settings > Configuration > Reports. If REPORT_NAME already exists in REPORT_PACKAGE, it is
   reused (no second copy). Otherwise REPORT_SOURCE_NAME (package REPORT_SOURCE_PACKAGE) is
   duplicated: three-dot menu > Duplicate, Title REPORT_TITLE, Name REPORT_NAME, Package
   REPORT_PACKAGE, Duplicate. The copy must then be found in the list.
2. Open it. Data Source: if it is not REPORT_INFOLET yet, remove the current infolet and
   choose REPORT_INFOLET (MetricStream then clears the report's columns). An infolet that is
   already right is left alone, so a rerun keeps the columns and their labels.
3. Next > Next to Data Setup. Add Columns: every infolet column not in the report yet is moved
   across (>>) and applied (check mark). On a rerun after new fields, only those are added.
4. Column labels, so the report reads like the form instead of showing column names:
   - every column the source report labels (e.g. RISK_ID "ID", CREATED_DATE "Created On") gets
     that label, read from the source report as saved (a read-only API call);
   - each field this run added to the form gets its form label (e.g. "Risk Remarks");
   - REPORT_COLUMN_LABELS (COLUMN=Label;...) overrides both.
   A label is set only when the column is in the report, it does not already have it, and no
   other column uses it. Columns without a label from these sources keep theirs.
5. Publish, when something changed; otherwise leave without publishing.
6. Check the outcome by reopening the report: Data Source is REPORT_INFOLET, Add Columns
   has nothing left to add, and the saved labels are the ones set. Fails with what
   MetricStream showed otherwise.
7. View the report: play button, then scroll from the left end to the right end (view_report).
   This ends the flow.

Evidence in the run folder: report_columns_added.json, report_labels.json, report_publish.txt,
report_view_<n>.png.
"""

import json
import logging

from grc.flows.collect_field_attributes import STATE_KEY
from grc.flows.context import StepContext
from grc.infolet_sql import column_alias
from grc.pages.report_designer_page import ReportDesigner, ReportDesignerError, report_labels
from grc.pages.reports_list_page import ReportRow, ReportsListPage
from grc.pages.settings_menu import open_configuration

log = logging.getLogger(__name__)


class ReportNotFoundError(Exception):
    """A report that should exist is not in the Reports list."""


class ReportPublishError(Exception):
    """After Publish, the report does not have the infolet or columns it should."""


def run(ctx: StepContext) -> None:
    from grc.flows import view_report  # imported here: view_report uses find_report from this module

    _create_or_update(ctx)
    view_report.run(ctx)


def _create_or_update(ctx: StepContext) -> None:
    settings = ctx.settings
    name, package, infolet = settings.report_name, settings.report_package, settings.report_infolet

    row = find_report(ctx, name, package)
    if row is None:
        source = find_report(ctx, settings.report_source_name, settings.report_source_package)
        if source is None:
            raise ReportNotFoundError(
                f"Report to copy not found: '{settings.report_source_name}' in package {settings.report_source_package}"
            )
        messages = source.duplicate(settings.report_title, name, package)
        row = find_report(ctx, name, package)
        if row is None:
            raise ReportNotFoundError(
                f"Duplicate did not create '{name}' in package {package}. "
                f"MetricStream showed: {' | '.join(messages) or 'no message'}"
            )
        log.info("Created report '%s' (%s) in package %s", row.title, name, package)
    else:
        log.info("Report '%s' already exists in package %s: updating it", name, package)

    designer = row.open()
    infolet_changed = designer.choose_infolet(infolet)
    designer.go_to_data_setup()
    added = designer.add_all_columns()
    (ctx.run_dir / "report_columns_added.json").write_text(json.dumps(added, indent=2), encoding="utf-8")
    saved = {} if infolet_changed else _saved_labels(ctx, settings.report_package, name)
    relabelled = _set_labels(ctx, designer, saved)

    if not infolet_changed and not added and not relabelled:
        log.info("Report is up to date (infolet, columns and labels): nothing to publish")
        designer.cancel()
        return

    messages = designer.publish()
    (ctx.run_dir / "report_publish.txt").write_text("\n".join(messages) + "\n", encoding="utf-8")
    if designer.is_open():
        log.info("Designer still open after Publish (%s); leaving it", " | ".join(messages) or "no message")
        designer.cancel()
    _verify_published(ctx, messages, relabelled)


def _saved_labels(ctx: StepContext, package: str, name: str) -> dict[str, str]:
    """{column: label} of a report as saved; {} (with the reason logged) if it cannot be read."""
    try:
        return {column.upper(): label for column, label in report_labels(ctx.page, ctx.settings.base_url, package, name).items()}
    except ReportDesignerError as exc:
        log.warning("Labels of report '%s' (%s) not read: %s", name, package, exc)
        return {}


def _wanted_labels(ctx: StepContext) -> dict[str, tuple[str, str]]:
    """{column: (label, where it comes from)}; later sources override earlier ones."""
    settings = ctx.settings
    wanted: dict[str, tuple[str, str]] = {}
    source = _saved_labels(ctx, settings.report_source_package, settings.report_source_name)
    for column, label in source.items():
        if label != column:
            wanted[column] = (label, f"source report {settings.report_source_name}")
    for attr in ctx.state.get(STATE_KEY) or []:
        wanted[column_alias(attr, settings.infolet_alias_strip_prefix).upper()] = (attr.label, "form field")
    for column, label in settings.report_column_labels.items():
        wanted[column] = (label, "REPORT_COLUMN_LABELS")
    return wanted


def _set_labels(ctx: StepContext, designer: ReportDesigner, saved: dict[str, str]) -> dict[str, str]:
    """Set the wanted labels in Data Setup. Returns {column: label} of the labels changed.

    The grid shows labels only, so a column is found by its saved label, else by its name (the
    label MetricStream gives a column it adds).
    """
    wanted = _wanted_labels(ctx)
    grid = designer.labels()
    changed: dict[str, str] = {}
    evidence = []
    for column, (label, origin) in wanted.items():
        candidates = [c for c in dict.fromkeys([saved.get(column), column]) if c]
        current = next((c for c in candidates if grid.count(c) == 1), None)
        entry = {"column": column, "label": label, "from": origin}
        if current is None:
            entry["result"] = "not in this report"
        elif current == label:
            entry["result"] = "already set"
        elif label in grid:
            entry["result"] = f"not set: another column is already labelled '{label}'"
            log.info("Label '%s' for %s not set: another column already has it", label, column)
        elif designer.set_label(current, label):
            entry["result"] = f"set (was '{current}')"
            changed[column] = label
            grid = designer.labels()
        else:
            entry["result"] = f"not set: '{current}' is not a single row"
        evidence.append(entry)
    (ctx.run_dir / "report_labels.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    absent = [e["column"] for e in evidence if e["result"] == "not in this report"]
    log.info(
        "Labels: %d set, %d already right, %d not in this report%s",
        len(changed), sum(e["result"] == "already set" for e in evidence), len(absent),
        f" ({', '.join(absent)})" if absent else "",
    )
    return changed


def find_report(ctx: StepContext, name: str, package: str) -> ReportRow | None:
    if not ReportsListPage.is_showing(ctx.page):
        open_configuration(ctx.page, "Reports")
    reports = ReportsListPage(ctx.page)
    reports.search(name, package=package)
    return reports.row(name, package)


def _verify_published(ctx: StepContext, messages: list[str], labels: dict[str, str] | None = None) -> None:
    """Reopen the report: the published version must use the infolet, have every column and
    have the labels set in this run."""
    settings = ctx.settings
    shown = " | ".join(messages) or "no message"
    row = find_report(ctx, settings.report_name, settings.report_package)
    if row is None:
        raise ReportNotFoundError(f"'{settings.report_name}' is gone after Publish. MetricStream showed: {shown}")
    designer = row.open()
    infolet = designer.infolet()
    missing = designer.unassigned_columns() if infolet.lower() == settings.report_infolet.lower() else []
    designer.cancel()
    if infolet.lower() != settings.report_infolet.lower():
        raise ReportPublishError(
            f"Published report uses infolet '{infolet or 'none'}', not '{settings.report_infolet}'. "
            f"MetricStream showed: {shown}"
        )
    if missing:
        raise ReportPublishError(f"Published report is missing columns: {', '.join(missing)}. MetricStream showed: {shown}")
    saved = _saved_labels(ctx, settings.report_package, settings.report_name)
    wrong = {c: l for c, l in (labels or {}).items() if saved.get(c) != l}
    if wrong:
        raise ReportPublishError(
            "Published report does not have these labels: "
            + ", ".join(f"{c} '{l}' (saved: '{saved.get(c, 'none')}')" for c, l in wrong.items())
            + f". MetricStream showed: {shown}"
        )
    log.info("Published: '%s' uses infolet '%s' with every column%s", settings.report_name, infolet,
             f" and {len(labels)} new label(s)" if labels else "")
