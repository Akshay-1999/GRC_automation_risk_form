"""The chat's web app, on this machine only.

    python -m grc.chat        # then open http://127.0.0.1:8000

Endpoints (the page in static/index.html uses them):
    GET  /api/state            server, user, model, latest run
    POST /api/chat {message}   one chat turn -> {"events": [...]}
    POST /api/new              new conversation; reloads .env
    POST /api/run {plan_id}    starts a plan the chat proposed (the Run button)
    GET  /api/runs/{id}?since=N    run status and log lines from N on
    GET  /runs/<folder>/...    run evidence (report.html, screenshots, run.log)
POSTs need the header X-GRC-Chat: 1, which a page from another site cannot send without the
browser asking first (and this app never says yes), so only this page can start a run.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from grc.chat.agent import Chat
from grc.chat.runs import RunBusyError, RunManager
from grc.config import load_settings

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"


class ChatIn(BaseModel):
    message: str


class RunIn(BaseModel):
    plan_id: str


def create_app() -> FastAPI:
    settings = load_settings()
    runs = RunManager()
    state = {"chat": Chat(settings, runs)}
    runs_dir = settings.artifacts_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)

    app = FastAPI(title="GRC automation chat", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def only_this_page(request: Request, call_next):
        if request.method == "POST" and request.headers.get("x-grc-chat") != "1":
            return JSONResponse({"detail": "Use the chat page"}, status_code=403)
        return await call_next(request)

    app.mount("/runs", StaticFiles(directory=runs_dir), name="runs")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/api/state")
    def api_state() -> dict:
        chat: Chat = state["chat"]
        latest = runs.latest()
        return {
            "server": chat.settings.base_url,
            "user": chat.settings.username,
            "model": chat.model,
            "busy": runs.busy(),
            "latest_run": latest.summary() if latest else None,
        }

    @app.post("/api/chat")
    def api_chat(body: ChatIn) -> dict:  # sync: runs in a worker thread (lookups use the browser)
        message = body.message.strip()
        if not message:
            raise HTTPException(status_code=400, detail="Empty message")
        return {"events": state["chat"].send(message)}

    @app.post("/api/new")
    def api_new() -> dict:
        state["chat"] = Chat(load_settings(), runs)
        return {"ok": True}

    @app.post("/api/run")
    def api_run(body: RunIn) -> dict:
        plan = state["chat"].plan(body.plan_id)
        if plan is None:
            raise HTTPException(status_code=404, detail="No such plan in this conversation")
        try:
            run = runs.start(list(plan.steps), plan.overrides, plan.settings)
        except RunBusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        log.info("Run %s started from plan %s: %s %s", run.id, plan.id, plan.steps, plan.overrides)
        return run.summary()

    @app.get("/api/runs/{run_id}")
    def api_run_status(run_id: str, since: int = 0) -> dict:
        run = runs.runs.get(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="No such run")
        lines = run.lines[since:]
        return {**run.summary(), "lines": lines, "next": since + len(lines)}

    return app
