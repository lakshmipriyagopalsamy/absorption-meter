"""Monthly delivery and absorption metrics computed from repository history.

Every measure here is a *proxy*: an observable stand-in for a concept that a
repository doesn't record directly. Each function says what it approximates and
what it misses.
"""

from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from statistics import mean, median
from typing import Dict, List, Optional, Sequence, Tuple

from .contracts import DriftEvent
from .gitlog import Change, month_of

DAY = 86400

# A follow-up change whose subject matches this is treated as a fix.
FIX_PATTERN = re.compile(
    r"\b(fix(e[sd])?|bug(fix)?|hotfix|regression|revert(ed|s)?|broke(n)?|rollback|roll back|patch(ed)?)\b",
    re.IGNORECASE,
)
# v0.3 (docs/METHOD-v0.3.md): maintenance titles that mention "fix" are not fixes.
NOT_FIX_PATTERN = re.compile(
    r"^\s*(chore|build|ci|docs?|style|tests?|refactor|perf|release|bump)\b|"
    r"^\s*\w+\((deps?|dependencies|ci|docs?|build|release|lint)\)|\bbump(s|ed)?\b|\btypos?\b",
    re.IGNORECASE,
)
# v0.3: files that link unrelated changes to fixes because most changes touch them.
HUB_PATTERN = re.compile(
    r"(^|/)(CHANGELOG|CHANGES|HISTORY|NEWS|RELEASE)[^/]*$|"
    r"(^|/)(Cargo\.toml|package\.json|pyproject\.toml|setup\.py|setup\.cfg|go\.mod|Gemfile|[^/]*\.gemspec|pom\.xml|"
    r"build\.gradle(\.kts)?|requirements[^/]*\.txt)$|"
    r"(^|/)(VERSION|version\.py|_version\.py|version\.txt)$|^\.github/",
    re.IGNORECASE,
)
HUB_SHARE = 0.10        # a path touched by more than this share of changes is a hub ...
HUB_MIN_CHANGES = 100   # ... in a history of at least this many changes
RULES = ("strict", "legacy", "line")


def is_fix(change: Change, rule: str = "strict") -> bool:
    """Whether a change looks like a fix under the given rework rule."""
    if rule == "legacy":
        return change.fix_legacy if change.fix_legacy is not None else bool(FIX_PATTERN.search(change.subject))
    if change.fix_strict is not None:
        return change.fix_strict
    if change.fix_legacy is not None:      # an older dataset: only the legacy flag was recorded
        return change.fix_legacy
    return bool(FIX_PATTERN.search(change.subject)) and not NOT_FIX_PATTERN.search(change.subject)


def hub_paths(changes: Sequence[Change]) -> set:
    """Paths excluded from fix linkage under the strict rule: hub patterns, plus paths touched by more than
    HUB_SHARE of the changes (only in histories of at least HUB_MIN_CHANGES changes)."""
    counts: Dict[str, int] = {}
    for c in changes:
        for p in set(c.paths):
            counts[p] = counts.get(p, 0) + 1
    hubs = {p for p in counts if HUB_PATTERN.search(p)}
    if len(changes) >= HUB_MIN_CHANGES:
        hubs |= {p for p, n in counts.items() if n > HUB_SHARE * len(changes)}
    return hubs


_SEMVER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")

# Test files, by common conventions across ecosystems.
TEST_PATTERN = re.compile(
    r"(^|/)(tests?|spec|specs|__tests__|testing|e2e)/|(^|/)test_[^/]*$|_test\.[a-z]+$|\.(test|spec)\.[a-z]+$|"
    r"_spec\.rb$|Tests?\.(java|kt|cs|swift)$",
    re.IGNORECASE,
)
# Files that are neither code nor tests: changes touching only these don't need a test.
NON_CODE_PATTERN = re.compile(
    r"\.(md|rst|txt|adoc|ya?ml|json|toml|ini|cfg|lock|csv|svg|png)$|(^|/)(docs?|\.github)/|(^|/)(LICENSE|CHANGELOG|"
    r"README|AUTHORS|CODEOWNERS)[^/]*$",
    re.IGNORECASE,
)


def is_untested_code_change(change: Change) -> Optional[bool]:
    """True if the change touches code but no test file; False if it touches tests; None if it
    touches no code at all (documentation or configuration only)."""
    tests = [p for p in change.paths if TEST_PATTERN.search(p)]
    code = [p for p in change.paths if not TEST_PATTERN.search(p) and not NON_CODE_PATTERN.search(p)]
    if not code:
        return None
    return not tests


