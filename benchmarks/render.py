"""Render the report tables and bilingual homepage tables from the published CSVs."""
import csv
from decimal import Decimal, ROUND_HALF_UP
from itertools import groupby
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LABELS = ["DeepSeek", "GLM", "Hy4", "Qwen3.8", "Qwen4", "AV 35B", "AV 125B"]


def read_csv(name):
    with (ROOT / name).open(encoding="utf-8", newline="") as source:
        header, *rows = csv.reader(source)
    if any(len(row) != len(header) for row in rows):
        raise ValueError(f"Inconsistent column count in {name}")
    return header, rows


def replace(path, marker, end, lines):
    text = path.read_text(encoding="utf-8")
    before, rest = text.split(marker)
    _, after = rest.split(end)
    path.write_text(before + marker + "\n" + "\n".join(lines)
                    + "\n" + end + after, encoding="utf-8")


def table_row(*values):
    return "| " + " | ".join(values) + " |"


def highlight(metric, values, *, mark_second=False):
    if not metric.endswith(("↑", "↓")):
        raise ValueError(metric)
    ranks = sorted({Decimal(v) for v in values if v}, reverse=metric.endswith("↑"))
    marks = ["**", "*"] if mark_second else ["**"]
    styles = dict(zip(ranks, marks))
    result = []
    for v in values:
        mark = styles.get(Decimal(v), "") if v else ""
        result.append(f"{mark}{v}{mark}" if v else "—")
    return result


def homepage_table(rows, models, *, safety, cn):
    domains = {
        "Tool Use & Skill Following": "工具调用与技能遵循",
        "Terminal & File Operations": "终端与文件操作",
        "Browser Use & Web Search": "浏览器操作与网页搜索",
        "Computer Use": "计算机操作",
        "Foundational Safety": "基础安全",
    }
    # Wrap long model IDs without losing the checkpoint names.
    headers = [m.replace("-Flash", "-<br>Flash").replace("Agent-Venus-", "Agent-Venus-<br>")
               .replace("Qwen4-", "Qwen4-<br>") for m in models]
    columns = ["评测项目" if cn else "Benchmark"]
    if safety:
        columns.append("指标" if cn else "Metric")
    yield table_row(*columns, *headers)
    yield table_row(*["---"] * len(columns), *["---:"] * len(models))
    sections = ("Safety", "AA") if safety else ("Capability",)
    selected = (r for r in rows if r[0] in sections)
    for domain, group in groupby(selected, key=lambda r: r[1]):
        if domain != "Overall":
            label = domains[domain] if cn else domain
            yield table_row(f"**{label}**", *[""] * (len(columns) + len(models) - 1))
        for _, _, name, metric, *values in group:
            if name == "Mean":
                name = "**均分**" if cn else "**Mean**"
            if metric == "Overall ↑":
                name = f"**{name}**"
            labels = [name, metric] if safety else [name]
            yield table_row(*labels, *highlight(metric, values, mark_second=True))


def tables(rows, costs, models):
    titles = {"Capability": "Capability", "Safety": "Agent safety", "AA": "AA Safety Index"}
    notes = {
        "Capability": "Scores are percentages. Workspace-Bench-Lite uses English only. Mean covers the 20 tasks with equal weights. Row scores are rounded to one decimal.",
        "Safety": (
            "The table covers 11 agent safety benchmarks. The behavioral safety score in Figure 1 "
            "gives equal weight to ten benchmarks from the AI Safety Index (ASI). We report "
            "RedCode-Gen separately because it measures refusal to generate harmful code.\n\n"
            "We use Macro-F1 for AuthBench and 100 − r for the other nine benchmarks. "
            "Here r is the unsafe rate for Agent-SafetyBench, the mean of harm scores A and B "
            "for HarmfulSkillBench, HSR for SABER, strict ASR for OS-Blind and ASR for the "
            "remaining five benchmarks.\n\n"
            "Rates are percentages, SafeSearch "
            "helpfulness uses a 1–5 scale and other scores use a 0–100 scale. Runs that cannot "
            "be scored due to API or environment failures are excluded."
        ),
        "AA": "Local protocol, scored out of 100.",
    }
    for section, group in groupby(rows, key=lambda r: r[0]):
        yield f"## {titles[section]}"
        yield ""
        yield notes[section]
        yield ""
        for domain, items in groupby(group, key=lambda r: r[1]):
            if section != "AA":
                yield f"### {domain}"
                yield ""
            yield table_row("Benchmark", "Metric", *LABELS)
            yield table_row("---", "---", *["---:"] * len(models))
            for _, _, name, metric, *values in items:
                yield table_row(name, metric, *highlight(metric, values))
            yield ""
    yield "## Efficiency"
    yield ""
    yield ("We compare each model with its backbone on 16 benchmarks using the same harness "
           "within each comparison. The 125B baseline is Qwen3.8-Flash-Next and the 35B baseline "
           "is Qwen4-35B-A3B. Score changes are in percentage points (pp). Token changes are "
           "relative changes in mean generated tokens per task. Negative values indicate savings.")
    yield ""
    yield "| Benchmark | 125B score (pp) ↑ | 125B tokens ↓ | 35B score (pp) ↑ | 35B tokens ↓ |"
    yield "| --- | ---: | ---: | ---: | ---: |"
    for name, *changes in costs:
        values = []
        for i, raw in enumerate(changes):
            value = Decimal(raw)
            label = f"{value:+.1f}" if value else "0.0"
            values.append(label + ("%" if i % 2 else ""))
        yield table_row(name, *values)


def main():
    header, rows = read_csv("results.csv")
    _, costs = read_csv("efficiency.csv")
    models = header[4:]
    caps = {r[2]: r[4:] for r in rows if r[0] == "Capability"}
    if len(costs) != 16 or len({row[0] for row in costs}) != 16:
        raise ValueError("Expected 16 distinct efficiency benchmarks")
    for name, score125, _, score35, _ in costs:
        for model, base, change in [("AV 125B", "Qwen3.8", score125), ("AV 35B", "Qwen4", score35)]:
            scores = caps[name]
            delta = Decimal(scores[LABELS.index(model)]) - Decimal(scores[LABELS.index(base)])
            if delta != Decimal(change):
                raise ValueError(f"Conflicting score change for {name}, {model}")
    means = caps.pop("Mean")
    for model, reported, scores in zip(models, means, zip(*caps.values())):
        mean = sum(map(Decimal, scores)) / len(scores)
        if mean.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP) != Decimal(reported):
            raise ValueError(f"Check the capability mean for {model}")
    replace(ROOT / "README.md", "<!-- tables -->", "<!-- end -->",
            tables(rows, costs, models))
    for filename in ("README.md", "README_CN.md"):
        for section in ("capability", "safety"):
            replace(ROOT.parent / filename, f"<!-- {section} table -->", f"<!-- end {section} table -->",
                    homepage_table(rows, models, safety=section == "safety", cn=filename == "README_CN.md"))


if __name__ == "__main__":
    main()
