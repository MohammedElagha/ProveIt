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

from . import claims, signals
from .baseline import parse_status, repo_status, resolve_roots, snapshot_directory
from .fingerprint import LARGE_BYTES, HashCache, fingerprint, is_placeholder
from .gitutil import head_commit, resolve_commit, run_git, split_z
from .redact import is_sensitive_path, redact
from .util import ProveItError, clean_text

_EMPTY = {"sha1": "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
          "sha256": "6ef19b41225c5369f1c104d45d8d85efa9b057b53b14b4b9b939dd74decc5321"}
_DIFF = ["diff", "--no-ext-diff", "--no-textconv", "-M"]
ANALYSE_LIMIT = 400
BATCH_LINES = 200000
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


def _all_diffs(root, base: str, rows: List[Dict], stats: Dict[str, Tuple]) -> Dict[str, str]:
    """Diffs of all changed tracked files from one Git call, or {} if they cannot be told apart for certain.

    One call per file is slow in large repositories, because each of them goes through the whole index.
    """
    if sum((added or 0) + (removed or 0) for added, removed in stats.values()) > BATCH_LINES:
        return {}
    text = run_git(root, _DIFF + ["-U0", base, "--"], check=False) or ""
    # Without context lines, every line of content starts with a sign, so this can only be a header.
    sections = ["diff --git " + part for part in ("\n" + text).split("\ndiff --git ")[1:]]
    if len(sections) != len(rows) or any(r["status"] not in "AMDR" for r in rows):
        return {}
    return {row["path"]: section for row, section in zip(rows, sections)}  # both lists come in Git's order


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


class _Claims:
    """Completion claims in the text that belongs to the change."""

    def __init__(self):
        self.groups, self.files, self.skipped, self.commits, self.limitations = [], 0, 0, 0, []

    def read(self, row: Dict, added: List[str], complete: bool = True) -> None:
        if row.get("attribution") == "pre_existing" or row["status"] == "D":
            return
        text = not (row.get("binary") or row.get("sensitive"))
        found = claims.in_file(row["path"], added) if text else None
        if found is None:
            return
        # Lines counted by Git but not read: a file beyond the limits of the analysis.
        if complete and (added or not row.get("additions")):
            self.files += 1
            self.groups.append(found)
        else:
            self.skipped += 1

    def result(self) -> Dict:
        if self.skipped:
            self.limitations.append("%d changed text file(s) were not searched for completion claims." % self.skipped)
        return {"groups": self.groups, "files": self.files, "commits": self.commits, "limitations": self.limitations}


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
    diffs = _all_diffs(root, base, rows, stats) if len(rows) > 1 else {}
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
    said = _Claims()
    for number, row in enumerate(rows):
        row.pop("old_blob", None)
        added, removed, blank = [], [], False
        if row["untracked"]:
            if not row["sensitive"]:
                added = _read_text(root, row["path"])
            row.update(additions=len(added), binary=bool(fingerprint(root, row["path"]).get("binary")))
        elif number < ANALYSE_LIMIT and not (row["sensitive"] or row.get("binary") or row.get("lost_user_changes")):
            added, removed = _changed_lines((diffs.get(row["path"]) or file_diff(root, base, row, 0))[:4 * TEXT_LIMIT])
            squash = lambda lines: "".join("".join(lines).split())
            blank = bool(added or removed) and squash(added) == squash(removed)
        row.update(signals.analyse(row["path"], row["status"], added, removed, blank))
        said.read(row, added, number < ANALYSE_LIMIT or row["untracked"])
        if row.get("lost_user_changes"):
            row["signals"].append({"kind": "user_changes_lost",
                                   "detail": "uncommitted work present at the baseline is gone"})
    commits = []
    if head and base not in (head, empty):
        log = run_git(root, ["log", "--format=%h%x09%s%x1f%b%x1e", "-n", "51", "%s..HEAD" % base], check=False) or ""
        entries = [e.strip("\n").partition("\x1f") for e in log.split("\x1e") if e.strip()]
        commits = [redact(clean_text(subject))[0] for subject, _, _ in entries[:50]]
        for subject, _, body in entries[:50]:
            short, _, title = subject.partition("\t")
            said.groups.append(claims.find([title, ""] + body.splitlines(), "commit " + short, message=True))
        said.commits = len(commits)
        if len(entries) > 50:
            said.limitations.append("Only the latest 50 commit messages were searched for completion claims.")
    info["claims"] = said.result()
    info.update(root=str(root), vcs="git", base=base, head=head, commits=commits,
                files=sorted(rows, key=lambda r: r["path"]), limitations=limits)
    return info


