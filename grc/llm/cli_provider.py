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


class CliProvider:
    name = "cli"

    def __init__(self, settings: LlmSettings) -> None:
        if not settings.cli_command:
            raise LlmError("LLM_PROVIDER=cli needs LLM_CLI_COMMAND, e.g. 'claude -p'")
        # Windows-style splitting keeps backslashes in paths like C:\tools\claude.exe.
        args = [arg.strip('"') for arg in shlex.split(settings.cli_command, posix=os.name != "nt")]
        # On Windows, npm-installed tools are .cmd shims; which() finds them via PATHEXT.
        executable = shutil.which(args[0])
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
