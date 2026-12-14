"""The Form Designer (opened from the Forms list).

Interface:
    designer = FormDesignerPage(page)
    designer.wait_until_open("Risk", "GRX")     # check the right form loaded
    designer.has_field("Risk Score")            # any field on the form with that label
    designer.field_attributes("Risk Score")     # FieldAttributes(label, unique_name, mapping_attribute, size)
    designer.add_textbox("Additional Details", FieldSpec("Risk Score", "Number", 10))
    designer.validate()                         # Validate > "Form is valid" > OK
    designer.save()                             # Save (+ Mapping Confirmation > auto derivation)
    designer.publish_all()                      # Publish > All > Deploy with CLOB
Each method returns once the designer has finished, and raises FormDesignerError
with the application's own message when it reports a problem.
"""

from __future__ import annotations

import logging
import re
import time

from playwright.sync_api import Locator, Page, expect
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from grc.model import FieldAttributes, FieldSpec
from grc.pages.widgets import (
    click_modal_button,
    drag_and_drop,
    exact_text,
    modal_text,
    pick_select2_option,
    wait_for_modal,
)

log = logging.getLogger(__name__)

# Words in a result dialog that mean the action did not succeed.
_FAILURE_WORDS = re.compile(r"\b(error|fail(ed|ure)?|invalid|not valid|unable|exception)\b", re.IGNORECASE)


class FormDesignerError(Exception):
    """The Form Designer did not do what was asked."""


