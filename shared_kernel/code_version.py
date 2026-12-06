"""The git commit the code runs from, stamped on everything Warren stores.

Analysis runs, evaluation batches, range builds, forecast origins, pipeline runs and news
clustering runs all record it, so it lives in the kernel rather than in any one layer
(backlog #750). Standard library only: the kernel imports no other package.
"""

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def code_version(root: Path = REPO_ROOT) -> str:
    """The git commit the code runs from, with '+dirty' when there are uncommitted changes."""
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return commit + ("+dirty" if status else "")
