"""Step 5a: read the Mapping Attribute of each INFOLET_FIELDS field from the Form Designer.

For each label: click the field, read Field Label, Unique Name, Size and Mapping Attribute
from the properties panel. Saves them to field_attributes.json in the run folder and hands
them to later steps as ctx.state["field_attributes"]. Changes nothing in the application.
"""

import json
import logging

from grc.flows.context import StepContext
from grc.pages.form_designer_page import FormDesignerPage

log = logging.getLogger(__name__)

STATE_KEY = "field_attributes"
OUTPUT_FILE = "field_attributes.json"


def run(ctx: StepContext) -> None:
    settings = ctx.settings
    if not settings.infolet_fields:
        raise ValueError("No fields to look up: set INFOLET_FIELDS (or FORM_FIELDS) in .env")

    designer = FormDesignerPage(ctx.page)
    designer.wait_until_open(settings.form_name, settings.form_package)
    attributes = [designer.field_attributes(label) for label in settings.infolet_fields]

    path = ctx.run_dir / OUTPUT_FILE
    path.write_text(json.dumps([a.to_dict() for a in attributes], indent=2), encoding="utf-8")
    ctx.state[STATE_KEY] = attributes
    log.info("Saved %d field attribute(s) to %s", len(attributes), path)
