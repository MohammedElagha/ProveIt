"""Evidence store. Every item is one JSON file plus an optional artifact, so runs can write in parallel."""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional

from .fingerprint import sha256_file
from .redact import is_sensitive_path, redact, redact_command
from .schema import load as load_schema, require_valid
from .util import ProveItError, clean_text, create_exclusive, now_iso, read_json, slugify, write_bytes, write_json

OUTPUT_LIMIT = 256 * 1024
ARTIFACT_LIMIT = 64 * 1024 * 1024
TYPES = load_schema("evidence.schema.json")["properties"]["type"]["enum"]

_GIT_WRITES = {"push", "commit", "reset", "clean", "stash", "checkout", "switch", "restore", "rebase", "merge",
               "rm", "mv", "add", "apply", "am", "cherry-pick", "revert", "tag", "branch", "gc", "prune",
               "filter-branch", "update-ref", "pull"}
_BLOCKED_PROGRAMS = {"rm", "rmdir", "shred", "dd", "mkfs", "sudo", "su", "doas", "shutdown", "reboot", "killall",
                     "dropdb", "scp", "rsync", "ssh"}
_BLOCKED_TEXT = re.compile(
    r"\brm\s+-\w*[rf]|\bsudo\s|\bgit\s+(?:push|commit|reset|clean|stash|checkout|restore|rebase)\b|"
    r"migrate:(?:fresh|reset|refresh)|\bdb:(?:wipe|drop|reset)\b|\bDROP\s+(?:TABLE|DATABASE|SCHEMA)\b|\bTRUNCATE\s+TABLE\b|"
    r"\b(?:terraform|tofu)\s+(?:apply|destroy)|\bkubectl\s+(?:apply|delete|patch|scale)|\bhelm\s+(?:install|upgrade|uninstall)|"
    r"\b(?:npm|yarn|pnpm|cargo|gem)\s+publish|\bnpm\s+(?:i|install)\s+(?:.*\s)?(?:-g|--global)|\bdocker\s+push|"
    r"\bcurl\b.*\|\s*(?:ba|z)?sh\b", re.I)


def guard(command: List[str]) -> Optional[str]:
    """Name the reason a command is refused by default. A speed bump, not a sandbox."""
    program = os.path.basename(command[0]).lower()
    if program in _BLOCKED_PROGRAMS or program.startswith("mkfs"):
        return "program %r is not allowed during verification" % program
    if program == "git":
        words = [w for w in command[1:] if not w.startswith("-")]
        if any(w in _GIT_WRITES for w in words[:2]):
            return "git commands that change a repository are not allowed during verification"
    match = _BLOCKED_TEXT.search(" ".join(command))
    return "potentially destructive operation: %s" % match.group(0).strip() if match else None


def folder(run_dir: Path) -> Path:
    return run_dir / "evidence"


def _allocate(run_dir: Path) -> str:
    number = 1 + max([int(p.stem[1:]) for p in folder(run_dir).glob("E*.json") if p.stem[1:].isdigit()] or [0])
    while not create_exclusive(folder(run_dir) / ("E%03d.json" % number)):
        number += 1
    return "E%03d" % number


def _safe_suffix(name: str) -> str:
    suffix = Path(name).suffix.lower()
    return suffix if re.match(r"^\.[a-z0-9]{1,8}$", suffix) else ".bin"


def _store(run_dir: Path, meta: Dict, artifact: Optional[bytes] = None, source: Optional[Path] = None,
           name: str = "output.txt") -> Dict:
    evidence_id = _allocate(run_dir)
    target = folder(run_dir) / (evidence_id + ".json")
    try:
        record = dict({"id": evidence_id, "timestamp": now_iso(), "outcome": "not_applicable"}, **meta)
        for field in ("title", "input", "observed", "expected", "limitations", "authorization"):
            if record.get(field):
                record[field] = redact(clean_text(record[field]))[0]
        if artifact is not None or source is not None:
            filename = "%s-%s%s" % (evidence_id, slugify(Path(name).stem), _safe_suffix(name))
            path = folder(run_dir) / filename
            if source is not None:
                shutil.copyfile(str(source), str(path))
                os.chmod(str(path), 0o600)
            else:
                write_bytes(path, artifact)
            record.update(artifact="evidence/" + filename, sha256=sha256_file(path), bytes=path.stat().st_size)
        record = {k: v for k, v in record.items() if v is not None or k == "exit_code"}
        for field in ("input", "observed", "expected", "limitations"):
            record.setdefault(field, "")
        if record["execution_status"] == "executed" and not (record["observed"] and record["expected"]):
            raise ProveItError("evidence from an execution needs --expected and --observed")
        require_valid(record, "evidence")
        write_json(target, record)
        return record
    except BaseException:
        if target.exists() and target.stat().st_size == 0:
            target.unlink()
        raise


