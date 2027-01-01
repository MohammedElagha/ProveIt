"""Safe, read-only Git access. Never builds shell strings and never mutates a repository."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional

from .util import ProveItError

_BASE = [
    "--no-optional-locks", "-c", "core.quotepath=off", "-c", "core.fsmonitor=false",
    "-c", "core.hooksPath=" + os.devnull, "-c", "color.ui=false", "-c", "diff.noprefix=false",
    "-c", "diff.mnemonicPrefix=false",
    # A repository could tell Git to overlook edits that keep a file's size and modification time.
    "-c", "core.trustctime=true", "-c", "core.checkStat=default",
]
READ_ONLY = {"rev-parse", "status", "diff", "ls-files", "cat-file", "remote", "symbolic-ref",
             "merge-base", "log", "for-each-ref"}


def git_available() -> bool:
    return shutil.which("git") is not None


def run_git(root, args: List[str], check: bool = True, timeout: int = 60) -> Optional[str]:
    """Run a read-only git command. Returns None on failure when check is False."""
    if args[0] not in READ_ONLY:
        raise ProveItError("refusing non read-only git command: %s" % args[0])
    if not git_available():
        if check:
            raise ProveItError("git is not installed")
        return None
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_EXTERNAL_DIFF")}
    env.update(LC_ALL="C", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_PAGER="cat")
    try:
        proc = subprocess.run(["git"] + _BASE + ["-C", str(root)] + args, env=env, timeout=timeout,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except subprocess.TimeoutExpired:
        raise ProveItError("git %s timed out after %ss" % (args[0], timeout))
    if proc.returncode != 0:
        if check:
            raise ProveItError("git %s failed: %s" % (
                args[0], proc.stderr.decode("utf-8", "replace").strip()[:300]))
        return None
    return proc.stdout.decode("utf-8", "surrogateescape")


def find_root(path) -> Optional[Path]:
    path = Path(path)
    if not path.is_dir():
        raise ProveItError("not a directory: %s" % path)
    out = run_git(path, ["rev-parse", "--show-toplevel"], check=False)
    return Path(out.rstrip("\n")).resolve() if out and out.strip() else None


def head_commit(root) -> Optional[str]:
    out = run_git(root, ["rev-parse", "--verify", "-q", "HEAD^{commit}"], check=False)
    return out.strip() if out else None


def resolve_commit(root, ref: str) -> Optional[str]:
    if not ref or ref.startswith("-") or "\0" in ref:
        raise ProveItError("invalid git reference: %r" % ref)
    out = run_git(root, ["rev-parse", "--verify", "-q", ref + "^{commit}"], check=False)
    return out.strip() if out else None


def split_z(text: Optional[str]) -> List[str]:
    return [part for part in (text or "").split("\0") if part]


def discover(paths, max_depth: int = 3) -> List[Path]:
    """Find repositories at, above, or nested below the given paths."""
    found: List[Path] = []

    def add(item: Path):
        if item not in found:
            found.append(item)

    for raw in paths:
        start = Path(raw).resolve()
        root = find_root(start)
        if root:
            add(root)
            continue
        for current, dirs, files in os.walk(str(start), followlinks=False):
            depth = len(Path(current).relative_to(start).parts)
            if ".git" in dirs or ".git" in files:
                nested = find_root(current)
                if nested:
                    add(nested)
                dirs[:] = []
                continue
            dirs[:] = [] if depth >= max_depth else sorted(
                d for d in dirs if d not in ("node_modules", "vendor") and not d.startswith("."))
    return found
