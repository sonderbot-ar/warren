"""The code version helper in the kernel (backlog #750): same value as before the move."""

import subprocess
from pathlib import Path

import pytest

from domains.analysis import runs
from shared_kernel import code_version as cv


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=True
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test")
    (root / "a.txt").write_text("one\n")
    _git(root, "add", "a.txt")
    _git(root, "commit", "-qm", "first")
    return root


def test_a_clean_commit_gives_its_hash(repo):
    head = _git(repo, "rev-parse", "HEAD")
    assert len(head) == 40
    assert cv.code_version(repo) == head


def test_a_changed_tracked_file_is_dirty(repo):
    (repo / "a.txt").write_text("two\n")
    assert cv.code_version(repo) == _git(repo, "rev-parse", "HEAD") + "+dirty"


def test_an_untracked_file_alone_is_not_dirty(repo):
    (repo / "b.txt").write_text("new\n")
    assert cv.code_version(repo) == _git(repo, "rev-parse", "HEAD")


def test_outside_a_repository_is_unknown(tmp_path, monkeypatch):
    lone = tmp_path / "lone"
    lone.mkdir()
    # stop git from finding a repository above the scratch folder
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    assert cv.code_version(lone) == "unknown"


def test_a_missing_folder_is_unknown(tmp_path):
    assert cv.code_version(tmp_path / "nowhere") == "unknown"


def test_runs_reexports_the_kernel_helper():
    assert runs.code_version is cv.code_version


def test_the_default_root_is_this_repository():
    root = Path(__file__).resolve().parents[2]
    assert cv.REPO_ROOT == root
    head = _git(root, "rev-parse", "HEAD")
    assert cv.code_version() in {head, head + "+dirty"}
