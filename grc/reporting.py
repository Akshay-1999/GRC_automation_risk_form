"""Evidence for each run: a log file, screenshots and an HTML report.

Interface:

    with recorded_run(artifacts_dir) as run:
        with run.step("login", page):
            ...                      # anything logged here lands in run.log
        run.skip("next_step")        # record a step that never ran

All times are IST. Each run gets its own folder, artifacts/runs/<YYYYMMDD-HHMMSS>/, containing:
    run.log          every log line, timestamped like 10-12-2026 03:12:30.123 PM IST
    screenshots/     one timestamped full-page screenshot per step, pass or fail
    report.html      summary, step table with screenshots, and the full log
The report is written even when the run fails. Exceptions are recorded, then re-raised.
"""

from __future__ import annotations

import html
import logging
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

from playwright.sync_api import Page

# All times are Indian Standard Time, whatever the machine's own timezone is.
IST = timezone(timedelta(hours=5, minutes=30), "IST")
DISPLAY_FORMAT = "%d-%m-%Y %I:%M:%S %p IST"   # 10-12-2026 03:12:30 PM IST
FILE_STAMP_FORMAT = "%Y%m%d-%H%M%S"           # sortable, for folder and file names

LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"


def now_ist() -> datetime:
    return datetime.now(IST)


class IstFormatter(logging.Formatter):
    """Log formatter whose timestamps read like 10-12-2026 03:12:30.123 PM IST."""

    def __init__(self) -> None:
        super().__init__(LOG_FORMAT)

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        moment = datetime.fromtimestamp(record.created, IST)
        return moment.strftime(f"%d-%m-%Y %I:%M:%S.{int(record.msecs):03d} %p IST")

log = logging.getLogger(__name__)


@dataclass
class StepResult:
    number: int
    name: str
    status: str = "running"  # running | passed | failed | skipped
    started_at: datetime | None = None
    duration_s: float | None = None
    screenshot: Path | None = None
    error: str | None = None


@dataclass
class Run:
    dir: Path
    started_at: datetime
    finished_at: datetime | None = None
    error: str | None = None
    steps: list[StepResult] = field(default_factory=list)

    @property
    def log_file(self) -> Path:
        return self.dir / "run.log"

    @property
    def report_file(self) -> Path:
        return self.dir / "report.html"

    @property
    def status(self) -> str:
        return "FAILED" if self.error else "PASSED"

    @contextmanager
    def step(self, name: str, page: Page) -> Iterator[None]:
        result = StepResult(len(self.steps) + 1, name, started_at=now_ist())
        self.steps.append(result)
        log.info("STEP %d '%s' started", result.number, name)
        started = time.perf_counter()
        try:
            yield
            result.status = "passed"
        except Exception as exc:
            result.status = "failed"
            result.error = f"{type(exc).__name__}: {exc}"
            log.error("STEP %d '%s' failed: %s", result.number, name, result.error)
            log.debug("Traceback for step '%s'", name, exc_info=True)
            raise
        finally:
            result.duration_s = time.perf_counter() - started
            result.screenshot = self._screenshot(page, result)
            log.info(
                "STEP %d '%s' %s in %.1fs",
                result.number, name, result.status.upper(), result.duration_s,
            )

    def skip(self, name: str) -> None:
        self.steps.append(StepResult(len(self.steps) + 1, name, status="skipped"))
        log.info("STEP '%s' skipped because an earlier step failed", name)

    def _screenshot(self, page: Page, result: StepResult) -> Path | None:
        stamp = now_ist().strftime(FILE_STAMP_FORMAT)
        path = self.dir / "screenshots" / f"{stamp}_{result.number:02d}_{result.name}_{result.status}.png"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(path), full_page=True)
        except Exception as exc:  # the browser may already be gone
            log.warning("Could not take screenshot for '%s': %s", result.name, exc)
            return None
        log.info("Screenshot saved: %s", path)
        return path


