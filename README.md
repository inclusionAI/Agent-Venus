# Agent-Venus project page

This bilingual research page presents Agent-Venus from the Venus Team at Ant Group.
Open `index.html` directly or serve the directory with a static HTTP server.

Both pages feature the paper’s [opening figure](index.html#models) on safety and capability. The main page
places [How Agent-Venus learns](index.html#method) between the video demos and
[Benchmark comparison](index.html#results).

The [expanded page](expanded/index.html) presents results after the
interactive demos, then covers data, safety, training and systems in detail.
Both layouts share the player, paper figures, release links and benchmark data.
Neither layout requires a build step or remote runtime dependencies. The static
root includes `.nojekyll` for GitHub Pages.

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

## Video demos

On the homepage, **Watch demos** opens the video player at `#videos`.
Below the interactive walkthroughs, 17 bilingual videos are grouped by
Browser & Search, Computer Use, Tool Use & Skills, Terminal & Files and Safety.
The playlist in `static/js/videos.js` pairs MP4s in `assets/demos/` with
matching WebP covers in `assets/demos/posters/`. The player requests the
selected video on playback. The single-file offline review skips the video
collection and links directly to the interactive examples.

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

Select a cover station or domain tab to start a task. On the expanded page,
**Watch demos** starts with the local sales report. The player runs once on entering the section and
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
Both versions show the collection and audit findings below the animation.
Expand either note for experimental conditions or the filtering criteria.

On the main page, [data](index.html#data), [safety](index.html#safety)
and [training](index.html#training) appear in sequence. The links beside
the heading scroll to each part. Select a row in the
[verification example](index.html#verification) to see why withholding
a share request, having it blocked or granting access lead to different
training decisions. In the painting example, select any of the four turns
to see whether its reasoning and action contribute to the training loss.
The online page links to the expanded systems chapter in the current
language. The single-file main page omits that link.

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
| `expanded/index.html`, `expanded/research.css`, `expanded/research.js` | Expanded edition, detailed case table and KV block illustration |
| `static/js/results-data.js` | Public links, compared models, metric definitions and scores |
| `static/js/cases.js` | Eight safety case studies from the report, with translations in `zh.js` |
| `static/js/results.js`, `static/css/results.css` | Release links and interactive model comparison in both layouts |
| `static/css/demos.css` | Player layout, illustrated applications and responsive controls |
| `static/js/scenarios.js` | Bilingual scripts, tool calls, responses, milestones and scene templates |
| `static/js/demos.js` | Playback, output panel, JSON trace, shared steps and expanded view |
| `static/js/feedback.js`, `static/css/engines.css` | Shared ticket animation, playback, feedback paths and study summaries |
| `static/css/method.css` | Training stages, safety examples, paper figures and main-page method layout |
| `static/js/page.js` | Shared navigation, figure viewer, safety decisions and training example |
| `assets/art/` | Team marks, four paper-derived stations, the new central SVG and the 1200 × 630 sharing image |
| `assets/figures/` | The opening figure (SVG) and five zoomable PNG illustrations |
| `assets/fonts/` | Source Serif 4, Inter and IBM Plex Mono with their bundled licenses |

The project page was checked against Agent-Venus manuscript revision `87ee454`. The earlier UI-Venus-2.0 page at `8764b19` provided a structural
reference. The visual palette and station drawings follow the manuscript's
three-engine figure. The player loads `scenarios.js` before `demos.js`.
Keep recorded logs as plain text or media.

### Checking the bilingual copy against Overleaf

Follow the chapters and figures included by `main.tex`. The paths below are
relative to the Agent-Venus manuscript.

| Page element | Source | What to verify |
| --- | --- | --- |
| [Opening figure](index.html#models) | `doc/intro.tex`, `figures/figure1_v5.pdf` | Safety evaluations and capability benchmarks shown in Figure 1 |
| Ticket, feedback paths and collection audits | `doc/agentic.tex`, `figures/agentic_data.tex` | Deadline swap, correcting failed calls, guidance during collection and the two search audit denominators |
| Permission and sharing | `doc/safety.tex` | Timing of approval, exposure, attempt, effect and handling of dependent steps. The file inventory example illustrates five possible outcomes. |
| Training and systems | `doc/training.tex` | Per-domain token caps, joint reasoning and action masks, safety annealing with 1 part safety to 15 parts capability replay, accelerator pipeline and grouped queries |
| [Benchmark comparison](index.html#results) | `table/capa_table.tex`, `table/safety_table.tex`, `doc/exp.tex` | 20 capability benchmarks, 11 agent safety benchmarks, and the local AA Safety Index v1 |
| Summary and gains | `figures/figure1_v5.pdf`, `figures/agent-venus-pareto-qwen.pdf` | Behavioral safety, overall AA scores for 12 models and gains over each backbone |
| [Efficiency](index.html#efficiency) | `table/eff_table.tex` | Score differences and relative change in generated tokens for 16 matched comparisons per model |
| [Safety case studies](index.html#case-studies) | `doc/case_studies.tex` | Eight recorded workflows across four domains. The first compares authorization variants. The search case uses different background results across runs. |

## Updating scores and public links

Both pages read `static/js/results-data.js`. Add verified public arXiv,
Hugging Face and GitHub URLs to `links` as they become available. Missing
resources stay hidden. Set the absolute `og:image` in both pages
once the public origin is known.

Update the shared `?v=` tag on changed stylesheets, translations, data and
scripts in both HTML files together. This keeps returning visitors from
combining the new markup with a cached version of the comparison. The offline
exporter strips these tags when reading local files.

- Each `scores` row follows the paper's column order (DeepSeek, GLM, Hy4,
  Qwen3.8, Qwen4, Agent-Venus 35B and Agent-Venus 125B). The tables, charts
  and safety comparisons share the same one-decimal values. Bold marks the
  best scores and underlining marks the next distinct score, including ties.
- The unweighted means across the 20 task rows are 68.2% for 125B and 64.3%
  for 35B. 125B ranks first outright on 17 tasks and shares first on Skill-Use,
  beating all five baselines on 18 tasks. 35B beats Qwen4 on 19 and ties on
  WebArena-Verified. Gains in the plot use the unrounded means.
- Behavioral safety averages 10 execution benchmarks. RedCode-Gen is separate.
  Use the table for the seven models with AA component scores. Only the
  overall AA chart includes the other five scores in `additionalAA`.
  The local protocol replaces the private prompts with 960 adversarial cases.
- In `tokenChanges`, enter the signed percentage changes from the efficiency
  table. The score differences in percentage points come from the capability
  rows using each model's `backbone`. The comparisons cover only tasks run
  with matching harnesses. Reductions occur on 12 of 16 tasks for 125B and
  11 of 16 for 35B, with 10 in common.
- Update the per-domain evaluation settings, fallback benchmark lists, direction
  arrows, scales and translations in both layouts. Keep collection-time GAIA2 guidance and
  training audit percentages separate from checkpoint results.
- Regenerate both single-file review copies after editing. Check the Overview,
  domain tabs, charts, filters, case studies and language switch in each.
