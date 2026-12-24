"""Native tool transport using the OpenAI Chat Completions API."""
from __future__ import annotations

import base64
from dataclasses import asdict, dataclass, field
from pathlib import Path

from openai import APIError, OpenAI


MAX_OUTPUT_TOKENS = 8192


@dataclass
class LLMToolCall:
    id: str
    name: str
    arguments: str

    def to_dict(self):
        return asdict(self)


@dataclass
class LLMResponse:
    content: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_content: str | None = None
    tool_calls: list[LLMToolCall] = field(default_factory=list)


class LLMClient:
    def __init__(self, model: str, api_key: str, base_url: str | None):
        self.model = model
        self.client = OpenAI(api_key=api_key, base_url=base_url, timeout=120, max_retries=2)

    def close(self):
        self.client.close()

    def call(self, messages, *, tools):
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                max_tokens=MAX_OUTPUT_TOKENS,
                extra_body={"chat_template_kwargs": {"thinking": True}},
                tools=tools,
                tool_choice="auto",
                parallel_tool_calls=False,
            )
        except APIError as exc:
            # Provider error bodies can include credentials or page contents.
            status = getattr(exc, "status_code", None)
            hint = {
                401: "Check OPENAI_API_KEY.",
                404: "Check the model name and OPENAI_BASE_URL.",
                429: "Check your quota or try again later.",
            }.get(status, "Check the endpoint and support for vision and native tools.")
            raise RuntimeError(f"Model request failed ({status or type(exc).__name__}). {hint}") from None
        choice = response.choices[0]
        if choice.finish_reason == "length":
            raise RuntimeError("The model output was truncated.")
        message = choice.message
        calls = [
            LLMToolCall(call.id, call.function.name, call.function.arguments)
            for call in message.tool_calls or []
        ]
        return LLMResponse(
            content=message.content or "",
            reasoning_content=(getattr(message, "reasoning_content", None)
                               or getattr(message, "reasoning", None)),
            tool_calls=calls,
            prompt_tokens=getattr(response.usage, "prompt_tokens", 0),
            completion_tokens=getattr(response.usage, "completion_tokens", 0),
        )

    @staticmethod
    def encode_image(image_path: str) -> str:
        encoded = base64.b64encode(Path(image_path).read_bytes()).decode("ascii")
        return f"data:image/png;base64,{encoded}"
