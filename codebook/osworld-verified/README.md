# OSWorld-Verified · Venus desktop agent

[System prompt](system.txt) · [19 tool definitions](tools.json) · [Run settings](settings.json) · [Benchmark index](../README.md)

[Agent-Venus CUA Skill](../../skills/agent-venus-cua/SKILL.md) · [macOS action mapping](../../skills/agent-venus-cua/references/macos.md)

<details>
<summary>First-turn request example · 首轮请求示例</summary>

```python
import base64
import json
from pathlib import Path

root = Path("codebook/osworld-verified")

def first_turn(task, vm_password, screenshot_png):
    cfg = json.loads((root / "settings.json").read_text(encoding="utf-8"))
    system = (root / "system.txt").read_text(encoding="utf-8").format(
        user_task=task, sudo_password=vm_password
    )
    image = base64.b64encode(screenshot_png).decode("ascii")
    return {
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": [
                {"type": "text", "text": "Current Screenshot:\n"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image}},
            ]},
        ],
        "tools": json.loads((root / "tools.json").read_text(encoding="utf-8")),
        "temperature": cfg["temperature"],
        "top_p": cfg["top_p"],
        "max_tokens": cfg["max_tokens"],
        "stream": cfg["enable_streaming"],
        "chat_template_kwargs": {"enable_thinking": cfg["enable_thinking"]},
    }
```

</details>
