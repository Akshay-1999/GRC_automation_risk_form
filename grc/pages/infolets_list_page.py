"""Settings > Configuration > Infolets: the list of infolets.

Interface:
    infolets = InfoletsListPage(page)      # page must already be on the Infolets list
    infolets.search("MS GRX Risk Infolet", package="GRX")   # package optional
    row = infolets.row("MS GRX Risk Infolet", "GRX")   # exact title (and package) match, or None
    row.is_active()                        # True if the row shows the green "Active" label
    row.status()                           # "Active", "Inactive", or the info icon's tooltip
    row.deactivate()                       # three-dot menu > Deactivate (confirms if asked)
    row.activate()                         # three-dot menu > Activate (confirms if asked)
    editor = row.open()                    # opens the Edit Infolet dialog
    row.copy(title, name, package)         # three-dot menu > Copy (Duplicate Infolet dialog)
    infolet_details(page, base_url, name)  # the infolet as saved on the server (read-only API call)

Search matches the SQL and description too, not only titles, and the list shows 20 rows
at a time: row() scrolls to load more pages until the infolet shows or the list ends.
"""

from __future__ import annotations

import logging
import re
import time

from urllib.parse import quote

from playwright.sync_api import Locator, Page, expect

from grc.pages.duplicate_dialog import DuplicateDialog, DuplicateError
from grc.pages.infolet_editor_page import InfoletEditor
from grc.pages.widgets import click_modal_button, dialog_text, exact_text, newest_dialog, pick_select2_option

log = logging.getLogger(__name__)


class InfoletStateError(Exception):
    """MetricStream did not change the infolet's status as asked."""


class InfoletListError(Exception):
    """The Infolets list did not show the search results."""


class InfoletCopyError(Exception):
    """MetricStream did not copy the infolet."""


def infolet_details(page: Page, base_url: str, name: str) -> dict | None:
    """The infolet ``name`` (its Name, not title) as the server has it, or None if it is not found.

    Read-only API call in the signed-in session; includes package_name and infolet_group_name.
    """
    response = page.request.get(f"{base_url}/metricstream/api/7.0/infolets/{quote(name)}")
    if response.status == 404:
        return None
    if not response.ok:
        raise InfoletListError(f"Could not read infolet '{name}': HTTP {response.status}")
    return response.json()

# Buttons that confirm a MetricStream dialog.
_CONFIRM = re.compile(r"^\s*(ok|yes|deactivate|confirm|continue)\s*$", re.IGNORECASE)


