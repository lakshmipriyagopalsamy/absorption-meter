"""Line-level fix linkage for the ``line`` rework rule (SZZ-style).

The ``strict`` rule links a fix to every earlier change in the window that touched one of the same
(non-hub) files. The ``line`` rule links a fix only to the changes that last wrote the lines the fix
deletes or modifies. For each fix, ``git blame --first-parent`` on the fix's first parent attributes
each such line to the first-parent change (merged pull request, squash merge or direct commit) that
last wrote it: the same unit ``read_changes`` counts as a change. Whitespace-only differences are
ignored.

A fix that only adds lines cannot be linked (a known limitation of SZZ-style linkage), so the rule
trades some recall for precision. Reverts are linked by commit id, as in the other rules.

This needs the repository, so it runs when analyzing a repository, or at export time
(``export --line-rework``), which stores the links in the dataset.
"""

from __future__ import annotations

import re
import subprocess
from typing import Dict, List, Sequence, Tuple

from .gitlog import Change, _git

DAY = 86400
MAX_LINK_DAYS = 365          # links further back than this are not stored (longer than any useful window)
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+")


def _deleted_ranges(repo: str, base: str, sha: str, path: str) -> List[Tuple[int, int]]:
    """Old-side line ranges (start, count) that the change deletes or modifies in ``path``."""
    out = []
    diff = _git(repo, ["diff", "-U0", "-w", "--no-renames", "--no-ext-diff", "--no-color", base, sha, "--", path])
    for line in diff.splitlines():
        m = _HUNK.match(line)
        if m:
            start, count = int(m[1]), int(m[2]) if m[2] is not None else 1
            if count > 0:
                out.append((start, count))
    return out


def _blamed(repo: str, base: str, path: str, ranges: Sequence[Tuple[int, int]]) -> Dict[str, int]:
    """First-parent changes that last wrote the given lines of ``path`` at ``base``, with line counts."""
    args = ["blame", "--first-parent", "-w", "-s", "-l", base]
    for start, count in ranges:
        args += ["-L", f"{start},+{count}"]
    counts: Dict[str, int] = {}
    for line in _git(repo, [*args, "--", path]).splitlines():
        sha = line.split(" ", 1)[0].lstrip("^")
        if len(sha) == 40:
            counts[sha] = counts.get(sha, 0) + 1
    return counts


def add_line_links(repo: str, changes: Sequence[Change], max_days: int = MAX_LINK_DAYS) -> None:
    """Set ``line_reworks`` on every fix: the earlier changes whose lines it deletes or modifies.

    Only changes in ``changes`` and within ``max_days`` before the fix are kept. Changes that are not
    fixes keep ``line_reworks = None``; a fix with no linked change gets an empty list.
    """
    from .metrics import hub_paths, is_fix

    ordered = sorted(changes, key=lambda c: c.timestamp)
    by_sha = {c.sha: c for c in ordered}
    hubs = hub_paths(ordered)
    for fix in ordered:
        if not is_fix(fix, "strict"):
            continue
        linked = set()
        if fix.parents:
            base = fix.parents[0]
            for path in sorted(set(fix.paths) - hubs):
                try:
                    ranges = _deleted_ranges(repo, base, fix.sha, path)
                    blamed = _blamed(repo, base, path, ranges) if ranges else {}
                except subprocess.CalledProcessError:
                    continue      # e.g. a path git cannot blame at the parent: no link from this file
                for sha in blamed:
                    earlier = by_sha.get(sha)
                    if earlier is not None and 0 < fix.timestamp - earlier.timestamp <= max_days * DAY:
                        linked.add(sha)
        fix.line_reworks = sorted(linked)
