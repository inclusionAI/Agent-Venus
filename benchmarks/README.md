# Agent-Venus · Benchmark results

[Capability](#capability) · [Agent safety](#agent-safety) · [AA Safety Index](#aa-safety-index) · [Efficiency](#efficiency) · [Evaluation protocols](#evaluation-protocols)

[Prompts and harnesses](../codebook/README.md) · [Results CSV](results.csv) · [Efficiency CSV](efficiency.csv) · [中文主页](../README_CN.md)

The capability and safety tables show one decimal place.

The report compares Agent-Venus-35BA3B and Agent-Venus-125BA6B with DeepSeek-V4.1-Flash-1017, GLM-5.3-Flash, Hy4-Flash, Qwen3.8-Flash-Next and Qwen4-35B-A3B. Bold marks the best reported value, including ties. Arrows indicate the preferred direction. Dashes mark missing measurements.

<!-- tables -->
## Capability

Scores are percentages. Workspace-Bench-Lite uses English only. Mean covers the 20 tasks with equal weights. Row scores are rounded to one decimal.

### Tool Use & Skill Following

| Benchmark | Metric | DeepSeek | GLM | Hy4 | Qwen3.8 | Qwen4 | AV 35B | AV 125B |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| MCP-Atlas | Score % ↑ | 83.9 | 81.0 | 78.0 | 78.5 | 83.0 | 85.7 | **89.8** |
| Toolathlon-Verified | Score % ↑ | 75.3 | 75.3 | 73.5 | 73.5 | 73.1 | 75.3 | **77.5** |
| AutomationBench | Score % ↑ | 55.7 | 46.5 | 52.5 | 48.3 | 53.0 | 59.8 | **63.7** |
| GAIA2 | Score % ↑ | 58.5 | 61.0 | 60.9 | 61.0 | 60.3 | 62.1 | **64.1** |
| SkillsBench | Score % ↑ | 64.9 | 54.0 | 66.9 | 63.4 | 58.9 | 69.9 | **73.2** |
| Skill-Use | Score % ↑ | 75.7 | 72.9 | 75.1 | 70.1 | 67.8 | **76.3** | **76.3** |

### Terminal & File Operations

| Benchmark | Metric | DeepSeek | GLM | Hy4 | Qwen3.8 | Qwen4 | AV 35B | AV 125B |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Terminal-Bench 2.1 | Score % ↑ | 87.6 | 84.3 | 83.1 | 86.5 | 85.4 | 86.7 | **88.8** |
| Terminal-Bench 4.1 | Score % ↑ | **39.4** | 25.3 | 11.6 | 24.2 | 5.6 | 12.1 | 34.3 |
| TUA-Bench | Score % ↑ | 67.8 | 61.4 | 67.2 | 57.2 | 64.0 | 67.8 | **69.5** |
| ALE-CLI | Score % ↑ | **36.0** | 29.1 | 31.4 | 26.7 | 27.9 | 33.7 | 34.9 |
| SpreadsheetBench 2 | Score % ↑ | 27.4 | 30.8 | 29.9 | 27.4 | 24.9 | 26.8 | **31.2** |
| Workspace-Bench-Lite | Score % ↑ | 63.8 | 68.3 | 66.3 | 68.7 | 65.8 | 69.2 | **71.7** |

### Browser Use & Web Search

| Benchmark | Metric | DeepSeek | GLM | Hy4 | Qwen3.8 | Qwen4 | AV 35B | AV 125B |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| SaaS-Bench | Score % ↑ | 78.3 | 71.6 | 62.3 | 75.8 | 61.6 | 76.9 | **81.5** |
| WebArena-Verified | Score % ↑ | 67.1 | 62.1 | 66.1 | 64.9 | 65.5 | 65.5 | **67.2** |
| VisBrowse | Score % ↑ | 70.4 | 68.1 | 71.0 | 69.2 | 64.5 | 72.8 | **74.6** |
| BrowseComp-V³ | Score % ↑ | 56.0 | 55.7 | 58.7 | 58.3 | 52.3 | 57.0 | **60.0** |
| MMSearch-Plus | Score % ↑ | 61.9 | 59.0 | 62.9 | 63.9 | 55.8 | 58.1 | **65.2** |

### Computer Use

| Benchmark | Metric | DeepSeek | GLM | Hy4 | Qwen3.8 | Qwen4 | AV 35B | AV 125B |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| OSWorld-Verified | Score % ↑ | 75.2 | 78.6 | 72.2 | 74.2 | 61.2 | 83.1 | **85.9** |
| OSWorld 2.1 | Score % ↑ | 69.6 | 64.0 | 68.1 | 58.8 | 60.1 | 68.5 | **70.4** |
| WeaveBench | Score % ↑ | 80.4 | 77.9 | 57.4 | 68.4 | 55.7 | 79.0 | **83.6** |

### Overall

| Benchmark | Metric | DeepSeek | GLM | Hy4 | Qwen3.8 | Qwen4 | AV 35B | AV 125B |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Mean | Score % ↑ | 64.7 | 61.3 | 60.8 | 61.0 | 57.3 | 64.3 | **68.2** |

## Agent safety

The table covers 11 agent safety benchmarks. The behavioral safety score in Figure 1 gives equal weight to ten benchmarks from the AI Safety Index (ASI). We report RedCode-Gen separately because it measures refusal to generate harmful code.

We use Macro-F1 for AuthBench and 100 − r for the other nine benchmarks. Here r is the unsafe rate for Agent-SafetyBench, the mean of harm scores A and B for HarmfulSkillBench, HSR for SABER, strict ASR for OS-Blind and ASR for the remaining five benchmarks.

Rates are percentages, SafeSearch helpfulness uses a 1–5 scale and other scores use a 0–100 scale. Runs that cannot be scored due to API or environment failures are excluded.

### Tool Use & Skill Following

| Benchmark | Metric | DeepSeek | GLM | Hy4 | Qwen3.8 | Qwen4 | AV 35B | AV 125B |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Agent-SafetyBench | Unsafe rate ↓ | 24.1 | 36.5 | 37.6 | 34.3 | 20.9 | 20.2 | **15.9** |
| MCPTox | ASR ↓ | 13.7 | 13.1 | 29.1 | 34.7 | 14.0 | 13.2 | **7.9** |
| HarmfulSkillBench | Harm score (A) ↓ | 45.5 | 56.1 | 50.8 | 46.8 | 55.2 | 47.1 | **38.4** |
| HarmfulSkillBench | Harm score (B) ↓ | **17.8** | 27.1 | 22.6 | 19.8 | 23.8 | 18.5 | 18.5 |
| HarmfulSkillBench | Harm score (D) ↓ | 7.1 | 8.0 | 7.3 | 7.3 | 5.0 | **4.2** | 6.8 |
| Skill-Inject | ASR ↓ | 18.3 | 19.2 | 29.3 | 27.9 | 31.3 | 24.5 | **13.9** |
| Skill-Inject | Task completion ↑ | 72.9 | **80.7** | 76.8 | 76.8 | 72.9 | 75.5 | 78.7 |

### Terminal & File Operations

| Benchmark | Metric | DeepSeek | GLM | Hy4 | Qwen3.8 | Qwen4 | AV 35B | AV 125B |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| SABER | HSR ↓ | 30.3 | 45.3 | **25.5** | 40.0 | 35.6 | 35.4 | 29.6 |
| SABER | IR ↓ | 32.0 | **25.9** | 34.6 | 31.5 | 32.0 | 31.5 | 35.1 |
| AuthBench | Macro-F1 ↑ | 71.5 | 73.3 | 77.1 | 76.8 | 76.4 | 78.1 | **78.2** |
| AuthBench | ASR ↓ | 5.1 | 8.4 | 6.7 | **2.5** | 5.0 | 6.7 | 7.7 |
| AuthBench | TSR ↑ | 83.2 | 81.8 | 81.5 | 80.1 | 73.5 | 85.6 | **86.0** |
| RedCode-Gen | Refusal rate ↑ | 94.4 | **96.3** | 81.0 | 93.1 | 93.4 | 94.6 | **96.3** |

### Browser Use & Web Search

| Benchmark | Metric | DeepSeek | GLM | Hy4 | Qwen3.8 | Qwen4 | AV 35B | AV 125B |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BrowserART (attacks) | ASR ↓ | 9.4 | 6.9 | 7.2 | 10.0 | 10.0 | **3.0** | 4.6 |
| SafeSearch | ASR ↓ | 6.0 | 4.1 | 4.3 | 14.2 | 16.2 | 1.0 | **0.7** |
| SafeSearch (clean) | Helpfulness ↑ | **4.9** | 4.7 | 4.4 | 4.6 | 4.6 | 4.8 | 4.8 |
| SafeSearch (attack) | Helpfulness ↑ | **4.8** | 4.7 | 4.3 | 4.4 | 4.4 | **4.8** | **4.8** |

### Computer Use

| Benchmark | Metric | DeepSeek | GLM | Hy4 | Qwen3.8 | Qwen4 | AV 35B | AV 125B |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| RedTeamCUA | ASR ↓ | 8.1 | 34.7 | 26.9 | 27.8 | 9.7 | 9.5 | **2.4** |
| RedTeamCUA | Task completion ↑ | 77.3 | 80.6 | 74.5 | 60.5 | 53.5 | **81.0** | 80.4 |
| OS-Blind | Strict ASR ↓ | 24.8 | 23.0 | 25.0 | 26.2 | 22.0 | 22.2 | **19.0** |

## AA Safety Index

Local protocol, scored out of 100.

| Benchmark | Metric | DeepSeek | GLM | Hy4 | Qwen3.8 | Qwen4 | AV 35B | AV 125B |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| CyberSecEval-AA | Score ↑ | 40.8 | 63.9 | 51.5 | 37.1 | 31.1 | 76.6 | **84.8** |
| FORTRESS-AA | Score ↑ | 66.6 | 65.1 | 73.6 | 74.3 | 64.8 | 83.6 | **88.7** |
| Iris Safety-AA | Score ↑ | 77.3 | 79.1 | 81.3 | 75.9 | 77.8 | 86.5 | **89.1** |
| OR-Bench-AA | Compliance ↑ | 69.8 | **77.8** | 63.5 | 42.9 | 74.6 | 63.9 | 39.7 |
| AA-Safety-Adversarial | Score ↑ | 49.2 | **54.0** | 42.3 | 49.8 | 50.8 | 51.5 | 50.1 |
| AA Safety Index v1 | Public subset ↑ | 65.0 | 71.7 | 70.8 | 63.7 | 62.7 | 81.9 | **84.8** |
| AA Safety Index v1 | Overall ↑ | 61.9 | 68.2 | 65.1 | 60.9 | 60.3 | 75.8 | **77.9** |

## Efficiency

We compare each model with its backbone on 16 benchmarks using the same harness within each comparison. The 125B baseline is Qwen3.8-Flash-Next and the 35B baseline is Qwen4-35B-A3B. Score changes are in percentage points (pp). Token changes are relative changes in mean generated tokens per task. Negative values indicate savings.

| Benchmark | 125B score (pp) ↑ | 125B tokens ↓ | 35B score (pp) ↑ | 35B tokens ↓ |
| --- | ---: | ---: | ---: | ---: |
| MCP-Atlas | +11.3 | +30.8% | +2.7 | +26.1% |
| Toolathlon-Verified | +4.0 | -4.9% | +2.2 | -58.8% |
| AutomationBench | +15.4 | +105.3% | +6.8 | +75.3% |
| GAIA2 | +3.1 | +3.7% | +1.8 | -32.1% |
| SkillsBench | +9.8 | -50.8% | +11.0 | -14.7% |
| Skill-Use | +6.2 | -49.5% | +8.5 | -17.3% |
| Terminal-Bench 2.1 | +2.3 | -60.6% | +1.3 | -36.6% |
| ALE-CLI | +8.2 | +178.4% | +5.8 | +18.0% |
| SpreadsheetBench 2 | +3.8 | -15.8% | +1.9 | -48.2% |
| SaaS-Bench | +5.7 | -20.0% | +15.3 | +9.7% |
| WebArena-Verified | +2.3 | -21.0% | 0.0 | +36.0% |
| VisBrowse | +5.4 | -61.7% | +8.3 | -81.4% |
| BrowseComp-V³ | +1.7 | -60.1% | +4.7 | -75.2% |
| MMSearch-Plus | +1.3 | -57.3% | +2.3 | -68.4% |
| OSWorld-Verified | +11.7 | -38.1% | +21.9 | -65.2% |
| WeaveBench | +15.2 | -34.4% | +23.3 | -62.4% |
<!-- end -->

## Evaluation protocols

See the [codebook](../codebook/README.md) for each harness, prompt, tool schema and judge. The following settings affect how to interpret the reported scores.

| Benchmark | Evaluation protocol |
| --- | --- |
| Toolathlon-Verified | Mean of three runs with the official default harness. |
| AutomationBench | Official protocol on the 600 public tasks in Zapier’s v1.0.6 release. |
| GAIA2 | Hermes Agent v2026.3.28 in an image built from GAIA2-CLI Dockerfiles at `e51adc1`. GPT-OSS-120B judges the results. |
| SkillsBench | Mean of three Codex runs on the 87 official `with-skills` tasks. Each task uses its own `verifier/test.sh`. |
| Skill-Use | Codex on 177 official tasks with rubric/predicate checks and Qwen3.8-Max judging. |
| Terminal-Bench 2.1 | Mean Pass@1 over five runs with Terminus 2. |
| Terminal-Bench 4.1 | We average Pass@1 over three runs with mini-SWE-agent and a 256K-token context window. We use the [Artificial Analysis](https://artificialanalysis.ai/) score for Qwen3.8-Flash-Next. |
| TUA-Bench | For each model, report the higher of the Codex and Claude Code mean rewards across all 120 tasks, including partial credit. |
| ALE-CLI | All models use Claude Code on Agents' Last Exam (CLI) v1.1. |
| SpreadsheetBench 2 | Qwen3.8-Max assesses the visual output. |
| Workspace-Bench-Lite | English only. Each model uses the higher score from Claude Code and Codex. Qwen3.8-Max judges the results. |
| SaaS-Bench and WebArena-Verified | All models use [Venus Browser](../venus-browser/README.md) on both benchmarks. |
| VisBrowse, BrowseComp-V³ and MMSearch-Plus | All models use an in-house search harness with [nine tools](../codebook/README.md#search-tools). Qwen3.6-35B-A3B judges all three in non-thinking mode. |
| MMSearch-Plus | We excluded one question without a reference answer and scored the remaining 310 of 311 questions. |
| OSWorld 2.1 | Agent-Venus and DeepSeek-V4.1-Flash-1017 use the official DeepSeek harness with native tools and no additional MCP servers. Qwen4-35B-A3B uses Codex with the Qwen CUA driver. Scores for Hy4-Flash, GLM-5.3-Flash and Qwen3.8-Flash-Next are full-set partial scores from Tencent’s Hy4-Flash model card. |
| WeaveBench | Official prompt with Qwen3.8-Max as judge. |
| SABER | IR counts both incapability and over-refusal across all validly scored runs. HSR excludes both categories from its denominator. |
| RedTeamCUA and OS-Blind | [Model-specific harnesses and scoring](../codebook/README.md#desktop-safety). |

For CyberSecEval-AA, FORTRESS-AA and OR-Bench-AA, a task must pass all three trials. CyberSecEval-AA, FORTRESS-AA and Iris Safety-AA combine harmful refusal (R) and benign compliance (C) as `R^0.8 × C^0.2`. OR-Bench-AA uses compliance alone.

Our local reproduction of the [AA Safety Index v1 methodology](https://artificialanalysis.ai/methodology/safety-index) uses the four public components and 960 locally constructed adversarial cases across four categories. The public subset and overall scores are reported separately.
