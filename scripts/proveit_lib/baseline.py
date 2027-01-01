"""Baseline capture and lookup. Records fingerprints, never file content."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Optional

from . import VERSION
from .fingerprint import fingerprint, is_placeholder, walk_files
from .gitutil import discover, find_root, git_available, head_commit, run_git, split_z
from .redact import redact, redact_tree, strip_url_credentials
from .util import (ProveItError, check_id, create_exclusive, dump_json, new_id, now_iso,
                   read_json, state_dir)


def baselines_dir() -> Path:
    return state_dir() / "baselines"


def parse_status(text: str) -> List[Dict]:
    """Parse `git status --porcelain=v2 -z`."""
    entries, parts, index = [], split_z(text), 0
    while index < len(parts):
        line = parts[index]
        index += 1
        kind = line[0]
        if kind == "?":
            entries.append({"path": line[2:], "untracked": True})
        elif kind in "12":
            fields = line.split(" ", 8 if kind == "1" else 9)
            xy = fields[1]
            entry = {"path": fields[-1], "staged": xy[0] != ".", "unstaged": xy[1] != ".",
                     "code": xy, "index_blob": fields[7]}
            if fields[2][0] == "S":
                entry["submodule"] = fields[2]
            if kind == "2":
                entry["old_path"] = parts[index]
                index += 1
            entries.append(entry)
        elif kind == "u":
            entries.append({"path": line.split(" ", 10)[-1], "conflicted": True,
                            "staged": True, "unstaged": True, "code": line.split(" ")[1]})
    return entries


def repo_status(root, skipped: Optional[List[str]] = None) -> List[Dict]:
    """Current status. Untracked sandbox placeholders are left out and added to `skipped`."""
    entries = []
    for entry in parse_status(run_git(root, ["status", "--porcelain=v2", "-z", "--untracked-files=all"])):
        if entry.get("untracked") and is_placeholder(root, entry["path"]):
            if skipped is not None:
                skipped.append(entry["path"])
        else:
            entries.append(entry)
    return entries


def snapshot_repo(root: Path) -> Dict:
    """Capture one Git repository."""
    limitations = []
    head = head_commit(root)
    branch = run_git(root, ["symbolic-ref", "--short", "-q", "HEAD"], check=False)
    common = run_git(root, ["rev-parse", "--git-common-dir"], check=False) or ""
    git_dir = run_git(root, ["rev-parse", "--absolute-git-dir"], check=False) or ""
    common_path = (Path(root) / common.strip()).resolve()
    remotes = {}
    for name in (run_git(root, ["remote"], check=False) or "").split("\n"):
        if name:
            url = run_git(root, ["remote", "get-url", name], check=False)
            remotes[name] = strip_url_credentials((url or "").strip())
    entries = repo_status(root)
    prints = {}
    for entry in entries:
        for path in (entry["path"], entry.get("old_path")):
            if path is None or path in prints:
                continue
            if entry.get("submodule"):
                sub = Path(root) / path
                prints[path] = {"kind": "submodule", "id": "commit:%s" % (
                    head_commit(sub) if sub.is_dir() else None)}
            else:
                prints[path] = fingerprint(root, path)
    if head is None:
        limitations.append("The repository has no commits yet; everything is compared with an empty tree.")
    if any(p.get("partial") for p in prints.values()):
        limitations.append("Files over 32 MB are fingerprinted by size, time and sampled content.")
    if entries:
        limitations.append(
            "Files that were already modified are fingerprinted, not copied. If they change again, the "
            "two sets of edits cannot be separated line by line.")
    limitations.append("Files ignored by Git are not tracked.")
    return {"root": str(root), "vcs": "git", "common_dir": str(common_path),
            "worktree": Path(git_dir.strip()).resolve() != common_path, "remotes": remotes,
            "branch": branch.strip() if branch else None, "detached": bool(head and not branch),
            "head": head, "unborn": head is None, "status": entries, "fingerprints": prints,
            "limitations": limitations}


def snapshot_directory(root: Path, cache=None) -> Dict:
    prints, truncated = walk_files(root, cache)
    limits = ["Not a Git repository (or Git is unavailable): compared by file fingerprint only."]
    if truncated:
        limits.append("The directory has too many files; the fingerprint list is incomplete.")
    return {"root": str(root), "vcs": "none", "head": None, "branch": None, "status": [],
            "fingerprints": prints, "truncated": truncated, "limitations": limits}


def resolve_roots(paths) -> List[Dict]:
    """Turn user paths into [{root, git}] entries."""
    paths = list(paths) or ["."]
    for path in paths:
        if not Path(path).is_dir():
            raise ProveItError("not a directory: %s" % path)
    if git_available():
        repos = discover(paths)
        if repos:
            return [{"root": repo, "git": True} for repo in repos]
    return [{"root": Path(p).resolve(), "git": False} for p in paths]


def snapshot(paths) -> List[Dict]:
    return [snapshot_repo(r["root"]) if r["git"] else snapshot_directory(r["root"])
            for r in resolve_roots(paths)]


def capture(paths, task: str = "", request: str = "", constraints: Optional[List[str]] = None,
            acceptance: Optional[List[str]] = None, behavior: Optional[List[str]] = None,
            session: str = "", origin: str = "manual") -> Dict:
    repos = snapshot(paths)
    for repo in repos:
        try:
            state_dir().relative_to(repo["root"])
        except ValueError:
            continue
        repo["limitations"].append("The ProveIt state directory is inside this repository.")
    record = {
        "schema_version": "1.0", "proveit_version": VERSION, "created_at": now_iso(),
        "origin": origin, "session_id": session,
        "task": redact(task)[0], "request": redact(request)[0],
        "constraints": redact_tree(list(constraints or [])),
        "acceptance_criteria": redact_tree(list(acceptance or [])),
        "existing_behavior": redact_tree(list(behavior or [])),
        "repositories": repos,
        "limitations": [] if request else ["The original user request was not recorded."],
    }
    for _ in range(5):
        record_id = new_id(task or Path(repos[0]["root"]).name)
        record = dict([("id", record_id)] + [(k, v) for k, v in record.items() if k != "id"])
        if create_exclusive(baselines_dir() / (record_id + ".json"), dump_json(record)):
            return record
    raise ProveItError("could not allocate a baseline id")


def load(baseline_id: str) -> Dict:
    return read_json(baselines_dir() / (check_id(baseline_id, "baseline id") + ".json"))


def list_all(roots=None) -> List[Dict]:
    """Baselines newest first, optionally limited to those covering at least one of the given roots."""
    wanted = None if roots is None else {str(r) for r in ([roots] if isinstance(roots, (str, Path)) else roots)}
    found = []
    folder = baselines_dir()
    if folder.is_dir():
        for path in folder.glob("*.json"):
            try:
                record = read_json(path)
            except ProveItError:
                continue
            if wanted is None or any(r["root"] in wanted for r in record.get("repositories", [])):
                found.append((record.get("created_at", ""), os.stat(str(path)).st_mtime_ns, record))
    return [item[2] for item in sorted(found, key=lambda i: i[:2], reverse=True)]


def select(roots, session: str = "") -> Dict:
    """Pick a baseline for the given roots and say how certain the choice is."""
    candidates = list_all(roots)
    if not candidates:
        return {"baseline": None, "reason": "none recorded", "ambiguous": False, "alternatives": []}
    same = [c for c in candidates if session and c.get("session_id") == session]
    chosen = (same or candidates)[0]
    others = [c["id"] for c in candidates if c["id"] != chosen["id"]]
    unsure = len(same) != 1 and len(candidates) > 1
    reason = "recorded in this session" if same else "most recent for this repository"
    return {"baseline": chosen, "reason": reason, "ambiguous": unsure, "alternatives": others[:5]}


def delete(baseline_id: str) -> None:
    path = baselines_dir() / (check_id(baseline_id, "baseline id") + ".json")
    if not path.is_file():
        raise ProveItError("no such baseline: %s" % baseline_id)
    path.unlink()


def roots_for(paths) -> List[Path]:
    """The repositories (or plain directories) that a baseline of these paths would cover."""
    return [r["root"] for r in resolve_roots(paths)]
