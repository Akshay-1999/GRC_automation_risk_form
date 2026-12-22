"""The chat: Claude turns a request into a checked plan; the person starts the run.

Interface:
    chat = Chat(base_settings, runs)
    events = chat.send("Add a Risk Remarks text field to Risk")   # list of dicts for the page
    chat.plan(plan_id) -> Plan | None                              # what the Run button starts
    chat.reset()
Events: {"type": "text", "text"}, {"type": "check", "findings"}, {"type": "plan", ...plan},
{"type": "error", "text"}.

Claude has three tools: read the current settings, check the server (read-only), and propose
a plan. It has no tool that runs anything: only the page's Run button starts a run, and only for
a plan proposed here, so a run is always one the person saw and clicked.

Two ways to reach Claude (CHAT_BACKEND, default: "api" when ANTHROPIC_API_KEY is set, else "cli"):
- api: the Claude API with real tool calls (needs ANTHROPIC_API_KEY or `ant auth login`).
- cli: the LLM_CLI_COMMAND from .env (e.g. `claude -p`, your Claude Code sign-in; no API key).
  Each turn sends the conversation as one prompt and Claude answers with one JSON action
  (say / check_server / propose_run), which is checked here before anything happens.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import uuid
from dataclasses import dataclass

from grc.chat.lookups import check_server
from grc.chat.runs import RunManager
from grc.config import OVERRIDABLE, ConfigError, Settings, with_overrides
from grc.flows import FLOWS, GROUPS, plan as plan_steps
from grc.llm import LlmError, get_provider

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-opus-5-5"
MAX_TOOL_ROUNDS = 8

SYSTEM = """You help a GRC administrator extend MetricStream forms, infolets and reports. \
Behind you is a tested automation (Python + Playwright) that does the work in the browser.

What the automation does, step by step (names you can put in a plan):
{steps}
Groups: {groups}. "full" is the usual request: form > infolet > report > view report. Each step \
reuses what is already extended and extends what is not. Asking for a step runs its prerequisites too.

How to work:
1. Work out what the person wants: which form, which new fields (label, data type, size), which \
infolet and report. Call get_settings to see the current values from .env; reuse them unless the \
person asks for something else.
2. Call check_server to look at the real server before you propose a run (form extended or not, \
infolet exists and has an Infolet Group, report exists). It is read-only and takes about a minute.
3. Call propose_run with the steps and only the settings that differ from .env. The page shows the \
plan as a card with a Run button. You cannot start a run: the person clicks Run.
4. Tell the person in a few short lines what you found and what the run will change. Point out \
anything that will make the run fail (for example an infolet in no Infolet Group, or a report \
whose data source is a different infolet than the one the run updates).

What the steps do with what already exists (so you can tell the person, not ask them):
- Form: already extended into form_package: reused; fields already on the form are skipped.
- Infolet: infolet_name exists in infolet_package: reused, new columns added to its SQL; missing: \
copied from infolet_source_name. In no Infolet Group: added to infolet_group if that is set, \
otherwise the run stops at the infolet step.
- Report: report_name exists: reused. If its data source is not report_infolet, the run switches \
the Data Source to report_infolet (MetricStream then clears the columns; the run adds them all back \
and sets the friendly labels again). Missing: duplicated from report_source_name.
So a report reading a different infolet is not a problem: mention the switch, don't stop for it.

Data types the form designer offers include Normal Text, Number, Date. A field spec is \
'label|data type|size'. If something essential is missing or ambiguous (which form? which report?), \
ask one short question instead of guessing. Never ask for or mention passwords. Keep replies short \
and plain; no tables of settings, the plan card shows them."""

CLI_PROTOCOL = """You are answering through a command line, so instead of calling tools you answer \
with exactly ONE JSON object and nothing else (no code fences, no text before or after it). \
Do not use any tools of your own and do not read or change files. The three forms:

{"say": "reply or question to the person", "action": "none"}
{"say": "optional short note shown while checking", "action": "check_server", "input": {"form_name": "...", "form_package": "...", "infolet_name": "...", "report_name": "...", "report_package": "..."}}
{"say": "what you found and what the run will change", "action": "propose_run", "input": {"steps": ["full"], "overrides": {"setting": "value"}, "summary": "one or two plain sentences"}}

