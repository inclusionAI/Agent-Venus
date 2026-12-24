"""Public, single-task interface for Venus Browser."""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from uuid import uuid4


@dataclass(frozen=True)
class Result:
    """Outcome of a single browser session."""

    status: str
    answer: str
    steps: int
    error: str = ""
    output_dir: Path | None = None

    @property
    def success(self) -> bool:
        return self.status == "completed"

    def final_result(self) -> str:
        """Return the final answer, raising on incomplete tasks."""
        if not self.success:
            raise RuntimeError(self.error or self.answer or self.status)
        return self.answer


@dataclass(frozen=True)
class Agent:
    """Run a task in local Chromium or attach to an existing Chrome via cdp_url."""

    task: str
    url: str | None = None
    model: str | None = None
    api_key: str | None = field(default=None, repr=False)
    base_url: str | None = None
    headless: bool = True
    max_steps: int = 15
    output_dir: str | Path | None = None
    allow_code: bool = True
    cdp_url: str | None = field(default=None, repr=False)
    verbose: bool = False
    plan_cpkt_step: int = 500

    def __post_init__(self) -> None:
        if not isinstance(self.task, str) or not self.task.strip():
            raise ValueError("Provide a non-empty task.")
        if type(self.max_steps) is not int or self.max_steps < 1:
            raise ValueError("max_steps must be a positive integer.")
        if type(self.plan_cpkt_step) is not int or self.plan_cpkt_step < 1:
            raise ValueError("plan_cpkt_step must be a positive integer.")
        if type(self.allow_code) is not bool:
            raise ValueError("allow_code must be a boolean.")
        if type(self.verbose) is not bool:
            raise ValueError("verbose must be a boolean.")
        if self.cdp_url is not None:
            try:
                endpoint = urlsplit(self.cdp_url)
                valid = (
                    endpoint.scheme in {"http", "https", "ws", "wss"}
                    and endpoint.hostname and endpoint.port != 0
                    and not any(c.isspace() for c in self.cdp_url)
                )
            except (TypeError, ValueError, AttributeError):
                valid = False
            if not valid:
                raise ValueError("cdp_url must be an HTTP(S) or WebSocket browser endpoint.")
        if self.url is not None:
            parsed = urlsplit(self.url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise ValueError("url must start with http:// or https:// and include a host.")

    def run_sync(self) -> Result:
        """Run synchronously. In a running event loop use await agent.run()."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise RuntimeError("Use await agent.run() inside an event loop.")

        from .agent import BrowserAgent
        from .llm_client import LLMClient

        key = (self.api_key or os.getenv("OPENAI_API_KEY") or "").strip()
        if not key:
            raise ValueError("Set OPENAI_API_KEY or pass api_key= to Agent.")
        model = self.model or os.getenv("BROWSER_VENUS_MODEL") or "agent-venus"
        base_url = self.base_url or os.getenv("OPENAI_BASE_URL")
        if base_url:
            endpoint = urlsplit(base_url)
            if endpoint.scheme not in ("http", "https") or not endpoint.hostname:
                raise ValueError("Set OPENAI_BASE_URL or base_url to an HTTP(S) API base URL.")
        client = LLMClient(model, key, base_url)
        try:
            if self.output_dir is not None:
                root = Path(self.output_dir).expanduser().resolve()
                return BrowserAgent(self, client, root / uuid4().hex).run()
            with TemporaryDirectory(prefix="venus-browser-") as tmp:
                return BrowserAgent(self, client, Path(tmp)).run()
        finally:
            client.close()

    async def run(self) -> Result:
        """Run the synchronous Playwright session on its own worker thread."""
        return await asyncio.to_thread(self.run_sync)


def run(task: str, **options) -> str:
    """Return just the answer. See Agent for the available options."""
    return Agent(task, **options).run_sync().final_result()
