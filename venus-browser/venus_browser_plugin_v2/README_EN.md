# Venus Browser Agent v2.0.0

[简体中文](./README.md) | **English**

Enter a task in Chrome’s side panel. Venus can interact with web pages, run commands and Python code through a local MCP service, and save files on your computer.

**Demo · LeetCode 76, Minimum Window Substring**

Venus writes Python code in the browser, runs the examples, and submits the solution. All 268 test cases pass.

[![Venus writes, tests, and submits a Python solution in the LeetCode editor](./docs/leetcode-demo.gif)](./docs/leetcode-demo.gif)

**Demo · Writing a company due diligence report**

Venus searches public records and news coverage about 铁马量子, reviews changes to the company’s registration, and generates a due diligence report in Word and PDF formats.

[![Venus researches a company and generates Word and PDF reports. The demo shows the cover and sample pages in Word.](./docs/due-diligence-demo.gif)](./docs/due-diligence-demo.gif)

**Install MCP once.** The installer starts it in the background, and it starts automatically each time you sign in to your computer. You can close the installer and use the extension directly in Chrome.

- New to Venus? Start with [First-time setup](#first-time-setup).
- Already installed? [Manage the background service](#manage-the-background-service) to start MCP, find your connection token, or fix a connection problem.

## First-time setup

### 1. Install and start MCP

Use Chrome 125 or later. Download `venus-browser-agent-2.0.0.zip` and extract the entire archive. The installer needs an internet connection and sets up Python for you. It uses mirrors in China by default. You can also run the installer from the root of a source checkout.

**Windows** — Open the extracted folder in File Explorer. Type `powershell` in the address bar and press Enter. Keep the folder contents together and run the following command.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

Use the same command with an offline release. The installer detects the adjacent `offline` folder and verifies the bundled Python, uv and packages before installing them.

**macOS and Linux** — Open a terminal in the folder containing `install.sh`. On macOS, type `cd` followed by a space, drag the extracted folder into Terminal, and press Return. Then run this command.

```sh
sh install.sh
```

The extension handles PDF, DOCX and PPTX locally. **Default installation skips Homebrew, APT, Poppler, LibreOffice, Tesseract and OCR language packs.** Python and package downloads still require a reachable source unless already available locally.

On macOS or Linux, `VENUS_DOCUMENT_TOOLS=auto sh install.sh` optionally installs Poppler. Use `VENUS_DOCUMENT_TOOLS=required sh install.sh` to also require LibreOffice, Tesseract and English and Simplified Chinese OCR data. Both options can invoke Homebrew or APT and require network access and administrator privileges. The Windows script skips system document tools.

Wait for **“Venus MCP is running in the background. You can close this terminal.”** Keep the window open long enough to copy the following details.

| Installer output | What to do with it |
| --- | --- |
| `Extension` | Select this folder when you load the extension in Chrome. |
| `Local service URL / 本地服务地址` | Copy the entire `ws://127.0.0.1:<port>/mcp` address, including the actual port shown. |
| `Connection token / 本地服务连接密钥` | Copy just the token into the matching field. Keep it private and hide it in screenshots. |

### 2. Load the extension in Chrome

1. Open `chrome://extensions` and enable **Developer mode** in the top right.
2. Click **Load unpacked** and select the `Extension` folder printed by the installer. The table shows the default locations.

| System | How to find the folder |
| --- | --- |
| Windows | Paste `%LOCALAPPDATA%\VenusMcp\extension` into the folder picker’s address bar and press Enter. |
| macOS | In the folder picker, press `⌘ + Shift + G`, paste `~/.local/share/venus-mcp/extension`, and press Return. |
| Linux | In the folder picker, press `Ctrl + L` and enter `~/.local/share/venus-mcp/extension`. |

### 3. Connect the model and local service

Open a regular web page, click **Venus Browser Agent** in Chrome’s Extensions menu, then click the gear in the top right of the side panel. The extension uses Chinese labels. The steps below include the labels you’ll see on screen.

1. The default model is `Agent-Venus-35BA3B`, with the literal API key `EMPTY` and the URL `https://venusapi.alipay.com/router/agent-venus-35ba3b/v1/chat/completions`. Replace all three fields if using a different provider. Check the context window, output budget, and headroom against your model’s limits. Click **测试连接** (Test connection) to check the model. The default step limit is 200 and the default temperature is 1.0. Updates preserve your saved values.
2. The local service URL starts blank. Paste the installer’s URL into **本地服务地址** (Local service URL) and its token into **本地服务连接密钥** (Connection token). The model API key and the local MCP token go in separate fields.
3. Click **测试本地服务** (Test local service). When **本地服务连接成功** (Connected to local service) and a task folder path appear, click **保存设置** (Save settings). You can now close the installer.

### 4. Run your first task

Open the side panel on the page you want to work with. Enter the following task, click **运行任务** (Run task), and keep the panel open while Venus works.

> Save the current page’s title, URL, and a three-point summary in page-summary.md.

When Venus finishes, click **打开所在文件夹** (Show in folder) on the file card. By default, task folders are under `VenusWorkspace` in your home directory. If you leave **在本机记住 Key** (Remember key on this device) unchecked, you may need to enter your model API key again after restarting Chrome.

## Manage the background service

**MCP normally starts automatically.** If you closed the installer, lost the token, or can’t connect, run `status` first. It checks the connection and prints the current URL and token. If it reports `Background service is not running`, run `restart` to start the service and enable automatic startup at sign-in.

On macOS, press `⌘ + Space` and search for Terminal. On Windows, open PowerShell from the Start menu. On Linux, open a terminal. You can run these commands from any directory. Copy just the command you need. If you set `VENUS_INSTALL_DIR`, substitute your installation path.

| Action | macOS / Linux terminal | Windows PowerShell |
| --- | --- | --- |
| Check status and retrieve the URL and token | `~/.local/share/venus-mcp/service.sh status` | `& "$env:LOCALAPPDATA\VenusMcp\service.cmd" status` |
| **Start or restart MCP** | `~/.local/share/venus-mcp/service.sh restart` | `& "$env:LOCALAPPDATA\VenusMcp\service.cmd" restart` |
| Stop until the next sign-in | `~/.local/share/venus-mcp/service.sh stop` | `& "$env:LOCALAPPDATA\VenusMcp\service.cmd" stop` |
| Stop and disable automatic startup, keeping task files and connection settings | `~/.local/share/venus-mcp/service.sh uninstall` | `& "$env:LOCALAPPDATA\VenusMcp\service.cmd" uninstall` |

### Troubleshoot a connection

- **MCP is running but the extension can’t connect.** Copy both values from `status` into the extension again, test the local service, and save. MCP tries port `38765` on first launch and picks another free port if necessary.
- **The installer says a service is already running.** If you started a foreground service with `start.sh` or `start.cmd`, press `Ctrl+C` in that window, then run `restart` from the table above. Foreground mode requires an open terminal. Use the background service for everyday work.
- **You can’t find the management script.** Check that installation finished and whether you chose a custom directory. The installer creates `service.sh` or `service.cmd` in the installation directory.
- **The background service fails to start.** Check the installer error and the log at `~/.venus-mcp/service.log` on macOS or Linux, or `%USERPROFILE%\.venus-mcp\service.log` on Windows. On macOS, also check `~/.venus-mcp/launcher.log`. Background logs rotate automatically and exclude the connection token.
- **Downloads fail or return HTTP 403.** See [Download sources and mirrors](#download-sources-and-mirrors).

## Upgrades and advanced settings

To upgrade, extract the new release, run the installer for your system again, then click **Reload** for Venus at `chrome://extensions`. Your task files and connection settings stay on your computer. If you’re upgrading from an older foreground installation, press `Ctrl+C` in the original terminal first.

### How automatic startup works

| System | Installation directory | Background service |
| --- | --- | --- |
| macOS | `~/.local/share/venus-mcp` | Per-user LaunchAgent that restarts the process on exit |
| Linux | `~/.local/share/venus-mcp` | User systemd unit that restarts the process on exit |
| Windows | `%LOCALAPPDATA%\VenusMcp` | Scheduled task for the current user that starts at sign-in and restarts on failure |

These services run under your account without administrator privileges. Linux needs a working systemd user session. If registration fails because the session is unavailable, you can run `~/.local/share/venus-mcp/start.sh` in the foreground. Tasks pause or stop when the computer sleeps or shuts down.

On macOS, reinstalls and restarts reuse the LaunchAgent plist when its contents and permissions already match. If you get `Operation not permitted`, check which operation failed (reading, writing, or setting permissions) and the local access restrictions. Ordinary file permissions alone may not explain the error.

### Change the port or workspace

MCP stores the random token and selected port in `~/.venus-mcp/config.json`. It tries the last port again on startup. If that port is busy, MCP binds an available port and keeps the socket open to prevent another process from taking it. Use `status` to retrieve the new URL.

To choose a preferred port and workspace, run the following command on macOS or Linux.

```sh
~/.local/share/venus-mcp/service.sh restart --port 38765 --workspace "$HOME/MyVenusFiles"
```

Use `--port 0` to let the OS choose a free port. If an explicitly requested port is busy, MCP also falls back to an available port. It prints connection details after startup succeeds and reports other binding errors.

The installer accepts the same arguments. Restarts remember the workspace, config path, and any explicit port preference. On Windows, pass these arguments to `service.cmd` in the installation directory. Set `VENUS_INSTALL_DIR` to override the installation location. The service listens on **127.0.0.1** and supports local connections only. If you use `--config`, logs go alongside the specified config file.

### Download sources and mirrors

The installer prefers domestic mirrors by default. Mirror settings apply only to the installer process. Your system pip configuration stays unchanged.

On first online installation, the Windows, macOS and Linux installers look for Python 3.11 or later on your PATH, create a private virtual environment with `venv`, and install dependencies with its pip. Upgrades reuse the existing MCP environment and try to restore missing pip offline with `ensurepip`. Keep the underlying Python installation available. The script leaves previously installed copies of uv and Python in place.

If the script cannot prepare a working virtual environment, it uses uv to reuse or download a managed Python 3.12. The native pip path checks `UV_DEFAULT_INDEX`, `UV_INDEX_URL`, then `PIP_INDEX_URL` in that order. An explicit index disables automatic index fallback.

- On macOS and Linux, uv starts with the [USTC GitHub Release mirror](https://mirrors.ustc.edu.cn/help/github-release.html). If the installer script or binary download fails, including HTTP 403, the installer tries the [Tsinghua PyPI mirror](https://mirrors.tuna.tsinghua.edu.cn/help/pypi/). It checks the uv 0.9.5 wheel against the SHA-256 digest from the [official PyPI release](https://pypi.org/project/uv/0.9.5/) before extraction. This supports Apple Silicon, Intel Macs, and Linux x86_64 and ARM64 without preinstalled Python. If the required tools or wheel are unavailable or verification fails, the official uv installer is tried next.
- Python 3.12 uses USTC first and retries the default upstream download on failure. Packages and build dependencies use Tsinghua first, then official PyPI.
- If a 403 is followed by a retry message, wait for the script to finish. A successful installation prints the local service URL and connection token.

**Windows** downloads uv only when needed. It chooses the x64 or ARM64 wheel, tries Tsinghua first and retries from PyPI on failure. It verifies the SHA-256 digest before extracting `uv.exe`.

To use official sources on macOS or Linux, run the following command. Explicit mirror overrides still take precedence.

```sh
VENUS_DOWNLOAD_SOURCE=official sh install.sh
```

On Windows, use PowerShell.

```powershell
$env:VENUS_DOWNLOAD_SOURCE = 'official'
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

Leaving `VENUS_DOWNLOAD_SOURCE` unset is equivalent to setting it to `china`. You can override individual sources with these variables.

| Variable | Purpose |
| --- | --- |
| `VENUS_UV_INSTALLER_URL` | Full HTTPS URL of the platform’s uv installer script (`.sh` or `.ps1`) |
| `VENUS_UV_WHEEL_INDEX` | Windows uv wheel index, defaulting to the Tsinghua mirror’s `/simple/uv/` |
| `UV_DOWNLOAD_URL` | Mirror directory for uv binaries matching the installer version |
| `UV_PYTHON_INSTALL_MIRROR` | Python build mirror root, followed by the build date and filename |
| `UV_DEFAULT_INDEX` | Python package index. The installer also respects an existing `UV_INDEX_URL`. |

On Windows, setting `VENUS_UV_INSTALLER_URL` or `UV_DOWNLOAD_URL` switches from the default wheel download to the installer script. If you set either variable while investigating a 403 error, open a fresh PowerShell window or clear the overrides in the current process before retrying.

Explicit uv download URLs, Python mirrors and package indexes disable automatic fallback for their respective online installation steps. All sources require network access. USTC retains only the latest release, so `install.sh` refreshes an older uv before the first Python download. A failed uv or Python download leaves the existing service running.

Installation prints the selected Python or uv version. The official uv installer uses 0.9.5. The service pins Playwright to 1.56.0 and websockets to 15.0.1.

## How it works

The Chrome extension handles model requests, the task loop, page observations, and the user interface. The local `venus-local-mcp` service runs shell commands and Python Playwright code. The extension routes browser operations through `chrome.debugger` to existing tabs. You can use your current browser without opening a Chrome remote debugging port.

```text
Chrome side panel / page assistant
  ├─ Model API → tool calls, planning, context management
  ├─ snapshot / find_pattern / GUI → service worker → chrome.debugger
  └─ WebSocket MCP → local service
       ├─ command → shell subprocess
       ├─ browser_code → Python + Playwright subprocess
       │    └─ local CDP WebSocket → extension → chrome.debugger → task tab
       └─ workspace → local task directory
```

## Tools and files

`gui.drag` takes `start` and `end` as screenshot coordinates `[x, y]` normalized to 0–999. Omit `phase` for a single drag that releases the left button at the endpoint. For a segmented drag, call `gui.drag({"start":[100,300],"end":[400,300],"phase":"dragging"})`, then `gui.drag({"start":[400,300],"end":[700,300],"phase":"end"})` on the same tab. You can take a screenshot or snapshot between segments. Continue from the previous endpoint.

Snapshots label visible Monaco, CodeMirror 5/6, Ace, ProseMirror and Slate editors. Focus the editor before calling `gui.type` with multiple lines. Venus uses the editor API or an in-page paste event to preserve indentation and blank lines.

### Browser automation

`browser_code` accepts the **body of an async Python function**, including top-level `await` and `return`. For example, after a snapshot identifies a name field and a Save button, you can use their exact labels.

```python
await page.get_by_label('Name', exact=True).fill('Alex Chen')
await page.get_by_role('button', name='Save', exact=True).click()
return {'title': await page.title(), 'url': page.url}
```

`page` represents the selected task tab. Use `page.frame_locator(...)` for iframes. Each call runs in a new process, so variables and handles expire after the call. The executor follows `browser_venus/playwright_code.py`, including its checks for functions, imports, and `await`, and its Page interface. Use the supplied `page` and manage tabs with `launch`, `tab_select`, and `tab_close`. Avoid starting Playwright or connecting to a browser yourself.

By default, `launch` and `tab_select` change the tab Venus operates on within the Chrome window without bringing the window or desktop to the front. You can switch desktops or cover the side panel while a task runs. Closing the panel or browser, or putting the computer to sleep, can interrupt the task. You can select other tabs, but avoid typing into a page while Venus is working on it.

While Venus controls a page, ordinary links that open a new window and calls to `window.open` create background tabs in the same window. Venus can switch to them with `tab_select`. The page’s `window.focus()` cannot bring the window forward. Forms targeting a new window submit in the original task tab, preserving POST data and files.

`window.open` returns `null`. Background tabs lack the popup communication provided by `WindowProxy` and `window.opener`. If a sign-in flow relies on this behavior, stop the task, sign in manually, and then continue. Venus restores the page functions when it releases control. Other tabs remain unaffected. Sites that cache native functions may still take focus. Verify macOS Spaces behavior on an actual Mac.

### Commands and Office files

The `command` tool takes `{"cmd":"..."}`. It runs `/bin/sh` on macOS and Linux or `cmd.exe` on Windows, with the conversation’s task directory as its working directory. The service puts its own `python` first on `PATH` so you can write cross-platform file operations in Python. The tool name is `command` and the argument name is `cmd`.

The installer includes three Office libraries. Use the following imports in Python scripts run through `command` and save the output in the task directory.

| Output | Package | Import |
| --- | --- | --- |
| Word `.docx` | [python-docx 1.2.0](https://pypi.org/project/python-docx/1.2.0/) | `from docx import Document` |
| PowerPoint `.pptx` | [python-pptx 1.0.2](https://pypi.org/project/python-pptx/1.0.2/) | `from pptx import Presentation` |
| Excel `.xlsx` | [openpyxl 3.1.5](https://pypi.org/project/openpyxl/3.1.5/) | `from openpyxl import Workbook` |

When converting Markdown to Word, map headings, paragraphs, lists, and tables explicitly. If an older installation lacks these libraries, update the code and rerun the installer. The service uses its own virtual environment, separate from system Python and Conda.

### Workspace and results

- Each conversation uses `<workspace root>/task-<conversation-id>`. Continuing a conversation reuses that directory.
- Python, `command`, plan files, `review_file`, uploads, and saved PDFs share the task directory.
- The extension temporarily stages downloads in the browser’s origin private file system (OPFS), then imports them into the local directory. A numeric suffix resolves duplicate filenames. If the import fails, the tool reports a failure.
- `review_file` accepts a 1-based `offset` and `limit` for text lines and Jupyter notebook cells. The ordinary text budget is 25,000 estimated tokens and 256 KiB. A standalone text read may request spare context with `allow_large: true`. Images are downscaled. PDF, DOC/DOCX and PPT/PPTX accept `mode` and up to 20 pages per call, such as `pages: "3-7"` or `pages: [1,3,5]`. Read Excel with `command` and openpyxl.
- The bundled [PDF.js](https://github.com/mozilla/pdf.js) engine handles PDFs up to 20 MiB locally. By default the tool reads all pages of PDFs up to 10 pages long, or the first 5 pages of longer files. Both `auto` and `text` extract text and attach images of pages without readable text for the configured vision model. Use `mode: "image"` to check complex tables, columns or watermarked scans. Images have a 1080-pixel long edge. Only selected page text or images go to the model. The PDF itself stays local. Split larger files or use an existing Poppler installation.
- DOCX and PPTX default to static previews of the first five pages. Chrome renders them in a hidden sandbox without opening a tab or contacting a preview service. The tool sends the resulting images to the configured model. DOCX preview pages and fonts may differ from Word. PPTX page numbers follow slide order. Complex charts, masters and effects can differ from PowerPoint. Animations are omitted.
- Use `mode: "text"` to read DOCX body text and tables without `pages`, or PPTX text and tables for selected slides. Legacy DOC/PPT and page-specific DOCX text extraction require LibreOffice and Poppler. Office previews accept files up to 20 MiB with decompressed parts up to 8 MiB each and 40 MiB combined. Larger files and failed renders fall back to local LibreOffice conversion if available.
- Upgrading from the legacy JavaScript extension syncs plans for existing conversations and keeps chat history in extension storage. Files in the old private browser filesystem stay there until you move them.

When a task finishes, waits for input, stops, or encounters an error, the **本次产物** (Task files) card lists only files created or changed during the run under the workspace’s top-level `submit/` directory, including subdirectories. Files outside `submit/` are excluded from cards, counts and searches even when the final answer mentions them. This also applies to saved conversations. Venus compares file metadata before and after the run and shows the name, type, size, and relative path. By default, the card shows up to five files. Explicit paths in the final answer rank first, followed by exact filenames that identify a single file, then formats such as Word, Excel, PowerPoint, and PDF. If several files have the same name, Venus needs a path to distinguish them.

Expand the list to search all results by name or path. Scripts, logs, screenshots, and raw data usually appear under **过程文件** (Intermediate files). Explicit mentions in the final answer can promote them. Grouping leaves files in place. Plans, execution traces, hidden files, dependency folders, and common temporary files are excluded. Reopening a conversation restores the saved order and checks whether the files still exist.

Click **打开所在文件夹** (Show in folder) to have the service verify the file’s location and open the folder in Finder, File Explorer, or your Linux file manager. The file stays closed and no copy is downloaded. **打开任务文件夹** (Open task folder) lets you browse the whole directory. The card reports moved or deleted files, workspace changes, and incomplete scans caused by time or file-count limits.

Collecting files leaves the runtime prompt and model context unchanged. To upgrade an older installation for this feature, rerun the installer and reload the extension in Chrome.

### Execution limits and permissions

| Resource | Limit |
| --- | ---: |
| Python snippet | 6 seconds |
| Python process, including connection setup | 9 seconds |
| Shell command | 3 seconds |
| Standard output and standard error | Returned in full |
| File transfer | 20 MiB |

Cancellation, disconnection, and timeouts terminate the execution process. POSIX systems terminate the process group and Windows uses `taskkill /T`. Completed page actions and file changes persist, so inspect the current state before retrying.

Venus checks the local service every 20 seconds and waits 10 seconds for each heartbeat. Three consecutive misses trigger a timeout. Any valid service message resets the count. A closed socket ends pending requests immediately. Request timeout messages identify the operation and the wait time.

**Local code runs with your user account’s permissions.** The file tools restrict paths to the task directory. Shell commands and Python imports can access resources available to your account, with no OS sandbox. The extension displays a warning in Settings. The service requires a random token and rejects ordinary web page origins. Its CDP channel uses a separate single-use random capability and exposes only task tabs controlled by the extension.

## Cross-task skills

After upgrading, rerun the installer and reload the extension. Choose **学习到技能库** (Learn from this run) under a finished task to start a review. The review only runs on request and can make multiple billable calls to the current model. The control shows progress, results and usage, including when you reopen a conversation.

A review ends at the selected answer. It includes recent user requests, final replies or questions, and relevant browser action excerpts from the same conversation. The extension looks back up to 24 exchanges, with separate budgets of about 16,000 characters for dialogue and 10,000 for action excerpts. Long records may be shortened. Review inputs filter addresses, screenshots, snapshots and prior skill results. They can still include task text, tool arguments and file content. Start a review only if the current model may receive this information.

Short tasks are reviewed across plan boundaries. Longer tasks use up to eight review packets, with one reserved for user teaching and cross-turn actions. The reviewer checks for guidance even if `update_plan.experience` is empty. Untried teaching stays in the local review report. A practiced procedure can pass review with a reminder to verify the final outcome. Lesson text and scoring reasons can use Chinese, English, or both.

Expand **复盘详情** for extraction and audit results. **重试复盘** resumes from existing checkpoints. **重新复盘** requests a fresh review against existing skills. Repeated reviews of the same action run do not increase the support count. Both options can incur model charges.

A fresh installation starts with an empty skill library. Search and load tools stay hidden until you choose to learn from a run and the review saves a lesson. The next task can then search for it.

The default local catalog under `~/.venus-mcp/skills/` holds review records, per-site `knowledge.json` and `SKILL.md`. It survives reinstallations. With a populated library, Venus asks the model to return a plan call and `search_skills` together on the first step. If a call is missing or invalid, Venus retries up to twice. If the third attempt still fails this check, Venus skips skill search and loading for the rest of the task and runs the other calls from that attempt after normal validation. Skills are available again on the next task. Each task can search up to three times, with up to three queries per call and three matches per query. Later steps can use `load_skills` for IDs from any previous search in the task, with a combined 24,000-character budget. Step cards show queries, match counts and loaded skill titles. Set `VENUS_SITE_SKILL_DIR` in the service environment for an isolated catalog.

For reusable `browser_code`, supply `code`, `script_path` and `params` once, then reuse the path with new parameters. The runtime rereads and validates the workspace script before each execution. Source is limited to 50,000 characters. The model is instructed to place final files under `submit/` in the task directory.

## Token usage and estimated costs

Tasks can finish without a `usage` field. When neither the run nor the conversation has any usage data, the summary shows a single notice. If the provider explicitly rejects `stream_options` or `include_usage`, Venus retries once without that option.

Venus sends `chat_template_kwargs: {"thinking": true}` by default. If a provider explicitly rejects that field with HTTP 400 or 422, Venus retries without it. For JSON and streaming responses, Venus reads `reasoning_content` first and falls back to `reasoning` when empty. It uses `reasoning_content` for the next request’s history.

Streams must return a single choice with `index=0` and a `finish_reason` of `stop` or `tool_calls`. The `[DONE]` event only ends reading. Venus assembles tool calls by index and validates the entire batch before execution. Each call needs a unique ID, a tool name, and a complete JSON object for its arguments. Invalid batches never execute.

When the main task receives `finish_reason=length`, Venus discards the entire response and retries the current step with the same confirmed progress. The first retry asks the model to shorten its response and split long code across steps. The second asks for one small, complete tool call. Retries do not consume additional task steps. Each request counts toward usage. Three consecutive truncations, including the original request, stop the task. Check the output budget in model settings and the output limit enforced by the model service.

After `finish_reason`, Venus waits up to five seconds for optional usage data. During generation, 120 seconds without data triggers a timeout. If the stream breaks, Venus never automatically replays a partially received tool call.

When a task finishes, waits for input, stops, or encounters an error, Venus shows cache-hit input, cache-miss input, output tokens, and estimated cost for the run and the conversation. The current context size appears separately from cumulative input. Venus saves each API usage record and counts each request once when you resume a conversation.

The calculator uses the following fixed DeepSeek Flash rates in CNY per million tokens.

| Period | Cached input | Uncached input | Output |
| --- | ---: | ---: | ---: |
| Off-peak | 0.02 | 1 | 4 |
| Peak | 0.04 | 2 | 8 |

Each request uses its start time in Beijing. Peak hours are Monday through Friday from 09:00 to 12:00 and 14:00 to 18:00, excluding the end times. All other hours, including weekends, are off-peak. The simplified schedule ignores holidays and make-up workdays. Venus prices requests individually and sums them. These estimates use the same rates for every model and do not query the provider’s bill.

Venus reads [DeepSeek cache usage fields](https://api-docs.deepseek.com/guides/kv_cache/) first and also accepts `prompt_tokens_details.cached_tokens`. If the cache breakdown is missing, Venus shows unclassified input and a cost range. Incomplete usage is flagged so missing data never counts as free usage. Older conversations without cache details show totals since tracking began, without retroactive estimates.

## Harness synchronization

`harness-sync.json` records the reference sources and SHA-256 hashes for verification.

The native tools and prompts follow `browser_venus_dev`. Structured memory follows `configs/venus.yaml`, with `fork_context` disabled. The system message contains the static core policy. The current request and its attachments follow the earlier exchanges and inherited memory. Tool results and runtime state go to the configured model endpoint as supplied, matching `redact_sensitive: false`. Observation tools supply browser screenshots. Standalone state messages at initialization and compaction boundaries are omitted. Each new run assembles model history from step 1 while the UI retains conversation history and reuses the workspace.

Follow-ups include earlier text requests, final answers and requests for user input. Previous exchanges have a separate budget of 8,192 estimated tokens. Recent exchanges take priority. An oversized latest exchange retains its beginning and end. Context pressure can shorten the history further without changing the complete local record. Previous tool calls, screenshots, snapshots, image attachments and reasoning are excluded.

Each run inherits structured entries from the latest memory update in this conversation, including unresolved `@V` risks. Short runs without compaction preserve this memory. Step numbers restart, with earlier evidence identified by `run:<run ID>:step:<number>`. Loading history needs no extra model call. New conversations have separate history, task memory and workspace. Skills explicitly saved to the shared library remain searchable. Rerun the installer and reload the extension to enable memory inheritance. With an older MCP service, only text exchanges carry over.

Each message starts a new run in the same conversation. The first successful plan operation determines which plan the run uses. Calling `create_plan` saves the previous plan under `.tmp/plans/` before writing a fresh `plan.json`. Calling `update_plan` continues the saved plan. Once a run creates or continues a plan, another `create_plan` cannot overwrite it during that run.

The extension uses native function tools. It omits the Python harness’s XML, ling, and other text-based protocols, the reflection prompt, and YAML `prompt_file` switching. After editing local prompts, run `python3 scripts/sync-prompts.py`. To sync from upstream and verify the result, run these commands.

```sh
python3 scripts/sync-prompts.py --source /path/to/browser_venus_dev/prompts
python3 scripts/sync-prompts.py --check
```

The release build checks that the generated module matches the prompt sources.

### Snapshots and dialogs

- The semantic DOM collector follows `snapshot.py` and supports `preserveRefs` and bold/normal font weights for tables and options. It detects custom controls using React `onClick`, `onClickCapture`, and native `onclick` in the page’s main world. It reports `clickable`, `ref`, and `click-source` without invoking handlers.
- If `snapshot(ref=...)` can’t find an element, it captures the whole page and records the call as `snapshot()` in the action history and model context. Duplicate refs and invisible elements still produce errors. Dropdown operations keep strict validation. Refs containing whitespace also count as omitted. If serialization returns an invalid semantic snapshot, Venus retries the full page directly through CDP within the original deadline.
- Venus checks for a missing observation after a browser interaction. Read-only Python, commands, plans and skill operations do not trigger an automatic snapshot. Identical consecutive automatic snapshots are omitted from history. Consecutive calls to the same observation tool keep the last call. Snapshots are capped at 100,000 characters. The former 5,000-character limit on `command` and `browser_code` results and errors is removed. GUI coordinates range from 0 to 999.
- Iframes expand in place under their DOM elements with parent and child frame IDs. Each frame has its own four-level depth limit. Captured iframes remain visible under collapsed ancestors. A regional snapshot can include child frames inside the region.
- A snapshot has a three-second total timeout and a one-second child-frame capture timeout. Partial results are marked, and ref allocation stops when continuing could create duplicates. `find_pattern` searches the full semantic tree and preserves frame and ancestor paths.
- Use `handle_dialog` with the observed ID for native `alert`, `confirm`, `prompt`, and `beforeunload` dialogs. If a dialog interrupts `browser_code`, Venus cancels the remaining Python statements and leaves the dialog for explicit handling. It never automatically repeats the interrupted action.

### Context compaction

- After a successful `update_plan` changes a node to `completed` or `blocked`, Venus checks the estimated input for the next step. Plan compaction and the associated memory update run only above 66% of the configured context window. For the default 262,144-token window, the first qualifying input is 173,016 tokens. Skipped transitions do not trigger compaction later. The triggering batch, task tool results and loaded skills remain. At each new boundary a separate request to the configured model updates structured memory, including progress, evidence, artifacts, blockers, data contracts and next steps. Its default view budget is 8,192 estimated tokens. A failed update keeps the last good entries, shows recent results and retries the uncovered interval at the next boundary. The view and journal live under `.tmp/memory/` in the workspace.
- Entries such as `@V1` flag evidence gaps or contradictions that could affect a deliverable. Before delivery, the model should check the cited records, correct unsupported claims or disclose unresolved gaps. Completing a plan alone does not clear a risk. Look for `V1` and similar keys under `entries` in `.tmp/memory/working_memory.json`. The adjacent `memory_history.jsonl` records changes. The risk list uses up to 450 estimated tokens or one third of the memory budget, whichever is smaller. `@V0` indicates that some saved risks did not fit in the current view.
- Token pressure compaction is enabled by default. With a 262144-token window, 16384 output tokens and 65536 reserved tokens, the threshold is 180224 using `min(window × 0.8, window − output budget − headroom)`. Clearing the window disables pressure compaction. The plan check still uses 66% of the default window.
- With pressure compaction enabled, Venus uses the previous batch of tool results to estimate the next batch’s cost at a compaction boundary. If the current or projected estimate exceeds the threshold, it keeps only the newest third of summaries. It reports an error only if the current estimate still exceeds the budget after trimming.
- The base estimate divides the UTF-8 byte count of serialized text, including tool schemas, by three. Images and message overhead count separately. When history is stable, Venus adds new content to the previous request’s measured prompt and completion tokens. It recalibrates after compaction and records context assembly and compaction in the event log.

## MCP protocol

Venus uses a **custom WebSocket transport for MCP 2025-11-25**. A client must support this transport. Streamable HTTP and SSE clients cannot use the WebSocket URL directly. Supported methods include `initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call`, and `notifications/cancelled`.

- Connect to `ws://127.0.0.1:<port>/mcp` using the port printed at startup. The initial preference is `38765`.
- Send the connection token in `params._meta["venus/token"]` during `initialize`.
- For `tools/call`, set `params._meta.conversationId` to select the task directory. `browser_code` also needs `targetId`.
- Private extensions include `venus/workspace`, service-initiated requests `venus/cdp` and `venus/cdp_reset`, and the extension notification `venus/cdp_event`.
- Tool execution failures set MCP `isError`. Protocol failures return a JSON-RPC error. The client avoids automatically retrying calls with side effects after a disconnect.

See [MCP transports](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports), [Playwright connect_over_cdp](https://playwright.dev/python/docs/api/class-browsertype#browser-type-connect-over-cdp), and [uv installation](https://docs.astral.sh/uv/getting-started/installation/).

## Development and verification

Development requires Python 3.11+ and Node.js 22+. The extension runs without Node.js. To start a development service, run the following commands.

```sh
python3 -m venv .venv
.venv/bin/pip install -e ./local-mcp aiohttp
.venv/bin/venus-mcp
```

In another terminal, run the checks you need. Replace the example harness and Chrome paths with your local paths.

```sh
npm test
npm run check
VENUS_HARNESS_ROOT=/path/to/browser_venus_dev python3 tests/context_parity.py
.venv/bin/python -m unittest discover -s local-mcp/tests -v
VENUS_TEST_CHROME=/path/to/chrome .venv/bin/python tests/local_mcp_integration.py
VENUS_TEST_CHROME=/path/to/chrome .venv/bin/python tests/token_settlement_integration.py
VENUS_TEST_CHROME=/path/to/chrome .venv/bin/python tests/artifact_cards_integration.py
VENUS_TEST_HEADED=1 VENUS_TEST_CHROME=/path/to/chrome .venv/bin/python tests/background_browser_integration.py
npm run build
```

Integration tests use a real Chrome extension, the local MCP service, and a deterministic mock model. They make no paid model API calls. The legacy JavaScript tests in `tests/legacy-v2/` remain available for migration reference and are outside the current test suite.

- `local_mcp_integration.py` exercises Python page and iframe operations, uploads, local downloads, reconnection, dialogs, and the model tool loop.
- `token_settlement_integration.py` checks the usage display, history after refresh, cumulative usage when continuing a conversation, and cost recording for truncated output.
- `artifact_cards_integration.py` checks new and updated files, folder buttons, history restoration, deleted files, and results retained after stopping. It mocks the OS file manager launch to avoid opening desktop windows.
- `background_browser_integration.py` uses a separate Chrome window to simulate foreground work. It checks background navigation, Python typing and clicks, tab switching, new-window links, `window.open`, POST forms, screenshots, continued execution with the panel obscured, and restoration of page behavior. On Linux without a display, use `xvfb-run -a env VENUS_TEST_HEADED=1 ...`. Headless runs cover baseline behavior only. Check window focus in headed mode and verify macOS Spaces on a Mac.

`npm run build` creates `dist/venus-browser-agent-2.0.0.zip` and a SHA-256 checksum file. The archive includes both READMEs, the loadable extension, installation scripts, and Python service source. The build uses an allowlist that excludes API keys, `.local.json` files, local environments, and task files. You can skip the old playwright-crx build. Before releasing, verify installation and integration on the target macOS and Windows machines.
