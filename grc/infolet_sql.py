"""Add form fields to an infolet's SQL expression, using an LLM.

Interface:
    missing = missing_columns(sql, attributes)        # fields whose column is not in the SQL yet
    new_sql = add_columns(provider, prompt_template, sql, missing, hints="")
    fixed = fix_sql(provider, fix_template, original, rejected_sql, error, new_columns)

``add_columns`` asks the LLM for the updated SQL, then checks the answer before it is used:
it must be a query, keep every bind variable of the original (MetricStream rejects an
infolet whose parameters are not used), and select every new mapping attribute under the
alias column_alias() gives it (Unique Name without INFOLET_ALIAS_STRIP_PREFIX).
``fix_sql`` is used when MetricStream rejects the SQL at Validate: the LLM gets the message as
shown and returns a corrected SQL, which must pass the same checks and also keep every
output alias of the original query (reports depend on those names).
No browser code here, so this module is testable on its own.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from grc.llm import LlmProvider
from grc.model import FieldAttributes

log = logging.getLogger(__name__)

_BIND = re.compile(r"(?<![:\w]):([A-Za-z_]\w*)")
_FENCE = re.compile(r"^\s*```[\w-]*\s*\n(.*?)\n\s*```\s*$", re.DOTALL)


class SqlBuildError(Exception):
    """The LLM's SQL could not be used."""


def contains_column(sql: str, column: str) -> bool:
    """True if ``column`` appears in ``sql`` as a whole identifier (case-insensitive)."""
    return re.search(rf"(?<![\w$#]){re.escape(column)}(?![\w$#])", sql, re.IGNORECASE) is not None


def missing_columns(sql: str, attributes: list[FieldAttributes]) -> list[FieldAttributes]:
    return [attr for attr in attributes if not contains_column(sql, attr.mapping_attribute)]


def bind_variables(sql: str) -> set[str]:
    return {name.upper() for name in _BIND.findall(_strip_literals(sql))}


def column_alias(attr: FieldAttributes, strip_prefix: str = "") -> str:
    """The output column name for a field: its Unique Name without ``strip_prefix``.

    E.g. A_RISK_IMPACT -> RISK_IMPACT with strip_prefix "A_" (INFOLET_ALIAS_STRIP_PREFIX),
    matching how the existing extension columns are named in the infolet.
    """
    name = attr.unique_name
    if strip_prefix and name.upper().startswith(strip_prefix.upper()) and len(name) > len(strip_prefix):
        name = name[len(strip_prefix):]
    return name.upper()


def build_prompt(
    template: str, sql: str, columns: list[FieldAttributes], hints: str = "", alias_strip_prefix: str = ""
) -> str:
    new_columns = json.dumps(
        [{**attr.to_dict(), "alias": column_alias(attr, alias_strip_prefix)} for attr in columns], indent=2
    )
    hint_text = f"Additional guidance:\n{hints}" if hints else ""
    return (
        template.replace("{{HINTS}}", hint_text)
        .replace("{{NEW_COLUMNS}}", new_columns)
        .replace("{{EXISTING_SQL}}", sql)
    )


def extract_sql(reply: str) -> str:
    """The SQL from an LLM reply, without Markdown fences or surrounding blank lines."""
    text = reply.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1)
    return text.strip().rstrip(";").strip()


def check_sql(
    original: str, updated: str, columns: list[FieldAttributes], alias_strip_prefix: str = ""
) -> None:
    if not re.match(r"^\s*(SELECT|WITH)\b", updated, re.IGNORECASE):
        raise SqlBuildError(f"LLM reply is not a SELECT query: {updated[:200]!r}")
    lost = bind_variables(original) - bind_variables(updated)
    if lost:
        raise SqlBuildError(f"LLM reply dropped bind variables: {', '.join(sorted(lost))}")
    absent = [attr.mapping_attribute for attr in columns if not contains_column(updated, attr.mapping_attribute)]
    if absent:
        raise SqlBuildError(f"LLM reply does not use the new columns: {', '.join(absent)}")
    wrong_alias = [
        f"{attr.mapping_attribute} AS {column_alias(attr, alias_strip_prefix)}"
        for attr in columns
        if not re.search(
            rf"(?<![\w$#]){re.escape(attr.mapping_attribute)}\s+AS\s+{re.escape(column_alias(attr, alias_strip_prefix))}(?![\w$#])",
            updated,
            re.IGNORECASE,
        )
    ]
    if wrong_alias:
        raise SqlBuildError(f"LLM reply does not use the expected aliases: {', '.join(wrong_alias)}")


