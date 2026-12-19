# Agent-Venus project page

This bilingual research page presents Agent-Venus from the Venus Team at Ant Group.
Open `index.html` directly or serve the directory with a static HTTP server.

The [expanded page](expanded/index.html) opens with a short overview and
four interactive demos. Model details follow the demos.
It includes five paper figures, the interactive three-engine illustration,
safety examples and training details. Both layouts
share the same player, release links and benchmark data. Neither layout requires
a build step or remote runtime dependencies. The static root includes `.nojekyll`
for GitHub Pages.

## Language selection

Choose **EN** or **中文** in the header. English is the initial default. A
manual selection is remembered in browser storage when available. A shared
link such as `/expanded/?lang=zh#demo/computer/7` or
`/expanded/?lang=en#results` takes precedence over the saved preference.
The switch works without reloading the page and keeps the current demo,
playback position and research examples in place.

The four tasks pair English and Chinese in `static/js/scenarios.js`. For
other English copy, update the corresponding keys in `static/js/zh.js`.
Plain messages use English text with whitespace collapsed. Paragraphs with
inline emphasis use a named `data-copy` entry. Keep HTML in these entries
limited to trusted editorial markup. Both editions share the original paper
figures, with translated captions and alternative text. The English HTML remains
readable without JavaScript. The selector and interactive examples require it.

## Review copy

The optional exporter uses only the Python standard library. It packages the
page, player, figures, fonts and benchmark table into a single HTML file for offline
review. Open the file in a browser with JavaScript enabled. Regenerate it
after editing the site.

```sh
python3 tools/export_preview.py /tmp/Agent-Venus.html
python3 tools/export_preview.py --expanded /tmp/Agent-Venus-expanded.html
```

## Interactive demos

Each domain has one authored, bilingual walkthrough. The scenarios illustrate
the task designs in the manuscript. All records, tool names, arguments, replies
and JSON formats are examples for this page. The page makes no real bookings,
runs no commands and sends no data to a model. The examples carry no
checkpoint attribution or benchmark score.

| Domain | Steps | Task |
| --- | ---: | --- |
| Tool use and skills | 8 | Query flights and trains in parallel, rebook within budget and verify the trip and calendar |
| Terminal and files | 8 | Check a duplicate order across three monthly ledgers, write net totals locally and verify the file |
| Browser and search | 8 | Identify a museum from a photo, resolve a conflicting guide and check which entry times are still available |
| Computer use | 10 | Adjust for closures in a workbook, build a chart, add it to a deck and recover from a failed save |

Select a cover station or domain tab to start a task. **Watch demos** starts
with the local sales report. The player runs once on entering the section and
stops at the final answer. Two links beneath each answer return to the steps
that support it. Reduced motion disables autoplay and decorative transitions.
Use the five milestones or the scrubber to pause at a step. **View full trace**
opens the same calls and results as JSON and lets you jump to any turn.

At 1×, pressing Play on an existing step advances after 0.8 seconds. Each
subsequent step lasts 2 seconds. **Replay** gives the first step a full 2
seconds. Select 0.5× for more reading time.

With the player focused, use **Space** to play or pause, **←** and **→** to step
through a task, and **Home** or **End** to jump to its boundaries. **Esc** closes
the active dialog. Individual controls retain their native keyboard actions.

Step links such as `#demo/computer/7` include the domain and one-based step.
They open paused. Links from the old paired player open the corresponding
domain at step one. A link copied from a local file refers to that file on the
same machine.

## Research illustrations

