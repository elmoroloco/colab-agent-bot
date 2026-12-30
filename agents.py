"""
Multi-Subagent Orchestrator using OpenRouter (DeepSeek) + Codex CLI + Browser + Shell.
"""
import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any, Callable, Dict, List, Optional
from openai import AsyncOpenAI

from browser_ctrl import BrowserController
from codex_runner import ConsoleController


TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": "Execute a bash command in the Google Colab terminal.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to execute"}
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_codex",
            "description": "Run Codex CLI (configured with OpenRouter/DeepSeek) to write, edit, debug, or automate code in the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "Task prompt for Codex CLI"}
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_goto",
            "description": "Navigate the visual Chromium browser to a URL.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_click",
            "description": "Click at (x, y) coordinates in the 1280x720 browser viewport.",
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {"type": "number"},
                    "y": {"type": "number"},
                },
                "required": ["x", "y"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_click_selector",
            "description": "Click an element by CSS selector in the browser.",
            "parameters": {
                "type": "object",
                "properties": {"selector": {"type": "string"}},
                "required": ["selector"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_type",
            "description": "Type text into the currently focused element in the browser.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "press_enter": {"type": "boolean", "default": False},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_scroll",
            "description": "Scroll the browser vertically (positive = down, negative = up).",
            "parameters": {
                "type": "object",
                "properties": {"delta_y": {"type": "integer", "default": 500}},
                "required": ["delta_y"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_read",
            "description": "Read visible text, links, and form controls from the current browser page.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "spawn_subagent",
            "description": "Spawn a parallel autonomous subagent with a specific role and task.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Short unique name, e.g. 'researcher-1'"},
                    "role": {"type": "string", "description": "Role description, e.g. 'Browser Researcher' or 'Codex Engineer'"},
                    "task": {"type": "string", "description": "Detailed task instructions for the subagent"},
                },
                "required": ["name", "role", "task"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_subagents",
            "description": "Check the status and results of all spawned subagents.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

SUBAGENT_TOOLS = [t for t in TOOLS_SCHEMA if t["function"]["name"] not in ("spawn_subagent", "list_subagents")]


@dataclass
class SubagentRecord:
    id: str
    name: str
    role: str
    task: str
    status: str = "running"  # running | done | error | stopped
    created_at: float = field(default_factory=time.time)
    result: str = ""
    steps: List[str] = field(default_factory=list)


class AgentOrchestrator:
    def __init__(
        self,
        browser: BrowserController,
        console: ConsoleController,
        on_event: Optional[Callable[[Dict[str, Any]], Any]] = None,
    ):
        self.browser = browser
        self.console = console
        self._on_event = on_event
        self.api_key: str = ""
        self.model: str = "deepseek/deepseek-chat"
        self.subagents: Dict[str, SubagentRecord] = {}
        self._subagent_tasks: Dict[str, asyncio.Task] = {}
        self.chat_history: List[Dict[str, Any]] = []

    def configure(self, api_key: str, model: str):
        if api_key:
            self.api_key = api_key.strip()
        if model:
            self.model = model.strip()

    async def _emit(self, event: Dict[str, Any]):
        if self._on_event:
            res = self._on_event(event)
            if asyncio.iscoroutine(res):
                await res

    def _client(self) -> AsyncOpenAI:
        if not self.api_key:
            raise ValueError("OpenRouter API key is not set. Configure it in the top bar.")
        return AsyncOpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=self.api_key,
            default_headers={
                "HTTP-Referer": "https://colab.research.google.com",
                "X-Title": "Colab Visual Agent Bot",
            },
        )

    async def _exec_tool(self, name: str, args: Dict[str, Any], source: str) -> str:
        try:
            if name == "run_shell":
                res = await self.console.run_shell(args["command"], source=source)
                return json.dumps(res, ensure_ascii=False)
            if name == "run_codex":
                res = await self.console.run_codex_cli(
                    args["prompt"], api_key=self.api_key, model=self.model, source=source
                )
                return json.dumps(res, ensure_ascii=False)
            if name == "browser_goto":
                res = await self.browser.goto(args["url"])
                return json.dumps(res, ensure_ascii=False)
            if name == "browser_click":
                res = await self.browser.click(float(args["x"]), float(args["y"]))
                return json.dumps(res, ensure_ascii=False)
            if name == "browser_click_selector":
                res = await self.browser.click_selector(args["selector"])
                return json.dumps(res, ensure_ascii=False)
            if name == "browser_type":
                res = await self.browser.type_text(args["text"], bool(args.get("press_enter", False)))
                return json.dumps(res, ensure_ascii=False)
            if name == "browser_scroll":
                res = await self.browser.scroll(int(args.get("delta_y", 500)))
                return json.dumps(res, ensure_ascii=False)
            if name == "browser_read":
                res = await self.browser.get_dom_summary()
                return json.dumps(res, ensure_ascii=False)
            if name == "spawn_subagent":
                rec = await self.spawn_subagent(args["name"], args["role"], args["task"])
                return json.dumps({"spawned": asdict(rec)}, ensure_ascii=False)
            if name == "list_subagents":
                return json.dumps(
                    [asdict(r) for r in self.subagents.values()],
                    ensure_ascii=False,
                )
            return json.dumps({"error": f"Unknown tool: {name}"})
        except Exception as exc:
            return json.dumps({"error": str(exc)})

    async def spawn_subagent(self, name: str, role: str, task: str) -> SubagentRecord:
        sid = str(uuid.uuid4())[:8]
        rec = SubagentRecord(id=sid, name=name, role=role, task=task, status="running")
        self.subagents[sid] = rec
        await self._emit({"type": "subagent_update", "subagent": asdict(rec)})

        async def _runner():
            try:
                client = self._client()
                messages: List[Dict[str, Any]] = [
                    {
                        "role": "system",
                        "content": (
                            f"You are subagent '{name}' ({role}) running inside Google Colab. "
                            "You have real control over the shell, Codex CLI, and visual Chromium browser. "
                            "Complete your assigned task concisely and report your final findings."
                        ),
                    },
                    {"role": "user", "content": task},
                ]
                for _ in range(10):
                    resp = await client.chat.completions.create(
                        model=self.model,
                        messages=messages,
                        tools=SUBAGENT_TOOLS,
                        tool_choice="auto",
                    )
                    msg = resp.choices[0].message
                    if msg.tool_calls:
                        messages.append(msg.model_dump())
                        for tc in msg.tool_calls:
                            fn = tc.function.name
                            fargs = json.loads(tc.function.arguments or "{}")
                            step_txt = f"{fn}({json.dumps(fargs, ensure_ascii=False)[:120]})"
                            rec.steps.append(step_txt)
                            await self._emit({"type": "subagent_update", "subagent": asdict(rec)})
                            out = await self._exec_tool(fn, fargs, source=f"sub:{name}")
                            messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc.id,
                                    "content": out[:6000],
                                }
                            )
                    else:
                        rec.result = msg.content or "(done)"
                        rec.status = "done"
                        await self._emit({"type": "subagent_update", "subagent": asdict(rec)})
                        return
                rec.result = "Reached max steps."
                rec.status = "done"
                await self._emit({"type": "subagent_update", "subagent": asdict(rec)})
            except asyncio.CancelledError:
                rec.status = "stopped"
                rec.result = "Stopped by user."
                await self._emit({"type": "subagent_update", "subagent": asdict(rec)})
            except Exception as exc:
                rec.status = "error"
                rec.result = f"Error: {exc}"
                await self._emit({"type": "subagent_update", "subagent": asdict(rec)})

        self._subagent_tasks[sid] = asyncio.create_task(_runner())
        return rec

    async def stop_subagent(self, sid: str) -> bool:
        task = self._subagent_tasks.get(sid)
        if task and not task.done():
            task.cancel()
            return True
        return False

    async def run_main_turn(self, user_prompt: str) -> str:
        await self._emit({"type": "chat", "role": "user", "content": user_prompt})
        client = self._client()
        if not self.chat_history:
            self.chat_history.append(
                {
                    "role": "system",
                    "content": (
                        "You are Grok-style Visual Autonomous Agent running inside Google Colab. "
                        "You have real control over a live Chromium browser, a Linux bash console, "
                        "Codex CLI (powered by OpenRouter/DeepSeek), and you can spawn parallel subagents "
                        "with spawn_subagent whenever a task benefits from parallel work. "
                        "Be proactive, concise, and report real outputs."
                    ),
                }
            )
        self.chat_history.append({"role": "user", "content": user_prompt})

        try:
            for _ in range(12):
                resp = await client.chat.completions.create(
                    model=self.model,
                    messages=self.chat_history,
                    tools=TOOLS_SCHEMA,
                    tool_choice="auto",
                )
                msg = resp.choices[0].message
                if msg.tool_calls:
                    self.chat_history.append(msg.model_dump())
                    for tc in msg.tool_calls:
                        fn = tc.function.name
                        fargs = json.loads(tc.function.arguments or "{}")
                        await self._emit(
                            {
                                "type": "tool_call",
                                "agent": "main",
                                "tool": fn,
                                "args": fargs,
                            }
                        )
                        out = await self._exec_tool(fn, fargs, source="main")
                        self.chat_history.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": out[:8000],
                            }
                        )
                else:
                    text = msg.content or ""
                    self.chat_history.append({"role": "assistant", "content": text})
                    await self._emit({"type": "chat", "role": "assistant", "content": text})
                    return text

            fallback = "Reached maximum reasoning steps for this turn."
            await self._emit({"type": "chat", "role": "assistant", "content": fallback})
            return fallback
        except Exception as exc:
            err_msg = f"Error de OpenRouter ({self.model}): {exc}\nPrueba otro modelo (ej: deepseek/deepseek-chat o openrouter/free)."
            await self._emit({"type": "chat", "role": "assistant", "content": err_msg})
            return err_msg