@dataclass
class MonthStats:
    month: str
    changes: int = 0
    median_lines: Optional[float] = None
    median_files: Optional[float] = None
    mean_dirs: Optional[float] = None
    rework_rate: Optional[float] = None
    revert_rate: Optional[float] = None
    # Leading verification signal: share of code changes merged without any test change.
    untested_share: Optional[float] = None
    # Absorption: P = size-weighted changes whose rework window has closed,
    # A = the part of P that was not reworked. AR = A / P.
    production: Optional[float] = None
    absorbed: Optional[float] = None
    absorption_ratio: Optional[float] = None
    # Late rework: reworked 15-90 days after merging (beyond W, within the late window), over changes
    # whose late window has closed. Catches defects that surface weeks later but are fixed in the repo.
    late_rework_rate: Optional[float] = None
    # Examined absorption (needs pull-request data): the size-weighted share of matured changes that
    # were absorbed AND reviewed by someone other than the author. AR minus this is unexamined absorption.
    examined_absorption_ratio: Optional[float] = None
    releases: int = 0
    patch_release_rate: Optional[float] = None
    recovery_hours: Optional[float] = None
    contract_drift: int = 0
    contract_drift_per_100: Optional[float] = None
    # Team-reported (from --team-metrics); git can't see these.
    time_to_detect_hours: Optional[float] = None
    telemetry_coverage: Optional[float] = None
    mutation_score: Optional[float] = None
    critical_verified: Optional[float] = None
    escaped_defects: Optional[int] = None            # defects found after release (production, field)
    escaped_defects_per_100: Optional[float] = None  # per 100 changes that month
    days_to_first_defect: Optional[float] = None     # median days from release to first escaped defect
    # Filled from pull-request data when available.
    prs: Optional[int] = None
    median_lead_hours: Optional[float] = None
    median_first_review_hours: Optional[float] = None
    review_comments_per_100_lines: Optional[float] = None
    unreviewed_share: Optional[float] = None
    median_pr_lines: Optional[float] = None


@dataclass
class Analysis:
    months: List[MonthStats]
    total_changes: int
    first: Optional[str]
    last: Optional[str]
    rework_window_days: int
    releases_used: bool
    drift_events: List[DriftEvent] = field(default_factory=list)
    pr_data: bool = False
    team_data: bool = False
    late_window_days: int = 90
    rework_rule: str = "strict"


def size_weight(change: Change) -> float:
    """Weight of a change in P and A: log(1 + lines), so that one very large
    change can't dominate a month."""
    return math.log1p(max(change.lines, 0)) or 1.0


def _shares_path(a: Change, b: Change) -> bool:
    return bool(set(a.paths) & set(b.paths))


def rework_flags(changes: Sequence[Change], window_days: int = 14, rule: str = "strict") -> Dict[str, bool]:
    """Flag each change that was reworked within ``window_days``.

    A change counts as reworked if a later change reverts it, or if a later change
    that looks like a fix touches at least one of the same files. This is an
    SZZ-style approximation: it misses fixes with uninformative messages and can
    count unrelated fixes to a busy file.

    Each fix or revert looks back through a per-file (and per-commit-prefix) index
    of the changes in its window, so the cost grows with the number of fixes and
    the files they touch rather than with every pair of changes.

    ``rule="strict"`` (default, v0.3) ignores maintenance titles and links only through non-hub files;
    ``rule="legacy"`` is the v0.1/v0.2 rule (docs/METHOD-v0.3.md);
    ``rule="line"`` links a strict-rule fix only to the changes that last wrote the lines it deletes or
    modifies (``Change.line_reworks``, set by ``lines.add_line_links``).
    """
    if rule not in RULES:
        raise ValueError(f"unknown rework rule {rule!r}")
    if rule == "line":
        return _line_rework_flags(changes, window_days)
    ordered = sorted(changes, key=lambda c: c.timestamp)
    hubs = hub_paths(ordered) if rule == "strict" else set()
    window = window_days * DAY
    flagged = [False] * len(ordered)
    by_path: Dict[str, List[int]] = {}      # path -> indices of earlier changes touching it
    by_prefix: Dict[str, List[int]] = {}    # first 7 hex digits of a sha -> indices
    for j, later in enumerate(ordered):
        cutoff = later.timestamp - window
        target = later.reverted_sha
        if target:
            for i in by_prefix.get(target[:7], ()):
                if ordered[i].timestamp >= cutoff:
                    flagged[i] = True
        if is_fix(later, rule):
            for path in set(later.paths) - hubs:
                hits = by_path.get(path)
                if not hits:
                    continue
                k = len(hits)
                while k and ordered[hits[k - 1]].timestamp >= cutoff:
                    k -= 1
                for i in hits[k:]:
                    flagged[i] = True
                del hits[:k]                  # older entries can never fall inside a later window
        for path in set(later.paths) - hubs:
            by_path.setdefault(path, []).append(j)
        by_prefix.setdefault(later.sha[:7], []).append(j)
    return {c.sha: flagged[i] for i, c in enumerate(ordered)}


