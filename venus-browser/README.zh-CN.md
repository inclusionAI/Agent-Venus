# Venus Browser

[English](README.md) · 简体中文

Venus Browser 是 [Agent-Venus](../README_CN.md) 执行浏览器任务时使用的框架。它将页面快照和截图发送给模型，再通过 Playwright 执行模型返回的工具调用。你可以从 Python 或命令行发起任务。

**Chrome 插件** · [Venus Browser Agent](./venus_browser_plugin_v2/README.md) 支持直接在 Chrome 侧边栏输入任务。它可以操作网页，还能通过本地 MCP 服务运行 Python 并将文件保存到电脑上。

| 运行方式 | 如何启动 | 任务结束后 |
| --- | --- | --- |
| [本地 Chromium](#本地-chromium) | 每次自动启动一个全新的浏览器，默认不显示窗口 | 关闭浏览器，清理临时会话 |
| [通过 CDP 连接 Chrome](#通过-cdp-连接-chrome) | 连接你提前启动的 Chrome，可以复用登录状态 | 只断开连接，保留浏览器和仍然打开的标签页 |

## 浏览器任务如何执行

- **观察页面** · DOM 快照提供文字和控件信息，截图补充空间位置和视觉布局。模型可按需选择输入方式。
- **批量调用** · 一轮模型响应可以包含多个按顺序执行的工具调用。例如，输入关键词、点击搜索，再读取结果页快照。除结束任务或请求用户介入外，每批调用都以页面观测收尾，供下一轮决策使用。
- **管理计划树** · 模型通过 `create_plan` 建立计划树，将目标拆解为叶子任务，再通过 `update_plan` 更新节点状态、执行结果和完成证据。每条证据都包含引用和摘要，便于回查已完成的步骤。
- **控制代码执行** · Python 和 Shell 默认开启，可用 `--no-allow-code` 或 `allow_code=False` 关闭。Playwright 代码有执行时限，但仍能以当前用户权限访问系统资源。请先阅读[隐私与权限](#隐私与权限)。

## 安装与模型配置

需要 Python 3.10 或以上版本。在 `venus-browser` 目录下运行 `python -m pip install -e .`，然后在运行任务的终端里填入你部署的 Agent Venus 服务的 API 密钥和基础地址。默认模型为 `agent-venus`。

**macOS / Linux**

```bash
export OPENAI_API_KEY="你的密钥"
export OPENAI_BASE_URL="你部署的agent venus api url"
export BROWSER_VENUS_MODEL="agent-venus"
```

**Windows PowerShell**

```powershell
$env:OPENAI_API_KEY = "你的密钥"
$env:OPENAI_BASE_URL = "你部署的agent venus api url"
$env:BROWSER_VENUS_MODEL = "agent-venus"
```

`OPENAI_BASE_URL` 填模型服务的 API 基础地址，无需追加 `/chat/completions`。本地 Chromium 和 CDP 模式共用这组配置。模型服务需要支持图片输入、原生工具自动选择（`tool_choice="auto"`）和 `chat_template_kwargs.thinking=true`。每次请求的输出上限为 8,192 tokens，使用随包提供的 Qwen3.8 分词器离线估算上下文长度。Python 中传入的 `api_key`、`base_url` 和 `model` 优先于环境变量。

## 本地 Chromium

首次运行时安装一次 Playwright 的 Chromium。加上 `--headed` 就能看到浏览器操作。

```bash
python -m playwright install chromium
venus-browser "这个网页的主标题是什么？" --url https://example.com --headed
```

```python
from venus_browser import run

print(run("这个网页的主标题是什么？", url="https://example.com", headless=False))
```

省略 `url` 时从空白标签页开始。你也可以把网址直接写进任务描述里。

## 通过 CDP 连接 Chrome

如果需要先手动登录网站，再交给模型操作，可以使用 Chrome DevTools Protocol（CDP）。只用这种方式时，可以跳过 Playwright 的 Chromium 下载。网站仍可能要求验证或限制自动化操作。

### 1. 启动带调试端口的 Chrome

另开一个终端，按操作系统选择一条命令。如果 Chrome 安装位置不同，请调整可执行文件路径。[从 Chrome 136 起，开启远程调试需要指定独立的用户数据目录](https://developer.chrome.com/blog/remote-debugging-port)。下面的命令只允许本机连接。能访问调试端口的人可以控制浏览器，请勿把端口暴露到公网。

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

保持这个 Chrome 窗口打开。如果任务需要登录，先在这个窗口里手动登录。以后用同一个用户数据目录启动，就能继续使用该目录中保存的登录信息。如果要更换端口等启动参数，先退出使用这个专用目录的 Chrome 实例。

### 2. 检查调试端口

用另一个浏览器打开 [http://127.0.0.1:9222/json/version](http://127.0.0.1:9222/json/version)，或在另一个终端执行以下命令。PowerShell 用户请用 `curl.exe`。

```bash
curl http://127.0.0.1:9222/json/version
```

返回的 JSON 里有 `webSocketDebuggerUrl` 就表示调试服务已启动。运行任务时可以传下面示例中的 HTTP 地址，也可以传该字段里的完整浏览器 WebSocket 地址。`/json/version` 只用于检查。连接失败时，请确认 Chrome 是用上面的专用目录启动的，且端口一致。如果 9222 已被占用，请同时修改启动命令和连接地址中的端口。

### 3. 运行任务

```bash
venus-browser "这个网页的主标题是什么？" --cdp-url http://127.0.0.1:9222 --url https://example.com
```

```python
from venus_browser import Agent

agent = Agent(
    "这个网页的主标题是什么？",
    cdp_url="http://127.0.0.1:9222",
    url="https://example.com",
)
result = agent.run_sync()
print(result.status, result.answer or result.error)
```

- `cdp_url` 指定连接哪个浏览器。`url` 指定要访问的网页，传入后会在浏览器的默认上下文中新建标签页，共享该配置目录的登录状态。
- 省略 `url` 时，程序会使用 Playwright 列表中最后一个 HTTP 或 HTTPS 标签页，可能与当前选中的标签页不同。没有合适的页面时会新建空白页。可以试试 `venus-browser "总结这个网页" --cdp-url http://127.0.0.1:9222`。
- CDP 模式下，窗口是否显示由你启动的 Chrome 决定。`--headed` 只适用于本地启动。CDP 连接失败会直接报错，不会另开浏览器。
- 任务运行期间，模型可以看到同一浏览器上下文中的标签页标题和网址，也可能切换或操作其他标签页。请使用专用配置目录，并关闭无关页面。

## 实时查看每轮返回

```bash
venus-browser "这个网页的主标题是什么？" --url https://example.com -v
```

本地启动和 CDP 模式都支持 `-v` 或 `--verbose`。每轮会显示模型回复正文、工具调用和执行结果或错误的预览（每条最多 800 个字符）。有些模型只返回工具调用，正文可能为空。Python 中可以给 `Agent` 或 `run` 传入 `verbose=True`。

开启后会分别显示启动与导航、浏览器观察、上下文准备、模型请求和各个工具的耗时。`Model request` 包括网络传输、重试和模型生成时间。

首轮请求只发送系统提示词和任务文本，首张截图保存在本地轨迹中。模型可以通过 `screenshot` 获取截图。GUI 工具固定使用截图原始像素坐标。

提示词要求首轮创建计划，每轮输出一个 `<conclusion>`。上下文压缩后和到达刷新间隔时会附上当前计划树。默认间隔为 500 轮，设置 `--plan-cpkt-step 1` 或 `plan_cpkt_step=1` 可在计划创建后每轮刷新。常规操作后没有固定等待，自动 `snapshot` 返回页面文本，此时动态内容可能还在加载。

过程信息实时写入标准错误。在命令末尾加上 `> answer.txt`，终端里能看到每轮进度，文件里只保存最终答案。日志可能包含网页内容和工具参数，分享前请检查。

## 结果与文件

`run(...)` 直接返回答案。需要查看状态和步数时，使用 `agent.run_sync()`。在异步程序或 Jupyter 中使用 `await agent.run()`。两种浏览器模式都支持这些调用方式。

| 状态 | 含义 |
| --- | --- |
| `completed` | 任务已完成，答案在 `result.answer` |
| `waiting_user` | 需要补充信息或授权，问题在 `result.answer` |
| `failed` | 运行失败，原因在 `result.error` |

任务未完成时，`run(...)` 和 `result.final_result()` 会抛出 `RuntimeError`。参数无效或缺少密钥时，会在启动浏览器前抛出 `ValueError`。

默认最多执行 15 轮模型调用。可以用 `--max-steps 8` 或 `max_steps=8` 调整上限。指定 `--output-dir results` 或 `output_dir="results"` 后，每次运行都会保存到独立子目录，包含 `result.json`、`events.jsonl`、`task_state.json`、首轮截图 `trajectory/screenshot0.png`、按需截图目录 `workspace/observations/` 和下载目录 `workspace/`。默认使用临时目录。运行 `python -m venus_browser --help` 可查看全部参数。

## 隐私与权限

模型服务会收到任务描述、浏览器观察结果和工具返回值，调用可能产生费用。请只操作已获授权的网站和数据。浏览器操作可能改变真实账户中的内容。保存的轨迹可能包含私人文字和截图，请妥善保管。

默认允许模型以你的系统权限执行 Python 和 Shell 命令，访问文件、环境变量和网络。请在隔离的一次性环境中使用，或通过 `allow_code=False` 或 `--no-allow-code` 关闭这两个工具。Shell 命令依赖 Bash。可选的文档预览功能使用 Poppler、LibreOffice 和 Tesseract。
