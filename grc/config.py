"""Run settings.

Interface: ``load_settings() -> Settings``. Everything a flow needs to know about
the environment (URLs, credentials, browser behaviour, form and fields) comes from here, so when
the inputs move from .env to Excel only this module changes.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ConfigError(Exception):
    """A required setting is missing or invalid."""


@dataclass(frozen=True)
class FieldSpec:
    """A field to add to the form. ``size`` None keeps the designer's default."""

    label: str
    data_type: str  # as shown in the designer's Data Type list, e.g. "Normal Text", "Number"
    size: int | None = None


DEFAULT_FIELDS = "Risk Owner|Normal Text;Risk Score|Number|10"


@dataclass(frozen=True)
class Settings:
    base_url: str
    username: str
    password: str = field(repr=False)
    headless: bool = False
    slow_mo_ms: int = 0
    default_timeout_ms: int = 30_000
    post_login_wait_s: float = 5
    close_delay_s: float = 5
    form_name: str = "Risk"
    form_package: str = "GRX"
    form_section: str = "Additional Details"
    form_fields: tuple[FieldSpec, ...] = ()
    artifacts_dir: Path = PROJECT_ROOT / "artifacts"

    @property
    def signin_url(self) -> str:
        return f"{self.base_url}/metricstream/auth/signin.jsp"


def load_settings(env_file: Path | None = None) -> Settings:
    """Read settings from the environment, loading ``.env`` first if present.

    Raises ConfigError naming every missing required key.
    """
    load_dotenv(env_file or PROJECT_ROOT / ".env")

    required = ("GRC_BASE_URL", "GRC_USERNAME", "GRC_PASSWORD")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise ConfigError(f"Missing required settings in .env: {', '.join(missing)}")

    return Settings(
        base_url=os.environ["GRC_BASE_URL"].rstrip("/"),
        username=os.environ["GRC_USERNAME"],
        password=os.environ["GRC_PASSWORD"],
        headless=_as_bool(os.getenv("HEADLESS", "false")),
        slow_mo_ms=_as_int("SLOW_MO_MS", 0),
        default_timeout_ms=_as_int("DEFAULT_TIMEOUT_MS", 30_000),
        post_login_wait_s=_as_float("POST_LOGIN_WAIT_SECONDS", 5),
        close_delay_s=_as_float("CLOSE_DELAY_SECONDS", 5),
        form_name=os.getenv("FORM_NAME", "Risk").strip(),
        form_package=os.getenv("FORM_PACKAGE", "GRX").strip(),
        form_section=os.getenv("FORM_SECTION", "Additional Details").strip(),
        form_fields=parse_fields(os.getenv("FORM_FIELDS") or DEFAULT_FIELDS),
    )


def parse_fields(raw: str) -> tuple[FieldSpec, ...]:
    """Parse ``label|data type[|size]`` entries separated by ``;``.

    Example: ``Risk Owner|Normal Text;Risk Score|Number|10``.
    """
    fields = []
    for entry in filter(None, (part.strip() for part in raw.split(";"))):
        parts = [part.strip() for part in entry.split("|")]
        if len(parts) not in (2, 3) or not all(parts):
            raise ConfigError(f"FORM_FIELDS entry {entry!r} must be 'label|data type' or 'label|data type|size'")
        size = None
        if len(parts) == 3:
            if not parts[2].isdigit():
                raise ConfigError(f"FORM_FIELDS size in {entry!r} must be a whole number")
            size = int(parts[2])
        fields.append(FieldSpec(parts[0], parts[1], size))
    if not fields:
        raise ConfigError("FORM_FIELDS is empty")
    return tuple(fields)


def _as_bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "y"}


def _as_float(key: str, default: float) -> float:
    raw = os.getenv(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{key} must be a number, got {raw!r}") from exc


def _as_int(key: str, default: int) -> int:
    raw = os.getenv(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{key} must be a whole number, got {raw!r}") from exc