class FormDesignerPage:
    _URL = "**/ui/designer/form/**"
    _TOOLBAR = "#form-toolbar"
    _FORM_TITLE = "#form-toolbar .designer-brand-secondary"
    _FIELD = "[key-type=FIELD]"
    _FIELD_LABEL = "label.control-label"
    _PALETTE_TEXTBOX = 'li.form-component[type="TEXTBOX"]'
    _PROP_LABEL = 'input[key-attr="label"]:visible'
    _PROP_SIZE = 'input[key-attr="maxlength"]:visible'
    _PROP_UNIQUE_NAME = 'input[key-attr="result_column_name"]:visible'
    _PROP_MAPPING = 'input[key-attr="mapping-attribute"]:visible'
    _VALIDATE = "#validate"
    _SAVE = "#save"
    _PUBLISH = "#btn-publish"
    _PUBLISH_ALL = "#deployBoth"

    def __init__(self, page: Page) -> None:
        self._page = page

    # --- opening -----------------------------------------------------------

    def appears_within(self, timeout_ms: int) -> bool:
        """True if the browser reaches the Form Designer within ``timeout_ms``."""
        try:
            self._page.wait_for_url(self._URL, timeout=timeout_ms)
        except PlaywrightTimeoutError:
            return False
        return True

    def wait_until_open(self, form_name: str, package: str, timeout_ms: int = 60_000) -> None:
        page = self._page
        log.info("Waiting for the Form Designer to open '%s' in package %s", form_name, package)
        page.wait_for_url(self._URL, timeout=timeout_ms)
        title = page.locator(self._FORM_TITLE)
        # The title reads "UNTITLED FORM" until the form has loaded.
        try:
            expect(title).to_have_text(exact_text(form_name), timeout=timeout_ms)
        except AssertionError as exc:
            shown = title.inner_text().strip() if title.count() else "(no title)"
            raise FormDesignerError(f"Designer opened form '{shown}', expected '{form_name}'") from exc
        try:
            expect(page.locator(self._TOOLBAR).get_by_text(exact_text(package)).first).to_be_visible(
                timeout=timeout_ms
            )
        except AssertionError as exc:
            raise FormDesignerError(f"Designer is not showing package '{package}' for '{form_name}'") from exc
        log.info("Form Designer open: form '%s', package %s, %s", form_name, package, page.url)

    # --- fields ------------------------------------------------------------

    def has_field(self, label: str) -> bool:
        labels = self._page.locator(f"{self._FIELD} {self._FIELD_LABEL}").filter(has_text=exact_text(label))
        return labels.count() > 0

    def field_attributes(self, label: str, timeout_ms: int = 10_000) -> FieldAttributes:
        """Click the field labelled ``label`` and read its properties panel.

        Raises FormDesignerError if the field is not on the form, or if it has no
        Mapping Attribute yet (the form must be saved after a field is added).
        """
        page = self._page
        field = page.locator(self._FIELD).filter(
            has=page.locator(self._FIELD_LABEL, has_text=exact_text(label))
        )
        if field.count() == 0:
            raise FormDesignerError(f"No field labelled '{label}' on the form")
        field.first.scroll_into_view_if_needed()
        field.first.locator(".field-label").first.click()

        label_input = page.locator(self._PROP_LABEL)
        try:
            expect(label_input).to_have_value(exact_text(label), timeout=timeout_ms)
        except AssertionError as exc:
            raise FormDesignerError(f"Properties panel did not show field '{label}'") from exc

        attrs = FieldAttributes(
            label=label_input.input_value().strip(),
            unique_name=self._input_value(self._PROP_UNIQUE_NAME),
            mapping_attribute=self._input_value(self._PROP_MAPPING),
            size=self._input_value(self._PROP_SIZE),
        )
        if not attrs.mapping_attribute:
            raise FormDesignerError(
                f"Field '{label}' has no Mapping Attribute yet: save and publish the form first"
            )
        log.info("Field '%s': unique name %s, mapping attribute %s", label, attrs.unique_name, attrs.mapping_attribute)
        return attrs

    def _input_value(self, selector: str) -> str:
        box = self._page.locator(selector)
        return box.first.input_value().strip() if box.count() else ""

    def add_textbox(self, section: str, spec: FieldSpec) -> None:
        """Drag a Textbox into ``section`` and set its label, data type and size."""
        page = self._page
        fields = self._section(section).locator(self._FIELD)
        before = set(self._keys(fields))

        log.info("Adding Textbox '%s' to section '%s'", spec.label, section)
        drag_and_drop(page, self._palette_textbox(), self._section(section).locator("fieldset.section-fieldset"))
        new_field = self._wait_for_new_field(fields, before)

        new_field.locator(".field-label").click()
        label_input = page.locator(self._PROP_LABEL)
        label_input.wait_for(state="visible")
        label_input.fill(spec.label)
        label_input.press("Tab")
        log.info("Field label set to '%s'", spec.label)

        data_type = page.locator(".form-group-styles:visible").filter(
            has=page.locator("label", has_text=re.compile(r"^\s*Data Type", re.IGNORECASE))
        )
        pick_select2_option(page, data_type.first.locator("a.select2-choice"), spec.data_type)
        log.info("Data type set to '%s'", spec.data_type)

        size_input = page.locator(self._PROP_SIZE)
        if spec.size is not None:
            if size_input.input_value() != str(spec.size):
                size_input.fill(str(spec.size))
                size_input.press("Tab")
            log.info("Size set to %s", spec.size)
        elif size_input.count():
            log.info("Size left at default %s", size_input.input_value())

        try:
            expect(new_field.locator(self._FIELD_LABEL)).to_have_text(exact_text(spec.label), timeout=5_000)
        except AssertionError as exc:
            raise FormDesignerError(f"New field does not show label '{spec.label}' on the form") from exc
        log.info("Added field '%s' (%s)", spec.label, self._keys(new_field)[0])

    # --- validate / save / publish ----------------------------------------

    def validate(self) -> None:
        page = self._page
        log.info("Clicking Validate")
        page.locator(self._VALIDATE).click()
        dialog = wait_for_modal(page, re.compile("Validation", re.IGNORECASE), timeout_ms=60_000)
        message = modal_text(dialog)
        log.info("Validation dialog: %s", message)
        if "form is valid" not in message.lower():
            raise FormDesignerError(f"Validation failed: {message}")
        click_modal_button(dialog, "OK")
        dialog.wait_for(state="hidden")
        log.info("Form is valid")

    def save(self, timeout_ms: int = 120_000) -> None:
        """Save; answer Mapping Confirmation with auto derivation if it is asked.

        A successful save shows no dialog: only a short-lived green banner
        ("Risk has been Saved Successfully.") that the app also writes to its
        screen-reader status element, which is what this waits on.
        """
        page = self._page
        self._clear_status()
        log.info("Clicking Save")
        page.locator(self._SAVE).click()

        deadline = time.monotonic() + timeout_ms / 1000
        last_status = ""
        while time.monotonic() < deadline:
            modal = page.locator(".modal:visible")
            if modal.count():
                text = modal_text(modal.first)
                if "mapping confirmation" in text.lower():
                    log.info("Mapping Confirmation: clicking 'Continue with auto derivation'")
                    click_modal_button(modal.first, re.compile(r"continue with auto.?derivation", re.IGNORECASE))
                    modal.first.wait_for(state="hidden", timeout=timeout_ms)
                    continue
                if _FAILURE_WORDS.search(text):
                    raise FormDesignerError(f"Save failed: {text}")

            status = self._status()
            if status != last_status and status:
                log.info("Save status: %s", status)
                last_status = status
            if re.search(r"saved successfully", status, re.IGNORECASE):
                return
            if _FAILURE_WORDS.search(status):
                raise FormDesignerError(f"Save failed: {status}")
            page.wait_for_timeout(250)
        raise FormDesignerError(f"Save: no 'Saved Successfully' message within {timeout_ms // 1000} s")

    def publish_all(self, timeout_ms: int = 300_000) -> None:
        """Publish > All > Deploy with CLOB; wait for "Form Published Successfully"."""
        page = self._page
        log.info("Clicking Publish > All")
        page.locator(self._PUBLISH).click()
        page.locator(self._PUBLISH_ALL).click()
        choice = wait_for_modal(page, re.compile("Deploy with CLOB", re.IGNORECASE), timeout_ms=60_000)
        click_modal_button(choice, re.compile(r"^\s*deploy with clob\s*$", re.IGNORECASE))
        log.info("Clicked 'Deploy with CLOB'; waiting for publishing to finish (can take a minute)")

        # The same dialog element is reused for the result once publishing ends.
        outcome = re.compile(r"published successfully|error|fail|unable|exception", re.IGNORECASE)
        try:
            result = wait_for_modal(page, outcome, timeout_ms=timeout_ms)
        except PlaywrightTimeoutError as exc:
            raise FormDesignerError(f"Publish: no result within {timeout_ms // 1000} s") from exc
        message = modal_text(result)
        log.info("Publish result: %s", message)
        if "published successfully" not in message.lower():
            raise FormDesignerError(f"Publish failed: {message}")
        click_modal_button(result, "OK")
        result.wait_for(state="hidden")
        log.info("Form published")

    # --- internals ---------------------------------------------------------

    _STATUS = "#announcerPlaceholder"

    def _clear_status(self) -> None:
        """Blank the app's status element so an old message is not mistaken for a new one."""
        self._page.evaluate(
            "sel => { const e = document.querySelector(sel); if (e) e.textContent = ''; }", self._STATUS
        )

    def _status(self) -> str:
        """The app's latest status message (green/red banner text)."""
        status = self._page.locator(self._STATUS)
        text = (status.text_content() or "") if status.count() else ""
        return " ".join(text.replace("<br>", " ").split())

    def _section(self, name: str) -> Locator:
        section = self._page.locator("form.form-horizontal").filter(
            has=self._page.locator("legend.handle", has_text=exact_text(name))
        )
        if section.count() == 0:
            raise FormDesignerError(f"Section '{name}' not found on the form")
        return section.first

    def _palette_textbox(self) -> Locator:
        textbox = self._page.locator(self._PALETTE_TEXTBOX)
        if not textbox.is_visible():
            log.info("Opening the FIELDS list in the left panel")
            self._page.get_by_text("FIELDS", exact=True).first.click()
            textbox.wait_for(state="visible")
        return textbox

    @staticmethod
    def _keys(fields: Locator) -> list[str]:
        return fields.evaluate_all(
            "els => els.map(e => (e.querySelector('[key-attr]') || e).getAttribute('key-attr') || '')"
        )

    def _wait_for_new_field(self, fields: Locator, before: set[str], timeout_s: float = 10) -> Locator:
        page = self._page
        for _ in range(int(timeout_s * 4)):
            keys = self._keys(fields)
            added = [i for i, key in enumerate(keys) if key not in before]
            if added:
                return fields.nth(added[0])
            page.wait_for_timeout(250)
        raise FormDesignerError("Dropped Textbox did not appear in the section")