class InfoletsListPage:
    _URL = "**/ui/admin/infolets**"
    _SEARCH = "#infolets_search_text"
    _PACKAGE = "#s2id_package_package_name"  # the filter panel's Package picker
    _APPLY = 'button[data-action="apply"]'
    _ROW = ".asset-body"
    _ROW_TITLE = "a.asset-item-title"

    def __init__(self, page: Page) -> None:
        self._page = page
        page.wait_for_url(self._URL)
        page.locator(self._SEARCH).wait_for(state="visible")

    def search(self, text: str, package: str | None = None, timeout_ms: int = 30_000) -> None:
        """Filter the list by ``text`` and, if given, exactly one package; returns once the
        server's results are on screen.

        The rows already showing are marked first and only rows drawn after the server's
        reply are accepted: the old list can contain the same infolet with an out-of-date
        status (e.g. right after its columns were saved), so matching titles is not enough.
        """
        page = self._page
        log.info("Searching infolets for '%s'%s", text, f" in package {package}" if package else "")
        picker = page.locator(self._PACKAGE)
        self._close_pickers()
        chosen = [c.strip().lower() for c in picker.locator(".select2-search-choice").all_inner_texts()]
        if chosen and chosen != [(package or "").lower()]:
            # Packages chosen earlier stay in the filter: Reset Filters clears them.
            with page.expect_response(lambda r: r.request.method == "GET" and "/infolets?" in r.url, timeout=timeout_ms):
                page.get_by_text("Reset Filters", exact=True).click()
            expect(picker.locator(".select2-search-choice")).to_have_count(0, timeout=timeout_ms)
            page.wait_for_load_state("networkidle", timeout=timeout_ms)
            chosen = []
        page.evaluate(
            "sel => document.querySelectorAll(sel).forEach(e => e.setAttribute('data-grc-stale', '1'))",
            self._ROW,
        )
        box = page.locator(self._SEARCH)
        box.fill(text)
        picked = bool(package and not chosen)
        if picked:
            pick_select2_option(page, picker.locator("input.select2-input"), package)
            self._close_pickers()  # the open list would cover Apply Filters
        with page.expect_response(
            lambda r: r.request.method == "GET" and "search_text=" in r.url, timeout=timeout_ms
        ):
            # Apply Filters sends the text and the package, but only when the filters changed;
            # Enter searches with the filters already applied.
            if picked:
                page.locator(self._APPLY).click()
            else:
                box.press("Enter")
        try:
            page.wait_for_function(
                "row => !document.querySelector(row + '[data-grc-stale]')", arg=self._ROW, timeout=10_000
            )
            page.wait_for_load_state("networkidle", timeout=timeout_ms)
        except Exception:
            raise InfoletListError(f"The Infolets list did not show the results for '{text}'") from None
        log.info("%d infolet(s) listed", page.locator(f"{self._ROW} {self._ROW_TITLE}").count())

    def _close_pickers(self) -> None:
        """Close an open dropdown list: its invisible overlay would take the next click."""
        mask = self._page.locator("#select2-drop-mask")
        if mask.count() and mask.is_visible():
            self._page.keyboard.press("Escape")
            mask.wait_for(state="hidden", timeout=5_000)

    def row(self, name: str, package: str | None = None) -> InfoletRow | None:
        """The infolet titled ``name`` (in ``package``, if given), loading more pages if needed."""
        while True:
            rows = self._page.locator(self._ROW).filter(
                has=self._page.locator(self._ROW_TITLE, has_text=exact_text(name))
            )
            found = [
                r for r in rows.all() if not package or _package_of(r).lower() == package.lower()
            ]
            if found:
                if len(found) > 1:
                    log.warning("%d infolets named '%s'; using the first", len(found), name)
                return InfoletRow(self._page, found[0], name, _package_of(found[0]))
            if not self._load_more():
                where = f" in package {package}" if package else ""
                log.info("No infolet named '%s'%s in the results", name, where)
                return None

    def _load_more(self, timeout_ms: int = 5_000) -> bool:
        """Scroll to the end of the list; True if the server sent more rows."""
        page = self._page
        rows = page.locator(self._ROW)
        count = rows.count()
        if count == 0:
            return False
        try:
            with page.expect_response(
                lambda r: r.request.method == "GET" and "/infolets?" in r.url and "offset=" in r.url
                and "offset=0&" not in r.url,
                timeout=timeout_ms,
            ):
                rows.last.scroll_into_view_if_needed()
                page.mouse.wheel(0, 5000)
            page.wait_for_function(
                "([sel, n]) => document.querySelectorAll(sel).length > n", arg=[self._ROW, count], timeout=timeout_ms
            )
        except Exception:
            return False  # no more pages
        log.info("Loaded more infolets: %d listed", rows.count())
        return True


def _package_of(row: Locator) -> str:
    """The row's Module (package) as listed, e.g. "GRC"."""
    return row.evaluate(
        """r => { const g = [...r.querySelectorAll('.control-group')]
                    .find(c => c.querySelector('.attr-value')?.textContent.trim() === 'Module');
                  return (g?.querySelector('.attr-label')?.textContent || '').trim(); }"""
    )


