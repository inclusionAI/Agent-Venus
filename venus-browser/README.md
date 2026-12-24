# Venus Browser

English · [简体中文](README.zh-CN.md)

Venus Browser is the [Agent-Venus](../README.md) harness for browser tasks. It sends page snapshots and screenshots to the model and executes its tool calls through Playwright. Run tasks from Python or the command line.

**Chrome extension** · [Venus Browser Agent](./venus_browser_plugin_v2/README_EN.md) lets you give tasks directly in Chrome’s side panel. It can interact with web pages and use a local MCP service to run Python and save files on your computer.

| Choose a browser | How it starts | What happens when the task ends |
| --- | --- | --- |
| [Local Chromium](#local-chromium) | A fresh, headless browser for each task | The browser closes and the temporary session is discarded. |
| [Existing Chrome via CDP](#existing-chrome-via-cdp) | Connect to a Chrome profile you started and signed in to | The agent disconnects. Chrome and any remaining tabs stay open. |

## How browser tasks run

- **Page observations** · DOM snapshots expose text and controls. Screenshots show their position and visual layout. The model chooses the observation it needs at each step.
- **Batched tool calls** · One model response can enter a query, click Search and read the resulting page snapshot in sequence. Unless the agent finishes or asks the user for help, each batch ends with an observation for the next decision.
- **Plan trees** · The model uses `create_plan` to break a goal into executable leaf tasks and `update_plan` to record each node’s status, result and evidence. Each evidence entry includes a reference and a summary so the agent can revisit completed steps.
- **Code execution controls** · Python and shell execution are on by default. Use `--no-allow-code` or `allow_code=False` to disable both. Playwright code has an execution time limit but retains the current user’s system permissions. Read [Privacy and permissions](#privacy-and-permissions) before enabling it.

## Install and configure the model

Use Python 3.10 or newer. Run `python -m pip install -e .` from the `venus-browser` directory. In the terminal where you will run the agent, replace the placeholders with your Agent Venus API key and base URL. The default model is `agent-venus`.

**macOS / Linux**

```bash
export OPENAI_API_KEY="your-key"
export OPENAI_BASE_URL="your deployed Agent Venus API URL"
export BROWSER_VENUS_MODEL="agent-venus"
```

**Windows PowerShell**

```powershell
$env:OPENAI_API_KEY = "your-key"
$env:OPENAI_BASE_URL = "your deployed Agent Venus API URL"
$env:BROWSER_VENUS_MODEL = "agent-venus"
```

Set `OPENAI_BASE_URL` to the model provider's API base URL without appending `/chat/completions`. Local Chromium and CDP use the same settings. The endpoint must support image input, native tools with `tool_choice="auto"`, and `chat_template_kwargs.thinking=true`. The request reserves 8,192 output tokens. The bundled Qwen3.8 tokenizer estimates context size offline. Python arguments `api_key`, `base_url` and `model` override the environment.

## Local Chromium

Install Playwright's Chromium once, then try a simple task. Add `--headed` to watch the browser.

```bash
python -m playwright install chromium
venus-browser "What is the main heading?" --url https://example.com --headed
```

```python
from venus_browser import run

print(run("What is the main heading?", url="https://example.com", headless=False))
```

Omit `url` to start on a blank tab. You can include a destination in the task itself.

## Existing Chrome via CDP

Use the Chrome DevTools Protocol (CDP) to reuse a signed-in browser session. You can skip the Playwright browser download for this mode. Site restrictions and verification challenges can still apply.

### 1. Start Chrome with a dedicated profile

In a separate terminal, run the command for your system. Adjust the executable path if needed. [Chrome 136 and newer require a separate data directory for remote debugging](https://developer.chrome.com/blog/remote-debugging-port). Keep the debugging port on loopback. Anyone with access to the port can control this browser.

**macOS**

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --remote-debugging-address=127.0.0.1 \
  --remote-debugging-port=9222 \
  --user-data-dir="$HOME/.browser-venus/chrome"
```

**Linux**

```bash
google-chrome \
  --remote-debugging-address=127.0.0.1 \
  --remote-debugging-port=9222 \
  --user-data-dir="$HOME/.browser-venus/chrome"
```

**Windows PowerShell**

```powershell
& "$env:ProgramFiles\Google\Chrome\Application\chrome.exe" --remote-debugging-address=127.0.0.1 --remote-debugging-port=9222 "--user-data-dir=$env:LOCALAPPDATA\BrowserVenus\Chrome"
```

Keep this Chrome window open. Sign in to the site manually in this window if needed. Reuse the same directory on subsequent launches to keep profile data. Close only windows using that dedicated directory before relaunching Chrome with different flags.

### 2. Check the connection

Open [http://127.0.0.1:9222/json/version](http://127.0.0.1:9222/json/version) in another browser or run the following command in a second terminal. In PowerShell use `curl.exe`.

```bash
curl http://127.0.0.1:9222/json/version
```

Look for `webSocketDebuggerUrl` in the JSON response. Pass the HTTP base address below or the full browser WebSocket URL from that field. Use `/json/version` only for diagnostics. If the connection fails, check that Chrome is running with the dedicated profile and that the port matches. Change 9222 in both commands if the port is busy.

### 3. Run a task

```bash
venus-browser "What is the main heading?" --cdp-url http://127.0.0.1:9222 --url https://example.com
```

```python
from venus_browser import Agent

agent = Agent(
    "What is the main heading?",
    cdp_url="http://127.0.0.1:9222",
    url="https://example.com",
)
result = agent.run_sync()
print(result.status, result.answer or result.error)
```

- `cdp_url` selects the browser. `url` opens a new tab in its default context, sharing the profile's login state.
- Without `url`, the agent uses the last HTTP(S) tab in Playwright's list, which may differ from the focused tab. It opens a blank tab if none qualify. For example, try `venus-browser "Summarize this page" --cdp-url http://127.0.0.1:9222`.
- Chrome controls window visibility in CDP mode. Use `--headed` only for local launches. A failed CDP connection returns an error without starting a replacement browser.
- The agent can see tab titles and URLs and may interact with other tabs during the task. Keep unrelated tabs and sensitive accounts out of this profile.

## Watch each turn

```bash
venus-browser "What is the main heading?" --url https://example.com -v
```

Use `-v` or `--verbose` with either browser mode. Each step shows the model's reply, tool calls, and a preview of each result or error (up to 800 characters). A model may return only tool calls. Python callers can pass `verbose=True` to `Agent` or `run`.

Verbose output shows startup and navigation, browser observation, context preparation, model requests and individual tool durations. `Model request` includes network time, retries and generation.

The first request contains the system policy and task text. The initial screenshot stays in the local trace. The model can request screenshots with `screenshot`. GUI tools use raw screenshot pixels.

The policy requests a plan on the first turn and one `<conclusion>` per turn. The agent refreshes the current plan after compaction and at the configured interval (default 500 turns). Set `--plan-cpkt-step 1` or `plan_cpkt_step=1` to include it on every eligible turn. Regular actions have no fixed delay. The automatic `snapshot` after actions returns page text, so dynamic content may still be loading.

Progress goes to stderr. Append `> answer.txt` to save just the final answer while watching the steps in your terminal. The trace can include page content and tool arguments. Review it before sharing.

## Results and files

`run(...)` returns the answer. For status and step count, call `agent.run_sync()` or `await agent.run()` in async code. The same browser options work with both APIs.

| Status | Meaning |
| --- | --- |
| `completed` | Read `result.answer`. |
| `waiting_user` | Read the question in `result.answer`. |
| `failed` | Read `result.error`. |

`run(...)` and `result.final_result()` raise `RuntimeError` for incomplete tasks. Invalid input or a missing API key raises `ValueError` before browser startup.

The default limit is 15 model turns. Use `--max-steps 8` or `max_steps=8` to change it. Set `--output-dir results` or `output_dir="results"` to save each run under a unique subdirectory with `result.json`, `events.jsonl`, `task_state.json`, the initial image in `trajectory/screenshot0.png`, requested screenshots in `workspace/observations/` and downloads in `workspace/`. Otherwise the agent's files are temporary. Run `python -m venus_browser --help` for all options.

## Privacy and permissions

The model provider receives the task, browser observations and tool results. Usage may incur charges. Use only authorized sites and data. Actions can change real accounts. Protect saved traces, which can include private text and screenshots.

By default the model can execute Python and shell commands with your operating system permissions, including access to files, environment variables and the network. Use an isolated, disposable environment or disable these tools with `allow_code=False` or `--no-allow-code`. Shell commands need Bash. Optional document previews use Poppler, LibreOffice and Tesseract.
