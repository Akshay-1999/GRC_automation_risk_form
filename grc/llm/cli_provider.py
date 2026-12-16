"""Any local LLM command-line tool that reads a prompt on stdin and prints the answer.

LLM_CLI_COMMAND examples:
    claude -p          Claude Code (uses your Claude Code sign-in)
    gemini             Gemini CLI
    codex exec -       OpenAI Codex CLI
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess

from grc.config import LlmSettings
from grc.llm.base import LlmError


def _find_executable(command: str) -> str | None:
    """Full path of ``command``, preferring something Windows can actually start.

    npm installs a tool as three files: ``claude`` (a shell script for Git Bash),
    ``claude.cmd`` and ``claude.ps1``. Some Python versions' shutil.which return the
    extensionless script, which Windows cannot run ("not a valid Win32 application"),
    so on Windows a name without an extension is tried with each PATHEXT extension first.
    """
    if os.name == "nt" and not os.path.splitext(command)[1]:
        for ext in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";"):
            if ext and (found := shutil.which(command + ext)):
                return found
    return shutil.which(command)


class CliProvider:
    name = "cli"

    def __init__(self, settings: LlmSettings) -> None:
        if not settings.cli_command:
            raise LlmError("LLM_PROVIDER=cli needs LLM_CLI_COMMAND, e.g. 'claude -p'")
        # Windows-style splitting keeps backslashes in paths like C:\tools\claude.exe.
        args = [arg.strip('"') for arg in shlex.split(settings.cli_command, posix=os.name != "nt")]
        executable = _find_executable(args[0])
        if executable is None:
            raise LlmError(f"LLM_CLI_COMMAND: '{args[0]}' was not found on PATH")
        self._args = [executable, *args[1:]]
        self._timeout_s = settings.timeout_s

    def complete(self, prompt: str) -> str:
        try:
            result = subprocess.run(
                self._args,
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=self._timeout_s,
            )
        except subprocess.TimeoutExpired as exc:
            raise LlmError(f"'{self._args[0]}' did not answer within {self._timeout_s:.0f} s") from exc
        except OSError as exc:
            raise LlmError(f"Could not start '{self._args[0]}': {exc}") from exc
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()[:1000]
            raise LlmError(f"'{self._args[0]}' exited with code {result.returncode}: {detail}")
        if not result.stdout.strip():
            raise LlmError(f"'{self._args[0]}' returned no text")
        return result.stdout