class InfoletRow:
    _STATUS = "#infoletStatus"
    _ACTIVE = "#infoletStatus .label-success"
    _MENU_BUTTON = ".btn-group button.dropdown-toggle"
    _MENU_ACTION = 'a[data-action="{action}"]'
    _TITLE = "a.asset-item-title"

    def __init__(self, page: Page, row: Locator, name: str, package: str = "") -> None:
        self._page = page
        self._row = row
        self.name = name
        self.package = package

    def status(self) -> str:
        """The row's status as shown: the green "Active" / red "Inactive" label, or the
        tooltip of the info icon shown instead (e.g. "Add Columns to Activate")."""
        label = self._row.locator(f"{self._STATUS} .label")
        if label.count():
            return label.first.inner_text().strip()
        icon = self._row.locator(f"{self._STATUS} [data-original-title]")
        return (icon.first.get_attribute("data-original-title") or "Inactive") if icon.count() else "Inactive"

    def is_active(self) -> bool:
        return self._row.locator(self._ACTIVE).count() > 0

    def deactivate(self, timeout_ms: int = 15_000) -> None:
        """Three-dot menu > Deactivate. If it stays Active, raises InfoletStateError with
        MetricStream's dialog as shown, e.g. the reports that depend on the infolet."""
        self._change_status("deactivateInfolet", "deactivate", want_active=False, timeout_ms=timeout_ms)

    def activate(self, timeout_ms: int = 30_000) -> None:
        """Three-dot menu > Activate. Passes when the green Active label shows; otherwise
        raises InfoletStateError with MetricStream's dialog as shown."""
        self._change_status("activateInfolet", "activate", want_active=True, timeout_ms=timeout_ms)

    def _change_status(self, action: str, verb: str, want_active: bool, timeout_ms: int) -> None:
        """Run a three-dot menu action and answer any dialog MetricStream shows.

        Success is judged by the outcome (the Active label appears / goes), not by the
        dialog's wording, so unknown messages need no code change: they are reported.
        """
        page = self._page
        log.info("%s infolet '%s'", verb.capitalize(), self.name)
        menu_item = self._row.locator(self._MENU_ACTION.format(action=action))
        menu_button = self._row.locator(self._MENU_BUTTON)
        if menu_button.is_disabled():
            # e.g. an infolet with no columns: its menu is disabled ("Add Columns to Activate")
            raise InfoletStateError(f"'{self.name}' cannot be {verb}d now: {self.status()}")
        menu_button.click()
        if menu_item.count() == 0:
            page.keyboard.press("Escape")
            raise InfoletStateError(
                f"'{self.name}' has no {verb.capitalize()} option (status: {self.status()})"
            )
        menu_item.click()

        shown = ""
        dialog = newest_dialog(page, timeout_ms=5_000)
        if dialog is not None:
            shown = dialog_text(dialog)
            log.info("%s dialog: %s", verb.capitalize(), shown)
            click_modal_button(dialog, _CONFIRM)
            dialog.wait_for(state="hidden")
        if self._wait_for_status(want_active, timeout_ms):
            log.info("Infolet '%s' %sd (status: %s)", self.name, verb, self.status())
            return
        reason = shown or "no message shown"
        raise InfoletStateError(
            f"MetricStream did not {verb} '{self.name}' (status after reloading the list: "
            f"{self.status()}): {reason}"
        )

    def _wait_for_status(self, want_active: bool, timeout_ms: int, refresh_every_ms: int = 5_000) -> bool:
        """True once the infolet's status is ``want_active``.

        The list does not always redraw a row after a menu action (the change is saved but
        the old label stays), so the list is reloaded and searched again between checks.
        """
        page = self._page
        deadline = time.monotonic() + timeout_ms / 1000
        while True:
            try:
                expect(self._row.locator(self._ACTIVE)).to_have_count(
                    1 if want_active else 0, timeout=refresh_every_ms
                )
                return True
            except AssertionError:
                if time.monotonic() >= deadline:
                    return False
            log.info("Status still shows '%s'; reloading the list to read it again", self.status())
            page.reload()
            infolets = InfoletsListPage(page)
            infolets.search(self.name, self.package or None)
            fresh = infolets.row(self.name, self.package or None)
            if fresh is None:
                raise InfoletStateError(f"'{self.name}' is no longer in the Infolets list")
            self._row = fresh._row

    def open(self) -> InfoletEditor:
        log.info("Opening infolet '%s'", self.name)
        self._row.locator(self._TITLE).first.click()
        editor = InfoletEditor(self._page)
        editor.wait_until_open(self.name)
        return editor

    def copy(self, title: str, name: str, package: str, timeout_ms: int = 60_000) -> list[str]:
        """Three-dot menu > Copy: fill Title, Name and Package in the Duplicate Infolet dialog
        and click Duplicate (choosing the package also sets its Infolet Group). Returns the messages MetricStream showed;
        whether the copy exists is for the caller to check (search for it)."""
        log.info("Copying infolet '%s' (%s) as '%s' (%s) in package %s", self.name, self.package, title, name, package)
        self.copy_groups: list[str] = []  # the Infolet Group(s) the copy was to be added to
        self._row.locator(self._MENU_BUTTON).click()
        self._row.locator(self._MENU_ACTION.format(action="duplicateInfolet")).click()
        dialog = DuplicateDialog.wait_for(self._page, "Duplicate Infolet")
        # Duplicate sends two requests: the copy, then one adding the copy to its Infolet Group. The
        # second can fail while the screen shows nothing; its answer is recorded here.
        group_answers: list[str] = []

        def on_response(response) -> None:
            if "/infoletgroups/infolet" in response.url and response.request.method == "POST":
                try:
                    body = response.text()
                except Exception:
                    body = ""
                group_answers.append(f"HTTP {response.status}: {body[:300]}" if not response.ok else "")
                try:
                    self.copy_groups = list((response.request.post_data_json or {}).get("metricgroup_name_list") or [])
                except Exception:
                    pass

        self._page.on("response", on_response)
        try:
            dialog.fill(title, name)
            dialog.set_package(package)
            messages = dialog.submit(timeout_ms)
            self._page.wait_for_timeout(3_000)  # the group request follows the copy
        except DuplicateError as exc:
            raise InfoletCopyError(str(exc)) from None
        finally:
            self._page.remove_listener("response", on_response)
        failed = [answer for answer in group_answers if answer]
        if failed:
            messages.append(f"Adding the copy to its Infolet Group failed: {' | '.join(failed)}")
            log.warning("Adding the copy to its Infolet Group failed: %s", " | ".join(failed))
        return messages