def _line_rework_flags(changes: Sequence[Change], window_days: int) -> Dict[str, bool]:
    """The ``line`` rule: reverts as in the other rules; fixes flag only their line-level links."""
    ordered = sorted(changes, key=lambda c: c.timestamp)
    window = window_days * DAY
    flagged = {c.sha: False for c in ordered}
    by_sha = {c.sha: c for c in ordered}
    by_prefix: Dict[str, List[Change]] = {}
    for c in ordered:
        by_prefix.setdefault(c.sha[:7], []).append(c)
    for later in ordered:
        cutoff = later.timestamp - window
        target = later.reverted_sha
        if target:
            for c in by_prefix.get(target[:7], ()):
                if cutoff <= c.timestamp < later.timestamp:
                    flagged[c.sha] = True
        if is_fix(later, "strict"):
            if later.line_reworks is None:
                raise ValueError("the line rework rule needs line-level links: analyze a repository, "
                                 "or export the dataset with --line-rework")
            for sha in later.line_reworks:
                earlier = by_sha.get(sha)
                if earlier is not None and cutoff <= earlier.timestamp < later.timestamp:
                    flagged[sha] = True
    return flagged


def release_failures(tags: Sequence[Tuple[int, str]], window_days: int = 7) -> List[Tuple[int, bool, Optional[float]]]:
    """For each semantic-version release, whether a patch release followed quickly.

    A patch release of the same major.minor within ``window_days`` is the proxy for
    a failed release, and the hours until that patch is the proxy for recovery
    time. Not every patch release fixes a failure, and not every failure gets a
    patch release, so read the trend, not the level.
    """
    parsed = []
    for ts, name in tags:
        m = _SEMVER.match(name)
        if m:
            parsed.append((ts, tuple(int(x) for x in m.groups())))
    parsed.sort()
    result = []
    for i, (ts, (major, minor, patch)) in enumerate(parsed):
        patches = [
            ts2 for ts2, (ma, mi, pa) in parsed[i + 1:]
            if 0 < ts2 - ts <= window_days * DAY and (ma, mi) == (major, minor) and pa > patch
        ]
        hours = round((min(patches) - ts) / 3600, 2) if patches else None
        result.append((ts, bool(patches), hours))
    return result


def _month_range(first: str, last: str) -> List[str]:
    y, m = map(int, first.split("-"))
    ly, lm = map(int, last.split("-"))
    months = []
    while (y, m) <= (ly, lm):
        months.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return months


