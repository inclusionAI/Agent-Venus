# Venus Browser Agent v2.0.0

**简体中文** | [English](./README_EN.md)

在 Chrome 侧边栏输入任务，Venus 会操作网页，通过电脑上的 MCP 服务执行命令、运行 Python 并生成文件。

**演示 · LeetCode 第 76 题「最小覆盖子串」**

Venus 在网页上编写 Python 代码，运行示例并提交，全部 268 个测试用例通过。

[![Venus 在力扣编辑器中写入代码、运行测试并提交通过](./docs/leetcode-demo.gif)](./docs/leetcode-demo.gif)

**演示 · 撰写企业尽调报告**

Venus 搜索铁马量子的公开资料，查阅工商变更记录和新闻报道，生成 Word 和 PDF 两个版本的尽调报告。

[![Venus 查阅企业资料、生成 Word 和 PDF 报告，随后在 Word 中展示报告封面和内页](./docs/due-diligence-demo.gif)](./docs/due-diligence-demo.gif)

**MCP 只需安装一次。** 安装成功后它会在后台运行，下次登录电脑时自动启动。平时直接打开 Chrome 使用插件即可，可以关闭安装窗口。

- 第一次使用，按下面的 [首次安装](#首次安装) 操作。
- 已经装过，想开启服务、找回密钥或解决连接失败，直接看 [管理后台服务](#管理后台服务)。

## 首次安装

### 1. 安装并启动 MCP

准备 Chrome 125 或更高版本，下载并完整解压发行包 `venus-browser-agent-2.0.0.zip`。安装需要联网，默认使用国内镜像，会自动准备 Python 环境。也可以直接在源码仓库根目录安装。

**Windows** 打开解压后的文件夹，在资源管理器地址栏输入 `powershell` 并回车。保留完整目录，在打开的窗口中运行以下命令。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

离线发行包使用同一条命令。脚本会自动识别同级的 `offline` 目录，校验并使用随包提供的 Python、uv 和依赖。

**macOS / Linux** 打开终端，进入包含 `install.sh` 的文件夹。macOS 上可以输入 `cd` 和一个空格，把解压后的文件夹拖进终端，按回车。然后运行以下命令。

```sh
sh install.sh
```

PDF、DOCX 和 PPTX 均在插件内处理。**默认安装不调用 Homebrew 或 APT，也不安装 Poppler、LibreOffice、Tesseract 或 OCR 语言包。** Python 和依赖仍需从可访问的源下载，已有环境和缓存可复用。

macOS / Linux 需要额外的本机转换功能时，可用 `VENUS_DOCUMENT_TOOLS=auto sh install.sh` 尝试补装 Poppler，或用 `VENUS_DOCUMENT_TOOLS=required sh install.sh` 同时要求 LibreOffice、Tesseract 和中英文 OCR 数据。这两个选项可能启动 Homebrew 或 APT，需要联网和管理员权限。Windows 脚本不安装系统文档工具。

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

1. 默认模型为 `Agent-Venus-35BA3B`，API Key 预填字面值 `EMPTY`，API URL 为 `https://venusapi.alipay.com/router/agent-venus-35ba3b/v1/chat/completions`。使用其他服务时请替换这三项。按模型规格确认上下文窗口、输出预算和预留，点击「测试连接」验证模型。默认最大步数为 200，温度为 1.0。升级后会保留已保存的设置。
2. 本地服务地址默认留空。从安装窗口复制「本地服务地址」和「本地服务连接密钥」。这里的密钥由本机 MCP 生成，与模型的 API Key 分开填写。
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

安装器默认优先使用国内镜像。配置仅对本次安装有效，不修改系统 pip 配置。

首次在线安装时，Windows、macOS 和 Linux 脚本优先使用本机 Python 3.11 或更高版本，通过 `venv` 创建独立环境，用环境内的 pip 安装依赖。升级时优先复用已有的 MCP 虚拟环境，缺少 pip 时尝试用 `ensurepip` 离线补齐。请保留该环境依赖的基础 Python。安装器不会删除之前安装的 uv 或 Python。

无法准备可用的虚拟环境时，脚本才会使用 uv，复用或下载由 uv 管理的 Python 3.12。使用本机 Python 时，包索引按 `UV_DEFAULT_INDEX`、`UV_INDEX_URL`、`PIP_INDEX_URL` 的顺序选择。指定索引后，安装失败不会自动切到其他源。

- macOS 和 Linux 上，uv 先使用[中科大 GitHub Release 镜像](https://mirrors.ustc.edu.cn/help/github-release.html)。如果安装脚本或二进制包下载失败，包括 HTTP 403，会尝试[清华 PyPI 镜像](https://mirrors.tuna.tsinghua.edu.cn/help/pypi/)的 uv 0.9.5 wheel，按 [PyPI 官方发布记录](https://pypi.org/project/uv/0.9.5/)校验 SHA-256 再解压。支持 Apple Silicon、Intel Mac 和 Linux x86_64、ARM64，无需预装 Python。如果缺少解压或校验工具、平台不匹配或镜像不可用，会自动尝试官方安装脚本。
- Python 3.12 先尝试中科大，失败后切换到 uv 默认的官方下载地址。Python 包和构建依赖先使用清华，失败后重试官方 PyPI。
- 如果看到 403 后出现“正在尝试”，请等脚本运行结束。安装成功后会打印本地服务地址和连接密钥。

**Windows** 需要下载 uv 时，会根据 x64 或 ARM64 架构选择安装包，优先使用清华镜像，失败后重试官方 PyPI。脚本校验 SHA-256 后提取 `uv.exe`。

镜像不可用时可切回官方源（仍保留显式设置的镜像变量）：

```sh
VENUS_DOWNLOAD_SOURCE=official sh install.sh
```

Windows 对应命令：

```powershell
$env:VENUS_DOWNLOAD_SOURCE = 'official'
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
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

显式指定 uv 下载地址、Python 镜像或包索引后，在线安装脚本不会为对应步骤自动换源。各下载源都需要联网。中科大仅保留最新 release，`install.sh` 首次下载 Python 前会刷新安装目录内的旧 uv，减少版本不匹配。uv 或 Python 下载失败不会停止已运行的 MCP 服务。

安装器会打印所选的 Python 或 uv 版本。uv 官方安装脚本使用 0.9.5。Playwright 固定为 1.56.0，websockets 固定为 15.0.1。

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

`gui.drag` 的 `start` 和 `end` 都是截图上的 `[x, y]` 坐标，取值范围为 0 到 999。单次拖动可以省略 `phase`，默认到终点松开左键。要分段拖动，先调用 `gui.drag({"start":[100,300],"end":[400,300],"phase":"dragging"})`，再在同一标签页调用 `gui.drag({"start":[400,300],"end":[700,300],"phase":"end"})`。中间可以截图或查看快照，下一段从上一段的终点继续。

快照会标注 Monaco、CodeMirror 5/6、Ace、ProseMirror 和 Slate 等可见编辑器。使用 `gui.type` 输入多行文本前，先聚焦编辑区。插件会通过编辑器接口或页面内粘贴事件插入文本，保留缩进和空行。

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
- `review_file` 按行读取文本，按单元格读取 Jupyter 笔记本。可用从 1 开始的 `offset` 和 `limit` 分段，常规文本预算为 25,000 个估算 token 和 256 KiB。单独调用时可用 `allow_large: true` 申请剩余上下文。图片会缩放。PDF、DOC/DOCX、PPT/PPTX 支持 `mode` 和 `pages`，每次最多 20 页，可传 `"3-7"` 或 `[1,3,5]`。Excel 用 `command` 和 openpyxl 读取。
- 不超过 20 MiB 的 PDF 通过插件内置的 [PDF.js](https://github.com/mozilla/pdf.js) 在本机解析。默认读取 10 页以内的全部页面，更长的文件默认读取前 5 页。`auto` 和 `text` 模式优先返回文字，对没有可读文字的页面附上图片，交给所配置的视觉模型识别。复杂表格、多栏或有水印的扫描件建议用 `mode: "image"` 核对。图片长边为 1080 像素。工具只向模型返回选定页面的文字或图片，不附加 PDF 原件。超过 20 MiB 时可拆分文件，或使用已安装的 Poppler 处理。
- DOCX 和 PPTX 默认在 Chrome 隐藏沙箱内生成前 5 页静态预览，图片会随工具结果发给所配置的模型。渲染期间不打开标签页，不调用在线预览服务。DOCX 页码是预览页码，分页和字体可能与 Word 不同。PPTX 按实际幻灯片顺序选页，复杂图表、母版和特效可能有差异，不播放动画。
- 仅核对内容时，用 `mode: "text"`。DOCX 不传 `pages` 时直接读取正文和表格，PPTX 可按 `pages` 读取文字和表格。旧版 DOC/PPT、指定页码的 DOCX 文本提取仍需 LibreOffice 和 Poppler。Office 浏览器预览上限为文件 20 MiB、解压后单个部件 8 MiB、选取的部件合计 40 MiB。超限或渲染失败时会尝试本机 LibreOffice 转换。
- 旧版 JavaScript 插件的浏览器私有文件不会自动批量迁移到本机目录；升级后旧会话计划会同步，历史对话仍在插件存储中。

任务完成、等待用户、停止或报错后，“本次产物”卡片只列出任务工作区根目录 `submit/` 及其子目录中本次新增或更新的文件。目录外的文件即使被最终回答提及，也不会出现在卡片、计数或搜索结果中。此规则也适用于历史会话。文件仍保留在原处。

卡片默认展开最多 5 个文件，优先匹配最终回答中的明确路径，其次是无重名的完整文件名，再按 Word、Excel、PPT、PDF 等类型排序。展开后可按文件名或路径搜索。脚本、日志、截图和原始数据等默认归入“过程文件”，最终回答明确提到时可优先展示。隐藏文件、依赖目录和常见临时文件仍按原规则排除。

点击卡片的“打开所在文件夹”，本地服务会再次校验文件位置，然后调用 Finder、资源管理器或 Linux 文件管理器；不会打开文件本身或下载副本。产物区域始终提供“打开任务文件夹”，便于查看全部文件。文件被移动、删除，或服务工作目录发生变化时会明确提示。目录扫描有数量和时间上限，未扫描完整时会提示。产物收集不会修改运行 prompt，也不会把扫描元数据追加到模型上下文。升级此功能需重新运行安装脚本更新本地 MCP，并在 Chrome 扩展页重新加载插件。

浏览器 Python 代码执行限时 6 秒，整个子进程（包含连接）限时 9 秒。同步阻塞代码可能持续到子进程被终止。命令执行限时 3 秒。stdout 和 stderr 完整返回，文件传输限 20 MiB。取消、断线和超时会回收执行进程；POSIX 会回收进程组，Windows 使用 `taskkill /T`。已完成的网页或文件操作不会回滚，重试前应先观察当前状态。

插件每 20 秒检查一次本地服务心跳，每次等待 10 秒。连续 3 次未收到响应才判定心跳超时，期间收到有效服务消息会重置计数。连接实际断开时会立即结束等待。请求超时提示会显示操作名称和等待时长。

本地代码以当前用户身份运行，**不是 OS 沙箱**。文件工具限制到任务目录，但 shell 和 Python import 本身具有本机用户权限。插件设置页会明确说明这一点。服务要求随机 token，并拒绝普通网页 Origin；CDP 通道另使用单次随机 capability，且只暴露插件接管的任务标签页。

## Token 与费用统计

模型可以不返回 `usage`，任务仍会正常执行。本次任务和会话都没有用量数据时，结算区只显示一行提示。接口明确拒绝 `stream_options` 或 `include_usage` 时，插件会去掉该选项重试一次。

插件默认发送 `chat_template_kwargs: {"thinking": true}`。如果接口通过 HTTP 400 或 422 明确拒绝该字段，插件会去掉它重试。普通和流式响应都优先读取 `reasoning_content`，该字段为空时读取 `reasoning`，并统一用 `reasoning_content` 回传历史。

流式响应只接受 `index=0` 的单个候选结果，必须收到 `finish_reason` 为 `stop` 或 `tool_calls` 的结束标记。`[DONE]` 仅结束读取。工具调用按索引拼接并整批校验，每个调用都需要唯一 ID、工具名称和完整的 JSON 对象参数。校验失败时整批不执行。

主任务收到 `finish_reason=length` 时，插件会丢弃整批输出，在当前步骤保留已确认的进度并自动重试。第一次重试会提示模型缩短输出、拆分代码，第二次会要求只返回一个完整的小工具调用。重试不占用额外任务步数，每次请求的用量都会计入结算。连续 3 次截断（含首次请求）后任务停止。此时请检查「模型设置」中的「输出预算」和模型服务端的输出上限。

模型返回 `finish_reason` 后，插件最多再等 5 秒接收可选的用量数据。生成期间连续 120 秒没有数据会触发超时。如果响应中断，插件不会自动重放已开始接收的工具调用。

任务完成、等待用户、停止或报错时，结算显示本次任务和会话累计的缓存命中输入、未命中输入、输出 token 及预估成本。当前上下文 token 单独显示，不作为累计输入用量。每次 API 返回的 usage 会保存，继续会话不会重复计算上一任务。

按指定的 DeepSeek Flash 费率估算，单位为人民币／百万 token：

| 时段 | 输入缓存命中 | 输入缓存未命中 | 输出 |
| --- | ---: | ---: | ---: |
| 空闲 | 0.02 | 1 | 4 |
| 高峰 | 0.04 | 2 | 8 |

使用每次请求开始时的北京时间：周一至周五 09:00–12:00、14:00–18:00 为高峰（结束时刻不包含），其余为空闲。按简化规则不处理节假日及调休，周末始终为空闲。跨时段请求按各自开始时间计算，最后汇总；这是指定费率下的估算，不读取服务商账单，也不随所选模型自动更换价格。

优先读取 [DeepSeek 缓存 usage 字段](https://api-docs.deepseek.com/guides/kv_cache/)，兼容 `prompt_tokens_details.cached_tokens`。未返回缓存明细时显示未知输入及费用区间；未返回完整 usage 时标注统计不完整，不将缺失值视为免费。旧会话没有缓存明细时不反推历史费用，累计范围标为“自启用统计起”。

## 跨任务技能库

升级时重新运行安装脚本并在 Chrome 重新加载插件。每次任务结束后，可以在结算区点击 **学习到技能库**。不点击就不会启动技能复盘。复盘使用当前模型，可能产生多次额外请求。按钮旁会显示进度、结果和用量，历史会话也能查看。

复盘范围截至你点击的那一轮。插件会附上同一会话中最近的用户输入、最终回答或求助，以及相关浏览器操作摘录。最多回看 24 轮，对话和操作摘录分别限制在约 16,000 和 10,000 字符，较长内容会截取。复盘会过滤地址、截图、快照和已有技能，但仍可能包含任务文本、工具参数及文件内容。仅在允许将这些记录发给当前模型时点击。

短任务会合并计划分段，便于把用户指导和后续操作联系起来。长任务最多审核 8 份记录，其中 1 份用于跨轮教学和操作概览，其余用于选中的计划分段。即使没有填写 `update_plan.experience`，也会检查对话中的教学。用户教过但尚未实践的方法只保存在复盘报告中。已操作但未确认最终结果的方法通过审核后可写入技能库，加载时会提醒核验。技能正文和评分理由支持中文、英文及中英混写。

展开 **复盘详情** 可查看提取和审核结果。**重试复盘** 会复用已完成的步骤。**重新复盘** 会再次请求模型并与现有技能合并，同一轮操作不会重复增加支持次数。这两种操作都可能产生额外费用。

首次安装时技能库为空，插件会隐藏技能搜索和加载工具。点击“学习到技能库”并成功写入第一条经验后，新任务就能搜索它。

本机默认将审核记录、站点 `knowledge.json` 和 `SKILL.md` 保存在 `~/.venus-mcp/skills/`，重装服务会保留。技能库非空时，插件会要求模型在首步同时提交计划和 `search_skills`。若调用缺失或无效，插件最多重试两次。第三次仍未通过时，本次任务会跳过技能搜索和加载，第三次回复中的其他工具调用按常规校验后执行。下一次任务会重新启用技能。每次任务最多搜索 3 次，每次最多 3 个关键词查询，每个查询最多返回 3 条。后续可用 `load_skills` 加载本次任务此前任意一步命中的条目，总预算 24,000 字符。步骤卡片显示搜索词、命中数和加载的技能名称。可用服务环境变量 `VENUS_SITE_SKILL_DIR` 指定独立技能库。

`browser_code` 支持可复用脚本。首次传 `code`、`script_path` 和 `params`，后续只传工作区脚本路径和新参数。执行前会重新读取并检查脚本，源码上限为 50,000 字符。模型用同一个任务目录中的 `submit/` 存放最终交付文件。

## 本次 harness 同步

`harness-sync.json` 记录参考源码及 SHA-256，用于后续核对。

插件同步了 `browser_venus_dev` 的原生工具和提示词，按 `configs/venus.yaml` 开启结构化工作记忆，关闭 `fork_context`。系统消息渲染静态核心策略，当前任务正文放在历史问答和继承的记忆之后。用户主动添加的图片随任务发送。工具结果和运行状态按原值发送至配置的模型端点，与 harness 的 `redact_sensitive: false` 一致。浏览器截图由观测工具回包提供，初始状态和压缩边界上的独立状态不进入消息。新一次运行从第 1 步开始组装模型历史，会话界面保留历史记录，工作目录继续复用。

同一会话内的追问会带上此前的文字提问、最终回答和请求用户接管时的提问。历史问答默认最多占 8,192 个估算 token，优先保留最近几轮。最近一轮过长时，保留开头和结尾。上下文紧张时，模型可见的历史会进一步缩短，完整对话仍保存在本地。不会回放以往的工具调用、截图、页面快照、图片附件和推理过程。

插件从当前会话最近一次有记忆更新的运行继承结构化条目，包括待核查的 `@V` 风险。中间没有触发压缩的简短追问不会清空记忆。每次运行重新计算步数，旧步骤证据标记为 `run:<运行 ID>:step:<步数>`。读取历史不额外调用模型。新建会话会隔离问答、任务记忆和工作区，用户主动保存的跨任务技能仍可检索。升级后请重新运行安装脚本并重新加载扩展，旧版 MCP 只能配合插件延续文字问答。

同一会话中，每次发送新消息都会启动一次运行。新一轮首次成功调用的计划工具决定如何处理计划。`create_plan` 会先把旧计划备份到工作目录的 `.tmp/plans/`，再创建新的 `plan.json`。`update_plan` 会接着修改上一轮保存的计划。同一轮内不能用 `create_plan` 覆盖已建立或已接续的计划。

插件使用原生 function tools；未接入 Python harness 的 XML/ling/其他文本调用协议、reflection 专用 prompt 或 YAML 的自定义 prompt_file 切换。修改仓库中的 prompt 后执行 `python3 scripts/sync-prompts.py`；要重新从上游同步，可执行：

```sh
python3 scripts/sync-prompts.py --source /path/to/browser_venus_dev/prompts
python3 scripts/sync-prompts.py --check
```

发布构建会检查生成模块与原始 prompt 是否一致，防止只改模板却打包旧策略。

- 语义 DOM 采集脚本直接同步新版 `snapshot.py`：支持 `preserveRefs`、表格/选项的 bold/normal 字重。在页面主环境采集 React `onClick` / `onClickCapture` 和原生 `onclick` 自定义控件，输出 `clickable`、`ref` 和 `click-source`；采集不会调用点击处理器。
- `snapshot(ref=...)` 找不到元素时，按无参数的 `snapshot()` 重新采集全页，调用记录和模型上下文也按无参数保存。重复 ref 或不可见元素仍报错。下拉选项操作保持严格校验，不使用此回退。包含空白字符的 ref 也按无参数处理。若语义快照的序列化结果无效，插件会在原时限内尝试通过 CDP 直接读取全页。
- 只有浏览器交互之后缺少观测时，才检查是否需要补 `snapshot`。只读 Python、命令、计划和技能操作不会单独触发。与上次自动快照相同的内容不进入历史。连续调用相同观测工具时保留最后一次。快照上限为 100,000 字符。`command` 和 `browser_code` 的结果与错误不再按 5,000 字符截断。GUI 坐标范围为 0 到 999。
- iframe 在所属 DOM 元素下原位展开，保留父子 frame ID；每个 frame 独立计算 4 层深度，不把已捕获 iframe 藏在折叠祖先下。区域 snapshot 可包含区域内的子 frame。
- snapshot 总时限 3 秒，子 frame 采集限时 1 秒；部分捕获会明确标注，不在未知结果后继续分配可能重复的 ref。`find_pattern` 搜索完整语义树并保留 frame/祖先路径。
- 原生 alert/confirm/prompt/beforeunload 通过观察到的 ID 调用 `handle_dialog`。弹窗打断 browser_code 后，剩余 Python 语句取消，不自动接受或重复触发操作。
- `update_plan` 成功后，如果节点实际转为 `completed` 或 `blocked`，插件会在下一步检查预计输入量。只有超过上下文窗口的 66% 才按计划压缩并更新结构化记忆。默认窗口为 262,144 个 token，从 173,016 个 token 起触发。未达到门槛的状态变化不会在后续步骤补触发。压缩时保留本批操作、任务工具调用和已加载技能。结构化工作记忆会额外调用一次当前模型，增量记录进度、事实、产物、阻碍、数据约定和后续操作等，默认注入预算为 8,192 个估算 token。更新失败时保留上次记忆，提供近期结果并在下个压缩点补处理。工作目录的 `.tmp/memory/` 保存本次运行的记忆视图和增量日志。
- `@V1` 等风险条目记录可能影响交付的证据缺口或矛盾。交付前，模型应核对引用的记录，修正缺乏依据的结论或说明尚未解决的问题。计划完成本身不会清除风险。可在 `.tmp/memory/working_memory.json` 的 `entries` 中查看 `V1` 等条目，在同目录的 `memory_history.jsonl` 中查看变更。上下文中的风险列表最多使用 450 个估算 token，且不超过记忆预算的三分之一。`@V0` 表示部分风险因空间不足暂未显示，完整条目仍保存在磁盘。
- 默认开启 token 压力压缩。窗口为 262144，输出预算为 16384，预留 65536。输入估算超过 `min(窗口 × 0.8, 窗口 − 输出预算 − 预留)`（默认 180224）时触发。清空窗口配置会关闭压力压缩，计划压缩仍按默认窗口的 66% 判断。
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
VENUS_HARNESS_ROOT=/path/to/browser_venus_dev python3 tests/context_parity.py
.venv/bin/python -m unittest discover -s local-mcp/tests -v
VENUS_TEST_CHROME=/path/to/chrome .venv/bin/python tests/local_mcp_integration.py
VENUS_TEST_CHROME=/path/to/chrome .venv/bin/python tests/token_settlement_integration.py
VENUS_TEST_CHROME=/path/to/chrome .venv/bin/python tests/artifact_cards_integration.py
VENUS_TEST_HEADED=1 VENUS_TEST_CHROME=/path/to/chrome .venv/bin/python tests/background_browser_integration.py
npm run build
```

集成测试使用真实 Chrome 扩展、本地 MCP 和确定性模拟模型，不调用付费模型 API。它验证 Python 页面/iframe 操作、文件上传、下载进入本机目录、重连、弹窗和完整模型工具循环。旧版 JavaScript 集成用例保存在 `tests/legacy-v2/` 供迁移参考，不属于当前测试套件。

`token_settlement_integration.py` 验证真实结算页面、刷新后的历史恢复、继续任务的累计用量及输出截断时的费用记录。

`artifact_cards_integration.py` 验证真实产物卡片、新增与更新识别、打开目录按钮、历史恢复、文件删除及停止后的产物保留；测试只模拟 OS 文件管理器启动，不会打开桌面窗口。

`background_browser_integration.py` 使用独立 Chrome 窗口模拟用户前台工作，验证后台导航、Python 输入点击、标签切换、新窗口链接、`window.open`、POST 表单、截图、隐藏侧边栏继续执行及结束后恢复网页行为。Linux 无显示环境可用 `xvfb-run -a env VENUS_TEST_HEADED=1 ...` 运行；无头模式只能验证基线状态，不能替代有界面窗口焦点测试或 Mac 桌面验收。

`npm run build` 生成 `dist/venus-browser-agent-2.0.0.zip` 和 SHA-256 校验文件。压缩包包含中英文 README、可加载插件、一键安装脚本与独立 Python 服务源码。打包采用白名单，排除 API Key、`.local.json`、本机环境和任务文件。无需运行旧版 playwright-crx 构建。发布前建议在目标 macOS / Windows 机器分别执行安装和集成验收。
