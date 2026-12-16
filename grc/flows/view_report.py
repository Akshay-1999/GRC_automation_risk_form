"""Step 7 (last): view the report, scrolling from the left end to the right end. Ends the flow.

1. Settings > Configuration > Reports, search REPORT_NAME in REPORT_PACKAGE, click the play
   button on the right of its row. The report opens with its data (the data request must
   succeed).
2. Hide Filters, then scroll the grid sideways from the first column to the last, one screen
   at a time, with a screenshot of each screen.

Evidence in the run folder: report_view_<n>.png. Changes nothing.
"""

import logging

from grc.flows.context import StepContext
from grc.flows.create_report import ReportNotFoundError, find_report
from grc.pages.report_viewer_page import ReportViewError

log = logging.getLogger(__name__)


def run(ctx: StepContext) -> None:
    settings = ctx.settings
    row = find_report(ctx, settings.report_name, settings.report_package)
    if row is None:
        raise ReportNotFoundError(f"No report named '{settings.report_name}' in package {settings.report_package}")

    viewer = row.view()
    viewer.hide_filters()
    screens, visible = 0, []
    for visible in viewer.scroll_left_to_right():
        screens += 1
        path = ctx.run_dir / f"report_view_{screens}.png"
        ctx.page.screenshot(path=str(path))
        log.info("Screen %d: %s (%s)", screens, ", ".join(visible), path.name)
    last = viewer.columns()[-1]
    if last not in visible:
        raise ReportViewError(f"Scrolling stopped before the last column ({last}); last screen: {', '.join(visible)}")
    log.info("Viewed report '%s' from the first to the last column (%d screens)", row.title, screens)
