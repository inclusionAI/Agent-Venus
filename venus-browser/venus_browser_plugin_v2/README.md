# Venus Browser Agent v2.0.0

**简体中文** | [English](./README_EN.md)

在 Chrome 侧边栏输入任务，Venus 会操作网页，通过电脑上的 MCP 服务执行命令、运行 Python 并生成文件。

**MCP 只需安装一次。** 安装成功后它会在后台运行，下次登录电脑时自动启动。平时直接打开 Chrome 使用插件即可，可以关闭安装窗口。

- 第一次使用，按下面的 [首次安装](#首次安装) 操作。
- 已经装过，想开启服务、找回密钥或解决连接失败，直接看 [管理后台服务](#管理后台服务)。

## 首次安装

### 1. 安装并启动 MCP

请使用 Chrome 125 或更高版本。安装需要联网，默认使用国内镜像，会自动准备 Python 环境。

- 从源码安装时，先进入仓库的 `venus_browser_plugin_v2/` 目录。
- 使用发行包时，完整解压 `venus-browser-agent-2.0.0.zip`，进入解压后的文件夹。

**Windows** 双击 `install.bat`。请保留同目录中的 `install.ps1`、`install-uv.ps1` 和其他文件。如果提示 `Missing install.ps1`，请先完整解压，再运行。

**macOS / Linux** 打开终端，进入包含 `install.sh` 的文件夹。macOS 上可以输入 `cd` 和一个空格，把解压后的文件夹拖进终端，按回车。然后运行以下命令。

```sh
sh install.sh
```

看到 **“后台服务已启动，可关闭终端”** 就表示安装成功。接下来会用到安装窗口里的三项信息。

| 安装窗口显示的内容 | 用在哪里 |
| --- | --- |
| `Extension` | 下一步在 Chrome 中选择这个文件夹 |
| `Local service URL / 本地服务地址` | 复制整个 `ws://127.0.0.1:端口/mcp` 地址，端口以实际输出为准 |
| `Connection token / 本地服务连接密钥` | 只复制密钥本身，填入插件的同名输入框。请勿分享密钥或包含它的截图 |

### 2. 在 Chrome 加载插件

1. 地址栏输入 `chrome://extensions`，打开右上角的「开发者模式」。
2. 点击「加载已解压的扩展程序」，选择安装器打印的 `Extension` 文件夹。默认位置如下。

| 系统 | 如何找到文件夹 |
| --- | --- |
| Windows | 在文件选择框的地址栏粘贴 `%LOCALAPPDATA%\VenusMcp\extension`，按回车 |
| macOS | 在文件选择框按 `⌘ + Shift + G`，粘贴 `~/.local/share/venus-mcp/extension`，按回车 |
| Linux | 在文件选择框按 `Ctrl + L`，输入 `~/.local/share/venus-mcp/extension` |

### 3. 连接模型和本地服务

打开一个普通网页，从 Chrome 扩展程序菜单点击 **Venus Browser Agent**，再点击侧边栏右上角的齿轮。

1. 填写模型服务商提供的 `API URL`、`Model` 和 `API Key`。按模型规格确认上下文窗口、输出预算和预留，点击「测试连接」验证模型。
2. 从安装窗口复制「本地服务地址」和「本地服务连接密钥」。这里的密钥由本机 MCP 生成，与模型的 API Key 分开填写。
3. 点击「测试本地服务」。看到 **“本地服务连接成功”** 和本地任务目录后，点击「保存设置」。现在可以关闭安装窗口。

### 4. 运行第一个任务

在目标网页打开侧边栏，输入下面的任务，点击「运行任务」。执行期间保持侧边栏打开。

> 请把当前网页的标题、网址和三条内容摘要写入 网页摘要.md。

任务结束后，在文件卡片点击「打开所在文件夹」查看结果。默认任务目录位于当前用户主目录下的 `VenusWorkspace`。如果没有勾选「在本机记住 Key」，下次启动 Chrome 时可能需要重新填写模型 API Key。

## 管理后台服务

**平时无需手动启动。** 如果关闭了安装窗口、忘了地址或插件连接失败，先运行 `status`。它会检查连接并重新显示当前地址和密钥。如果提示 `Background service is not running`，再运行 `restart`，它会启动后台服务并恢复登录自启动。

macOS 按 `⌘ + 空格` 搜索「终端」，Windows 在开始菜单搜索「PowerShell」，Linux 打开终端。以下命令可在任意目录执行，每次只复制需要的一条。自定义过 `VENUS_INSTALL_DIR` 时，请换成实际安装路径。

| 想做什么 | macOS / Linux 终端 | Windows PowerShell |
| --- | --- | --- |
| 查看状态、地址和密钥 | `~/.local/share/venus-mcp/service.sh status` | `& "$env:LOCALAPPDATA\VenusMcp\service.cmd" status` |
| **开启或重启 MCP** | `~/.local/share/venus-mcp/service.sh restart` | `& "$env:LOCALAPPDATA\VenusMcp\service.cmd" restart` |
| 暂停到下次登录 | `~/.local/share/venus-mcp/service.sh stop` | `& "$env:LOCALAPPDATA\VenusMcp\service.cmd" stop` |
| 停止并取消自启动，保留任务文件和连接配置 | `~/.local/share/venus-mcp/service.sh uninstall` | `& "$env:LOCALAPPDATA\VenusMcp\service.cmd" uninstall` |

### 连接失败怎么办

- **服务在运行，插件仍连不上**时，把 `status` 输出的地址和密钥重新填入插件，点击「测试本地服务」并保存。首次启动优先使用端口 `38765`，端口被占用时会自动更换。
- 如果**提示已有服务在运行**，检查是否手动运行过 `start.sh` 或 `start.cmd`。在对应的窗口按 `Ctrl+C` 停止前台服务，再执行上表的 `restart`。前台模式需要一直开着窗口，日常使用只需后台服务。
- 如果**找不到管理脚本**，确认已完成安装，并检查是否自定义过安装目录。`service.sh` 和 `service.cmd` 由安装器生成，保存在安装目录里。
- **后台启动失败**时，查看安装器报错和日志。默认日志为 macOS / Linux 的 `~/.venus-mcp/service.log` 或 Windows 的 `%USERPROFILE%\.venus-mcp\service.log`。macOS 还可查看 `~/.venus-mcp/launcher.log`。日志会自动轮转，后台日志不记录连接密钥。
- **安装时下载失败或出现 403**，请参考[下载源和镜像](#下载源和镜像)。

## 升级与高级设置

升级时完整解压新版发行包，重新运行对应系统的安装脚本，再到 `chrome://extensions` 点击 Venus 的「重新加载」。用户任务文件和连接配置保留在本机。从旧版前台模式升级时，先在原终端按 `Ctrl+C` 停止服务。

### 后台运行方式

| 系统 | 安装目录 | 后台运行方式 |
| --- | --- | --- |
| macOS | `~/.local/share/venus-mcp` | 用户 LaunchAgent，退出后自动重启 |
| Linux | `~/.local/share/venus-mcp` | 用户级 systemd，退出后自动重启 |
| Windows | `%LOCALAPPDATA%\VenusMcp` | 当前用户的登录计划任务，失败后自动重启 |

这些服务随当前用户登录启动，不要求管理员权限。Linux 需要可用的 systemd 用户会话；不支持时安装器会报告错误，可用 `start.sh` 手动在前台运行。电脑关机或休眠期间无法执行任务。

macOS 重复安装或重启时，会复用内容和权限均符合要求的 LaunchAgent plist，避免无变化的重写和 `chmod`。配置确实需要更新时仍会写入；失败信息会区分读取、写入和权限设置步骤。遇到 `Operation not permitted` 时，普通文件权限正常也不足以确定原因，应结合具体失败步骤与本机访问限制排查。

### 修改端口和工作目录

服务端配置保存于 `~/.venus-mcp/config.json`，随机连接密钥和实际选中的端口都会保存。后续启动优先复用上次端口；如果又被占用，会自动更换并重新显示配置地址。选端口时直接绑定并持有监听 socket，避免“检测空闲后被其他进程抢占”。指定首选端口或文件根目录：

```sh
~/.local/share/venus-mcp/service.sh restart --port 38765 --workspace "$HOME/MyVenusFiles"
```

`--port 0` 表示直接让系统分配空闲端口；显式指定的端口若被占用也会自动选择空闲端口。启动成功后才打印可用连接信息；其他绑定错误会报错。

上述参数也可传给安装脚本；后续重启会记住工作目录、配置文件和显式指定的首选端口。Windows 对应命令是安装目录中的 `service.cmd`。`VENUS_INSTALL_DIR` 可覆盖安装位置。服务默认监听 **127.0.0.1**，不支持从局域网远程连接。

自定义 `--config` 时，服务日志位于该配置文件所在目录。

### 下载源和镜像

Windows 也可以在解压目录的 PowerShell 中直接运行安装脚本。

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

安装器默认使用国内镜像：Windows 从[清华 PyPI 镜像](https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple/uv/)下载 uv wheel，校验 SHA-256 后直接提取独立的 `uv.exe`，无需预装 Python；自动选择 x64 或 ARM64。macOS/Linux 的 uv、各系统的 Python 使用[中科大 GitHub Release 镜像](https://mirrors.ustc.edu.cn/help/github-release.html)，Python 包及构建依赖使用[清华 PyPI 镜像](https://mirrors.tuna.tsinghua.edu.cn/help/pypi/)。配置只作用于本次安装进程，不修改系统 pip 配置。已有 uv 管理的 Python 3.12 会直接复用；需要首次下载 Python 且已有旧 uv 时，会先从镜像更新安装目录内的 uv，以避免旧元数据指向镜像已删除的构建。

镜像不可用时可切回官方源（仍保留显式设置的镜像变量）：

```sh
VENUS_DOWNLOAD_SOURCE=official sh install.sh
```

Windows 对应命令：

```powershell
$env:VENUS_DOWNLOAD_SOURCE = 'official'
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

`VENUS_DOWNLOAD_SOURCE=china` 使用国内默认源，也是未设置该变量时的行为。可用以下环境变量指定自己的镜像，显式设置优先：

| 变量 | 用途 |
| --- | --- |
| `VENUS_UV_INSTALLER_URL` | uv 安装脚本完整 HTTPS 地址；按系统选择 `.sh` 或 `.ps1` |
| `VENUS_UV_WHEEL_INDEX` | Windows uv wheel 索引页，默认清华镜像的 `/simple/uv/`；不需要预装 Python |
| `UV_DOWNLOAD_URL` | uv 二进制镜像目录，与安装脚本内的版本保持一致 |
| `UV_PYTHON_INSTALL_MIRROR` | Python 构建镜像根目录，后接构建日期和文件名 |
| `UV_DEFAULT_INDEX` | Python 包索引地址；也兼容已有的 `UV_INDEX_URL` |

Windows 显式设置 `VENUS_UV_INSTALLER_URL` 或 `UV_DOWNLOAD_URL` 时会使用指定的安装脚本路径，覆盖默认的清华 wheel 安装方式。若之前为排查 403 设置过这些变量，请在新的 PowerShell 窗口安装，或先删除当前进程中的这两个环境变量。

国内镜像需要联网，无法保证所有网络均可访问。中科大仅保留最新 release，Python 构建缺失时镜像可能重定向到 GitHub；镜像同步时间差、403 或下载超时仍可能导致失败。此时可更换上述镜像地址，或明确切换官方源并使用可访问官方源的网络。安装器不会在失败后自动切换到官方源。Python 下载失败时不会先停掉已运行的服务。

国内源首次安装使用中科大当前镜像的 uv 版本，安装时会打印实际版本；官方源首次安装仍使用 uv 0.9.5。已有 uv 和受管理的 Python 3.12 可复用。Playwright 固定为 1.56.0，websockets 固定为 15.0.1。

## 工作原理

Chrome 插件负责模型调用、任务循环、页面观察和界面；本机 `venus-local-mcp` 服务负责执行 shell 命令与 Python Playwright 代码。浏览器操作经插件的 `chrome.debugger` 转发到已有标签页，不启动另一份浏览器，也不需要打开 Chrome 远程调试端口。

```text
Chrome Side Panel / 页面助手
  ├─ 模型 API → 工具调用、计划、上下文管理
  ├─ snapshot / find_pattern / GUI → Service Worker → chrome.debugger
  └─ WebSocket MCP → 本机服务
       ├─ command → shell 子进程
       ├─ browser_code → Python + Playwright 子进程
       │    └─ 本机 CDP WebSocket → 插件 → chrome.debugger → 任务标签页
       └─ workspace → 本机任务目录
```

## 工具与文件

`browser_code` 现在接收 **Python async 函数体**，顶层 `await` 和 `return` 可直接使用。例如先用 snapshot 观察到姓名输入框和保存按钮后：

```python
await page.get_by_label('姓名', exact=True).fill('张三')
await page.get_by_role('button', name='保存', exact=True).click()
return {'title': await page.title(), 'url': page.url}
```

`page` 是当前选中的任务标签页；用 `page.frame_locator(...)` 操作 iframe。每次调用运行在新进程，变量和句柄不会保留。Python 执行器同步自 `browser_venus/playwright_code.py`，支持其函数、import、await 校验和 Page facade。不要启动 Playwright 或自行连接浏览器；标签页用 `launch` / `tab_select` / `tab_close` 管理。

任务默认安静运行：`launch`、`tab_select` 只切换 Chrome 窗口内的操作标签，不把窗口或桌面切到前台。切到其他桌面或遮挡侧边栏不会停止任务；关闭侧边栏、关闭浏览器或电脑休眠仍会影响任务。用户手动选择标签页不受限制，但应避免在 Agent 正在操作的任务页面同时输入。

接管期间，任务网页的普通新窗口链接和 `window.open` 改为同一窗口内的后台标签，Agent 可用 `tab_select` 继续操作；网页的 `window.focus()` 不会置前窗口。新窗口表单在原任务标签提交，保留 POST 内容和文件。`window.open` 返回 `null`，后台标签不提供原生弹窗的 `WindowProxy` / `window.opener` 通信；依赖这些行为的登录流程需停止任务后手动完成，再继续任务。任务释放时会移除拦截并恢复网页函数，其他未接管的标签不受影响。此策略覆盖常见网页打开方式，无法保证网站缓存原生函数等特殊行为也完全不抢焦点；macOS Spaces 效果需在实际 Mac 上验收。

`command` 的参数是 `{"cmd":"..."}`。macOS/Linux 使用 `/bin/sh`，Windows 使用 `cmd.exe`，工作目录都是本次会话的任务目录。安装环境中的 `python` 在 PATH 首位，可用 Python 编写跨平台文件操作。没有提供名为 `cmd` 的另一套工具。

一键安装包含 [python-docx 1.2.0](https://pypi.org/project/python-docx/1.2.0/)、[python-pptx 1.0.2](https://pypi.org/project/python-pptx/1.0.2/) 和 [openpyxl 3.1.5](https://pypi.org/project/openpyxl/3.1.5/)，用于生成 Word `.docx`、PowerPoint `.pptx` 和 Excel `.xlsx`。在 `command` 的 Python 脚本中分别使用 `from docx import Document`、`from pptx import Presentation`、`from openpyxl import Workbook`，并将结果保存到任务目录。Markdown 转 Word 时仍需按标题、段落、列表和表格组织内容，这些包不是自动格式转换器。旧安装需要更新代码并重新运行安装脚本，以将依赖装入服务自己的虚拟环境；仅在系统或 Conda Python 中安装不会作用于服务。

- 每个会话使用 `<workspace root>/task-<conversation-id>`，继续会话会复用目录。
- Python、command、计划文件、review_file、上传和 PDF 保存都使用该目录。
- 浏览器下载先由后台在 OPFS 暂存，操作完成后导入本机目录，同名文件自动加序号。导入失败会作为工具失败反馈，不能报告下载成功。
- `review_file` 可读取工作区文本、图片，以及 PDF、DOC/DOCX、PPT/PPTX。文档支持 `mode` 和每次最多 5 个页码的 `pages`。本机需要 Poppler，Office 转换需要 LibreOffice，扫描件文本识别需要 Tesseract。
- 旧版 JavaScript 插件的浏览器私有文件不会自动批量迁移到本机目录；升级后旧会话计划会同步，历史对话仍在插件存储中。

任务完成、等待用户、停止或报错后，结束消息中会显示“本次产物”卡片：按任务前后的文件元数据识别新增、更新的文件，显示文件名、类型、大小和相对路径。默认最多展开 5 个，优先匹配最终回答中的明确路径，其次是无重名的完整文件名，再按 Word、Excel、PPT、PDF 等类型排序。同名文件不凭文件名猜测。其余文件折叠，可展开后搜索本次全部文件名或路径；脚本、日志和明显的截图、原始数据目录默认归入“过程文件”，但最终回答明确提到时可优先展示。分类只改变展示，不移动或删除文件。计划文件、运行轨迹、隐藏文件、依赖目录和常见临时文件继续按已有规则不列入产物清单。卡片随会话保存，重新打开会话会恢复相同排序并核对文件是否仍存在。

点击卡片的“打开所在文件夹”，本地服务会再次校验文件位置，然后调用 Finder、资源管理器或 Linux 文件管理器；不会打开文件本身或下载副本。产物区域始终提供“打开任务文件夹”，便于查看全部文件。文件被移动、删除，或服务工作目录发生变化时会明确提示。目录扫描有数量和时间上限，未扫描完整时会提示。产物收集不会修改运行 prompt，也不会把扫描元数据追加到模型上下文。升级此功能需重新运行安装脚本更新本地 MCP，并在 Chrome 扩展页重新加载插件。

Python snippet 内部限时 60 秒，整个 Python 进程（包含连接）限时 80 秒；命令限时 120 秒。单进程 stdout/stderr 各限 2 MiB，文件传输限 20 MiB。取消、断线和超时会回收执行进程；POSIX 会回收进程组，Windows 使用 `taskkill /T`。已完成的网页或文件操作不会回滚，重试前应先观察当前状态。

本地代码以当前用户身份运行，**不是 OS 沙箱**。文件工具限制到任务目录，但 shell 和 Python import 本身具有本机用户权限。插件设置页会明确说明这一点。服务要求随机 token，并拒绝普通网页 Origin；CDP 通道另使用单次随机 capability，且只暴露插件接管的任务标签页。

## Token 与费用统计

模型可以不返回 `usage`，任务仍会正常执行。本次任务和会话都没有用量数据时，结算区只显示一行提示。接口明确拒绝 `stream_options` 或 `include_usage` 时，插件会去掉该选项重试一次。

插件默认发送 `chat_template_kwargs: {"thinking": true}`。如果接口通过 HTTP 400 或 422 明确拒绝该字段，插件会去掉它重试。普通和流式响应都优先读取 `reasoning_content`，该字段为空时读取 `reasoning`，并统一用 `reasoning_content` 回传历史。

流式响应只接受 `index=0` 的单个候选结果，必须收到 `finish_reason` 为 `stop` 或 `tool_calls` 的结束标记。`[DONE]` 仅结束读取。工具调用按索引拼接并整批校验，每个调用都需要唯一 ID、工具名称和完整的 JSON 对象参数。校验失败时整批不执行。

模型返回 `finish_reason` 后，插件最多再等 5 秒接收可选的用量数据。生成期间连续 120 秒没有数据会触发超时。如果响应中断，插件不会自动重放已开始接收的工具调用。

任务完成、等待用户、停止或报错时，结算显示本次任务和会话累计的缓存命中输入、未命中输入、输出 token 及预估成本。当前上下文 token 单独显示，不作为累计输入用量。每次 API 返回的 usage 会保存，继续会话不会重复计算上一任务。

按指定的 DeepSeek Flash 费率估算，单位为人民币／百万 token：

| 时段 | 输入缓存命中 | 输入缓存未命中 | 输出 |
| --- | ---: | ---: | ---: |
| 空闲 | 0.02 | 1 | 4 |
| 高峰 | 0.04 | 2 | 8 |

使用每次请求开始时的北京时间：周一至周五 09:00–12:00、14:00–18:00 为高峰（结束时刻不包含），其余为空闲。按简化规则不处理节假日及调休，周末始终为空闲。跨时段请求按各自开始时间计算，最后汇总；这是指定费率下的估算，不读取服务商账单，也不随所选模型自动更换价格。

优先读取 [DeepSeek 缓存 usage 字段](https://api-docs.deepseek.com/guides/kv_cache/)，兼容 `prompt_tokens_details.cached_tokens`。未返回缓存明细时显示未知输入及费用区间；未返回完整 usage 时标注统计不完整，不将缺失值视为免费。旧会话没有缓存明细时不反推历史费用，累计范围标为“自启用统计起”。

## 本次 harness 同步

`harness-sync.json` 记录参考源码及 SHA-256，用于后续核对。

默认原生工具配置与 browser_venus 的 `configs/default.yaml` 对齐。系统消息渲染静态核心策略，任务正文作为首条 user 消息。用户主动添加的图片随任务发送。工具结果和运行状态按原值发送至配置的模型端点，与 harness 的 `redact_sensitive: false` 一致。浏览器截图由观测工具回包提供，初始状态和压缩边界上的独立状态不进入消息。新一次运行从第 1 步开始组装模型历史，会话界面保留历史记录，工作目录继续复用。

插件使用原生 function tools；未接入 Python harness 的 XML/ling/其他文本调用协议、reflection 专用 prompt 或 YAML 的自定义 prompt_file 切换。修改仓库中的 prompt 后执行 `python3 scripts/sync-prompts.py`；要重新从上游同步，可执行：

```sh
python3 scripts/sync-prompts.py --source /path/to/browser_venus/prompts
python3 scripts/sync-prompts.py --check
```

发布构建会检查生成模块与原始 prompt 是否一致，防止只改模板却打包旧策略。

- 语义 DOM 采集脚本直接同步新版 `snapshot.py`：支持 `preserveRefs`、表格/选项的 bold/normal 字重。在页面主环境采集 React `onClick` / `onClickCapture` 和原生 `onclick` 自定义控件，输出 `clickable`、`ref` 和 `click-source`；采集不会调用点击处理器。
- `snapshot(ref=...)` 找不到元素时，附带 fallback 说明并重新采集全页；重复 ref 或不可见元素仍报错。下拉选项操作保持严格校验，不使用此回退。
- 每个非空、非终止工具批次在末尾缺少观察工具时自动追加 `snapshot`。连续调用同一种观察工具时保留最后一次。GUI 坐标使用 0 到 999 的归一化截图坐标。
- iframe 在所属 DOM 元素下原位展开，保留父子 frame ID；每个 frame 独立计算 5 层深度，不把已捕获 iframe 藏在折叠祖先下。区域 snapshot 可包含区域内的子 frame。
- snapshot 总时限 3 秒，子 frame 采集限时 1 秒；部分捕获会明确标注，不在未知结果后继续分配可能重复的 ref。`find_pattern` 搜索完整语义树并保留 frame/祖先路径。
- 原生 alert/confirm/prompt/beforeunload 通过观察到的 ID 调用 `handle_dialog`。弹窗打断 browser_code 后，剩余 Python 语句取消，不自动接受或重复触发操作。
- 插件默认每 50 步压缩一次，保留旧轮次的 `<conclusion>` 和任务工具调用及其结果。近期原生工具调用和回包成对保留，当前运行状态并入最后一条工具回包。
- 默认开启 token 压力压缩。上下文窗口默认为 262144，输出预算（`max_tokens`）为 16384，预留为 65536。按 `min(窗口 × 0.8, 窗口 − 输出预算 − 预留)` 计算，默认估算输入超过 180224 token 就会提前压缩，并重新计算 50 步间隔。清空上下文窗口并保存可关闭压力压缩，仅按步数压缩。
- 开启压力压缩后，到达压缩节点时还会按上一批工具结果的大小预估下一批开销。如果当前估算或加上这笔开销后超过阈值，只保留最近三分之一的摘要。只有裁剪后的当前估算仍超预算才会报错。
- 插件按序列化文本的 UTF-8 字节数除以 3 估算基础 token，另计图像和消息开销。工具 schema 计入文本。历史稳定时使用上一轮实测 prompt/completion tokens 加增量，压缩后重新校准。编译和压缩记录会写入事件日志。

## MCP 协议

这是 **MCP 2025-11-25 的自定义 WebSocket transport**，不是 Streamable HTTP 或 SSE。实现 `initialize`、`notifications/initialized`、`ping`、`tools/list`、`tools/call` 和 `notifications/cancelled`。通用 MCP 客户端需要支持此 transport，不能把本地址当成 HTTP MCP 地址直接添加。

- endpoint：`ws://127.0.0.1:<实际端口>/mcp`（首次首选 `38765`，以启动输出为准）
- initialize：`params._meta["venus/token"]` 携带密钥。
- tools/call：`params._meta.conversationId` 选择任务目录，browser_code 另需 `targetId`。
- 私有扩展方法：`venus/workspace`、服务反向请求 `venus/cdp` / `venus/cdp_reset`，以及插件通知 `venus/cdp_event`。
- 工具执行失败返回 MCP `isError`；协议错误返回 JSON-RPC error。客户端断线不自动重试有副作用的调用。

规范参考：[MCP transports](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)、[Playwright connect_over_cdp](https://playwright.dev/python/docs/api/class-browsertype#browser-type-connect-over-cdp)、[uv 安装](https://docs.astral.sh/uv/getting-started/installation/)。

## 开发与验证

开发环境需要 Python 3.11+、Node.js 22+；插件运行时不需要 Node.js：

```sh
python3 -m venv .venv
.venv/bin/pip install -e ./local-mcp aiohttp
.venv/bin/venus-mcp
```

另一个终端：

```sh
npm test
npm run check
VENUS_HARNESS_ROOT=/path/to/browser_venus python3 tests/context_parity.py
.venv/bin/python -m unittest discover -s local-mcp/tests -v
VENUS_TEST_CHROME=/path/to/chrome .venv/bin/python tests/local_mcp_integration.py
VENUS_TEST_CHROME=/path/to/chrome .venv/bin/python tests/token_settlement_integration.py
VENUS_TEST_CHROME=/path/to/chrome .venv/bin/python tests/artifact_cards_integration.py
VENUS_TEST_HEADED=1 VENUS_TEST_CHROME=/path/to/chrome .venv/bin/python tests/background_browser_integration.py
npm run build
```

集成测试使用真实 Chrome 扩展、本地 MCP 和确定性模拟模型，不调用付费模型 API。它验证 Python 页面/iframe 操作、文件上传、下载进入本机目录、重连、弹窗和完整模型工具循环。

`token_settlement_integration.py` 验证真实结算页面、刷新后的历史恢复、继续任务的累计用量及输出截断时的费用记录。

`artifact_cards_integration.py` 验证真实产物卡片、新增与更新识别、打开目录按钮、历史恢复、文件删除及停止后的产物保留；测试只模拟 OS 文件管理器启动，不会打开桌面窗口。

`background_browser_integration.py` 使用独立 Chrome 窗口模拟用户前台工作，验证后台导航、Python 输入点击、标签切换、新窗口链接、`window.open`、POST 表单、截图、隐藏侧边栏继续执行及结束后恢复网页行为。Linux 无显示环境可用 `xvfb-run -a env VENUS_TEST_HEADED=1 ...` 运行；无头模式只能验证基线状态，不能替代有界面窗口焦点测试或 Mac 桌面验收。

`npm run build` 生成 `dist/venus-browser-agent-2.0.0.zip` 和 SHA-256 校验文件。压缩包包含中英文 README、可加载插件、一键安装脚本与独立 Python 服务源码。打包采用白名单，排除 API Key、`.local.json`、本机环境和任务文件。
