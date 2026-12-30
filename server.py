"""
FastAPI + WebSocket server for Colab Visual Agent Bot.
Serves the live UI, browser frame stream, shell/Codex console, and multi-subagent API.
"""
import asyncio
import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Set

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from browser_ctrl import BrowserController
from codex_runner import ConsoleController
from agents import AgentOrchestrator

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="Colab Visual Agent Bot")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

clients: Set[WebSocket] = set()
console_buffer: List[Dict[str, str]] = []


async def broadcast(payload: Dict[str, Any]):
    dead = []
    msg = json.dumps(payload, ensure_ascii=False)
    for ws in list(clients):
        try:
            await ws.send_text(msg)
        except Exception:
            dead.append(ws)
    for ws in dead:
        clients.discard(ws)


async def on_browser_frame(b64: str, url: str, title: str):
    await broadcast({"type": "browser_frame", "frame": b64, "url": url, "title": title})


async def on_console_log(source: str, text: str):
    entry = {"source": source, "text": text}
    console_buffer.append(entry)
    if len(console_buffer) > 400:
        del console_buffer[:100]
    await broadcast({"type": "console_log", **entry})


browser = BrowserController(on_frame=on_browser_frame)
console = ConsoleController(on_log=on_console_log, cwd=os.environ.get("BOT_WORKDIR", "/content"))
orchestrator = AgentOrchestrator(browser=browser, console=console, on_event=broadcast)

# Pre-load from environment if provided in Colab
if os.environ.get("OPENROUTER_API_KEY"):
    orchestrator.configure(
        os.environ["OPENROUTER_API_KEY"],
        os.environ.get("OPENROUTER_MODEL", "deepseek/deepseek-chat"),
    )


@app.on_event("startup")
async def _startup():
    try:
        await browser.start()
    except Exception as exc:
        await on_console_log("system", f"[browser startup warning] {exc}\n")


@app.on_event("shutdown")
async def _shutdown():
    await browser.stop()


@app.get("/")
async def index():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    clients.add(ws)
    try:
        if not browser.last_frame_b64:
            try:
                await browser.start()
            except Exception as exc:
                await on_console_log("system", f"[browser init] {exc}\n")
        await ws.send_text(
            json.dumps(
                {
                    "type": "init",
                    "model": orchestrator.model,
                    "has_api_key": bool(orchestrator.api_key),
                    "browser": {
                        "frame": browser.last_frame_b64,
                        "url": browser.last_url,
                        "title": browser.last_title,
                    },
                    "subagents": [asdict(s) for s in orchestrator.subagents.values()],
                    "console": console_buffer[-120:],
                },
                ensure_ascii=False,
            )
        )
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
                if msg.get("type") == "browser":
                    act = msg.get("action")
                    if act == "click":
                        asyncio.create_task(browser.click(float(msg["x"]), float(msg["y"])))
                    elif act == "scroll":
                        asyncio.create_task(browser.scroll(int(msg.get("delta_y", 400))))
                    elif act == "type":
                        asyncio.create_task(browser.type_text(msg.get("text", ""), bool(msg.get("press_enter", False))))
                    elif act == "key":
                        asyncio.create_task(browser.press_key(msg.get("key", "")))
                    elif act == "goto":
                        asyncio.create_task(browser.goto(msg.get("url", "")))
                    elif act == "back":
                        asyncio.create_task(browser.go_back())
                    elif act == "forward":
                        asyncio.create_task(browser.go_forward())
                    elif act == "screenshot":
                        asyncio.create_task(browser.screenshot())
            except Exception:
                pass
    except WebSocketDisconnect:
        clients.discard(ws)


class ConfigReq(BaseModel):
    api_key: str = ""
    model: str = "deepseek/deepseek-chat"


@app.post("/api/config")
async def set_config(req: ConfigReq):
    orchestrator.configure(req.api_key, req.model)
    return {"ok": True, "model": orchestrator.model, "has_api_key": bool(orchestrator.api_key)}


class ChatReq(BaseModel):
    message: str


@app.post("/api/chat")
async def send_chat(req: ChatReq):
    if not orchestrator.api_key:
        raise HTTPException(status_code=400, detail="Configura tu OpenRouter API Key primero.")
    asyncio.create_task(orchestrator.run_main_turn(req.message))
    return {"ok": True}


class SubagentReq(BaseModel):
    name: str
    role: str
    task: str


@app.post("/api/subagents")
async def create_subagent(req: SubagentReq):
    if not orchestrator.api_key:
        raise HTTPException(status_code=400, detail="Configura tu OpenRouter API Key primero.")
    rec = await orchestrator.spawn_subagent(req.name, req.role, req.task)
    return {"ok": True, "subagent": asdict(rec)}


@app.post("/api/subagents/{sid}/stop")
async def stop_subagent(sid: str):
    ok = await orchestrator.stop_subagent(sid)
    return {"ok": ok}


class ShellReq(BaseModel):
    command: str
    mode: str = "shell"  # shell | codex


@app.post("/api/console")
async def run_console(req: ShellReq):
    if req.mode == "codex":
        if not orchestrator.api_key:
            raise HTTPException(status_code=400, detail="Configura tu OpenRouter API Key primero.")
        asyncio.create_task(
            console.run_codex_cli(req.command, api_key=orchestrator.api_key, model=orchestrator.model, source="codex-ui")
        )
    else:
        asyncio.create_task(console.run_shell(req.command, source="shell-ui"))
    return {"ok": True}


class BrowserActionReq(BaseModel):
    action: str
    url: str = ""
    x: float = 0
    y: float = 0
    text: str = ""
    key: str = ""
    press_enter: bool = False
    delta_y: int = 500


@app.post("/api/browser")
async def browser_action(req: BrowserActionReq):
    try:
        if req.action == "goto":
            return await browser.goto(req.url)
        if req.action == "click":
            return await browser.click(req.x, req.y)
        if req.action == "type":
            return await browser.type_text(req.text, req.press_enter)
        if req.action == "key":
            return await browser.press_key(req.key)
        if req.action == "scroll":
            return await browser.scroll(req.delta_y)
        if req.action == "back":
            return await browser.go_back()
        if req.action == "forward":
            return await browser.go_forward()
        if req.action == "screenshot":
            return await browser.screenshot()
        raise HTTPException(status_code=400, detail=f"Unknown browser action: {req.action}")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