@contextmanager
def recorded_run(artifacts_dir: Path) -> Iterator[Run]:
    started = now_ist()
    run = Run(dir=artifacts_dir / "runs" / started.strftime(FILE_STAMP_FORMAT), started_at=started)
    run.dir.mkdir(parents=True, exist_ok=True)

    handler = logging.FileHandler(run.log_file, encoding="utf-8")
    handler.setFormatter(IstFormatter())
    handler.setLevel(logging.DEBUG)
    root = logging.getLogger()
    root.addHandler(handler)
    grc_logger = logging.getLogger("grc")
    previous_level = grc_logger.level
    grc_logger.setLevel(logging.DEBUG)  # tracebacks go to the file; the console shows INFO

    log.info("Run started; evidence folder: %s", run.dir)
    try:
        yield run
    except Exception as exc:
        run.error = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        run.finished_at = now_ist()
        log.info("Run finished: %s", run.status)
        root.removeHandler(handler)
        handler.close()
        grc_logger.setLevel(previous_level)
        _write_report(run)
        log.info("Report: %s", run.report_file)


def _write_report(run: Run) -> None:
    def esc(value: object) -> str:
        return html.escape(str(value))

    rows = []
    for step in run.steps:
        shot = ""
        if step.screenshot:
            rel = step.screenshot.relative_to(run.dir).as_posix()
            shot = f'<a href="{esc(rel)}" target="_blank"><img src="{esc(rel)}" alt="{esc(step.name)}"></a>'
        rows.append(
            "<tr>"
            f"<td>{step.number}</td>"
            f"<td>{esc(step.name)}</td>"
            f'<td><span class="badge {step.status}">{step.status.upper()}</span></td>'
            f"<td>{step.started_at.strftime('%I:%M:%S %p') if step.started_at else ''}</td>"
            f"<td>{f'{step.duration_s:.1f}s' if step.duration_s is not None else ''}</td>"
            f"<td class='err'>{esc(step.error or '')}</td>"
            f"<td>{shot}</td>"
            "</tr>"
        )

    log_text = run.log_file.read_text(encoding="utf-8") if run.log_file.exists() else ""
    duration = (run.finished_at - run.started_at).total_seconds() if run.finished_at else 0
    status_class = "passed" if run.status == "PASSED" else "failed"

    run.report_file.write_text(
        f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>GRC run {esc(run.dir.name)} - {run.status}</title>
<style>
 body {{ font-family: Segoe UI, Arial, sans-serif; margin: 24px; color: #222; }}
 h1 {{ margin: 0 0 4px; font-size: 22px; }}
 .meta td {{ padding: 2px 16px 2px 0; }}
 table.steps {{ border-collapse: collapse; width: 100%; margin-top: 16px; }}
 table.steps th, table.steps td {{ border: 1px solid #ddd; padding: 8px; vertical-align: top; text-align: left; }}
 table.steps th {{ background: #f4f4f4; }}
 .badge {{ padding: 2px 8px; border-radius: 4px; color: #fff; font-weight: 600; font-size: 12px; }}
 .passed {{ background: #2e7d32; }} .failed {{ background: #c62828; }}
 .skipped {{ background: #757575; }} .running {{ background: #ef6c00; }}
 .err {{ color: #c62828; white-space: pre-wrap; }}
 img {{ max-width: 320px; border: 1px solid #ccc; }}
 pre {{ background: #f7f7f7; border: 1px solid #ddd; padding: 12px; overflow-x: auto; font-size: 12px; }}
</style></head><body>
<h1>GRC automation run <span class="badge {status_class}">{run.status}</span></h1>
<table class="meta">
 <tr><td>Started</td><td>{run.started_at.strftime(DISPLAY_FORMAT)}</td></tr>
 <tr><td>Finished</td><td>{run.finished_at.strftime(DISPLAY_FORMAT) if run.finished_at else ''}</td></tr>
 <tr><td>Duration</td><td>{duration:.1f}s</td></tr>
 <tr><td>Error</td><td class="err">{esc(run.error or '-')}</td></tr>
</table>
<table class="steps">
 <tr><th>#</th><th>Step</th><th>Status</th><th>Started (IST)</th><th>Duration</th><th>Error</th><th>Screenshot</th></tr>
 {''.join(rows) or '<tr><td colspan="7">No steps ran.</td></tr>'}
</table>
<h2>Log</h2>
<pre>{esc(log_text)}</pre>
</body></html>
""",
        encoding="utf-8",
    )
