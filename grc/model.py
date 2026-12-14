"""Plain data passed between steps and pages. No browser or settings code here."""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class FieldSpec:
    """A field to add to the form. ``size`` None keeps the designer's default."""

    label: str
    data_type: str  # as shown in the designer's Data Type list, e.g. "Normal Text", "Number"
    size: int | None = None


@dataclass(frozen=True)
class FieldAttributes:
    """What the Form Designer shows for an existing field (read from its properties panel)."""

    label: str
    unique_name: str        # "Unique Name", e.g. A_RISK_OWNER
    mapping_attribute: str  # "Mapping Attribute": the database column, e.g. A_RISK_OWNER_X11
    size: str = ""

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class ValidationResult:
    """Outcome of a Validate button, with whatever the application showed."""

    valid: bool
    message: str
