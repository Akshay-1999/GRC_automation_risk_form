"""Step 4: validate, save and publish the open form.

Validate (expects "Form is valid") > Save (Mapping Confirmation: Continue with
auto derivation) > Publish > All > Deploy with CLOB. Passes when publishing
reports no error.
"""

import logging

from grc.flows.context import StepContext
from grc.pages.form_designer_page import FormDesignerPage

log = logging.getLogger(__name__)


def run(ctx: StepContext) -> None:
    page, settings = ctx.page, ctx.settings
    designer = FormDesignerPage(page)
    designer.validate()
    designer.save()
    designer.publish_all()
    log.info("Form '%s' (package %s) published", settings.form_name, settings.form_package)
