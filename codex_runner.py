"""
Shell & Codex CLI runner configured for OpenRouter + DeepSeek.
Streams stdout/stderr live to the web UI.
"""
import asyncio
import os
import shutil
from pathlib import Path
from typing import Any, Callable, Dict, Optional


def ensure_codex_config(api_key: str, model: str = "deepseek/deepseek-chat"):
    """Write ~/.codex/config.toml so Codex CLI uses OpenRouter + DeepSeek seamlessly."""
    codex_dir = Path.home() / ".codex"
    codex_dir.mkdir(parents=True, exist_ok=True)
    cfg = f'''model = "{model}"
model_provider = "openrouter"

[model_providers.openrouter]
name = "OpenRouter"
base_url = "https://openrouter.ai/api/v1"
env_key = "OPENROUTER_API_KEY"
wire_api = "chat"
'''
    (codex_dir / "config.toml").write_text(cfg, encoding="utf-8")


class ConsoleController:
    def __init__(self, on_log: Optional[Callable[[str, str], Any]] = None, cwd: str = "/content"):
        self._on_log = on_log
        self.cwd = cwd if os.path.isdir(cwd) else os.getcwd()

    async def _emit(self, source: str, text: str):
        if self._on_log and text:
            res = self._on_log(source, text)
            if asyncio.iscoroutine(res):
                await res

    async def run_shell(self, command: str, timeout: int = 120, source: str = "shell") -> Dict[str, Any]:
        await self._emit(source, f"$ {command}\n")
        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=self.cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        chunks = []
        try:
            async def read_stream():
                assert proc.stdout is not None
                while True:
                    line = await proc.stdout.readline()
                    if not line:
                        break
                    decoded = line.decode("utf-8", errors="replace")
                    chunks.append(decoded)
                    await self._emit(source, decoded)

            await asyncio.wait_for(read_stream(), timeout=timeout)
            rc = await proc.wait()
        except asyncio.TimeoutError:
            proc.kill()
            await self._emit(source, f"\n[TIMEOUT after {timeout}s]\n")
            return {"exit_code": -1, "output": "".join(chunks)[-8000:], "timeout": True}

        out = "".join(chunks)
        return {"exit_code": rc, "output": out[-8000:], "timeout": False}

    async def run_codex_cli(
        self,
        prompt: str,
        api_key: str,
        model: str = "deepseek/deepseek-chat",
        timeout: int = 240,
        source: str = "codex-cli",
    ) -> Dict[str, Any]:
        """Run OpenAI Codex CLI pointing to OpenRouter + DeepSeek."""
        codex_bin = shutil.which("codex")
        if not codex_bin:
            msg = "[codex-cli] 'codex' binary not found in PATH. Install with: npm install -g @openai/codex\n"
            await self._emit(source, msg)
            return {"exit_code": 127, "output": msg}

        ensure_codex_config(api_key, model)
        env = {
            **os.environ,
            "OPENROUTER_API_KEY": api_key,
            "OPENAI_API_KEY": api_key,
            "OPENAI_BASE_URL": "https://openrouter.ai/api/v1",
            "PYTHONUNBUFFERED": "1",
        }
        await self._emit(source, f"[codex-cli ({model})] >>> {prompt}\n")
        proc = await asyncio.create_subprocess_exec(
            codex_bin,
            "exec",
            "--dangerously-bypass-approvals-and-sandbox",
            "-m",
            model,
            prompt,
            cwd=self.cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=env,
        )
        chunks = []
        try:
            async def read_stream():
                assert proc.stdout is not None
                while True:
                    line = await proc.stdout.readline()
                    if not line:
                        break
                    decoded = line.decode("utf-8", errors="replace")
                    chunks.append(decoded)
                    await self._emit(source, decoded)

            await asyncio.wait_for(read_stream(), timeout=timeout)
            rc = await proc.wait()
        except asyncio.TimeoutError:
            proc.kill()
            await self._emit(source, f"\n[codex-cli TIMEOUT after {timeout}s]\n")
            return {"exit_code": -1, "output": "".join(chunks)[-8000:], "timeout": True}

        return {"exit_code": rc, "output": "".join(chunks)[-8000:], "timeout": False}