def monthly(
    changes: Sequence[Change],
    tags: Sequence[Tuple[int, str]] = (),
    drift_events: Sequence[DriftEvent] = (),
    rework_window_days: int = 14,
    min_releases: int = 6,
    as_of: Optional[int] = None,
    late_window_days: int = 90,
    reviewed: Optional[Dict[str, bool]] = None,
    reviewed_from: Optional[int] = None,
    rework_rule: str = "strict",
) -> Analysis:
    """Aggregate changes into a contiguous month-by-month table.

    A change enters P and A only once its rework window has fully elapsed by ``as_of``, the analysis
    date. Pass the replay date to see what a team would have known then. Without ``as_of`` the newest
    change's time is used, which is conservative; the CLI passes the actual analysis date instead.

    ``late_window_days`` sets the late-rework window. ``reviewed`` maps change shas (merge or squash
    commits of pull requests) to whether someone other than the author reviewed them; when given,
    examined absorption is computed, and changes with no pull request count as unexamined.
    ``reviewed_from`` (a timestamp) limits that to months fully covered by the pull-request data.
    """
    if not changes:
        return Analysis([], 0, None, None, rework_window_days, False, list(drift_events))

    flags = rework_flags(changes, rework_window_days, rework_rule)
    late_flags = rework_flags(changes, late_window_days, rework_rule) if late_window_days > rework_window_days else None
    last_ts = as_of if as_of is not None else max(c.timestamp for c in changes)
    # Changes too recent for their rework window to have closed are right-censored.
    censor_after = last_ts - rework_window_days * DAY
    late_censor_after = last_ts - late_window_days * DAY
    reverted = {c.reverted_sha for c in changes if c.reverted_sha}
    lengths = sorted({len(r) for r in reverted})

    def was_reverted(c: Change) -> bool:   # some revert names a prefix of this sha
        return any(c.sha[:n] in reverted for n in lengths)

    first_m, last_m = changes[0].month, changes[-1].month
    by_month: Dict[str, List[Change]] = {m: [] for m in _month_range(first_m, last_m)}
    for c in changes:
        by_month[c.month].append(c)

    releases = [r for r in release_failures(tags) if first_m <= month_of(r[0]) <= last_m]
    releases_used = len(releases) >= min_releases

    rows = []
    for month, items in by_month.items():
        row = MonthStats(month=month, changes=len(items))
        if items:
            row.median_lines = float(median(c.lines for c in items))
            row.median_files = float(median(len(c.files) for c in items))
            row.mean_dirs = round(mean(len(c.top_dirs) for c in items), 3)
            code = [u for u in (is_untested_code_change(c) for c in items) if u is not None]
            if code:
                row.untested_share = round(sum(code) / len(code), 4)
            observable = [c for c in items if c.timestamp <= censor_after]
            if observable:
                row.rework_rate = round(sum(flags[c.sha] for c in observable) / len(observable), 4)
                row.revert_rate = round(
                    sum(was_reverted(c) for c in observable) / len(observable), 4
                )
                row.production = round(sum(size_weight(c) for c in observable), 3)
                row.absorbed = round(sum(size_weight(c) for c in observable if not flags[c.sha]), 3)
                row.absorption_ratio = round(row.absorbed / row.production, 4) if row.production else None
                covered = reviewed_from is None or month > month_of(reviewed_from)   # first month may be partial
                if reviewed is not None and row.production and covered:
                    examined = sum(size_weight(c) for c in observable if not flags[c.sha] and reviewed.get(c.sha))
                    row.examined_absorption_ratio = round(examined / row.production, 4)
            late_obs = [c for c in items if c.timestamp <= late_censor_after] if late_flags else []
            if late_obs:
                row.late_rework_rate = round(
                    sum(late_flags[c.sha] and not flags[c.sha] for c in late_obs) / len(late_obs), 4)
        month_releases = [(failed, hours) for ts, failed, hours in releases if month_of(ts) == month]
        row.releases = len(month_releases)
        if month_releases:
            row.patch_release_rate = round(sum(f for f, _ in month_releases) / len(month_releases), 4)
            hours = [h for _, h in month_releases if h is not None]
            if hours:
                row.recovery_hours = float(median(hours))
        row.contract_drift = sum(1 for e in drift_events if e.is_drift and month_of(e.timestamp) == month)
        if items:
            row.contract_drift_per_100 = round(100 * row.contract_drift / len(items), 3)
        rows.append(row)

    return Analysis(
        months=rows,
        total_changes=len(changes),
        first=first_m,
        last=last_m,
        rework_window_days=rework_window_days,
        releases_used=releases_used,
        drift_events=list(drift_events),
        late_window_days=late_window_days,
        rework_rule=rework_rule,
    )


def drop_incomplete_last_month(analysis: Analysis, now: Optional[datetime] = None) -> Analysis:
    """Remove the final month if it is the current, unfinished calendar month."""
    now = now or datetime.now(tz=timezone.utc)
    if analysis.months and analysis.months[-1].month == now.strftime("%Y-%m"):
        analysis.months = analysis.months[:-1]
        analysis.last = analysis.months[-1].month if analysis.months else None
    return analysis


TEAM_COLUMNS = {
    "recovery_hours": float,
    "time_to_detect_hours": float,
    "telemetry_coverage": float,
    "mutation_score": float,
    "critical_verified": float,
    "escaped_defects": int,
    "days_to_first_defect": float,
    "change_failure_rate": float,
    "deployments": int,
}


def load_team_metrics(analysis: Analysis, path: str) -> None:
    """Merge team-reported monthly measures from a CSV file.

    Columns: ``month`` (YYYY-MM) plus any of ``recovery_hours``,
    ``time_to_detect_hours``, ``telemetry_coverage`` (0-1, share of changes that
    ship with instrumentation), ``mutation_score`` (0-1, on critical test suites),
    ``critical_verified`` (0-1, share of critical requirements with automated verification),
    ``escaped_defects`` (count of defects found after release, in production or the field),
    ``days_to_first_defect`` (median days from release to the first escaped defect),
    ``change_failure_rate`` (0-1) and ``deployments``.
    Team values replace the repository proxies for the same month.
    """
    rows = {r.month: r for r in analysis.months}
    with open(path, newline="", encoding="utf-8") as fh:
        for record in csv.DictReader(fh):
            row = rows.get((record.get("month") or "").strip())
            if row is None:
                continue
            for column, cast in TEAM_COLUMNS.items():
                value = (record.get(column) or "").strip()
                if not value:
                    continue
                if column == "change_failure_rate":
                    row.patch_release_rate = float(value)
                elif column == "deployments":
                    row.releases = int(value)
                else:
                    setattr(row, column, cast(value))
    analysis.team_data = True
    for row in analysis.months:
        if row.escaped_defects is not None and row.changes:
            row.escaped_defects_per_100 = round(100 * row.escaped_defects / row.changes, 3)
    if any(r.releases for r in analysis.months):
        analysis.releases_used = True
