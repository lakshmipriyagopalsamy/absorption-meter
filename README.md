# absorption-meter

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24521870.svg)](https://doi.org/10.5281/zenodo.24521870)

**See when a repository produces change faster than it can absorb it, from the history you already have.**

`absorption-meter` is an open-source command-line tool and GitHub Action. It reads a repository's
version-control history (and, optionally, pull requests and your own delivery data) and reports, month by
month, how much change the team produces, how much of it sticks without rework, and where unabsorbed
change is building up as **delivery debt**. It also flags API and schema changes that broke compatibility
without a version bump.

It works on any Git repository. It needs no data about AI usage and compares a repository only with its
own history, never with other teams.

Created and maintained by **Lakshmi Priya Gopalsamy** ([ORCID 0009-0002-3628-2540](https://orcid.org/0009-0002-3628-2540)).
`absorption-meter` is an independent open-source tool. It implements the change absorption model from the
author's [CATS framework](#background-the-cats-framework), and can be used on its own.

> **Status: early-stage research software.** Every measure is a proxy, and the decision thresholds are
> starting points to tune to your own history. The rework measure is being validated: see
> [Accuracy of the rework measure](#accuracy-of-the-rework-measure).

## What it tells you

| Question | What the report shows |
|---|---|
| Is change being absorbed? | Production (**P**, changes merged, weighted by size), absorption (**A**, the part not reverted, hotfixed or reworked within 14 days) and the absorption ratio **AR_repo = A / P**, month by month |
| Is unabsorbed change piling up? | Delivery-debt signals, and the delivery metrics they hide behind (paired metrics, below) |
| Are changes getting harder to make? | Change cost: lines and top-level modules touched per change |
| Are tests keeping up? | Share of code changes merged without test changes |
| Are interfaces breaking silently? | OpenAPI, Swagger and JSON Schema changes that broke compatibility without a version bump |
| Was the change actually examined? | Late rework, review depth, unreviewed share and examined absorption (with pull-request data) |
| What should we do? | A decision, **Scale**, **Hold** or **Address**, from decision rules R0–R6, judged against the repository's own baseline |

Typical uses: watching delivery health while a team adopts AI coding assistants; setting a baseline
before a rollout; and studying how repositories behave as the volume and size of change grow.

## Quick start

```bash
pip install git+https://github.com/lakshmipriyagopalsamy/absorption-meter
absorption-meter analyze path/to/repo --since 2025-01-01
```

The report opens with a decision (Scale, Hold or Address), then the four pairs, a month-by-month table
and any contract drift.

Try it without a repository, on the bundled demo team:

```bash
absorption-meter analyze --input examples/demo/changes.jsonl --team-metrics examples/demo/team.csv
```

Options:

| Option | Adds |
|---|---|
| `--github OWNER/REPO` | Lead time, decision latency and review depth from pull requests (uses `GITHUB_TOKEN`) |
| `--team-metrics team.csv` | Telemetry coverage, time to detect, recovery, deployments, from your own systems ([template](docs/team-metrics-template.csv)) |
| `--format json` | Machine-readable output |
| `--fail-on-signal` | Exit status 2 on a debt signal or a Hold, for CI gates |
| `--recent 3 --baseline 6 --k 1` | Window sizes and sensitivity of the baseline comparison |
| `--robust` | Median and MAD baseline instead of mean and standard deviation (resists outlier months) |
| `--prs prs.json` | Pull-request data saved as JSON (the records `--github` reads), analyzed offline |
| `--rework-rule legacy` | The v0.2 rework rule (v0.3 default: ignore maintenance titles and hub files when linking fixes) |
| `--rework-rule line` | Line-level rule (experimental): link a fix only to the changes that last wrote the lines it deletes or modifies (`git blame`). Slower; for a dataset, export it with `--line-rework` |
| `--late-window 90` | Days for late rework: fixes after the 14-day window but within this many days |
| `--input data.jsonl` | Analyze an exported dataset instead of a repository |
| `--as-of YYYY-MM-DD` | Analysis date: changes whose 14-day window hasn't closed by then are left out of P and A (default: today, or `--until`; a dataset uses the date it was read) |

`absorption-meter contracts path/to/repo` lists OpenAPI or JSON Schema changes that broke
compatibility without a version bump. This is a partial compatibility check, not full contract
validation (see [Scope and limitations](#scope-and-limitations)). `absorption-meter export path/to/repo -o data.jsonl` writes a
shareable dataset that holds no names, e-mail addresses or commit messages.

### GitHub Action

```yaml
on:
  schedule: [{ cron: "0 6 1 * *" }]   # monthly
  workflow_dispatch:
jobs:
  absorption:
    runs-on: ubuntu-latest
    permissions: { contents: read, pull-requests: read }
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }
      - uses: lakshmipriyagopalsamy/absorption-meter@v0.3.0
        with: { github-prs: "true" }
```

The report appears in the job summary. For production workflows, pin the action to the release's
full commit SHA instead of the tag (`uses: lakshmipriyagopalsamy/absorption-meter@<sha>  # v0.3.0`).

## How it measures

- **AR_repo.** The full absorption model also requires a first-run CI pass; git history doesn't record
  CI, so the tool reports the repository proxy **AR_repo**.
- **Delivery debt** is broader than technical debt. Technical debt is shortcuts in the code or design;
  delivery debt is change shipped faster than the team could verify, integrate, observe and decide on it.
  DORA metrics measure the pipeline, so they can stay green while delivery debt grows.
- **Paired metrics.** The report reads each DORA outcome metric next to an earlier signal:

  | DORA metric | Paired indicator |
  |---|---|
  | Deployment frequency | Verification effectiveness: mutation score or critical requirements verified (code changes without test changes as proxy; rework rate corroborates) |
  | Lead time | Decision latency; change cost |
  | Change failure rate | Contract drift |
  | Recovery time | Telemetry coverage; time to detect |

  A DORA metric that improves or holds while its indicator worsens is the signature of hidden debt.
- **Decision rules R0–R6** turn the signals into Scale, Hold or Address, against the repository's own
  baseline (by default the last 3 months against the previous 6).

Operational definitions of every measure are in [`docs/PLAYBOOK.md`](docs/PLAYBOOK.md#9-operational-definitions)
and the rework rule is specified in [`docs/METHOD-v0.3.md`](docs/METHOD-v0.3.md).

## Scope and limitations

The tool measures what version control and optional team data can show. It does not run mutation
tests, instrument services or judge whether a human decision was a good one.

| Area (CATS control) | What `absorption-meter` does | Coverage |
|---|---|---|
| Contracts | Detects selected breaking changes in OpenAPI 3, Swagger 2 and JSON Schema files: removed paths, operations, 2xx responses or properties; newly required inputs; type changes; removed request enum values. External `$ref` targets, constraint changes (`pattern`, `minLength` …), `oneOf`/`anyOf`/`allOf`, AsyncAPI, protobuf and GraphQL are not analyzed | Partial |
| Automated verification | Share of code changes merged without test changes (a proxy); accepts team-reported mutation score or critical-requirements coverage | Partial |
| Telemetry | Accepts team-reported telemetry coverage, time to detect and recovery time | Partial (team data) |
| Simplification | Change cost: lines and top-level modules touched per change | Proxy |
| Ownership and decisions | Pull-request decision latency, review depth, unreviewed share and examined absorption (with `--github`); decision rules R0–R6 | Partial |

### Accuracy of the rework measure

Rework is detected from reverts and from fix-like follow-up changes to the same files within 14 days. It
misses silent fixes. Since v0.3 it ignores maintenance titles and hub files (changelogs, manifests, files
most changes touch), which reduced over-counting ([comparison](examples/rule_comparison.md)).

A first hand-labelled check found that over-counting remains high in a busy repository: of 30 randomly
sampled Homebrew links flagged by the v0.3 rule, 5 were judged real fixes (17%, 95% CI 8–35%; one
labeller). Treat AR_repo as indicative, and read it as a trend within one repository, not as a level. A
stricter line-level rule, which links a fix only to the change that wrote the lines it modifies, is
available as `--rework-rule line` and is being evaluated in a blind second round; results will be reported
here whatever they show. On the same Homebrew history it keeps 199 of the 1,530 v0.3 links and flags 177
changes as reworked instead of 884. It cannot link fixes that only add lines.

### Absorbed or unexamined?

Low rework can mean a change was solid, or that nobody looked closely and its defects surfaced later, in
production or on field devices, outside the git window. Since v0.2.0 the report separates the two:
- **Late rework:** fixes 15–90 days after merging (`--late-window`), over changes whose window has closed;
- **Examined absorption** and **unreviewed share** (with `--github` or `--prs`): how much absorbed change was
  actually reviewed by someone other than its author. A rising unreviewed share also fires R6;
- **Escaped defects** and **days to first defect** (team data): failures git never sees. Rising escaped
  defects fire R3.

When these point the other way from AR_repo, the report lists **cautions** under the decision. Cautions
qualify the verdict; they never change it on their own.

See it in one command, with no GitHub token: the `examples/unexamined/` team keeps AR_repo near 0.89, so AR
alone says *Scale cautiously*, while its review and defect data turn the verdict to *Address* with five
cautions:

```bash
absorption-meter analyze --input examples/unexamined/changes.jsonl \
  --prs examples/unexamined/prs.json --team-metrics examples/unexamined/team.csv
```

## Reproducibility

[`examples/`](examples/) holds:
- a synthetic demo team, where every signal fires;
- an "absorbed or unexamined?" demo;
- a worked example on the public history of Homebrew/brew, with the decision rules replayed month by month;
- [field tests on ten more public projects](examples/field-tests/README.md), eight of which adopted AI
  tooling.

| | |
|---|---|
| Homebrew source | [Homebrew/brew](https://github.com/Homebrew/brew) mainline, pinned to commit `3e47189a707c739ee1278a28a3b845f5834574e6` (BSD-2-Clause) |
| Dataset | `examples/homebrew/changes.jsonl`, made with `absorption-meter export path/to/brew --since 2024-07-01 --until 2026-11-01` (4,176 changes; no names, e-mails or messages) |
| Window and dates | Calendar months; rework window *W* = 14 days; only changes whose window has closed by the analysis date enter P and A; baseline: last 3 months against the previous 6 |
| Replay | `scripts/rule_timeline.py` re-runs the rules as of the end of each month using only history up to then (`timeline.csv`, `rule_timeline.md`; `robust/` uses the median/MAD baseline) |
| Demo | `examples/demo/make_demo.py`, deterministic (seed 20260101) |
| Regenerate everything | `scripts/reproduce.sh`, with no network access and no clones |
| Check | `git status --short` should show no changes afterwards; CI runs the script and fails on any difference |
| Outputs | `examples/*/report.md` and `report.json`, `examples/homebrew/{monthly,timeline}.csv`, `rule_timeline.md`, `robust/`, `figures/*.dat` |
| Environment | Python 3.9 or later (CI: 3.9, 3.12, 3.13), PyYAML; `pip install -e .` |
| Tests | `pytest`: includes merge counting, window boundaries, the matured-cohort replay, and checks that every worked-example number follows from the committed outputs |
| Performance | Linear in history length: about 2 s for 100,000 changes ([benchmark](docs/BENCHMARK.md)) |

## Background: the CATS framework

`absorption-meter` grew out of the author's research on the *AI velocity paradox*: AI raises how fast a
team can produce change, but not how fast its system can absorb that change. The **CATS framework**
describes how to raise absorption with four controls, **C**ontracts, **A**utomated verification,
**T**elemetry and **S**implification, on top of human decision ownership, and when to scale AI use or hold.

The framework is documented separately in the [CATS playbook](docs/PLAYBOOK.md), which also explains how
to apply it with or without this tool. The tool implements the framework's measurement model; the
framework does not depend on the tool.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
scripts/reproduce.sh                               # regenerate all example outputs and figure data
```

## Citing

Cite the software as: Gopalsamy, L. P. *absorption-meter: measuring change absorption and delivery debt
from version-control history* (software). Zenodo.
[doi:10.5281/zenodo.24521870](https://doi.org/10.5281/zenodo.24521870) (all versions; v0.3.0 is
[10.5281/zenodo.24600745](https://doi.org/10.5281/zenodo.24600745)). See also [`CITATION.cff`](CITATION.cff).
Results from earlier versions remain reproducible with `--rework-rule legacy` (checked by
`test_legacy_rule_reproduces_v0_2_homebrew_exactly`).

To refer to the framework, cite the [CATS playbook](docs/PLAYBOOK.md). The ideas were first presented in
*The AI Velocity Paradox* (October 2026) and at Raptors Conference 2026. A research article is in
preparation.

## License

Code: [MIT](LICENSE.txt). Documentation (`docs/`): [CC BY 4.0](LICENSE-docs.md).
