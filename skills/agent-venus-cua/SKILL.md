---
name: agent-venus-cua
description: Set up or troubleshoot Agent-Venus 35BA3B or 125BA6B for screenshot-based computer use (CUA). Check vLLM parsers, Venus desktop tool calls and coordinate mapping with a synthetic image. 适用于部署 Agent-Venus 桌面操作、检查工具协议及 macOS 坐标映射。
---

# Agent-Venus for Computer Use

**The serving parser decodes tool calls. The 19 Venus functions define desktop actions.** Keep the correct parser even if its name contains Qwen. Send the Venus desktop tools on every GUI request. A generic single `computer` tool changes the action space.

## 1. Choose the endpoint

Use an existing OpenAI-compatible endpoint when available. Match the model ID advertised by `GET /v1/models`. For a new vLLM deployment, check GPU memory and follow the [upstream launch commands](https://github.com/inclusionAI/Agent-Venus#quick-start). Enable `--enable-auto-tool-choice`.

| Weights | --tool-call-parser | --reasoning-parser |
|---|---|---|
| inclusionAI/Agent-Venus-35BA3B | qwen4 | qwen4 |
| inclusionAI/Agent-Venus-125BA6B | qwen3_coder | qwen3 |

For example, on a suitable single GPU with vLLM installed, review the model repository's Python code before using the following 35B command. Adjust context length for available memory. For 125B, use the multi-GPU recipe linked above.

```sh
vllm serve inclusionAI/Agent-Venus-35BA3B --host 127.0.0.1 --port 8000 \
    --trust-remote-code --tensor-parallel-size 1 --max-model-len 262144 \
    --enable-prefix-caching --enable-auto-tool-choice \
    --tool-call-parser qwen4 --reasoning-parser qwen4
```

## 2. Test one turn

Run from this skill directory with Python 3.9+. No desktop client, GUI permissions or Python packages are needed for the probe.

```sh
python3 scripts/check.py
# With an authorized server, change the model ID if needed
python3 scripts/check.py --base-url http://127.0.0.1:8000/v1 --model inclusionAI/Agent-Venus-35BA3B
```

The default run is offline. The second command sends one generated PNG, a fixed task, the public prompt and tools. Set `VENUS_API_KEY` only for an endpoint you trust. Unset it before testing a different endpoint. It never takes a screenshot or executes a click. A live PASS checks that the first structured Click lands on the blue button. It cannot verify OS execution or the other 18 tools.

## 3. Preview a desktop turn

Run `python3 scripts/macos_click.py` from this directory. The default preview uses simulated replies and two synthetic images. It checks the path from a normalized Click to a tool result, a fresh image and Finished. Only use the [live macOS demo](references/macos.md#click-demo) when the user explicitly authorizes the test-window click and the endpoint. A request for offline validation alone does not authorize live mode.

## 4. Integrate

Use `request_body()` in [check.py](scripts/check.py) as the first-turn example. Replace the synthetic task and image only in an authorized environment. Its short, non-streaming, thinking-off settings make the probe easy to inspect. [Benchmark settings](https://github.com/inclusionAI/Agent-Venus/blob/main/codebook/osworld-verified/settings.json) differ.

- Send the 19 function definitions in the request’s `tools` field. Preserve the assistant's complete `tool_calls` in history. Decode each function's JSON arguments and validate them against the corresponding schema before executing. For streaming, assemble fragments by call index first.
- Execute known actions in order. Send a matching `role=tool` result with each `tool_call_id`, including failures or skipped calls. Supply a fresh authorized screenshot for the next decision. Keep prior actions and replies. Stop for `CallUser` or `Finished`.
- For input semantics and a macOS prompt overlay, see [Desktop mapping](references/macos.md). For a two-turn example, follow the [macOS click demo](references/macos.md#click-demo). It handles one test button only. Other applications need their own executor.

Report offline validation, server output and desktop execution separately. Text-only output usually warrants inspecting the chat template and parser first. A correct Click on the wrong real-world target warrants checking screenshot bounds and display scaling.

The included [system prompt](assets/system.txt) and [tools](assets/tools.json) are unchanged snapshots of [the OSWorld-Verified configuration](https://github.com/inclusionAI/Agent-Venus/tree/main/codebook/osworld-verified). Use a dummy value for the benchmark password placeholder. Never include a real credential in the prompt.
