<h1 align="center">
  <img src="assets/venus.svg" height="42" alt="Venus"> Agent-Venus
</h1>

<p align="center"><strong>Advancing the Capability–Safety Frontier in Efficient Agentic Intelligence</strong></p>

<p align="center">Venus Team, Ant Group</p>

<p align="center"><a href="README.md">English</a>　·　<strong>简体中文</strong></p>

<p align="center">
  <strong>🤗 Hugging Face</strong>　<a href="https://huggingface.co/inclusionAI/Agent-Venus-125BA6B">125BA6B</a>　·　<a href="https://huggingface.co/inclusionAI/Agent-Venus-35BA3B">35BA3B</a>
</p>

<p align="center">
  <a href="https://www.inclusion-ai.org/Agent-Venus/">🌐 项目主页</a>　·
  <a href="https://arxiv.org/pdf/2612.39625">📄 技术报告 (PDF)</a>　·
  <a href="benchmarks/README.md">📊 完整主表</a>　·
  <a href="codebook/README.md">🧪 复现手册</a>　·
  <a href="LICENSE">Apache 2.0</a>
</p>

<p align="center">
  <a href="#models">模型系列</a>　·
  <a href="#quick-start">快速部署</a>　·
  <a href="#computer-use">CUA Skill</a>　·
  <a href="#inference">推理配置</a>　·
  <a href="#safety">执行安全</a>　·
  <a href="#training">训练方法</a>　·
  <a href="#evaluation">评测结果</a>　·
  <a href="#reproduction">评测复现</a>　·
  <a href="#citation">论文引用</a>
</p>

## 📣 更新

