"""Step 2: open the extended form, extending it first if it isn't yet.

Settings > Configuration > Forms, search FORM_NAME in package FORM_PACKAGE, then:
- the form shows a Configure (gear) button: configure it into FORM_PACKAGE, then open it;
- no Configure button: it is already extended, so open it;
- not listed in FORM_PACKAGE at all: find the original form in any package and
  configure that into FORM_PACKAGE.
Passes when the Form Designer shows FORM_NAME in FORM_PACKAGE.
"""

import logging

from grc.flows.context import StepContext
from grc.pages.form_designer_page import FormDesignerPage
from grc.pages.forms_list_page import FormsListPage
from grc.pages.settings_menu import open_configuration

log = logging.getLogger(__name__)


class FormNotFoundError(Exception):
    """The form to extend could not be found in the Forms list."""


def run(ctx: StepContext) -> None:
    page, settings = ctx.page, ctx.settings
    name, package = settings.form_name, settings.form_package

    open_configuration(page, "Forms")
    forms = FormsListPage(page)
    forms.search(name, package=package)
    row = forms.row(name, package=package)

    if row is None:
        log.info("'%s' is not in package %s yet; looking for the original form", name, package)
        forms.search(name)
        row = forms.row(name, prefer_configurable=True)
        if row is None:
            raise FormNotFoundError(f"No form named '{name}' in any package")
        if not row.is_configurable():
            raise FormNotFoundError(
                f"'{name}' (package {row.package}) has no Configure button and is not in "
                f"package {package}: it may be extended into a different package"
            )

    designer = FormDesignerPage(page)
    if row.is_configurable():
        log.info("'%s' is not extended yet: configuring it into %s", name, package)
        row.configure_into(package)
        if not designer.appears_within(10_000):
            log.info("Configure finished on the Forms list; opening the new form")
            forms.search(name, package=package)
            new_row = forms.row(name, package=package)
            if new_row is None:
                raise FormNotFoundError(f"'{name}' did not appear in package {package} after Configure")
            new_row.open()
    else:
        log.info("'%s' is already extended in package %s: opening it", name, package)
        row.open()

    designer.wait_until_open(name, package)
