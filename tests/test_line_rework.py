"""The ``line`` rework rule: a fix is linked only to the changes that last wrote the lines it changes."""

import io

import pytest
from conftest import day

from absorption_meter.cli import main
from absorption_meter.dataset import read_dataset, write_dataset
from absorption_meter.gitlog import read_changes
from absorption_meter.lines import add_line_links
from absorption_meter.metrics import rework_flags


def _lines(*rows):
    return "".join(f"{r}\n" for r in rows)


def _history(repo):
    """A writes lines 1-2 of app.py, B appends lines 3-4; the fix rewrites line 1 only."""
    base = repo.commit({"app.py": _lines("x = 0", "y = 0")}, "Initial version", day(2024, 1, 1))
    a = repo.commit({"app.py": _lines("x = 1", "y = 1")}, "Add feature A", day(2024, 3, 1))
    b = repo.commit({"app.py": _lines("x = 1", "y = 1", "z = 1", "w = 1")}, "Add feature B", day(2024, 3, 2))
    fix = repo.commit({"app.py": _lines("x = 2", "y = 1", "z = 1", "w = 1")}, "Fix x in A", day(2024, 3, 5))
    return base, a, b, fix


def test_fix_links_only_to_the_change_that_wrote_its_lines(repo):
    base, a, b, fix = _history(repo)
    changes = read_changes(repo.path)
    add_line_links(repo.path, changes)
    by_sha = {c.sha: c for c in changes}
    assert by_sha[fix].line_reworks == [a]
    assert by_sha[a].line_reworks is None            # not a fix: nothing computed

    line = rework_flags(changes, rule="line")
    strict = rework_flags(changes, rule="strict")
    assert line[a] and not line[b]
    assert strict[a] and strict[b]                    # the file-level rule also flags the unrelated change


def test_window_applies_to_line_links(repo):
    base, a, b, fix = _history(repo)
    changes = read_changes(repo.path)
    add_line_links(repo.path, changes)
    assert not rework_flags(changes, window_days=2, rule="line")[a]   # A is 4 days before the fix
    assert rework_flags(changes, window_days=7, rule="line")[a]


def test_additions_only_fix_links_nothing(repo):
    a = repo.commit({"app.py": _lines("x = 1")}, "Add feature", day(2024, 3, 1))
    fix = repo.commit({"app.py": _lines("x = 1", "check(x)")}, "Fix missing check", day(2024, 3, 3))
    changes = read_changes(repo.path)
    add_line_links(repo.path, changes)
    assert {c.sha: c for c in changes}[fix].line_reworks == []
    assert not rework_flags(changes, rule="line")[a]


def test_lines_from_a_merged_branch_link_to_the_merge(repo):
    repo.commit({"app.py": _lines("x = 0")}, "Initial version", day(2024, 1, 1))
    repo.checkout("feature", create=True)
    repo.commit({"app.py": _lines("x = 1")}, "Work in progress", day(2024, 3, 1))
    repo.checkout("main")
    merge = repo.merge("feature", "Merge pull request #1", day(2024, 3, 2))
    fix = repo.commit({"app.py": _lines("x = 2")}, "Fix x", day(2024, 3, 4))
    changes = read_changes(repo.path)
    add_line_links(repo.path, changes)
    assert {c.sha: c for c in changes}[fix].line_reworks == [merge]   # the first-parent change, not the branch commit
    assert rework_flags(changes, rule="line")[merge]


def test_revert_still_counts_under_line_rule(repo):
    repo.commit({"app.py": _lines("x = 0")}, "Initial version", day(2024, 1, 1))
    a = repo.commit({"app.py": _lines("x = 1")}, "Add feature", day(2024, 3, 1))
    repo.commit({"app.py": _lines("x = 0")}, f'Revert "Add feature"\n\nThis reverts commit {a}.', day(2024, 3, 3))
    changes = read_changes(repo.path)
    add_line_links(repo.path, changes)
    assert rework_flags(changes, rule="line")[a]


def test_dataset_keeps_line_links(repo):
    base, a, b, fix = _history(repo)
    changes = read_changes(repo.path)
    add_line_links(repo.path, changes)
    buf = io.StringIO()
    write_dataset(buf, changes)
    buf.seek(0)
    meta, loaded, _, _ = read_dataset(buf)
    assert meta["line_rework"] is True
    assert rework_flags(loaded, rule="line") == rework_flags(changes, rule="line")


def test_missing_links_are_an_error(repo):
    _history(repo)
    changes = read_changes(repo.path)
    with pytest.raises(ValueError, match="line-rework"):
        rework_flags(changes, rule="line")


def test_cli_line_rule_on_repository_and_dataset(repo, tmp_path, capsys):
    _history(repo)
    assert main(["analyze", repo.path, "--rework-rule", "line", "--keep-current-month"]) == 0

    plain = tmp_path / "plain.jsonl"
    assert main(["export", repo.path, "--output", str(plain)]) == 0
    assert main(["analyze", "--input", str(plain), "--rework-rule", "line"]) == 1
    assert "--line-rework" in capsys.readouterr().err

    linked = tmp_path / "linked.jsonl"
    assert main(["export", repo.path, "--line-rework", "--output", str(linked)]) == 0
    assert main(["analyze", "--input", str(linked), "--rework-rule", "line", "--keep-current-month"]) == 0