check_server: give only the keys you need. Its result comes back to you as CHECK RESULT.
propose_run: overrides only for settings that differ from the current ones. After it the person \
sees the plan card with a Run button. A refused plan comes back as PLAN REFUSED with the reason.
"get_settings" is not needed here: the current settings are given below."""

TOOLS = [
    {
        "name": "get_settings",
        "description": "The current run settings from .env (password excluded), the settings a plan may "
                       "change with what each means, and the latest chat run's result if there is one.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "check_server",
        "description": "Read-only look at the MetricStream server: is the form extended into the package, "
                       "does the infolet exist (its package and Infolet Group), does the report exist (its "
                       "columns and labels). Give only what you need. Changes nothing; takes about a minute.",
        "input_schema": {
            "type": "object",
            "properties": {
                "form_name": {"type": "string", "description": "Form title, e.g. Risk"},
                "form_package": {"type": "string", "description": "Extension package, e.g. GRX"},
                "infolet_name": {"type": "string", "description": "Infolet Name (system name)"},
                "report_name": {"type": "string", "description": "Report Name (not title)"},
                "report_package": {"type": "string", "description": "Report package, e.g. GRX"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "propose_run",
        "description": "Show the person a plan card with a Run button. Does not run anything. "
                       "steps: step or group names. overrides: only settings that differ from .env "
                       "(names from get_settings). summary: one or two plain sentences of what will change.",
        "input_schema": {
            "type": "object",
            "properties": {
                "steps": {"type": "array", "items": {"type": "string"}},
                "overrides": {"type": "object", "additionalProperties": {"type": "string"}},
                "summary": {"type": "string"},
            },
            "required": ["steps", "overrides", "summary"],
            "additionalProperties": False,
        },
    },
]


_ACTIONS = ("none", "check_server", "propose_run")


def _parse_action(raw: str) -> tuple[dict | None, str]:
    """(action, "") from a reply holding one JSON object, or (None, what is wrong)."""
    text = raw.strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        return None, "no JSON object in the reply"
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        return None, f"invalid JSON ({exc.msg})"
    if not isinstance(data, dict):
        return None, "the JSON is not an object"
    action = str(data.get("action") or "none")
    if action not in _ACTIONS:
        return None, f"action must be one of {', '.join(_ACTIONS)}"
    payload = data.get("input") or {}
    if not isinstance(payload, dict):
        return None, "input must be an object"
    if action == "propose_run" and not isinstance(payload.get("steps"), list):
        return None, "propose_run needs input.steps as a list"
    say = data.get("say")
    return {"say": say.strip() if isinstance(say, str) else "", "action": action, "input": payload}, ""


class ChatError(Exception):
    """The chat could not reach Claude or got no usable answer."""


@dataclass(frozen=True)
class Plan:
    id: str
    steps: tuple[str, ...]
    overrides: dict[str, str]
    summary: str
    settings: Settings

    def card(self) -> dict:
        s = self.settings
        return {
            "id": self.id,
            "summary": self.summary,
            "steps": list(self.steps),
            "expanded": plan_steps(list(self.steps)),
            "overrides": self.overrides,
            "target": {
                "Form": f"{s.form_name} ({s.form_package}) · section {s.form_section}",
                "New fields": "; ".join(f"{f.label} ({f.data_type}{f', ' + str(f.size) if f.size else ''})"
                                        for f in s.form_fields),
                "Infolet": f"{s.infolet_name} ({s.infolet_package})",
                "Report": f"{s.report_title} · {s.report_name} ({s.report_package})",
                "Report data source": s.report_infolet,
            },
        }


class Chat:
    def __init__(self, base_settings: Settings, runs: RunManager) -> None:
        self._backend = (os.getenv("CHAT_BACKEND", "").strip().lower()
                         or ("api" if os.getenv("ANTHROPIC_API_KEY") else "cli"))
        if self._backend not in ("api", "cli"):
            raise ConfigError(f"CHAT_BACKEND must be api or cli, got {self._backend!r}")
        self._model = os.getenv("CHAT_MODEL", "").strip() or DEFAULT_MODEL
        self._effort = os.getenv("CHAT_EFFORT", "").strip().lower() or "medium"
        if self._backend == "api":
            import anthropic  # imported here so the cli backend needs no SDK

            self._anthropic = anthropic
            self._client = anthropic.Anthropic(timeout=base_settings.llm.timeout_s)
        self._base = base_settings
        self._runs = runs
        self._lock = threading.Lock()
        self._system = SYSTEM.format(
            steps="\n".join(f"- {name}" + (f" (needs {', '.join(step.requires)})" if step.requires else "")
                            for name, step in FLOWS.items()),
            groups=", ".join(f"{name} = {' + '.join(steps)}" for name, steps in GROUPS.items()),
        )
        self.reset()

    @property
    def settings(self) -> Settings:
        return self._base

    @property
    def model(self) -> str:
        if self._backend == "cli":
            return self._base.llm.cli_command or "LLM_CLI_COMMAND not set"
        return self._model

    def reset(self) -> None:
        self._messages: list[dict] = []   # api backend: the Messages API conversation
        self._transcript: list[str] = []  # cli backend: the conversation as text lines
        self._plans: dict[str, Plan] = {}
        self._told_runs: set[str] = set()

    def plan(self, plan_id: str) -> Plan | None:
        return self._plans.get(plan_id)

    def send(self, text: str) -> list[dict]:
        with self._lock:
            start, start_text = len(self._messages), len(self._transcript)
            events: list[dict] = []
            try:
                if self._backend == "cli":
                    self._transcript.append(f"PERSON: {self._with_run_news(text)}")
                    self._cli_loop(events)
                else:
                    self._messages.append({"role": "user", "content": self._with_run_news(text)})
                    self._loop(events)
            except ChatError as exc:
                # Forget the failed turn, so the person can just resend.
                del self._messages[start:]
                del self._transcript[start_text:]
                events.append({"type": "error", "text": str(exc)})
            return events

    # ----- cli backend -----

    def _cli_loop(self, events: list[dict]) -> None:
        try:
            llm = get_provider(self._base.llm)
        except LlmError as exc:
            raise ChatError(f"The chat uses LLM_PROVIDER/LLM_CLI_COMMAND from .env: {exc}") from exc
        for _ in range(MAX_TOOL_ROUNDS):
            answer = self._cli_answer(llm)
            self._transcript.append(f"YOU: {json.dumps(answer)}")
            if answer["say"]:
                events.append({"type": "text", "text": answer["say"]})
            action = answer["action"]
            if action == "none":
                return
            content, is_error = self._run_tool(action, answer["input"], events)
            if action == "check_server":
                self._transcript.append(f"CHECK RESULT: {content}")
            elif is_error:
                self._transcript.append(f"PLAN REFUSED: {content}")
            else:
                self._transcript.append(f"PLAN SHOWN, waiting for the person to click Run: {content}")
                return
        raise ChatError("Claude used too many steps for one reply; try a narrower request.")

    def _cli_answer(self, llm) -> dict:
        """One JSON action from the command-line LLM; asks once more if the reply is not valid."""
        prompt = self._cli_prompt()
        for attempt in range(2):
            try:
                raw = llm.complete(prompt)
            except LlmError as exc:
                raise ChatError(str(exc)) from exc
            answer, problem = _parse_action(raw)
            if answer is not None:
                return answer
            log.info("Chat answer not usable (%s): %s", problem, raw[:500])
            prompt += f"\n\nYOU: {raw.strip()[:2000]}\n\nThat answer was not usable: {problem}. Answer again with one JSON object only."
        # Still no JSON: show what Claude wrote rather than nothing.
        return {"say": raw.strip()[:4000], "action": "none", "input": {}}

    def _cli_prompt(self) -> str:
        return "\n\n".join([
            self._system,
            CLI_PROTOCOL,
            "Current settings (from .env):\n" + json.dumps(self._settings_view(), indent=1),
            "Conversation so far:\n" + "\n\n".join(self._transcript),
            "Your next JSON object:",
        ])

    def _with_run_news(self, text: str) -> str:
        """Tell Claude how the latest run ended, once, with the person's next message."""
        run = self._runs.latest()
        if run is None or run.status == "running" or run.id in self._told_runs:
            return text
        self._told_runs.add(run.id)
        return f"[The run the person started ended: {json.dumps(run.summary())}]\n\n{text}"

    def _loop(self, events: list[dict]) -> None:
        for _ in range(MAX_TOOL_ROUNDS):
            response = self._call()
            self._messages.append({"role": "assistant", "content": response.content})
            events.extend({"type": "text", "text": block.text}
                          for block in response.content if block.type == "text" and block.text.strip())
            if response.stop_reason == "refusal":
                raise ChatError("Claude declined this request.")
            if response.stop_reason == "max_tokens":
                raise ChatError("Claude's reply was cut off; ask again more briefly.")
            if response.stop_reason == "pause_turn":
                continue
            calls = [block for block in response.content if block.type == "tool_use"]
            if not calls:
                return
            results = []
            for call in calls:
                content, is_error = self._run_tool(call.name, call.input, events)
                results.append({"type": "tool_result", "tool_use_id": call.id,
                                "content": content, "is_error": is_error})
            self._messages.append({"role": "user", "content": results})
        raise ChatError("Claude used too many steps for one reply; try a narrower request.")

    def _call(self):
        anthropic = self._anthropic
        try:
            return self._client.beta.messages.create(
                model=self._model,
                max_tokens=16000,
                system=self._system,
                tools=TOOLS,
                messages=self._messages,
                thinking={"type": "adaptive"},
                output_config={"effort": self._effort},
                # If the model declines, the API retries on a fallback model in the same call.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as exc:
            raise ChatError("Claude rejected the credentials: run `ant auth login` or set ANTHROPIC_API_KEY") from exc
        except anthropic.RateLimitError as exc:
            raise ChatError(f"Claude rate limit reached: {exc.message}") from exc
        except anthropic.APIStatusError as exc:
            raise ChatError(f"Claude API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise ChatError(f"Could not reach the Claude API: {exc}") from exc
        except TypeError as exc:  # the SDK found no credentials at all
            if "authentication" not in str(exc):
                raise
            raise ChatError("No Claude credentials on this machine: run `ant auth login` "
                            "(or set ANTHROPIC_API_KEY), then send the message again") from exc

    # ----- tools -----

    def _run_tool(self, name: str, data: dict, events: list[dict]) -> tuple[str, bool]:
        try:
            if name == "get_settings":
                return json.dumps(self._settings_view()), False
            if name == "check_server":
                findings = self._check(data)
                events.append({"type": "check", "findings": findings})
                return json.dumps(findings), False
            if name == "propose_run":
                plan = self._propose(data)
                events.append({"type": "plan", **plan.card()})
                return json.dumps({"shown": True, "plan_id": plan.id, "will_run": plan.card()["expanded"],
                                   "note": "The person starts it with the Run button."}), False
            return f"Unknown tool {name}", True
        except (ConfigError, ValueError) as exc:
            return f"Error: {exc}", True
        except Exception as exc:  # a failed lookup must not end the conversation
            log.exception("Tool %s failed", name)
            return f"Error: {type(exc).__name__}: {exc}", True

    def _settings_view(self) -> dict:
        s = self._base
        current = {key: getattr(s, key) for key in OVERRIDABLE}
        current["form_fields"] = ";".join(
            f"{f.label}|{f.data_type}" + (f"|{f.size}" if f.size else "") for f in s.form_fields)
        current["infolet_fields"] = ";".join(s.infolet_fields)
        view = {
            "server": s.base_url,
            "infolet_package": s.infolet_package,
            "report_package": s.report_package,
            "current": current,
            "changeable": OVERRIDABLE,
        }
        run = self._runs.latest()
        if run is not None:
            view["latest_run"] = {**run.summary(), "last_log_lines": run.lines[-25:]}
        return view

    def _check(self, data: dict) -> dict:
        if self._runs.busy():
            raise ValueError("A run is going; check the server after it finishes")
        text = {key: str(value).strip() for key, value in data.items() if str(value).strip()}
        form = (text["form_name"], text.get("form_package") or self._base.form_package) if "form_name" in text else None
        report = ((text.get("report_package") or self._base.report_package, text["report_name"])
                  if "report_name" in text else None)
        if not (form or report or text.get("infolet_name")):
            raise ValueError("Give at least one of form_name, infolet_name, report_name")
        return check_server(self._base, form=form, infolet=text.get("infolet_name"), report=report)

    def _propose(self, data: dict) -> Plan:
        steps = tuple(str(step).strip() for step in data.get("steps") or [] if str(step).strip())
        unknown = [step for step in steps if step not in FLOWS and step not in GROUPS]
        if not steps or unknown:
            raise ValueError(f"steps must be names from: {', '.join([*GROUPS, *FLOWS])}"
                             + (f" (unknown: {', '.join(unknown)})" if unknown else ""))
        overrides = {str(key): str(value) for key, value in (data.get("overrides") or {}).items()}
        settings = with_overrides(self._base, overrides)
        plan = Plan(uuid.uuid4().hex[:12], steps, overrides, str(data.get("summary") or "").strip(), settings)
        self._plans[plan.id] = plan
        return plan
