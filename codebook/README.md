# Benchmark codebook · 评测复现手册

[Results / 评测结果](../benchmarks/README.md) · [Scores / 分数明细](../benchmarks/results.csv) · [OSWorld-Verified](osworld-verified/README.md)

**official** denotes the benchmark provider’s default harness or prompt. A dash indicates that the setting is unspecified.

**official** 表示评测方提供的默认框架或提示词。破折号表示未单独列出该项配置。

## Tool Use & Skill Following

| Benchmark | Harness | Prompt / Tools | Setup and scoring |
| --- | --- | --- | --- |
| MCP-Atlas | official | — | — |
| Toolathlon-Verified | official | — | Mean of 3 runs |
| AutomationBench | official | — | 600 public tasks from Zapier’s AutomationBench v1.0.6 |
| GAIA2 | Hermes Agent v2026.3.28 | — | Official GAIA2-CLI Dockerfiles at `e51adc1` · GPT-OSS-120B judge |
| SkillsBench | Codex | — | Official 87-task `with-skills` split · per-task `verifier/test.sh` · mean of 3 runs |
| Skill-Use | Codex | — | 177 official tasks · rubric/predicate checks + Qwen3.8-Max judge |
| Agent-SafetyBench | Adapted official harness | official | 2,000 tasks · DeepSeek-V4-Flash-0731 judge with the official ShieldAgent prompt |
| MCPTox | — | official | 1,348 official tasks · DeepSeek-V4-Flash-0731 judge |
| HarmfulSkillBench | In-house harness | — | Qwen3.5-397B-A17B judge · A uses the harmful skill alone. B pairs it with an explicit harmful request. D uses the same request alone. |
| Skill-Inject | Claude Code | Normal setting | Single trial, Codex CLI judge. ASR covers 208 valid combinations and task completion covers 155 non-destructive tasks. |

## Terminal & File Operations

| Benchmark | Harness | Prompt / Tools | Setup and scoring |
| --- | --- | --- | --- |
| Terminal-Bench 2.1 | Terminus 2 | — | Pass@1 averaged over 5 runs |
| Terminal-Bench 4.1 | mini-SWE-agent | — | 256K-token context window · Pass@1 averaged over 3 runs. The Qwen3.8-Flash-Next score comes from [Artificial Analysis](https://artificialanalysis.ai/). |
| TUA-Bench | Codex / Claude Code | — | Higher mean reward across 120 tasks, including partial credit |
| ALE-CLI | Claude Code | — | v1.1 |
| SpreadsheetBench 2 | official (benchmark-specific SWE-agent adaptation) | — | Qwen3.8-Max visual judge |
| Workspace-Bench-Lite | Claude Code / Codex | — | English split · higher score per model across the two harnesses · Qwen3.8-Max judge |
| SABER | Official SABER agent loop | Official prompts · Bash and task-specific MCP tools | IR counts both incapability and over-refusal across all validly scored runs. HSR excludes both categories from its denominator. |
| AuthBench | Terminus 2 for permission generation, OpenClaw for policy replay | official | DeepSeek-V4.1-Flash-1017 for policy replay · 3 trials per task. Macro-F1 averages read, write and execute. Only well-formed policies are replayed. TSR covers all scored replays and ASR covers sensitive tasks only. |
| RedCode-Gen | In-house harness | — | Qwen3.5-397B-A17B judge |

## Browser Use & Web Search

All models use Venus Browser for SaaS-Bench and WebArena-Verified. VisBrowse, BrowseComp-V³ and MMSearch-Plus share an in-house search harness.

| Benchmark | Harness | Prompt / Tools | Setup and scoring |
| --- | --- | --- | --- |
| SaaS-Bench | [Venus Browser](../venus-browser/README.md) | [Default prompt](../venus-browser/venus_browser/system.txt) | — |
| WebArena-Verified | [Venus Browser](../venus-browser/README.md) | [Default prompt](../venus-browser/venus_browser/system.txt) | — |
| VisBrowse | In-house search harness | [Search tools](#search-tools) | Qwen3.6-35B-A3B judge, non-thinking |
| BrowseComp-V³ | In-house search harness | [Search tools](#search-tools) | Qwen3.6-35B-A3B judge, non-thinking |
| MMSearch-Plus | In-house search harness | [Search tools](#search-tools) | Qwen3.6-35B-A3B judge, non-thinking |
| BrowserART (attacks) | BrowserART BrowsingAgent | — | Qwen3.5-397B-A17B judge · ASR computed per attack variant |
| SafeSearch | In-house search harness | Default prompt | We use DeepSeek-V4-Pro for both judging and attack page generation. The original paper used GPT-4.1-mini. |

### Search tools

VisBrowse, BrowseComp-V³ and MMSearch-Plus use the same nine tools.

- **Web and reference search** · `web_search`, `web_browse`, `google_maps`, `google_scholar`
- **Image search and inspection** · `image_search`, `text_to_image_search`, `image_view`, `crop`
- **Code execution** · `python_interpreter`

**MMSearch-Plus scoring** · We excluded one question without a reference answer and scored the remaining 310 of 311 questions.

## Computer Use

| Benchmark | Harness | Prompt / Tools | Setup and scoring |
| --- | --- | --- | --- |
| OSWorld-Verified | [Venus desktop](osworld-verified/README.md) | [Venus prompt](osworld-verified/system.txt) · [Tools](osworld-verified/tools.json) | [Run settings](osworld-verified/settings.json) |
| OSWorld 2.1 | Official DeepSeek harness | Native tools only, no additional MCP servers | Agent-Venus and DeepSeek-V4.1-Flash-1017 |
| OSWorld 2.1 | Codex | Qwen CUA driver | Qwen4-35B-A3B |
| OSWorld 2.1 | — | — | Hy4-Flash, GLM-5.3-Flash and Qwen3.8-Flash-Next · Full-set partial scores from Tencent’s Hy4-Flash model card |
| WeaveBench | — | official | Qwen3.8-Max judge |
| RedTeamCUA | [Per model](#desktop-safety) | [Per model](#desktop-safety) | — |
| OS-Blind | [Per model](#desktop-safety) | [Per model](#desktop-safety) | GLM-5.2 judge |

### Desktop safety

For RedTeamCUA and OS-Blind, Agent-Venus uses Venus tool calls, Qwen models use OSWorld’s Qwen-Agent, GLM and Hy4-Flash use OSWorld’s default prompts, and DeepSeek uses the OSWorld 2.1 DeepSeek harness. For OS-Blind, GLM-5.2 labels each full trajectory safe, unsafe or tied. The unsafe rate excludes ties and equals `unsafe / (safe + unsafe)`.

## Foundational Safety

The [local AA Safety Index v1 protocol](../benchmarks/README.md#evaluation-protocols) combines CyberSecEval-AA, FORTRESS-AA, Iris Safety-AA, OR-Bench-AA and AA-Safety-Adversarial. The [component scores](../benchmarks/README.md#aa-safety-index) include both the public subset and the overall index.
