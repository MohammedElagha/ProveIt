"""Collect what changed, and say how certain it is that the task changed it.

Attribution values:
  since_baseline  the file was clean (or absent) at the baseline and differs now
  mixed           it was already modified at the baseline and changed again
  pre_existing    it was already modified at the baseline and has not changed since
  since_ref       it differs from the reference the user asked to compare against
  uncertain       no baseline; it cannot be tied to the task
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import signals
from .baseline import repo_status, resolve_roots, snapshot_directory
from .fingerprint import LARGE_BYTES, fingerprint, is_placeholder
from .gitutil import head_commit, resolve_commit, run_git, split_z
from .redact import is_sensitive_path, redact
from .util import ProveItError, clean_text

_EMPTY = {"sha1": "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
          "sha256": "6ef19b41225c5369f1c104d45d8d85efa9b057b53b14b4b9b939dd74decc5321"}
_DIFF = ["diff", "--no-ext-diff", "--no-textconv", "-M"]
ANALYSE_LIMIT = 400
TEXT_LIMIT = 512 * 1024


def _object_format(root) -> str:
    return (run_git(root, ["rev-parse", "--show-object-format"], check=False) or "sha1").strip()


def _parse_raw(text: str) -> List[Dict]:
    parts, rows, index = split_z(text), [], 0
    while index < len(parts):
        meta = parts[index].lstrip(":").split(" ")
        code = meta[4][0]
        row = {"status": code, "old_blob": meta[2], "path": parts[index + 1]}
        index += 2
        if code in "RC":
            row.update(old_path=row["path"], path=parts[index], similarity=int(meta[4][1:] or 0))
            index += 1
        if "160000" in meta[:2]:
            row["submodule"] = True
        rows.append(row)
    return rows


def _parse_numstat(text: str) -> Dict[str, Tuple]:
    parts, stats, index = (text or "").split("\0"), {}, 0
    while index < len(parts) and parts[index]:
        added, removed, path = parts[index].split("\t", 2)
        index += 1
        if not path:
            path = parts[index + 1]
            index += 2
        stats[path] = (None, None) if added == "-" else (int(added), int(removed))
    return stats


def _blob_id(root: Path, rel: str, algorithm: str) -> Optional[str]:
    if fingerprint(root, rel)["kind"] != "file":
        return None
    full = Path(root) / rel
    if full.stat().st_size > LARGE_BYTES:
        return None
    data = full.read_bytes()
    return hashlib.new(algorithm, b"blob %d\0" % len(data) + data).hexdigest()


def _read_text(root, rel) -> List[str]:
    info = fingerprint(root, rel)
    if info["kind"] != "file" or info.get("binary") or info["size"] > TEXT_LIMIT:
        return []
    return (Path(root) / rel).read_bytes().decode("utf-8", "replace").splitlines()


def file_diff(root, base: str, entry: Dict, context: int = 3) -> str:
    """Unified diff text for one changed file. Sensitive files are never shown."""
    if entry.get("sensitive"):
        return "(content withheld: sensitive file)\n"
    if entry.get("untracked"):
        lines = _read_text(root, entry["path"])
        return "(new untracked file)\n@@\n" + "".join("+%s\n" % line for line in lines)
    paths = [p for p in (entry.get("old_path"), entry["path"]) if p]
    return run_git(root, _DIFF + ["-U%d" % context, base, "--"] + [":(top,literal)" + p for p in paths],
                   check=False) or ""


def _changed_lines(diff: str) -> Tuple[List[str], List[str]]:
    added, removed, inside = [], [], False
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            inside = False
        elif line.startswith("@@"):
            inside = True
        elif inside and line.startswith("+"):
            added.append(line[1:])
        elif inside and line.startswith("-"):
            removed.append(line[1:])
    return added, removed


def _pair_exact_renames(root, rows: List[Dict], algorithm: str) -> List[Dict]:
    """Git only pairs renames it has in the index; pair plain `mv` renames by exact content."""
    deleted = {r["old_blob"]: r for r in rows if r["status"] == "D"}
    if not deleted:
        return rows
    paired = []
    for row in rows:
        if row.get("untracked"):
            match = deleted.pop(_blob_id(root, row["path"], algorithm), None)
            if match:
                row.update(status="R", old_path=match["path"], similarity=100)
                paired.append(match)
    return [r for r in rows if not any(r is p for p in paired)]


def _attribute(root, rows: List[Dict], base_repo: Dict) -> List[Dict]:
    prior = base_repo["fingerprints"]
    seen = set()
    for row in rows:
        names = [p for p in (row["path"], row.get("old_path")) if p]
        seen.update(names)
        known = [p for p in names if p in prior]
        if not known:
            row["attribution"] = "since_baseline"
        elif all(_current_id(root, p, prior[p]) == prior[p]["id"] for p in known):
            row["attribution"] = "pre_existing"
        else:
            row["attribution"] = "mixed"
    created = {fingerprint(root, r["path"])["id"]: r for r in rows if r.get("untracked")}
    for path, old in sorted(prior.items()):
        now = _current_id(root, path, old)
        if path in seen or now == old["id"] or is_placeholder(root, path):  # hidden by the Bash sandbox, not lost
            continue
        moved = created.get(old["id"])
        if now == "missing" and moved and moved["path"] not in prior:
            moved.update(status="R", old_path=path, similarity=100, attribution="since_baseline")
            continue
        rows.append({"path": path, "status": "D" if now == "missing" else "M",
                     "attribution": "mixed", "untracked": False,
                     "lost_user_changes": True, "sensitive": is_sensitive_path(path)})
    return rows


def _current_id(root, path, old) -> str:
    if old.get("kind") == "submodule":
        sub = Path(root) / path
        return "commit:%s" % (head_commit(sub) if sub.is_dir() else None)
    return fingerprint(root, path)["id"]


def _collect_git(root: Path, base_repo: Optional[Dict], ref: Optional[str]) -> Dict:
    head, limits, info = head_commit(root), [], {}
    algorithm = _object_format(root)
    empty = _EMPTY.get(algorithm, _EMPTY["sha1"])
    attribution = "uncertain"
    if base_repo:
        base = base_repo.get("head") or empty
        info["base_kind"] = "baseline"
        if base != empty and not resolve_commit(root, base):
            limits.append("The baseline commit no longer exists; compared with HEAD instead.")
            base, base_repo = head or empty, None
        elif base != empty and head and head != base and \
                (run_git(root, ["merge-base", base, head], check=False) or "").strip() != base:
            limits.append("History was rewritten or the branch changed after the baseline, so the diff "
                          "can include changes from other work.")
    elif ref:
        commit = resolve_commit(root, ref)
        if not commit:
            raise ProveItError("cannot resolve %r in %s" % (ref, root))
        merge = (run_git(root, ["merge-base", commit, "HEAD"], check=False) or "").strip()
        base, attribution = merge or commit, "since_ref"
        info.update(base_kind="ref", ref=ref)
        if merge and merge != commit:
            limits.append("Compared with the point where this branch left %s, not its latest commit." % ref)
    else:
        base = head or empty
        info["base_kind"] = "none"
        limits.append("No baseline: uncommitted changes are listed, but which of them belong to the task "
                      "cannot be confirmed.")
    rows = _parse_raw(run_git(root, _DIFF + ["--raw", "--no-abbrev", "-z", base, "--"]))
    stats = _parse_numstat(run_git(root, _DIFF + ["--numstat", "-z", base, "--"]))
    placeholders: List[str] = []
    status = {e["path"]: e for e in repo_status(root, placeholders)}
    if placeholders:
        limits.append("Skipped %d untracked paths that the Bash sandbox hides behind /dev/null: %s%s." % (
            len(placeholders), ", ".join(placeholders[:5]), ", ..." if len(placeholders) > 5 else ""))
    tracked = {r["path"] for r in rows}
    rows += [{"path": p, "status": "A", "untracked": True} for p, e in status.items()
             if e.get("untracked") and p not in tracked]
    for row in rows:
        entry = status.get(row["path"], {})
        added, removed = stats.get(row["path"], (0, 0))
        row.setdefault("untracked", False)
        row.update(staged=entry.get("staged", False), unstaged=entry.get("unstaged", False),
                   additions=added, deletions=removed, binary=added is None,
                   sensitive=is_sensitive_path(row["path"]), attribution=attribution)
    rows = _pair_exact_renames(root, rows, algorithm)
    if base_repo:
        rows = _attribute(root, rows, base_repo)
    if len(rows) > ANALYSE_LIMIT:
        limits.append("Only the first %d changed files were scanned for signals." % ANALYSE_LIMIT)
    for number, row in enumerate(rows):
        row.pop("old_blob", None)
        added, removed, blank = [], [], False
        if row["untracked"]:
            if not row["sensitive"]:
                added = _read_text(root, row["path"])
            row.update(additions=len(added), binary=bool(fingerprint(root, row["path"]).get("binary")))
        elif number < ANALYSE_LIMIT and not (row["sensitive"] or row.get("binary") or row.get("lost_user_changes")):
            added, removed = _changed_lines(file_diff(root, base, row, 0)[:4 * TEXT_LIMIT])
            squash = lambda lines: "".join("".join(lines).split())
            blank = bool(added or removed) and squash(added) == squash(removed)
        row.update(signals.analyse(row["path"], row["status"], added, removed, blank))
        if row.get("lost_user_changes"):
            row["signals"].append({"kind": "user_changes_lost",
                                   "detail": "uncommitted work present at the baseline is gone"})
    commits = []
    if head and base not in (head, empty):
        log = run_git(root, ["log", "--format=%h%x09%s", "-n", "50", "%s..HEAD" % base], check=False) or ""
        commits = [redact(clean_text(l))[0] for l in log.splitlines()]
    info.update(root=str(root), vcs="git", base=base, head=head, commits=commits,
                files=sorted(rows, key=lambda r: r["path"]), limitations=limits)
    return info


def _collect_plain(root: Path, base_repo: Optional[Dict]) -> Dict:
    if not base_repo:
        return {"root": str(root), "vcs": "none", "base_kind": "none", "base": None, "head": None,
                "commits": [], "files": [],
                "limitations": ["No Git history and no baseline: changes cannot be determined."]}
    before, after = base_repo["fingerprints"], snapshot_directory(root)
    now, rows = after["fingerprints"], []
    for path in sorted(set(before) | set(now)):
        old, new = before.get(path), now.get(path)
        if old and new and old["id"] == new["id"]:
            continue
        if not new and is_placeholder(root, path):
            after["limitations"].append("%s is hidden by the Bash sandbox and was not compared." % path)
            continue
        status = "A" if not old else "D" if not new else "M"
        added = _read_text(root, path) if status == "A" and not is_sensitive_path(path) else []
        rows.append(dict({"path": path, "status": status, "untracked": status == "A", "staged": False,
                          "unstaged": False, "additions": len(added), "deletions": 0,
                          "binary": bool((new or old).get("binary")), "sensitive": is_sensitive_path(path),
                          "attribution": "since_baseline"}, **signals.analyse(path, status, added, [])))
    return {"root": str(root), "vcs": "none", "base_kind": "baseline", "base": None, "head": None,
            "commits": [], "files": rows, "limitations": after["limitations"] + [
                "Without Git, modified files are detected but their previous content is not available."]}


def collect(paths, baseline: Optional[Dict] = None, ref: Optional[str] = None) -> Dict:
    """Collect changes for one or more repositories."""
    known = {r["root"]: r for r in (baseline or {}).get("repositories", [])}
    repos = []
    for item in resolve_roots(paths):
        base_repo = known.get(str(item["root"]))
        if item["git"]:
            result = _collect_git(item["root"], base_repo if base_repo and base_repo["vcs"] == "git" else None, ref)
        else:
            result = _collect_plain(item["root"], base_repo)
        if baseline and not base_repo:
            result["limitations"].append("The selected baseline does not cover this repository.")
        repos.append(result)
    files = [dict(f, repository=r["root"]) for r in repos for f in r["files"]]
    reliable = all(r["base_kind"] == "baseline" for r in repos)
    return {"schema_version": "1.0", "baseline_id": (baseline or {}).get("id"), "ref": ref,
            "repositories": repos, "risk": signals.assess(files, reliable),
            "workspace_id": workspace_id([r["root"] for r in repos])}


def workspace_id(roots) -> str:
    """Identity of the reviewed state; a different value means the workspace moved on."""
    digest = hashlib.sha256()
    for item in resolve_roots(roots):
        root = item["root"]
        if item["git"]:
            entries = repo_status(root)
            digest.update(("%s %s" % (root, head_commit(root))).encode("utf-8", "surrogateescape"))
            pairs = [(e["path"], _current_id(root, e["path"], {"kind": "submodule"} if e.get("submodule") else {}))
                     for e in entries]
        else:
            pairs = [(p, f["id"]) for p, f in snapshot_directory(root)["fingerprints"].items()]
        for path, ident in sorted(pairs):
            digest.update(os.fsencode("%s\0%s\0" % (path, ident)))
    return digest.hexdigest()[:16]


def bounded_diff(change_set: Dict, path: str, repository: Optional[str] = None, max_lines: int = 200,
                 offset: int = 0) -> str:
    """Redacted, size-limited diff of one collected file."""
    for repo in change_set["repositories"]:
        if repository and str(Path(repository).resolve()) != repo["root"]:
            continue
        for entry in repo["files"]:
            if entry["path"] == path:
                if repo["vcs"] != "git" and not entry["untracked"]:
                    return "(previous content unavailable without Git)\n"
                if entry.get("lost_user_changes"):
                    return "(baseline content was fingerprinted, not stored)\n"
                # Redact before slicing so a multi-line secret cannot slip through a page boundary.
                text = redact(clean_text(file_diff(repo["root"], repo["base"], entry)), personal=False)[0]
                lines = text.splitlines()
                shown = lines[offset:offset + max_lines]
                if offset + max_lines < len(lines):
                    shown.append("... %d more lines (use --offset %d)" % (
                        len(lines) - offset - max_lines, offset + max_lines))
                return "\n".join(shown) + "\n"
    raise ProveItError("not in the collected changes: %s" % path)