def add_columns(
    provider: LlmProvider,
    prompt_template: str,
    sql: str,
    columns: list[FieldAttributes],
    hints: str = "",
    evidence_dir: Path | None = None,
    alias_strip_prefix: str = "",
) -> str:
    """Return ``sql`` with ``columns`` added. Writes prompt and reply to ``evidence_dir`` if given."""
    prompt = build_prompt(prompt_template, sql, columns, hints, alias_strip_prefix)
    log.info(
        "Asking the LLM (%s) to add %s to the SQL",
        provider.name, ", ".join(f"{a.label} -> {a.mapping_attribute}" for a in columns),
    )
    reply = provider.complete(prompt)
    if evidence_dir:
        (evidence_dir / "llm_prompt.txt").write_text(prompt, encoding="utf-8")
        (evidence_dir / "llm_reply.txt").write_text(reply, encoding="utf-8")
    updated = extract_sql(reply)
    check_sql(sql, updated, columns, alias_strip_prefix)
    log.info("LLM returned updated SQL (%d -> %d characters)", len(sql), len(updated))
    return updated


_CANNOT_FIX = re.compile(r"^\s*CANNOT_FIX\s*:?\s*(.*)", re.IGNORECASE | re.DOTALL)
_ALIAS = re.compile(r"\bAS\s+(\"?)([A-Za-z_][\w$#]*)\1", re.IGNORECASE)


def output_aliases(sql: str) -> set[str]:
    """Names given with ``AS name`` in the query (quoted strings and comments ignored)."""
    return {match.group(2).upper() for match in _ALIAS.finditer(_strip_literals(sql))}


def check_fix(
    original: str, rejected: str, fixed: str, columns: list[FieldAttributes], alias_strip_prefix: str = ""
) -> None:
    """A corrected SQL must pass check_sql, keep the original's aliases, and differ from the rejected one."""
    check_sql(original, fixed, columns, alias_strip_prefix)
    lost = output_aliases(original) - output_aliases(fixed)
    if lost:
        raise SqlBuildError(f"LLM fix dropped or renamed columns: {', '.join(sorted(lost))}")
    if " ".join(fixed.split()).upper() == " ".join(rejected.split()).upper():
        raise SqlBuildError("LLM fix returned the rejected SQL unchanged")


def fix_sql(
    provider: LlmProvider,
    prompt_template: str,
    original: str,
    rejected: str,
    error: str,
    columns: list[FieldAttributes],
    hints: str = "",
    evidence_dir: Path | None = None,
    attempt: int = 1,
    alias_strip_prefix: str = "",
) -> str:
    """Return ``rejected`` corrected for MetricStream's ``error``. Raises SqlBuildError if unusable."""
    new_columns = json.dumps(
        [{**attr.to_dict(), "alias": column_alias(attr, alias_strip_prefix)} for attr in columns], indent=2
    )
    prompt = (
        prompt_template.replace("{{ERROR}}", error)
        .replace("{{HINTS}}", f"Additional guidance:\n{hints}" if hints else "")
        .replace("{{NEW_COLUMNS}}", new_columns)
        .replace("{{CURRENT_SQL}}", rejected)
    )
    log.info("Asking the LLM (%s) to fix the SQL (attempt %d): %s", provider.name, attempt, error)
    reply = provider.complete(prompt)
    if evidence_dir:
        (evidence_dir / f"llm_sql_fix_{attempt}_prompt.txt").write_text(prompt, encoding="utf-8")
        (evidence_dir / f"llm_sql_fix_{attempt}_reply.txt").write_text(reply, encoding="utf-8")
    cannot = _CANNOT_FIX.match(reply)
    if cannot:
        raise SqlBuildError(f"LLM says the SQL cannot fix this: {cannot.group(1).strip() or 'no reason given'}")
    fixed = extract_sql(reply)
    check_fix(original, rejected, fixed, columns, alias_strip_prefix)
    log.info("LLM returned a corrected SQL (%d characters)", len(fixed))
    return fixed


def _strip_literals(sql: str) -> str:
    """Remove quoted strings and comments, so ':' inside them is not taken as a bind variable."""
    sql = re.sub(r"'(?:[^']|'')*'", "''", sql)
    sql = re.sub(r"--[^\n]*", "", sql)
    return re.sub(r"/\*.*?\*/", "", sql, flags=re.DOTALL)
