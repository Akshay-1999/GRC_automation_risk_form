"""Run settings.

Interface: ``load_settings() -> Settings``. Everything a flow needs to know about
the environment (URLs, credentials, browser behaviour, form and fields) comes from here, so when
the inputs move from .env to Excel only this module changes.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path

from dotenv import load_dotenv

from grc.model import FieldSpec

__all__ = [
    "OVERRIDABLE", "ConfigError", "FieldSpec", "LlmSettings", "Settings",
    "load_settings", "parse_fields", "with_overrides",
]

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ConfigError(Exception):
    """A required setting is missing or invalid."""


DEFAULT_FIELDS = "Risk Owner|Normal Text;Risk Score|Number|10"
DEFAULT_PROMPT_FILE = PROJECT_ROOT / "grc" / "prompts" / "infolet_sql.txt"
DEFAULT_SQL_FIX_PROMPT_FILE = PROJECT_ROOT / "grc" / "prompts" / "infolet_sql_fix.txt"
DEFAULT_LABEL_FIX_PROMPT_FILE = PROJECT_ROOT / "grc" / "prompts" / "infolet_labels_fix.txt"


@dataclass(frozen=True)
class LlmSettings:
    """Which LLM writes the infolet SQL. Checked only when a step actually needs the LLM.

    provider: a name registered in grc/llm (anthropic, openai, gemini, cli).
    API keys are not held here: each provider's SDK reads its own standard variable
    (ANTHROPIC_API_KEY, OPENAI_API_KEY, GEMINI_API_KEY) from the environment / .env.
    """

    provider: str = ""
    model: str = ""
    effort: str = ""
    timeout_s: float = 300
    cli_command: str = ""
    prompt_file: Path = DEFAULT_PROMPT_FILE
    sql_fix_prompt_file: Path = DEFAULT_SQL_FIX_PROMPT_FILE      # SQL rejected by Validate
    label_fix_prompt_file: Path = DEFAULT_LABEL_FIX_PROMPT_FILE  # column labels rejected by Save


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
    record_video: bool = True  # recording.webm of the whole browser session, in the run folder
    record_trace: bool = True  # trace.zip (Playwright trace: every action, DOM snapshot, network)
    form_name: str = "Risk"
    form_package: str = "GRX"
    form_section: str = "Additional Details"
    form_fields: tuple[FieldSpec, ...] = ()
    infolet_name: str = "MS GRX Risk Infolet"  # title of the extended infolet (searched, and Title of a copy)
    # When the extended infolet does not exist yet, it is copied from this out-of-the-box one.
    infolet_system_name: str = "MS GRX Risk Infolet"  # Name field of the copy
    infolet_package: str = "GRX"
    infolet_source_name: str = "MS GRC Risk Infolet"
    infolet_source_package: str = "GRC"
    # Infolet Group to add the infolet to when it is in none (a report can only use an infolet that
    # is in a group). Empty: after a copy, the group MetricStream itself chose is used.
    infolet_group: str = ""
    infolet_fields: tuple[str, ...] = ()  # labels of form fields to add as infolet columns
    infolet_sql_hints: str = ""           # extra guidance for the LLM, e.g. which table/join to use
    infolet_save: bool = True             # True: Save Changes too; False: validate only (preview)
    infolet_alias_strip_prefix: str = "A_"  # column alias = Unique Name without this prefix
    # Columns page labels to set before saving, {column name: label}, e.g. {"CREATED_BY": "RISK_CREATED_BY"}.
    infolet_column_labels: dict[str, str] = field(default_factory=dict)
    # When MetricStream rejects a label it names on screen, rename it to this prefix + label and
    # save again. Empty: do not rename; the step stops with MetricStream's message.
    infolet_label_fix_prefix: str = ""
    # Automatic fix rounds when MetricStream rejects the SQL (Validate) or the column labels
    # (Save): the LLM proposes a fix, it is checked, then tried. 0: stop at the first error.
    infolet_fix_attempts: int = 2
    # When MetricStream refuses to deactivate the infolet (e.g. a report depends on it):
    # "continue" updates the SQL with the infolet active; "stop" fails the step.
    infolet_deactivate_refused: str = "continue"
    # Report step: the out-of-the-box report to duplicate, and the new report's identity.
    report_source_name: str = "MS_GRC_Risk Report"   # Name (not title) of the report to copy
    report_source_package: str = "GRC"
    report_title: str = "Risk Information Report"
    report_name: str = "MS_GRX_RISK_INFORMATION_REPORT"
    report_package: str = "GRX"
    report_infolet: str = "MS GRX Risk Infolet"      # data source of the new report
    # Report column labels: new fields get their form label, other columns the source report's
    # label; these {column name: label} pairs override both.
    report_column_labels: dict[str, str] = field(default_factory=dict)
    llm: LlmSettings = field(default_factory=LlmSettings)
    artifacts_dir: Path = PROJECT_ROOT / "artifacts"

    @property
    def signin_url(self) -> str:
        return f"{self.base_url}/metricstream/auth/signin.jsp"


def load_settings(env_file: Path | None = None) -> Settings:
    """Read settings from ``.env``, falling back to the environment for keys it lacks.

    ``.env`` wins over values already in the environment: editors such as VS Code
    (``python.terminal.useEnvFile``) copy ``.env`` into a terminal when it opens, so
    without this an edited ``.env`` is silently ignored until the terminal is reopened.
    Raises ConfigError naming every missing required key.
    """
    load_dotenv(env_file or PROJECT_ROOT / ".env", override=True)

    required = ("GRC_BASE_URL", "GRC_USERNAME", "GRC_PASSWORD")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise ConfigError(f"Missing required settings in .env: {', '.join(missing)}")

    form_fields = parse_fields(os.getenv("FORM_FIELDS") or DEFAULT_FIELDS)
    return Settings(
        base_url=os.environ["GRC_BASE_URL"].rstrip("/"),
        username=os.environ["GRC_USERNAME"],
        password=os.environ["GRC_PASSWORD"],
        headless=_as_bool(os.getenv("HEADLESS", "false")),
        slow_mo_ms=_as_int("SLOW_MO_MS", 0),
        default_timeout_ms=_as_int("DEFAULT_TIMEOUT_MS", 30_000),
        post_login_wait_s=_as_float("POST_LOGIN_WAIT_SECONDS", 5),
        close_delay_s=_as_float("CLOSE_DELAY_SECONDS", 5),
        record_video=_as_bool(os.getenv("RECORD_VIDEO", "true")),
        record_trace=_as_bool(os.getenv("RECORD_TRACE", "true")),
        form_name=os.getenv("FORM_NAME", "Risk").strip(),
        form_package=os.getenv("FORM_PACKAGE", "GRX").strip(),
        form_section=os.getenv("FORM_SECTION", "Additional Details").strip(),
        form_fields=form_fields,
        infolet_name=os.getenv("INFOLET_NAME", "MS GRX Risk Infolet").strip(),
        infolet_system_name=(os.getenv("INFOLET_SYSTEM_NAME") or os.getenv("INFOLET_NAME") or "MS GRX Risk Infolet").strip(),
        infolet_package=(os.getenv("INFOLET_PACKAGE") or os.getenv("FORM_PACKAGE") or "GRX").strip(),
        infolet_source_name=os.getenv("INFOLET_SOURCE_NAME", "MS GRC Risk Infolet").strip(),
        infolet_source_package=os.getenv("INFOLET_SOURCE_PACKAGE", "GRC").strip(),
        infolet_group=os.getenv("INFOLET_GROUP", "").strip(),
        # Default: the fields this run adds to the form.
        infolet_fields=_as_list("INFOLET_FIELDS") or tuple(spec.label for spec in form_fields),
        infolet_sql_hints=os.getenv("INFOLET_SQL_HINTS", "").strip(),
        infolet_save=_as_bool(os.getenv("INFOLET_SAVE", "true")),
        # Set but empty means "keep the Unique Name as it is".
        infolet_alias_strip_prefix=os.getenv("INFOLET_ALIAS_STRIP_PREFIX", "A_").strip(),
        infolet_column_labels=_as_mapping("INFOLET_COLUMN_LABELS"),
        infolet_label_fix_prefix=os.getenv("INFOLET_LABEL_FIX_PREFIX", "").strip(),
        infolet_fix_attempts=_as_int("INFOLET_FIX_ATTEMPTS", 2),
        infolet_deactivate_refused=_as_choice("INFOLET_DEACTIVATE_REFUSED", ("continue", "stop"), "continue"),
        report_source_name=os.getenv("REPORT_SOURCE_NAME", "MS_GRC_Risk Report").strip(),
        report_source_package=os.getenv("REPORT_SOURCE_PACKAGE", "GRC").strip(),
        report_title=os.getenv("REPORT_TITLE", "Risk Information Report").strip(),
        report_name=os.getenv("REPORT_NAME", "MS_GRX_RISK_INFORMATION_REPORT").strip(),
        # Defaults follow the form's package and the infolet this run updates.
        report_package=(os.getenv("REPORT_PACKAGE") or os.getenv("FORM_PACKAGE") or "GRX").strip(),
        report_infolet=(os.getenv("REPORT_INFOLET") or os.getenv("INFOLET_NAME") or "MS GRX Risk Infolet").strip(),
        report_column_labels=_as_mapping("REPORT_COLUMN_LABELS"),
        llm=LlmSettings(
            provider=os.getenv("LLM_PROVIDER", "").strip().lower(),
            model=os.getenv("LLM_MODEL", "").strip(),
            effort=os.getenv("LLM_EFFORT", "").strip().lower(),
            timeout_s=_as_float("LLM_TIMEOUT_SECONDS", 300),
            cli_command=os.getenv("LLM_CLI_COMMAND", "").strip(),
            prompt_file=_as_path("LLM_PROMPT_FILE", DEFAULT_PROMPT_FILE),
            sql_fix_prompt_file=_as_path("LLM_SQL_FIX_PROMPT_FILE", DEFAULT_SQL_FIX_PROMPT_FILE),
            label_fix_prompt_file=_as_path("LLM_LABEL_FIX_PROMPT_FILE", DEFAULT_LABEL_FIX_PROMPT_FILE),
        ),
    )


# Settings a run may take from somewhere other than .env (the chat), with what each means.
# Values are text, written as in .env (FORM_FIELDS syntax for form_fields, ';' lists).
OVERRIDABLE: dict[str, str] = {
    "form_name": "Form to extend, e.g. Risk",
    "form_package": "Package the form is extended into, e.g. GRX",
    "form_section": "Form section the new fields go in, e.g. Details",
    "form_fields": "Fields to add: 'label|data type[|size]' separated by ';', e.g. 'Risk Remarks|Normal Text|255;Risk Rank|Number|10'",
    "infolet_fields": "Labels of form fields to add as infolet columns, ';'-separated (default: the form_fields labels)",
    "infolet_name": "Title of the extended infolet (default for infolet_system_name and report_infolet too)",
    "infolet_system_name": "Name field of the extended infolet",
    "infolet_source_name": "Out-of-the-box infolet copied when the extended one does not exist",
    "infolet_group": "Infolet Group to add the infolet to when it is in none",
    "infolet_sql_hints": "Extra guidance for the AI writing the infolet SQL, e.g. which table/join to use",
    "report_source_name": "Name of the out-of-the-box report to duplicate",
    "report_title": "Title of the new report",
    "report_name": "Name of the new report",
    "report_infolet": "Data source (infolet title) of the report",
}


def with_overrides(settings: Settings, overrides: dict[str, str]) -> Settings:
    """``settings`` with the given OVERRIDABLE values replaced, following the same defaults as .env.

    A new infolet_name also becomes infolet_system_name and report_infolet, a new form_package
    the infolet and report package, and new form_fields the infolet_fields, unless those are given.
    Raises ConfigError for an unknown name or a bad value.
    """
    unknown = sorted(set(overrides) - set(OVERRIDABLE))
    if unknown:
        raise ConfigError(f"Unknown setting(s): {', '.join(unknown)}. Allowed: {', '.join(OVERRIDABLE)}")
    values: dict[str, object] = {}
    for key, raw in overrides.items():
        text = str(raw).strip()
        if not text and key not in ("infolet_group", "infolet_sql_hints"):
            raise ConfigError(f"{key} must not be empty")
        if key == "form_fields":
            values[key] = parse_fields(text)
        elif key == "infolet_fields":
            values[key] = tuple(item.strip() for item in text.split(";") if item.strip())
        else:
            values[key] = text
    if "infolet_name" in values:
        values.setdefault("infolet_system_name", values["infolet_name"])
        values.setdefault("report_infolet", values["infolet_name"])
    if "form_package" in values:
        values.setdefault("infolet_package", values["form_package"])
        values.setdefault("report_package", values["form_package"])
    if "form_fields" in values:
        values.setdefault("infolet_fields", tuple(spec.label for spec in values["form_fields"]))
    return replace(settings, **values)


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


def _as_list(key: str) -> tuple[str, ...]:
    """A ``;``-separated setting as a tuple of non-empty, trimmed items."""
    return tuple(item.strip() for item in os.getenv(key, "").split(";") if item.strip())


def _as_mapping(key: str) -> dict[str, str]:
    """A ``;``-separated list of ``NAME=VALUE`` pairs, names upper-cased."""
    mapping = {}
    for item in _as_list(key):
        name, sep, value = (part.strip() for part in item.partition("="))
        if not sep or not name or not value:
            raise ConfigError(f"{key} entry {item!r} must be 'NAME=VALUE'")
        mapping[name.upper()] = value
    return mapping


def _as_choice(key: str, choices: tuple[str, ...], default: str) -> str:
    value = (os.getenv(key) or default).strip().lower()
    if value not in choices:
        raise ConfigError(f"{key} must be one of {', '.join(choices)}, got {value!r}")
    return value


def _as_path(key: str, default: Path) -> Path:
    raw = os.getenv(key, "").strip()
    if not raw:
        return default
    path = Path(raw)
    return path if path.is_absolute() else PROJECT_ROOT / path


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
