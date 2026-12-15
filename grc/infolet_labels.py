"""Fix infolet column labels that MetricStream refuses to save.

Interface:
    named = labels_named(message, columns)            # labels the message mentions
    changes = fix_labels(provider, template, columns, message)   # {column: new label}

``fix_labels`` gives the LLM MetricStream's message as shown and the current columns, and
checks its answer before anything is typed into MetricStream: only labels of existing
columns change, at most the ones the message is about when it names any, each new label is
a plain identifier, and no two columns end up with the same label.
No browser code here, so this module is testable on its own.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from grc.infolet_sql import extract_sql
from grc.llm import LlmProvider

log = logging.getLogger(__name__)

_LABEL = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,59}$")


class LabelFixError(Exception):
    """The LLM's label changes could not be used."""


def labels_named(message: str, columns: dict[str, str]) -> dict[str, str]:
    """The {column: label} entries whose label appears in the message as a whole word."""
    named = {}
    for column, label in columns.items():
        if label and re.search(rf"(?<![A-Za-z0-9_]){re.escape(label)}(?![A-Za-z0-9_])", message, re.IGNORECASE):
            named[column] = label
    return named


def check_label_fix(changes: dict[str, str], columns: dict[str, str], message: str) -> None:
    by_upper = {name.upper(): name for name in columns}
    unknown = [name for name in changes if name.upper() not in by_upper]
    if unknown:
        raise LabelFixError(f"LLM named columns that do not exist: {', '.join(unknown)}")
    named = {name.upper() for name in labels_named(message, columns)}
    if named:
        others = [name for name in changes if name.upper() not in named]
        if others:
            raise LabelFixError(f"LLM changed labels the message is not about: {', '.join(others)}")
    bad = [label for label in changes.values() if not isinstance(label, str) or not _LABEL.match(label)]
    if bad:
        raise LabelFixError(f"LLM proposed labels that are not plain identifiers: {bad}")
    after = {name.upper(): (label or "").upper() for name, label in columns.items()}
    for name, label in changes.items():
        if after[name.upper()] == label.upper():
            raise LabelFixError(f"LLM proposed the current label {label} for {name}")
        after[name.upper()] = label.upper()
    used = [label for label in after.values() if label]
    duplicates = sorted({label for label in used if used.count(label) > 1})
    if duplicates:
        raise LabelFixError(f"LLM changes would give two columns the same label: {', '.join(duplicates)}")


def fix_labels(
    provider: LlmProvider,
    prompt_template: str,
    columns: dict[str, str],
    message: str,
    label_prefix: str = "",
    evidence_dir: Path | None = None,
    attempt: int = 1,
) -> dict[str, str]:
    """Return {column: new label} for the labels MetricStream rejected; {} if it is not about labels."""
    style = f"- Preferred style for a renamed label: {label_prefix}<old label>, e.g. {label_prefix}CREATED_BY." if label_prefix else ""
    prompt = (
        prompt_template.replace("{{ERROR}}", message)
        .replace("{{COLUMNS}}", json.dumps(columns, indent=2))
        .replace("{{LABEL_STYLE}}", style)
    )
    log.info("Asking the LLM (%s) to fix column labels (attempt %d): %s", provider.name, attempt, message)
    reply = provider.complete(prompt)
    if evidence_dir:
        (evidence_dir / f"llm_label_fix_{attempt}_prompt.txt").write_text(prompt, encoding="utf-8")
        (evidence_dir / f"llm_label_fix_{attempt}_reply.txt").write_text(reply, encoding="utf-8")
    try:
        changes = json.loads(extract_sql(reply))  # extract_sql strips Markdown fences
    except json.JSONDecodeError as exc:
        raise LabelFixError(f"LLM reply is not JSON: {reply[:200]!r}") from exc
    if not isinstance(changes, dict):
        raise LabelFixError(f"LLM reply is not a JSON object: {reply[:200]!r}")
    check_label_fix(changes, columns, message)
    if changes:
        log.info("LLM label changes: %s", ", ".join(f"{c}: {columns.get(c)} -> {l}" for c, l in changes.items()))
    return changes