Both editions share [one ticket workflow](index.html#feedback-paths) and
the same [three engines](expanded/index.html#method). Swapping the deadlines
makes A overdue. The harness reads A and B together, updates A, then checks
the linked record. Four calls in three turns is the count for this illustration.
The curation step shows a failed turn and the correction that follows it.
The last frame connects recurring failures to new task variants and costly
successes to more efficient execution under fixed conditions.

The illustration plays once on entry. Select an engine to replay from that
point, or inspect steps with the arrows, Home and End. **Paper figure**
opens the original. Reduced-motion mode keeps the steps available manually.
The compact version places the safety and training figures on separate tabs.
Both versions show the collection and audit findings below the animation.
Expand either note for experimental conditions or the filtering criteria.

The [verification example](expanded/index.html#verification) traces the
same note through three possible sharing decisions. Select a row to see
which actions to keep, mask or exclude. Both examples remain explorable
with reduced motion.

### Shared KV block reads

The expanded page’s [training systems example](expanded/index.html#systems)
keeps each query’s selection fixed. Circles mark requests, moving pulses follow
their paths, and squares mark memory reads. Toggle **Separate reads** and
**Grouped reads** or choose **Replay** to repeat the animation. Reduced-motion
mode shows the final paths and counts directly.

The four selections in `expanded/research.js` generate both diagrams. For
this example, the 12 selections cover six distinct blocks. Actual overlap
depends on the input.

## Content and maintenance

| File or folder | Purpose |
| --- | --- |
| `index.html` | Text, model specifications, figure captions, benchmark lists and example links |
| `static/js/language.js`, `static/css/language.css` | Language selection, page updates and Chinese typography |
| `static/js/zh.js` | Chinese text shared by both editions, including the player controls |
| `static/css/page.css` | Typography, colors, cover, section layout and dialogs |
| `expanded/index.html`, `expanded/research.css`, `expanded/research.js` | Expanded edition and its interactive examples |
| `static/js/results-data.js` | Public links, compared models, highlight rows, metric definitions and scores |
| `static/js/results.js`, `static/css/results.css` | Release links and interactive model comparison in both layouts |
| `static/css/demos.css` | Player layout, illustrated applications and responsive controls |
| `static/js/scenarios.js` | Bilingual scripts, tool calls, responses, milestones and scene templates |
| `static/js/demos.js` | Playback, output panel, JSON trace, shared steps and expanded view |
| `static/js/feedback.js`, `static/css/engines.css` | Shared ticket animation, playback, feedback paths and study summaries |
| `static/js/page.js` | Site navigation, figure browsing, zoom and keyboard controls |
| `assets/art/` | Team marks, four paper-derived stations, the new central SVG and the 1200 × 630 sharing image |
| `assets/figures/` | Five zoomable PNG illustrations |
| `assets/fonts/` | Source Serif 4, Inter and IBM Plex Mono with their bundled licenses |

The paper snapshot is `Agent-Venus` at `591b07a`. The previous project page
used as a structural reference is `UI-Venus-2.0` at `8764b19`. The visual
palette and station drawings come from the active `figures/agentic_data.tex`.
The three safety figures and the training diagram come from the same
manuscript. The player loads `scenarios.js` before `demos.js`. Its templates
are trusted page source. Keep any future recorded logs as plain text or media.

### Checking the bilingual copy against Overleaf

Use the sources included by `main.tex`. At `591b07a` the active safety
chapter is `doc/safety.tex`. The following references are relative to
the Agent-Venus Overleaf project.

| Page element | Source at this revision | What to verify |
| --- | --- | --- |
| Ticket and feedback paths | `doc/agentic.tex` lines 17–30, 42–45, 65, 132–138 and `figures/agentic_data.tex` lines 322–376, 413–438 | Deadline swap, update A, post-write check, failed call in context, two signals after testing without collection hints |
| Collection and audits | `doc/agentic.tex` lines 62–84 | Fixed-model harness experiment, GAIA2 gain during collection, distinct office and search denominators |
| Permission and sharing | `doc/safety.tex` lines 44, 73–103, 118, 145–156, 223–259 | Three permission variants, separate attempt and effect, and the five hypothetical file cases. The file and team names in the interactive example are illustrative. |
| Stages and recovery | `doc/training.tex` lines 124–146, 151–178, 183–202 and `doc/agentic.tex` line 81 | Per-domain trainable-token caps, turn masking, the safety-to-replay mixture and the failed crop example |
| Training systems | `doc/intro.tex` line 47 and `doc/training.tex` lines 10–28, 41–116 | Domestic accelerator pipeline and independent masks for grouped queries. The request pattern in the diagram is an example. |
| Metric guide | `doc/exp.tex` lines 10–35, 46–52 and `av-table-preview.tex` lines 164–205 | Benchmark coverage, model specifications, paired metrics and preferred directions. The preview supplies no scores. |

## Updating scores and public links

Both pages read `static/js/results-data.js`. Update its `links` object with the
confirmed arXiv abstract, Hugging Face and GitHub URLs. Until supplied, each
resource stays in the plain-text “Coming soon” group. Set an absolute
`og:image` URL in each page once the public origin is known.

The [comparison](expanded/index.html#results) includes the two Agent-Venus
models, their two backbones and four Flash models. Confirm the Qwen3.8
backbone parameter counts separately when they become available. The four
domain highlights pair the opening figure's eight capability and four
attack success measures with relevant utility measures. Until results are
available, the page shows a metric guide and model specifications.
Select **All metrics** for the full table within a domain.

- Add only confirmed benchmark IDs to the domain's `efficiencyBenchmarks`.
  For example, selecting `osworld` enables the `osworldTokens` and
  `osworldTurns` rows. Match task settings and coverage before comparing costs.
- The fifth tab has its own `aaModels` list for the AA Safety Index. Include
  Agent-Venus and confirmed peers with `id`, `family`, `variant` and optional
  `ours` fields. Leave it empty to show the index and component guide.

- Store each confirmed value in `scores[metricId][modelId]` as a number in
  the displayed unit. Use percentage points on a 0–100 scale for percentages.
  Leave unknown entries absent. Zero is a real score. Tied best scores share
  the highlight within a row. Do not compare runs with different protocols.
- **Chart** appears in domains with at least two reported model values for
  one confirmed metric. Choose a metric to compare raw values. Bar lengths
  start at zero and use the percentage, 0–100 or five-point scale when
  specified. Other nonnegative scores use the highest reported value as
  the upper bound, with a minimum upper bound of one.
- Confirm the metrics for MCP-SafetyBench, SkillSafetyBench and SafeArena
  before replacing the null metric definitions. Their names appear in the
  evaluation setup, without confirmed metric rows in the preview tables.
- Keep Workspace-Bench on the English Lite split and Hy4-Flash at 220B
  total parameters per the current main text. The layout preview also lists
  Lite-CN and uses 224B for Hy4. Reconcile these when the manuscript changes.
- The two collection experiments in the method section come from Section 2.3.
  The GAIA2 improvement concerns collection-time guidance. Independent reruns
  without that guidance have no separate improvement figure in this draft.
  The training audit percentages come from Section 2.4. Keep those measurements
  separate from release checkpoint scores.
- Refresh both offline copies after editing. For a recorded showcase, use
  approved Agent-Venus runs with verified checkpoint and task provenance.