def execute(run_dir: Path, command: List[str], cwd: Path, title: str, kind: str = "command_output",
            requirements: Optional[List[str]] = None, expected: str = "", expect_exit: int = 0,
            expect_text: Optional[List[str]] = None, input_note: str = "", synthetic: bool = False,
            timeout: int = 300, authorization: str = "", limitations: str = "") -> Dict:
    """Run a command without a shell and record what really happened."""
    if not command:
        raise ProveItError("no command given")
    reason = guard(command)
    if reason and not authorization.strip():
        raise ProveItError(reason + ". Pass --user-authorized with the user's own words to run it anyway.")
    if not cwd.is_dir():
        raise ProveItError("not a directory: %s" % cwd)
    started, timed_out, code = time.monotonic(), False, None
    with tempfile.TemporaryFile() as sink:
        try:
            proc = subprocess.Popen(command, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=sink,
                                    stderr=subprocess.STDOUT, start_new_session=(os.name != "nt"))
        except OSError as exc:
            raise ProveItError("cannot start %r: %s" % (command[0], exc.strerror or exc))
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            if proc.poll() is None:
                if os.name != "nt":
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
                proc.wait()
        duration = int((time.monotonic() - started) * 1000)
        size = sink.seek(0, os.SEEK_END)
        sink.seek(0)
        if size > OUTPUT_LIMIT:
            head = sink.read(OUTPUT_LIMIT // 2)
            sink.seek(-(OUTPUT_LIMIT // 2), os.SEEK_END)
            raw = head + b"\n... %d bytes omitted ...\n" % (size - OUTPUT_LIMIT) + sink.read()
        else:
            raw = sink.read()
    original = clean_text(raw.decode("utf-8", "replace"))
    matched = not timed_out and code == expect_exit and all(t in original for t in expect_text or [])
    text, redactions = redact(original)
    if not expected:
        expected = "exit code %d" % expect_exit + "".join("; output contains %r" % t for t in expect_text or [])
    lines = text.strip().splitlines()
    observed = ("timed out after %ds" % timeout if timed_out else "exit code %s" % code)
    if lines:
        observed += "\n" + "\n".join(lines if len(lines) <= 12 else lines[:3] + ["..."] + lines[-8:])
    shown = redact_command([clean_text(c) for c in command])
    header = "$ %s\n(cwd: %s)\n\n" % (" ".join(shown), cwd)
    return _store(run_dir, {
        "requirement_ids": requirements or [], "type": kind, "title": title, "origin": "proveit_exec",
        "execution_status": "executed", "outcome": "matched" if matched else "mismatched",
        "input": input_note, "input_is_synthetic": synthetic, "observed": observed, "expected": expected,
        "limitations": limitations, "command": shown, "cwd": str(cwd),
        "exit_code": code, "duration_ms": duration, "timed_out": timed_out, "redactions": redactions,
        "content_scanned": True, "authorization": authorization or None,
    }, artifact=(redact(header)[0] + text).encode("utf-8"), name="output.txt")


def add(run_dir: Path, title: str, kind: str, status: str, origin: str = "captured", file: Optional[Path] = None,
        text: Optional[str] = None, requirements: Optional[List[str]] = None, outcome: str = "not_applicable",
        **fields) -> Dict:
    """Register an artifact or observation that was produced outside `proveit_exec.py`."""
    if origin == "proveit_exec":
        raise ProveItError("origin proveit_exec is reserved for commands run by proveit_exec.py")
    meta = dict({"requirement_ids": requirements or [], "type": kind, "title": title, "origin": origin,
                 "execution_status": status, "outcome": outcome}, **fields)
    if file is None:
        if text is None:
            return _store(run_dir, meta)
        clean, meta["redactions"] = redact(clean_text(text))
        return _store(run_dir, dict(meta, content_scanned=True), artifact=clean.encode("utf-8"), name="note.txt")
    file = Path(file)
    if file.is_symlink() or not file.is_file():
        raise ProveItError("not a regular file: %s" % file)
    if is_sensitive_path(str(file.resolve())):
        raise ProveItError("refusing to copy a sensitive file into evidence: %s" % file.name)
    if file.stat().st_size > ARTIFACT_LIMIT:
        raise ProveItError("artifact is larger than %d MB" % (ARTIFACT_LIMIT >> 20))
    data = file.read_bytes()
    try:
        if b"\0" in data:
            raise UnicodeDecodeError("utf-8", b"", 0, 1, "binary")
        clean, meta["redactions"] = redact(data.decode("utf-8"))
        return _store(run_dir, dict(meta, content_scanned=True), artifact=clean.encode("utf-8"), name=file.name)
    except UnicodeDecodeError:
        note = "Binary artifact: its content was not scanned for sensitive data."
        meta["limitations"] = " ".join(x for x in (meta.get("limitations"), note) if x)
        return _store(run_dir, dict(meta, content_scanned=False), source=file, name=file.name)


def load_all(run_dir: Path) -> List[Dict]:
    """Load the index and re-check artifact hashes."""
    items = []
    for path in sorted(folder(run_dir).glob("E*.json"), key=lambda p: (len(p.stem), p.stem)):
        if path.stat().st_size == 0:
            continue  # reserved by a command that is still running or was interrupted
        item = read_json(path)
        if item.get("artifact"):
            target = folder(run_dir) / Path(item["artifact"]).name
            intact = target.is_file() and not target.is_symlink() and sha256_file(target) == item.get("sha256")
            item["integrity"] = "ok" if intact else "failed"
        items.append(item)
    return items
