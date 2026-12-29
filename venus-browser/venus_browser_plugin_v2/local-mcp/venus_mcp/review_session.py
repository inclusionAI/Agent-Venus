"""Run the dev learning pipeline on an explicitly selected, text-only conversation prefix."""
import asyncio
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

from .skill_evidence import clean
from .skill_learning import learn_from_trajectory, REVIEW_MAX_TOKENS


class ReviewClient:
    def __init__(self, peer, loop):
        self.peer, self.loop = peer, loop

    def call(self, messages, **kwargs):
        future = asyncio.run_coroutine_threadsafe(self.peer.reverse(
            "venus/review_model", {"messages": messages, "maxTokens": REVIEW_MAX_TOKENS}), self.loop)
        response = future.result()
        usage = response.get("usage") or {}
        return SimpleNamespace(content=response["content"], tool_calls=response.get("tool_calls"),
                               prompt_tokens=usage.get("prompt_tokens") or 0,
                               completion_tokens=usage.get("completion_tokens") or 0,
                               prompt_cache_hit_tokens=usage.get("prompt_cache_hit_tokens"),
                               prompt_cache_miss_tokens=usage.get("prompt_cache_miss_tokens"),
                               prompt_tokens_details=usage.get("prompt_tokens_details"))


def learn(data, store, client):
    with tempfile.TemporaryDirectory(prefix="venus-review-") as folder:
        path = Path(folder)
        (path / "events.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n"
                                                  for e in data["events"]), encoding="utf-8")
        (path / "task_state.json").write_text(json.dumps({**data["state"], "review_attempt": data.get("attempt")}), encoding="utf-8")
        config = SimpleNamespace(model=data["model"], max_retries=1, reasoning_effort="medium")
        report = learn_from_trajectory(path, store, config, max_rounds=32, client=client)
        parts = report["extraction"]["parts"]
        pending = [item["summary"] for part in parts for item in part.get("pending_teachings", [])]
        details = [f"待验证 · {summary}" for summary in dict.fromkeys(pending)]
        for part in parts:
            if part.get("error"):
                details.append(f"待重试 · {part['error'][:300]}")
            else:
                details.append(f"提取 {part['drafted']} 条，审核保留 {part['lessons']} 条。{part['summary']}")
                details.extend(f"已操作，结果待核验 · {title}" for title in part["practiced"])
        for site, result in report["reviews"].items():
            if result.get("merge_summary"):
                details.append(f"{site} · {str(result['merge_summary'])[:400]}")
        return {"status": report["status"], "experiences": report["experience_count"],
                "drafted": sum(part.get("drafted", 0) for part in parts),
                "audited": sum(part.get("lessons", 0) for part in parts),
                "unverified": len(set(pending)), "details": clean(details),
                "sites": {key: value["status"] for key, value in report["reviews"].items()},
                "pending": len(report["pending_review"]), "path": report["review_dir"]}
