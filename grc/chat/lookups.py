"""Read-only checks on the MetricStream server, for the chat to answer before it proposes a run.

Interface: ``check_server(settings, form=..., infolet=..., report=...) -> dict``.
- Signs in with its own headless browser, looks, signs out by closing the browser.
- Changes nothing: after sign-in every request that could write (POST/PUT/PATCH/DELETE) is
  aborted, except the few reads MetricStream sends as POST. Blocked requests are listed in
  the result so a missing read can be added to ``_READ_POSTS``.
- The password stays in this process; nothing here goes to the AI except the findings.
"""

from __future__ import annotations

import logging
from urllib.parse import quote

from playwright.sync_api import sync_playwright

from grc.config import Settings
from grc.pages.forms_list_page import FormsListPage
from grc.pages.login_page import LoginPage
from grc.pages.settings_menu import open_configuration

log = logging.getLogger(__name__)

# POST requests MetricStream uses only to read or to keep the session alive.
_READ_POSTS = ("auth/basic", "runstatus", "basicdetails", "jslogger")
_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def check_server(
    settings: Settings,
    form: tuple[str, str] | None = None,       # (form name, extension package)
    infolet: str | None = None,                # infolet Name (system name)
    report: tuple[str, str] | None = None,     # (package, report name)
) -> dict:
    findings: dict = {}
    blocked: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            context = browser.new_context(ignore_https_errors=True, viewport={"width": 1600, "height": 900})
            context.set_default_timeout(settings.default_timeout_ms)
            page = context.new_page()
            LoginPage(page, settings.signin_url).login(
                settings.username, settings.password, timeout_ms=settings.default_timeout_ms
            )

            def guard(route) -> None:
                request = route.request
                if request.method in _SAFE_METHODS or any(part in request.url for part in _READ_POSTS):
                    route.continue_()
                else:
                    blocked.append(f"{request.method} {request.url}")
                    route.abort()

            page.route("**/*", guard)
            page.wait_for_timeout(settings.post_login_wait_s * 1000)

            if infolet:
                findings["infolet"] = _infolet(page, settings, infolet)
            if report:
                findings["report"] = _report(page, settings, *report)
            if form:
                findings["form"] = _form(page, *form)
        finally:
            browser.close()
    if blocked:
        findings["blocked_requests"] = blocked
    return findings


def _form(page, name: str, package: str) -> dict:
    try:
        open_configuration(page, "Forms")
        forms = FormsListPage(page)
        forms.search(name, package=package)
        row = forms.row(name, package=package)
        if row is not None and not row.is_configurable():
            return {"name": name, "status": f"extended in {package}", "will": "be reused"}
        if row is not None:
            return {"name": name, "status": f"listed in {package}, not extended", "will": f"be configured into {package}"}
        forms.search(name)
        row = forms.row(name, prefer_configurable=True)
        if row is None:
            return {"name": name, "status": "not found in any package"}
        if row.is_configurable():
            return {"name": name, "status": f"not extended yet (original in {row.package})",
                    "will": f"be configured into {package}"}
        return {"name": name, "status": f"in package {row.package} without a Configure button",
                "note": f"may be extended into a package other than {package}"}
    except Exception as exc:
        log.debug("Form check failed", exc_info=True)
        return {"name": name, "error": f"{type(exc).__name__}: {exc}"}


def _infolet(page, settings: Settings, name: str) -> dict:
    url = f"{settings.base_url}/metricstream/api/7.0/infolets/{quote(name)}"
    try:
        response = page.request.get(url)
    except Exception as exc:
        return {"name": name, "error": f"{type(exc).__name__}: {exc}"}
    # A missing infolet comes back as 404, or 400 "Infolet/Metric not found".
    if response.status == 404 or (response.status == 400 and "not found" in response.text().lower()):
        return {"name": name, "exists": False, "will": f"be copied from '{settings.infolet_source_name}'"}
    if not response.ok:
        return {"name": name, "error": f"HTTP {response.status}: {response.text()[:200]}"}
    details = response.json()
    return {
        "name": name,
        "exists": True,
        "title": details.get("infolet_title"),
        "package_name": details.get("package_name"),
        # None: in no Infolet Group, so no report's Data Source offers it.
        "infolet_group_name": details.get("infolet_group_name"),
    }


def _report(page, settings: Settings, package: str, name: str) -> dict:
    url = f"{settings.base_url}/metricstream/api/7.0/reports/{quote(f'{package}-{name}')}?limited=false"
    try:
        response = page.request.get(url)
    except Exception as exc:
        return {"name": name, "error": f"{type(exc).__name__}: {exc}"}
    # A missing report comes back as 404, or 412 "Unable to resolve the given name".
    if response.status in (404, 412):
        return {"name": name, "package": package, "exists": False,
                "will": f"be duplicated from '{settings.report_source_name}'"}
    if not response.ok:
        return {"name": name, "package": package, "error": f"HTTP {response.status}"}
    data = response.json()
    columns = data.get("columns") or []
    return {
        "name": name,
        "package": package,
        "exists": True,
        "column_count": len(columns),
        "title": data.get("title"),
        "data_source_type": data.get("data_source_type"),
        "data_source_infolet": data.get("metric_name"),  # the infolet title the report reads
        "columns": {c.get("name"): c.get("display_name") for c in columns if c.get("name")},
    }