def _collect_plain(root: Path, base_repo: Optional[Dict]) -> Dict:
    after = snapshot_directory(root)
    # What exists now identifies the reviewed code later on: Git does this for repositories.
    members = {"members": sorted(after["fingerprints"]), "members_truncated": after["truncated"]}
    if not base_repo:
        return {"root": str(root), "vcs": "none", "base_kind": "none", "base": None, "head": None,
                "commits": [], "files": [], **members,
                "limitations": ["No Git history and no baseline: changes cannot be determined."]}
    before, said = base_repo["fingerprints"], _Claims()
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
        said.read(rows[-1], added, status != "M")
    return {"root": str(root), "vcs": "none", "base_kind": "baseline", "base": None, "head": None,
            "commits": [], "files": rows, "claims": said.result(), **members, "limitations": after["limitations"] + [
                "Without Git, modified files are detected but their previous content is not available."]}


def assess(repos: List[Dict], request: str) -> Dict:
    """Risk of collected changes, also later when more of the request is known."""
    return signals.assess([dict(f, repository=r["root"]) for r in repos for f in r["files"]], all(r["base_kind"] == "baseline" for r in repos), request)


def collect(paths, baseline: Optional[Dict] = None, ref: Optional[str] = None, request: str = "") -> Dict:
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
    return {"schema_version": "1.0", "baseline_id": (baseline or {}).get("id"), "ref": ref,
            "repositories": repos, "risk": assess(repos, request),
            "workspace_id": workspace_id([r["root"] for r in repos])}


def _digest(digest, root, head, pairs) -> None:
    digest.update(os.fsencode("%s %s" % (root, head)))
    for path, ident in sorted(pairs):
        digest.update(os.fsencode("%s\0%s\0" % (path, ident)))


def workspace_id(roots) -> str:
    """Identity of the reviewed state; a different value means the workspace moved on."""
    digest = hashlib.sha256()
    for item in resolve_roots(roots):
        root = item["root"]
        if item["git"]:
            _digest(digest, root, head_commit(root), [
                (e["path"], _current_id(root, e["path"], {"kind": "submodule"} if e.get("submodule") else {})) for e in repo_status(root)])
        else:
            for path, found in sorted(snapshot_directory(root)["fingerprints"].items()):
                digest.update(os.fsencode("%s\0%s\0" % (path, found["id"])))
    return digest.hexdigest()[:16]


def _tracked_state(root: Path) -> Tuple[Optional[str], List[Dict]]:
    """HEAD and the modified tracked files from one Git call. Git compares metadata with its index, so unchanged files
    are not read, and folders are not searched for untracked files."""
    if not (Path(root) / ".git").exists():
        raise ProveItError("no longer a Git repository: %s" % root)
    text = run_git(root, ["status", "--porcelain=v2", "--branch", "-z", "--untracked-files=no"])
    head = next(line[13:] for line in split_z(text) if line.startswith("# branch.oid "))
    return (None if head == "(initial)" else head), parse_status(text)


def _submodule_id(sub: Path) -> str:
    """The commit of a submodule and, unlike _current_id, the edits inside it."""
    if not (sub / ".git").exists():
        return "commit:None"
    head, entries = _tracked_state(sub)
    if not entries:
        return "commit:%s" % head
    digest = hashlib.sha256()
    _digest(digest, "", head, [(e["path"], _submodule_id(sub / e["path"]) if e.get("submodule") else fingerprint(sub, e["path"])["id"]) for e in entries])
    return "commit:%s:%s" % (head, digest.hexdigest())


def reviewed_state(change_set: Dict, cache: Optional[HashCache] = None) -> Tuple[Optional[str], Dict[str, Optional[str]]]:
    """(identity of the reviewed code, {repository: HEAD}). Files that a test creates and removes again do not count.

    The identity is None if a folder without Git has too many files to look at all of them.
    """
    digest, heads, complete = hashlib.sha256(), {}, True
    for repo in change_set["repositories"]:
        root = Path(repo["root"])
        head, entries = _tracked_state(root) if repo["vcs"] == "git" else (None, [])
        heads[str(root)] = head
        complete = complete and not repo.get("members_truncated")
        prefix = os.path.join(str(root), "")

        def ident(path):
            return cache and cache.ident(prefix + path) or fingerprint(root, path, cache)["id"]

        tracked = {e["path"] for e in entries}
        names = {f["path"] for f in repo["files"]}.union(repo.get("members", ())) - tracked
        pairs = {p: found for p, found in ((p, ident(p)) for p in names) if found != "directory"}
        pairs.update((e["path"], _submodule_id(root / e["path"]) if e.get("submodule") else ident(e["path"])) for e in entries)
        _digest(digest, root, head, pairs.items())
    if cache:
        cache.save()
    return (digest.hexdigest()[:16] if complete else None), heads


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
