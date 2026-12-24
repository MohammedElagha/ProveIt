"""Disposable repositories and small builders shared by the tests."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.dont_write_bytecode = True
CLI = [sys.executable, "-B", str(ROOT / "scripts" / "proveit.py")]
EXEC = [sys.executable, "-B", str(ROOT / "scripts" / "proveit_exec.py")]


class Sandbox(unittest.TestCase):
    """Each test gets its own temporary directory and state directory."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="proveit test ")).resolve()  # the space is deliberate
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        old = os.environ.get("PROVEIT_STATE_DIR")
        os.environ["PROVEIT_STATE_DIR"] = str(self.tmp / "state")
        self.addCleanup(lambda: os.environ.pop("PROVEIT_STATE_DIR") if old is None else os.environ.update(PROVEIT_STATE_DIR=old))

    def git(self, repo, *args):
        done = subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                               "-c", "init.defaultBranch=main"] + list(args), cwd=str(repo), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        return done.stdout.decode()

    def repo(self, files=None, name="repo", commit=True):
        path = self.tmp / name
        path.mkdir()
        self.git(path, "init", "-q")
        self.write(path, files or {})
        if commit:
            self.git(path, "add", "-A")
            self.git(path, "commit", "-q", "--allow-empty", "-m", "base")
        return path

    def write(self, repo, files):
        for name, content in files.items():
            target = repo / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    def cli(self, *args, cwd=None, data=None, code=0, script=CLI, env=None):
        done = subprocess.run(script + [str(a) for a in args], cwd=str(cwd or self.tmp), input=None if data is None else
                              (data if isinstance(data, str) else json.dumps(data)).encode("utf-8"),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=dict(os.environ, **(env or {})))
        out, err = done.stdout.decode("utf-8"), done.stderr.decode("utf-8")
        if code is not None:
            self.assertEqual(done.returncode, code, out + err)
        return out if code == 0 else out + err


def files_of(change_set, index=0):
    return {f["path"]: f for f in change_set["repositories"][index]["files"]}


def signal_kinds(entry):
    return {s["kind"] for s in entry["signals"]}


def requirement(rid="R001", method="execution", **extra):
    return dict({"id": rid, "text": "Requirement " + rid, "kind": "explicit", "source": "request", "mandatory": True,
                 "verification_method": method}, **extra)


def finding(fid="FUN-001", **extra):
    return dict({"id": fid, "category": "functional", "severity": "HIGH", "state": "confirmed", "title": "Title " + fid,
                 "actual": "actual", "confidence": "high", "recommended_action": "Fix " + fid, "files": ["a.py:1"]}, **extra)


def proof(eid="E001", **extra):
    return dict({"id": eid, "type": "test_output", "title": "Proof " + eid, "origin": "proveit_exec", "execution_status": "executed", "input": "", "limitations": "", "observed": "exit code 0", "expected": "exit code 0", "requirement_ids": [],
                 "outcome": "matched", "timestamp": "2026-01-01T00:00:00Z"}, **extra)


def model(**extra):
    """A complete model that passes unless a test changes something."""
    base = {
        "schema_version": "1.0", "run_id": "demo", "generated_at": "2026-01-01T00:00:00Z", "language": "en", "mode": "standard",
        "task": {"title": "Task", "request": "Do it", "sources": ["conversation"], "objective": "", "approved_decisions": []},
        "summary": {"delivered": [], "recommendation": ""},
        "risk": {"level": "LOW", "score": 0, "reasons": [], "recommended_mode": "quick"},
        "requirements": [dict(requirement(), status="PASS", evidence_ids=["E001"], implementation=["a.py:1"], integration=[], gaps=[], notes="")],
        "findings": [], "checks": [{"id": "FC-01", "name": "Tests", "kind": "unit", "status": "passed", "basis": "executed", "evidence_ids": ["E001"]}],
        "evidence": [proof()], "blockers": [], "decisions": [], "assumptions": [], "ambiguities": [], "comparisons": [], "conflicts": [],
        "baseline": {"id": None, "created_at": None, "selection": {"reason": "none", "ambiguous": False, "alternatives": []}},
        "changes": {"ref": None, "repositories": [{"root": "/repo", "base_kind": "baseline", "commits": [], "limitations": [], "files": [
            {"path": "a.py", "status": "M", "attribution": "since_baseline", "classification": ["REQUESTED"], "additions": 1, "deletions": 0, "signals": []}]}]},
        "process": {"reviewers": [{"name": n, "independent": True} for n in ("requirements", "scope", "functional", "regression")],
                    "reviewed": ["requirements", "scope", "functional", "regression"], "workspace_changed": False, "limitations": []},
    }
    base.update(extra)
    return base
