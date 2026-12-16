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
4. Publish, when something changed; otherwise leave without publishing.
5. Check the outcome by reopening the report: Data Source is REPORT_INFOLET and Add Columns
   has nothing left to add. Fails with what MetricStream showed otherwise.
6. View the report: play button, then scroll from the left end to the right end (view_report).
   This ends the flow.

Evidence in the run folder: report_columns_added.json, report_publish.txt, report_view_<n>.png.
"""

import json
import logging

from grc.flows.context import StepContext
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

    if not infolet_changed and not added:
        log.info("Report is up to date (infolet and every column already in it): nothing to publish")
        designer.cancel()
        return

    messages = designer.publish()
    (ctx.run_dir / "report_publish.txt").write_text("\n".join(messages) + "\n", encoding="utf-8")
    if designer.is_open():
        log.info("Designer still open after Publish (%s); leaving it", " | ".join(messages) or "no message")
        designer.cancel()
    _verify_published(ctx, messages)


def find_report(ctx: StepContext, name: str, package: str) -> ReportRow | None:
    if not ReportsListPage.is_showing(ctx.page):
        open_configuration(ctx.page, "Reports")
    reports = ReportsListPage(ctx.page)
    reports.search(name, package=package)
    return reports.row(name, package)


def _verify_published(ctx: StepContext, messages: list[str]) -> None:
    """Reopen the report: the published version must use the infolet and have every column."""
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
    log.info("Published: '%s' uses infolet '%s' with every column", settings.report_name, infolet)