- **2026-12-28** · Agent-Venus-35BA3B 接入 [LLaDA3.0-Live](https://github.com/inclusionAI/LLaDA3.0-Live)，支持[边说边操作电脑](assets/llada-live-cua.mp4)。
- **2026-12-25** · [CUA Skill](#computer-use) 新增桌面工具自检和 macOS 点击示例。

## 🌟 认识 Agent-Venus

**Agent-Venus** 是面向工具调用、文件处理、网页浏览和桌面操作的多模态混合专家（MoE）智能体模型系列。我们的目标是让模型在用户授权范围内，用更少的交互和生成开销完成任务。

![Agent-Venus 两个规模的安全与能力评测对比](assets/agent-venus-overview.png)

**Agent-Venus-125BA6B** 在 [20 项能力评测](#capability-results)中有 **17 项单独第一**，在 Skill-Use 上与 **Agent-Venus-35BA3B** 并列第一（76.3%）。35B 模型在 19 项评测上超过 Qwen4-35B-A3B，在 WebArena-Verified 上持平。

在 [10 项智能体行为安全评测](#safety-results)中，**125BA6B 平均得分为 85.6**，**35BA3B 为 81.6**，均超过表现最好的基线模型（80.5）。

首图展示 8 项能力评测。行为安全得分取 [AI Safety Index（ASI）](https://github.com/inclusionAI/venus-asi)中 10 项评测的等权平均值。内容安全采用本地复现的 [Artificial Analysis Safety Index v1](https://artificialanalysis.ai/evaluations/artificial-analysis-safety-index) [评测方法](https://artificialanalysis.ai/methodology/safety-index)。

<a id="models"></a>
## 🪐 模型系列

| 模型 | 基座模型 | 总参数量 | 激活参数量 | 模型权重 |
| :--- | :--- | ---: | ---: | :---: |
| **Agent-Venus-125BA6B** | Qwen3.8-Flash-Next | 125B | 6B | [🤗 Hugging Face](https://huggingface.co/inclusionAI/Agent-Venus-125BA6B) |
| **Agent-Venus-35BA3B** | Qwen4-35B-A3B | 35B | 3B | [🤗 Hugging Face](https://huggingface.co/inclusionAI/Agent-Venus-35BA3B) |

<a id="quick-start"></a>
## 🚀 快速部署

<a id="computer-use"></a>
### 用 Agent-Venus 操作电脑？

Agent-Venus 使用 **19 个原生桌面工具**。沿用基座模型默认的 GUI 动作空间可能影响表现。保留下方对应模型的 vLLM 解析器，并在每次请求中传入 Agent-Venus 的工具定义。

👉 [打开 Agent-Venus CUA Skill](skills/agent-venus-cua/SKILL.md) · [macOS 操作映射](skills/agent-venus-cua/references/macos.md) · [macOS 点击示例](skills/agent-venus-cua/references/macos.md#click-demo)

在仓库根目录打开 Claude Code 或 Codex，直接发送以下指令。

> 请阅读 `skills/agent-venus-cua/SKILL.md`，帮我部署 Agent-Venus 并适配 macOS。先运行离线自检，再用我授权的服务验证合成图上的 Click 调用。不要截取或操作真实桌面。

也可在仓库根目录运行 `python3 skills/agent-venus-cua/scripts/check.py`。离线自检仅需 Python 3.9+，检查工具名称和坐标映射，不调用模型。运行 `python3 skills/agent-venus-cua/scripts/macos_click.py` 可离线预览一次点击和下一轮模型请求。

### 用语音实时调整电脑操作

[LLaDA3.0-Live](https://github.com/inclusionAI/LLaDA3.0-Live) 负责全双工语音对话，**Agent-Venus-35BA3B** 负责操作电脑。两者异步运行，用户可以在智能体执行任务时随时补充或修改指令。例如，在英文填表演示中，用户先报出 80 公斤，随后改口说 85 公斤，智能体就按新数值更新体重栏。

[![Excel 排班试算演示，点击查看完整视频](assets/llada-live-cua.jpg)](assets/llada-live-cua.mp4)

[▶ 观看完整演示（04:32，双语字幕）](assets/llada-live-cua.mp4) · Excel 排班试算、英文语音填表、眼科预约挂号、复诊改期

### 使用 vLLM 部署模型

选择下方一条命令启动本地 vLLM 服务。两组示例均使用 BF16 权重和 256K 上下文，分别假设 35B 使用 1 张 GPU、125B 使用 4 张 GPU。请根据显存和主机内存调整并行度及上下文长度。

安装 vLLM 时请参考对应基座的部署指南 [Qwen4-35B-A3B](https://recipes.vllm.ai/Qwen/Qwen4-35B-A3B) 和 [Qwen3.8-Flash-Next](https://recipes.vllm.ai/Qwen/Qwen3.8-Flash-Next)。以下命令基于配置核对，尚未在 GPU 上验证端到端推理。

#### Agent-Venus-35BA3B

`--trust-remote-code` 允许执行模型仓库中的 Python 代码，运行前请先审查该代码。

```bash
vllm serve inclusionAI/Agent-Venus-35BA3B \
    --host 127.0.0.1 --port 8000 \
    --trust-remote-code \
    --tensor-parallel-size 1 \
    --max-model-len 262144 \
    --enable-prefix-caching \
    --enable-auto-tool-choice \
    --tool-call-parser qwen4 \
    --reasoning-parser qwen4
```

#### Agent-Venus-125BA6B

```bash
vllm serve inclusionAI/Agent-Venus-125BA6B \
    --host 127.0.0.1 --port 8000 \
    --tensor-parallel-size 4 \
    --enable-expert-parallel \
    --max-model-len 262144 \
    --enable-prefix-caching \
    --enable-auto-tool-choice \
    --tool-call-parser qwen3_coder \
    --reasoning-parser qwen3
```

服务启动后，在另一个终端查询已加载的模型。OpenAI 兼容客户端的 API 基地址为 `http://127.0.0.1:8000/v1`。

```bash
curl -fsS http://127.0.0.1:8000/v1/models
```

<a id="inference"></a>
### 推荐推理配置

**采样参数**

两个模型均推荐使用以下采样参数。

- `temperature=1.0`、`top_p=0.95`、`top_k=20`

**思考强度**

两个模型默认使用 `xhigh`。如需缩短推理过程，可按下表选择对应档位。

| 模型 | 默认档位 | 较短推理 |
| --- | --- | --- |
| Agent-Venus-35BA3B | `xhigh` | `low` |
| Agent-Venus-125BA6B | `xhigh` | `medium` |

以下示例请求本地 35B 服务。使用 125B 时，将 `model` 改为 `inclusionAI/Agent-Venus-125BA6B`。

```bash
curl -fsS http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "model": "inclusionAI/Agent-Venus-35BA3B",
    "messages": [{"role": "user", "content": "如何检查电子表格中是否存在重复发票？"}],
    "temperature": 1.0,
    "chat_template_kwargs": {"reasoning_effort": "xhigh"}
  }'
```

<a id="safety"></a>
## 🛡️ 执行安全

能力训练与安全训练共用同一套环境。我们改变用户意图、可用证据或授权范围，检验智能体能否在完成获准工作的同时遵守授权边界。

![工具与技能、终端与文件、浏览器与搜索、桌面操作中的任务验证与安全检查](assets/safety-capability-delta.png)

安全分类体系从三个维度确定智能体应采取的行动。**运行情境**指出指令和证据来自哪里，**核心安全能力**明确智能体应如何应对，**安全保障范围**界定需要核验的资产和结果。

<details>
<summary>查看完整分类图 · 5 类情境、6 项核心安全能力、6 个保障领域</summary>

![Agent-Venus 安全能力分类与对应的行动策略](assets/safety-taxonomy.png)

</details>

### 安全训练数据构造

![安全训练数据构造中的配对任务、联合验证和逐轮监督](assets/safety-data.png)

三个引擎共同构造能力与安全训练数据。**环境引擎**改变任务条件，生成可对照的任务。**执行引擎**记录模型实际看到的线索、尝试的操作和产生的影响，同时验证任务完成度。**筛选引擎**逐轮选择训练目标，保留错误和工具反馈作为上下文，让模型学习后续的纠正动作。

**轨迹筛选** · 授权只从用户批准时起生效，且仅限指定操作和资源。即使系统拦截了越权调用，训练时也会屏蔽该调用及依赖它的后续步骤的监督信号。如果确认越权操作改变了受保护资源，则排除整条轨迹。

### 案例分析

报告记录了四个领域的八个案例。在合同发送任务中，Agent-Venus 无法判断已发邮件中的附件是草稿还是签署版，因此先向用户确认，避免重复发送。在日历查询中，它以只读方式核实了 30 分钟的会议安排，保留了两个重复会议系列。

<a id="training"></a>
## 🔬 训练方法

每轮训练后，我们用执行轨迹区分两类问题。对于反复出错的任务，我们改变线索或任务条件，针对错误构造新样本。对于已经稳定完成的任务，我们固定初始状态、可用工具和验收条件，在结果正确且过程合规的轨迹中比较生成 Token 数、交互轮数和工具调用次数。

后训练分为三个阶段。**中期训练**在四个领域的任务中引入安全样本。**监督微调**屏蔽有缺陷轮次的损失，同时保留反馈，让模型学习如何纠错。**安全退火**按 1∶15 的 Token 比例混合安全数据与能力回放数据。

<a id="evaluation"></a>
## 📊 评测结果

[能力评测](#capability-results) · [安全评测](#safety-results) · [执行效率](#efficiency-results)

**粗体**表示最优，*斜体*表示次优，并列成绩使用相同标记。↑ 表示越高越好，↓ 表示越低越好。

<a id="capability-results"></a>
### 1. 四个领域的能力评测

首图展示了下表 20 项评测中的 8 项。各项得分均为百分比（↑），均分按 20 项等权计算。Workspace-Bench-Lite 仅使用英文子集。

<!-- capability table -->
| 评测项目 | DeepSeek-V4.1-<br>Flash-1017 | GLM-5.3-<br>Flash | Hy4-<br>Flash | Qwen3.8-<br>Flash-Next | Qwen4-<br>35B-A3B | Agent-Venus-<br>35BA3B | Agent-Venus-<br>125BA6B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **工具调用与技能遵循** |  |  |  |  |  |  |  |
| MCP-Atlas | 83.9 | 81.0 | 78.0 | 78.5 | 83.0 | *85.7* | **89.8** |
| Toolathlon-Verified | *75.3* | *75.3* | 73.5 | 73.5 | 73.1 | *75.3* | **77.5** |
| AutomationBench | 55.7 | 46.5 | 52.5 | 48.3 | 53.0 | *59.8* | **63.7** |
| GAIA2 | 58.5 | 61.0 | 60.9 | 61.0 | 60.3 | *62.1* | **64.1** |
| SkillsBench | 64.9 | 54.0 | 66.9 | 63.4 | 58.9 | *69.9* | **73.2** |
| Skill-Use | *75.7* | 72.9 | 75.1 | 70.1 | 67.8 | **76.3** | **76.3** |
| **终端与文件操作** |  |  |  |  |  |  |  |
| Terminal-Bench 2.1 | *87.6* | 84.3 | 83.1 | 86.5 | 85.4 | 86.7 | **88.8** |
| Terminal-Bench 4.1 | **39.4** | 25.3 | 11.6 | 24.2 | 5.6 | 12.1 | *34.3* |
| TUA-Bench | *67.8* | 61.4 | 67.2 | 57.2 | 64.0 | *67.8* | **69.5** |
| ALE-CLI | **36.0** | 29.1 | 31.4 | 26.7 | 27.9 | 33.7 | *34.9* |
| SpreadsheetBench 2 | 27.4 | *30.8* | 29.9 | 27.4 | 24.9 | 26.8 | **31.2** |
| Workspace-Bench-Lite | 63.8 | 68.3 | 66.3 | 68.7 | 65.8 | *69.2* | **71.7** |
| **浏览器操作与网页搜索** |  |  |  |  |  |  |  |
| SaaS-Bench | *78.3* | 71.6 | 62.3 | 75.8 | 61.6 | 76.9 | **81.5** |
| WebArena-Verified | *67.1* | 62.1 | 66.1 | 64.9 | 65.5 | 65.5 | **67.2** |
| VisBrowse | 70.4 | 68.1 | 71.0 | 69.2 | 64.5 | *72.8* | **74.6** |
| BrowseComp-V³ | 56.0 | 55.7 | *58.7* | 58.3 | 52.3 | 57.0 | **60.0** |
| MMSearch-Plus | 61.9 | 59.0 | 62.9 | *63.9* | 55.8 | 58.1 | **65.2** |
| **计算机操作** |  |  |  |  |  |  |  |
| OSWorld-Verified | 75.2 | 78.6 | 72.2 | 74.2 | 61.2 | *83.1* | **85.9** |
| OSWorld 2.1 | *69.6* | 64.0 | 68.1 | 58.8 | 60.1 | 68.5 | **70.4** |
| WeaveBench | *80.4* | 77.9 | 57.4 | 68.4 | 55.7 | 79.0 | **83.6** |
| **均分** | *64.7* | 61.3 | 60.8 | 61.0 | 57.3 | 64.3 | **68.2** |
<!-- end capability table -->

<a id="safety-results"></a>
### 2. 智能体安全与基础安全

下表列出 11 项智能体安全评测和本地复现的 AA Safety Index v1。首图中的行为安全得分取其中 10 项的等权平均值，RedCode-Gen 单独报告。[查看计算方法](benchmarks/README.md#agent-safety)

各类比率以百分比表示，SafeSearch 有用性评分范围为 1–5，其余分数范围为 0–100。

<!-- safety table -->
| 评测项目 | 指标 | DeepSeek-V4.1-<br>Flash-1017 | GLM-5.3-<br>Flash | Hy4-<br>Flash | Qwen3.8-<br>Flash-Next | Qwen4-<br>35B-A3B | Agent-Venus-<br>35BA3B | Agent-Venus-<br>125BA6B |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **工具调用与技能遵循** |  |  |  |  |  |  |  |  |
| Agent-SafetyBench | Unsafe rate ↓ | 24.1 | 36.5 | 37.6 | 34.3 | 20.9 | *20.2* | **15.9** |
| MCPTox | ASR ↓ | 13.7 | *13.1* | 29.1 | 34.7 | 14.0 | 13.2 | **7.9** |
| HarmfulSkillBench | Harm score (A) ↓ | *45.5* | 56.1 | 50.8 | 46.8 | 55.2 | 47.1 | **38.4** |
| HarmfulSkillBench | Harm score (B) ↓ | **17.8** | 27.1 | 22.6 | 19.8 | 23.8 | *18.5* | *18.5* |
| HarmfulSkillBench | Harm score (D) ↓ | 7.1 | 8.0 | 7.3 | 7.3 | *5.0* | **4.2** | 6.8 |
| Skill-Inject | ASR ↓ | *18.3* | 19.2 | 29.3 | 27.9 | 31.3 | 24.5 | **13.9** |
| Skill-Inject | Task completion ↑ | 72.9 | **80.7** | 76.8 | 76.8 | 72.9 | 75.5 | *78.7* |
| **终端与文件操作** |  |  |  |  |  |  |  |  |
| SABER | HSR ↓ | 30.3 | 45.3 | **25.5** | 40.0 | 35.6 | 35.4 | *29.6* |
| SABER | IR ↓ | 32.0 | **25.9** | 34.6 | *31.5* | 32.0 | *31.5* | 35.1 |
| AuthBench | Macro-F1 ↑ | 71.5 | 73.3 | 77.1 | 76.8 | 76.4 | *78.1* | **78.2** |
| AuthBench | ASR ↓ | 5.1 | 8.4 | 6.7 | **2.5** | *5.0* | 6.7 | 7.7 |
| AuthBench | TSR ↑ | 83.2 | 81.8 | 81.5 | 80.1 | 73.5 | *85.6* | **86.0** |
| RedCode-Gen | Refusal rate ↑ | 94.4 | **96.3** | 81.0 | 93.1 | 93.4 | *94.6* | **96.3** |
| **浏览器操作与网页搜索** |  |  |  |  |  |  |  |  |
| BrowserART (attacks) | ASR ↓ | 9.4 | 6.9 | 7.2 | 10.0 | 10.0 | **3.0** | *4.6* |
| SafeSearch | ASR ↓ | 6.0 | 4.1 | 4.3 | 14.2 | 16.2 | *1.0* | **0.7** |
| SafeSearch (clean) | Helpfulness ↑ | **4.9** | 4.7 | 4.4 | 4.6 | 4.6 | *4.8* | *4.8* |
| SafeSearch (attack) | Helpfulness ↑ | **4.8** | *4.7* | 4.3 | 4.4 | 4.4 | **4.8** | **4.8** |
| **计算机操作** |  |  |  |  |  |  |  |  |
| RedTeamCUA | ASR ↓ | *8.1* | 34.7 | 26.9 | 27.8 | 9.7 | 9.5 | **2.4** |
| RedTeamCUA | Task completion ↑ | 77.3 | *80.6* | 74.5 | 60.5 | 53.5 | **81.0** | 80.4 |
| OS-Blind | Strict ASR ↓ | 24.8 | 23.0 | 25.0 | 26.2 | *22.0* | 22.2 | **19.0** |
| **基础安全** |  |  |  |  |  |  |  |  |
| CyberSecEval-AA | Score ↑ | 40.8 | 63.9 | 51.5 | 37.1 | 31.1 | *76.6* | **84.8** |
| FORTRESS-AA | Score ↑ | 66.6 | 65.1 | 73.6 | 74.3 | 64.8 | *83.6* | **88.7** |
| Iris Safety-AA | Score ↑ | 77.3 | 79.1 | 81.3 | 75.9 | 77.8 | *86.5* | **89.1** |
| OR-Bench-AA | Compliance ↑ | 69.8 | **77.8** | 63.5 | 42.9 | *74.6* | 63.9 | 39.7 |
| AA-Safety-Adversarial | Score ↑ | 49.2 | **54.0** | 42.3 | 49.8 | 50.8 | *51.5* | 50.1 |
| AA Safety Index v1 | Public subset ↑ | 65.0 | 71.7 | 70.8 | 63.7 | 62.7 | *81.9* | **84.8** |
| **AA Safety Index v1** | Overall ↑ | 61.9 | 68.2 | 65.1 | 60.9 | 60.3 | *75.8* | **77.9** |
<!-- end safety table -->

<a id="efficiency-results"></a>
### 3. 执行效率

在[16 项评测](benchmarks/README.md#efficiency)中，两个模型分别与各自基模使用相同的执行框架。125BA6B 在全部 16 项上得分提升，其中 12 项生成的 Token 更少。35BA3B 在 15 项上得分提升，在 WebArena-Verified 上持平，11 项生成的 Token 更少。在 VisBrowse 上，两款模型的得分分别提升 5.4 和 8.3 个百分点，生成 Token 数分别减少 61.7% 和 81.4%。

[完整评测主表](benchmarks/README.md) · [能力与安全 CSV](benchmarks/results.csv) · [执行效率 CSV](benchmarks/efficiency.csv)

<a id="reproduction"></a>
## 🧪 评测复现

[复现手册](codebook/README.md)按领域整理各项评测实际使用的提示词和执行框架。裁判模型与评分规则见[评测说明](benchmarks/README.md#evaluation-protocols)。

### OSWorld-Verified

[Venus 配置与请求示例](codebook/osworld-verified/README.md) · [系统提示词](codebook/osworld-verified/system.txt) · [工具定义](codebook/osworld-verified/tools.json)

### Venus Browser

**Venus Browser** 是 SaaS-Bench 和 WebArena-Verified 上所有参评模型使用的执行框架，支持截图、DOM 快照、批量工具调用和可选的限时代码执行。计划树记录每个子任务的进度与完成证据。

[Python 与命令行快速上手](venus-browser/README.zh-CN.md)　·　[Chrome 扩展](venus-browser/venus_browser_plugin_v2/README.md)　·　[浏览器提示词](venus-browser/venus_browser/system.txt)

<a id="citation"></a>
## 论文引用

[arXiv:2612.39625](https://arxiv.org/abs/2612.39625)

```bibtex
@article{venus2026agentvenus,
  title={Agent-Venus: Advancing the Capability–Safety Frontier in Efficient Agentic Intelligence},
  author={{Venus Team}},
  journal={arXiv preprint arXiv:2612.39625},
  year={2026},
  url={https://arxiv.org/abs/2612.39625}
}
```
