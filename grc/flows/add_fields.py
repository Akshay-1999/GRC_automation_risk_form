"""Step 3: add the FORM_FIELDS to the FORM_SECTION of the open form.

Each field is a Textbox dragged from the FIELDS list, then given its label, data
type and size. A field whose label is already on the form is skipped, so a rerun
does not add duplicates. Nothing is saved here: run publish_form to save and
publish, or run this step alone as a preview.
"""

import logging

from grc.flows.context import StepContext
from grc.pages.form_designer_page import FormDesignerPage

log = logging.getLogger(__name__)


def run(ctx: StepContext) -> None:
    page, settings = ctx.page, ctx.settings
    designer = FormDesignerPage(page)
    for spec in settings.form_fields:
        if designer.has_field(spec.label):
            log.info("Field '%s' is already on the form: skipping", spec.label)
            continue
        designer.add_textbox(settings.form_section, spec)
