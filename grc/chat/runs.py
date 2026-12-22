"""Runs started from the chat: one at a time, in a background thread, with a live log.

Interface:
    runs = RunManager()
    run = runs.start(steps, settings)   # raises RunBusyError while another run is going
    run.lines / run.status / run.error / run.run_dir / run.steps
    runs.busy()                          # True while a run is going (the chat then skips lookups)
The run is ``grc.runner.run_flows``, the same as ``python main.py``, so it leaves the same
evidence in artifacts/runs/<timestamp>/.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from grc.config import Settings
from grc.reporting import IST
from grc.runner import run_flows


class RunBusyError(Exception):
    """A run is already going."""


@dataclass
class ChatRun:
    id: str
    steps: list[str]
    overrides: dict[str, str]
    status: str = "running"          # running | passed | failed
    error: str | None = None
    run_dir: Path | None = None
    started: float = field(default_factory=time.time)
    finished: float | None = None
    lines: list[str] = field(default_factory=list)
    step_status: dict[str, str] = field(default_factory=dict)  # step -> running | passed | failed | skipped

    def summary(self) -> dict:
        return {
            "id": self.id,
            "steps": self.steps,
            "overrides": self.overrides,
            "status": self.status,
            "error": self.error,
            "run_folder": self.run_dir.name if self.run_dir else None,
            "step_status": self.step_status,
            "duration_s": round((self.finished or time.time()) - self.started),
        }


class _Collector(logging.Handler):
    """Copies the run thread's log lines (INFO and above) into the ChatRun."""

    def __init__(self, run: ChatRun, thread_id: int) -> None:
        super().__init__(logging.INFO)
        self._run, self._thread = run, thread_id

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread != self._thread or not record.name.startswith("grc"):
            return
        run, message = self._run, record.getMessage()
        if message.startswith("Run started; evidence folder:") and record.args:
            run.run_dir = Path(str(record.args[0]))
        if message.startswith("STEP "):
            _note_step(run, message)
        moment = datetime.fromtimestamp(record.created, IST).strftime("%I:%M:%S %p")
        run.lines.append(f"{moment}  {record.levelname:<7} {record.name.rsplit('.', 1)[-1]:<18} {message}")


def _note_step(run: ChatRun, message: str) -> None:
    # "STEP 3 'add_fields' started" / "... PASSED in 2.0s" / "STEP 'x' skipped ..."
    parts = message.split("'")
    if len(parts) < 3:
        return
    name, rest = parts[1], parts[2]
    for word, status in (("started", "running"), ("PASSED", "passed"), ("FAILED", "failed"),
                         ("failed", "failed"), ("skipped", "skipped")):
        if word in rest:
            run.step_status[name] = status
            return


class RunManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.runs: dict[str, ChatRun] = {}
        self._current: ChatRun | None = None

    def busy(self) -> bool:
        return self._current is not None and self._current.status == "running"

    def latest(self) -> ChatRun | None:
        return max(self.runs.values(), key=lambda run: run.started, default=None)

    def start(self, steps: list[str], overrides: dict[str, str], settings: Settings) -> ChatRun:
        with self._lock:
            if self.busy():
                raise RunBusyError("A run is already going; wait for it to finish")
            run = ChatRun(id=uuid.uuid4().hex[:12], steps=steps, overrides=overrides)
            self.runs[run.id] = run
            self._current = run
        threading.Thread(target=self._work, args=(run, settings), name=f"run-{run.id}", daemon=True).start()
        return run

    @staticmethod
    def _work(run: ChatRun, settings: Settings) -> None:
        collector = _Collector(run, threading.get_ident())
        root = logging.getLogger()
        root.addHandler(collector)
        try:
            run_flows(run.steps, settings)
            run.status = "passed"
        except Exception as exc:
            run.status = "failed"
            run.error = f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}"
        finally:
            run.finished = time.time()
            root.removeHandler(collector)
