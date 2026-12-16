"""The report as users see it: Reports list > play button (/ui/report/<id>/...).

Interface:
    viewer = row.view()                     # ReportRow.view(): play button, waits for the data
    viewer.hide_filters()                   # more room for the grid
    for visible in viewer.scroll_left_to_right():   # one screen at a time, left end to right end
        ...                                 # visible: the column headers in view
    viewer.records()                        # "Records 1 - 20 of 258", as shown

The grid is one wide table (every column 320 px) inside a box that scrolls sideways; the
header row is a separate table kept in step with it. Scrolling is done the way a person
does it (sideways mouse wheel over the grid): setting scrollLeft directly leaves the
header and the body out of step.
"""

from __future__ import annotations

import logging
import re

from playwright.sync_api import Page

log = logging.getLogger(__name__)


class ReportViewError(Exception):
    """The report did not open or show its data."""


class ReportViewer:
    _URL = re.compile(r"/ui/report/\d+")
    _GRID = ".grid-container-left"
    _BODY = ".grid-container-left table.backgrid"
    _HEADER = ".header-container-left th"
    _RECORDS = re.compile(r"Records\s+\d+\s*-\s*\d+\s+of\s+\d+|No records", re.IGNORECASE)

    def __init__(self, page: Page) -> None:
        self._page = page

    def wait_until_open(self, title: str, timeout_ms: int = 60_000) -> None:
        page = self._page
        try:
            page.wait_for_url(self._URL, timeout=timeout_ms)
            page.locator(self._HEADER).first.wait_for(state="visible", timeout=timeout_ms)
        except Exception:
            raise ReportViewError(f"Report '{title}' did not open (page: {page.url})") from None
        log.info("Report '%s' open: %s", title, self.records() or "record count not shown")

    def hide_filters(self) -> None:
        link = self._page.get_by_text("Hide Filters", exact=True)
        if link.count() and link.first.is_visible():
            link.first.click()
            self._page.get_by_text("Show Filters", exact=True).first.wait_for(state="visible", timeout=10_000)
            log.info("Filters hidden")

    def records(self) -> str:
        text = self._page.locator("body").inner_text()
        match = self._RECORDS.search(text)
        return match.group(0) if match else ""

    def columns(self) -> list[str]:
        """Column headers in grid order, as shown."""
        return [t.strip() for t in self._page.locator(self._HEADER).all_inner_texts()]

    def visible_columns(self) -> list[str]:
        """Columns whose header is fully inside the grid's visible area."""
        return self._page.evaluate(
            """([grid, sel]) => { const box = document.querySelector(grid).getBoundingClientRect();
                 return [...document.querySelectorAll(sel)].filter(th => {
                   const r = th.getBoundingClientRect();
                   return r.left >= box.left - 1 && r.right <= box.right + 1; })
                 .map(th => th.innerText.trim()); }""",
            [self._GRID, self._HEADER],
        )

    def scroll_left_to_right(self, step_px: int = 300, max_screens: int = 100):
        """Scroll from the left end to the right end, one screen at a time.

        Yields the columns in view on each screen (the first screen as opened, then after
        each scroll). Moves in small wheel steps, as a person does: one large wheel jump is
        ignored by the grid. Stops once the grid will not scroll further.
        """
        page = self._page
        grid = page.locator(self._GRID)
        area = grid.bounding_box()
        page.mouse.move(area["x"] + area["width"] / 2, area["y"] + min(200, area["height"] / 2))
        self._wheel_until(grid, -step_px, target=0)  # start at the left end
        screen = int(grid.evaluate("e => e.clientWidth"))
        for _ in range(max_screens):
            yield self.visible_columns()
            before = grid.evaluate("e => e.scrollLeft")
            if self._wheel_until(grid, step_px, target=before + screen) <= before:
                return  # right end reached
        raise ReportViewError(f"The grid did not reach its right end after {max_screens} screens")

    def _wheel_until(self, grid, step_px: int, target: float) -> float:
        """Wheel sideways by ``step_px`` until scrollLeft reaches ``target`` or stops moving."""
        page = self._page
        position = grid.evaluate("e => e.scrollLeft")
        while (step_px > 0 and position < target) or (step_px < 0 and position > target):
            page.mouse.wheel(step_px, 0)
            page.wait_for_timeout(150)
            moved = grid.evaluate("e => e.scrollLeft")
            if moved == position:
                break  # an end of the grid
            position = moved
        page.wait_for_timeout(300)
        return position
