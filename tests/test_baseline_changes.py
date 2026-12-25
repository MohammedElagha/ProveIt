"""Baselines, change collection and attribution against real disposable repositories."""
import os
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from helpers import CLI, Sandbox, files_of, signal_kinds
from proveit_lib import baseline, changes, fingerprint, gitutil
from proveit_lib.util import ProveItError


class BaselineTest(Sandbox):
    def compare(self, repo, record):
        return files_of(changes.collect([repo], record))

    def test_dirty_tree_is_not_blamed_on_the_task(self):
        """Scenarios 7, 8, 9: dirty tree, staged files, untracked files."""
        repo = self.repo({"mine.py": "a\n", "both.py": "a\n", "clean.py": "a\n", "staged.py": "a\n"})
        self.write(repo, {"mine.py": "user\n", "both.py": "user\n", "note.txt": "user note\n", "staged.py": "user staged\n"})
        self.git(repo, "add", "staged.py")
        before = self.git(repo, "status", "--porcelain")
        record = baseline.capture([repo], task="t")
        self.assertEqual(before, self.git(repo, "status", "--porcelain"), "capture must not change the repository")
        self.write(repo, {"both.py": "user\ntask\n", "clean.py": "task\n", "new.py": "task\n"})
        files = self.compare(repo, record)
        self.assertEqual({p: f["attribution"] for p, f in files.items()}, {
            "mine.py": "pre_existing", "note.txt": "pre_existing", "staged.py": "pre_existing",
            "both.py": "mixed", "clean.py": "since_baseline", "new.py": "since_baseline"})
        self.assertTrue(files["staged.py"]["staged"])
        self.assertTrue(files["new.py"]["untracked"])

    def test_lost_user_changes_are_reported(self):
        repo = self.repo({"a.py": "a\n"})
        self.write(repo, {"a.py": "user work\n", "draft.txt": "draft\n"})
        record = baseline.capture([repo])
        self.git(repo, "checkout", "--", "a.py")
        os.unlink(str(repo / "draft.txt"))
        files = self.compare(repo, record)
        self.assertTrue(files["a.py"]["lost_user_changes"])
        self.assertEqual(files["draft.txt"]["status"], "D")

    def test_renames_and_deletions(self):
        """Scenarios 6 and 10: git mv, plain mv, and a deleted file."""
        body = "".join("line %d\n" % n for n in range(30))
        repo = self.repo({"a.py": body, "b.py": body + "b\n", "gone.py": "def keep():\n    pass\n"})
        record = baseline.capture([repo])
        self.git(repo, "mv", "a.py", "a2.py")
        os.rename(str(repo / "b.py"), str(repo / "b2.py"))
        os.unlink(str(repo / "gone.py"))
        files = self.compare(repo, record)
        self.assertEqual((files["a2.py"]["status"], files["a2.py"]["old_path"]), ("R", "a.py"))
        self.assertEqual((files["b2.py"]["status"], files["b2.py"]["old_path"]), ("R", "b.py"))
        self.assertIn("file_deleted", signal_kinds(files["gone.py"]))
        self.assertEqual(len(files), 3)

    def test_untracked_rename_keeps_identity(self):
        repo = self.repo({"a": "a"})
        self.write(repo, {"draft.txt": "text"})
        record = baseline.capture([repo])
        os.rename(str(repo / "draft.txt"), str(repo / "final.txt"))
        files = self.compare(repo, record)
        self.assertEqual(files["final.txt"]["old_path"], "draft.txt")
        self.assertNotIn("draft.txt", files)

    def test_committed_task_work_is_found(self):
        repo = self.repo({"a.py": "a\n"})
        record = baseline.capture([repo])
        self.write(repo, {"a.py": "b\n"})
        self.git(repo, "commit", "-qam", "task work")
        result = changes.collect([repo], record)
        self.assertEqual(files_of(result)["a.py"]["attribution"], "since_baseline")
        self.assertIn("task work", result["repositories"][0]["commits"][0])

    def test_rewritten_history_is_disclosed(self):
        repo = self.repo({"a.py": "a\n"})
        self.write(repo, {"a.py": "b\n"})
        self.git(repo, "commit", "-qam", "second")
        record = baseline.capture([repo])
        self.git(repo, "commit", "-q", "--amend", "-m", "rewritten")
        limits = changes.collect([repo], record)["repositories"][0]["limitations"]
        self.assertTrue(any("rewritten" in text for text in limits))

    def test_missing_baseline_is_uncertain(self):
        """Scenario 11."""
        repo = self.repo({"a.py": "a\n"})
        self.write(repo, {"a.py": "b\n"})
        result = changes.collect([repo])
        self.assertEqual(files_of(result)["a.py"]["attribution"], "uncertain")
        self.assertTrue(result["repositories"][0]["limitations"])
        self.assertIsNone(baseline.select(repo)["baseline"])

    def test_repository_without_commits(self):
        """Scenario 12."""
        repo = self.repo({"old.py": "a\n"}, commit=False)
        self.git(repo, "add", "old.py")
        record = baseline.capture([repo])
        self.assertTrue(record["repositories"][0]["unborn"])
        self.write(repo, {"new.py": "b\n"})
        files = self.compare(repo, record)
        self.assertEqual((files["old.py"]["attribution"], files["new.py"]["attribution"]), ("pre_existing", "since_baseline"))

    def test_detached_head_and_worktree(self):
        repo = self.repo({"a.py": "a\n"})
        tree = self.tmp / "tree"
        self.git(repo, "worktree", "add", "-q", "--detach", str(tree))
        record = baseline.capture([tree])["repositories"][0]
        self.assertTrue(record["detached"] and record["worktree"])
        self.assertFalse(baseline.capture([repo])["repositories"][0]["worktree"])
        self.assertEqual(len(baseline.list_all(tree)), 1)

    def test_multiple_repositories(self):
        """Scenario 18."""
        one, two = self.repo({"a": "1"}, "one"), self.repo({"b": "1"}, "two")
        record = baseline.capture([self.tmp])
        self.assertEqual([r["root"] for r in record["repositories"]], [str(one), str(two)])
        self.write(two, {"b": "2"})
        result = changes.collect([one, two], record)
        self.assertEqual([len(r["files"]) for r in result["repositories"]], [0, 1])
        self.assertEqual(baseline.select(baseline.roots_for([self.tmp]))["baseline"]["id"], record["id"])
        self.assertIn("baseline: " + record["id"], self.cli("start", cwd=self.tmp))

    def test_commit_subjects_are_redacted(self):
        repo = self.repo({"a": "1"})
        record = baseline.capture([repo])
        self.write(repo, {"a": "2"})
        self.git(repo, "commit", "-qam", "Use password=" + "hunter2secret")
        self.assertNotIn("hunter2secret", str(changes.collect([repo], record)))

    def test_unicode_and_arabic_paths(self):
        """Scenario 19, plus quotes, newlines, glob characters and undecodable bytes."""
        names = ["تقارير/ملف الطلبات.py", "dir with space/é.txt", 'quote".txt', "[a]*.txt"]
        if sys.platform.startswith("linux"):
            names += ["new\nline.txt", os.fsdecode(b"bad\xff.txt")]
        repo = self.repo({n: "a\n" for n in names if "\udcff" not in n})
        record = baseline.capture([repo])
        self.write(repo, {n: "b\n" for n in names})
        files = self.compare(baseline.roots_for([repo])[0], baseline.load(record["id"]))
        self.assertEqual(set(files), set(names))
        self.assertEqual(files[names[0]]["additions"], 1)
        run = self.cli("start", cwd=repo)
        self.assertIn(names[0], run)
        run_id = run.split("run: ", 1)[1].splitlines()[0]
        self.assertIn("+b", self.cli("diff", "--run", run_id, "--path", names[0], cwd=repo))
        self.assertEqual(self.cli("diff", "--run", run_id, "--path", "[a]*.txt", cwd=repo).count("diff --git"), 1)

    def test_symlinks_are_not_followed(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        self.write(outside, {"secret.txt": "one"})
        repo = self.repo({"a": "a"})
        os.symlink(str(outside / "secret.txt"), str(repo / "link"))
        os.symlink(str(outside), str(repo / "dirlink"))
        record = baseline.capture([repo])
        self.assertEqual(record["repositories"][0]["fingerprints"]["link"]["kind"], "symlink")
        self.write(outside, {"secret.txt": "two"})
        self.assertEqual({f["attribution"] for f in self.compare(repo, record).values()}, {"pre_existing"})

    def test_binary_large_and_sensitive_files(self):
        repo = self.repo({"a": "a"})
        self.write(repo, {"image.bin": b"\0\1\2", ".env": "API_KEY=supersecretvalue1\n"})
        with open(str(repo / "big.dat"), "wb") as handle:
            handle.truncate(40 * 1024 * 1024)
        record = baseline.capture([repo])
        prints = record["repositories"][0]["fingerprints"]
        self.assertTrue(prints["image.bin"]["binary"] and prints["big.dat"]["partial"] and prints[".env"]["sensitive"])
        stored = (baseline.baselines_dir() / (record["id"] + ".json")).read_text(encoding="utf-8")
        self.assertNotIn("supersecretvalue1", stored)
        result = changes.collect([repo])
        self.assertIn("withheld", changes.bounded_diff(result, ".env"))

    def test_directory_without_git(self):
        folder = self.tmp / "plain"
        folder.mkdir()
        self.write(folder, {"a.txt": "a", "b.txt": "b"})
        record = baseline.capture([folder])
        self.assertEqual(record["repositories"][0]["vcs"], "none")
        self.write(folder, {"a.txt": "changed", "c.txt": "new"})
        os.unlink(str(folder / "b.txt"))
        self.assertEqual({p: f["status"] for p, f in self.compare(folder, record).items()}, {"a.txt": "M", "b.txt": "D", "c.txt": "A"})

    def test_missing_git_program(self):
        folder = self.tmp / "nogit"
        folder.mkdir()
        self.write(folder, {"a.txt": "a"})
        out = self.cli("baseline", "capture", cwd=folder, env={"PATH": str(self.tmp / "empty")})
        self.assertIn("not a Git repository", out)

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_state_is_private(self):
        record = baseline.capture([self.repo()])
        path = baseline.baselines_dir() / (record["id"] + ".json")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)

    def test_concurrent_captures(self):
        """Scenario 25."""
        repo = self.repo({"a": "a"})
        jobs = [subprocess.Popen(CLI + ["baseline", "capture", "--task", "same"], cwd=str(repo), stdout=subprocess.PIPE) for _ in range(6)]
        ids = {job.communicate()[0].decode().split()[1] for job in jobs}
        self.assertEqual(len(ids), 6)
        self.assertEqual({r["id"] for r in baseline.list_all(repo)}, ids)

    def test_selection_prefers_the_session(self):
        repo = self.repo()
        mine = baseline.capture([repo], session="s1")
        baseline.capture([repo], session="s2")
        self.assertEqual(baseline.select(repo, "s1")["baseline"]["id"], mine["id"])
        self.assertFalse(baseline.select(repo, "s1")["ambiguous"])
        self.assertTrue(baseline.select(repo, "other")["ambiguous"])

    def test_ids_cannot_escape_the_state_directory(self):
        for bad in ("../x", "a/b", "", "..", "a..b"):
            with self.assertRaises(ProveItError):
                baseline.load(bad)

    def test_remote_credentials_are_removed(self):
        repo = self.repo()
        self.git(repo, "remote", "add", "origin", "https://user:pw123456@example.com/x.git")
        self.assertEqual(baseline.capture([repo])["repositories"][0]["remotes"]["origin"], "https://example.com/x.git")


@unittest.skipIf(os.name == "nt", "the Bash sandbox and /dev/null devices do not exist on Windows")
class BashSandboxTest(Sandbox):
    """Claude Code's Bash sandbox mounts /dev/null over protected paths, and Git lists them as untracked."""

    def test_only_the_null_device_is_a_placeholder(self):
        repo = self.repo({"a.py": "a = 1\n", "empty.py": ""})
        os.symlink(os.devnull, str(repo / "link"))
        self.assertTrue(fingerprint.is_placeholder(Path("/dev"), "null"))
        self.assertFalse(fingerprint.is_placeholder(Path("/dev"), "zero"))
        for name in ("a.py", "empty.py", "link", "missing"):
            self.assertFalse(fingerprint.is_placeholder(repo, name), name)

    def test_placeholders_are_not_changes_and_are_disclosed(self):
        repo = self.repo({"a.py": "a = 1\n", ".mcp.json": "{}\n"})
        clean = changes.workspace_id([repo])
        self.write(repo, {".bashrc": "", ".mcp.json": "[]\n"})
        with mock.patch.object(baseline, "is_placeholder", lambda root, rel: rel in (".bashrc", ".mcp.json")):
            found = changes.collect([repo])
            self.assertEqual([".mcp.json"], list(files_of(found)))  # tracked files always count
            self.assertIn(".bashrc", " ".join(found["repositories"][0]["limitations"]))
            self.write(repo, {".mcp.json": "{}\n"})
            self.assertEqual(clean, changes.workspace_id([repo]))

    def test_a_hidden_baseline_file_is_not_lost_work(self):
        repo = self.repo({"a.py": "a = 1\n"})
        self.write(repo, {".mcp.json": "{}\n"})
        captured = baseline.load(baseline.capture([repo])["id"])
        hidden = lambda root, rel: rel == ".mcp.json"
        self.write(repo, {".mcp.json": ""})  # what the masked path looks like to the fingerprint: different content
        with mock.patch.object(baseline, "is_placeholder", hidden), mock.patch.object(changes, "is_placeholder", hidden):
            self.assertEqual({}, files_of(changes.collect([repo], captured)))
        self.assertEqual([".mcp.json"], list(files_of(changes.collect([repo], captured))))

    def test_a_hidden_file_is_not_deleted_without_git(self):
        folder = self.tmp / "plain"
        self.write(folder, {"a.txt": "a", ".mcp.json": "{}"})
        captured = baseline.load(baseline.capture([folder])["id"])
        hidden = lambda root, rel: rel == ".mcp.json"
        with mock.patch.object(fingerprint, "is_placeholder", hidden), mock.patch.object(changes, "is_placeholder", hidden):
            found = changes.collect([folder], captured)
        self.assertEqual({}, files_of(found))
        self.assertIn(".mcp.json", " ".join(found["repositories"][0]["limitations"]))

    def test_an_unwritable_state_folder_is_explained(self):
        repo, blocked = self.repo({"a.py": "a = 1\n"}), self.tmp / "blocked"
        blocked.mkdir(mode=0o500)
        if os.access(str(blocked), os.W_OK):
            self.skipTest("running as a user who ignores permissions")
        out = self.cli("start", cwd=repo, code=2, env={"PROVEIT_STATE_DIR": str(blocked / "state")})
        self.assertIn("sandbox.filesystem.allowWrite", out)
        self.assertIn("PROVEIT_STATE_DIR", out)


class ReferenceTest(Sandbox):
    def test_against_branch_uses_the_merge_base(self):
        repo = self.repo({"a.py": "a\n"})
        self.git(repo, "checkout", "-q", "-b", "feature")
        self.write(repo, {"b.py": "b\n"})
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", "feature")
        self.git(repo, "checkout", "-q", "main")
        self.write(repo, {"other.py": "x\n"})
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", "other")
        self.git(repo, "checkout", "-q", "feature")
        files = files_of(changes.collect([repo], ref="main"))
        self.assertEqual({p: f["attribution"] for p, f in files.items()}, {"b.py": "since_ref"})

    def test_option_like_references_are_refused(self):
        repo = self.repo()
        for ref in ("--output=/tmp/x", "missing"):
            with self.assertRaises(ProveItError):
                changes.collect([repo], ref=ref)

    def test_git_writes_are_refused(self):
        with self.assertRaises(ProveItError):
            gitutil.run_git(self.repo(), ["reset", "--hard"])

    def test_external_diff_programs_do_not_run(self):
        repo = self.repo({"a.txt": "a\n"})
        flag = self.tmp / "ran"
        script = self.tmp / "evil.sh"
        script.write_text("#!/bin/sh\ntouch '%s'\n" % flag)
        script.chmod(0o755)
        self.git(repo, "config", "diff.external", "'%s'" % script)
        self.git(repo, "config", "diff.evil.textconv", "'%s'" % script)
        self.git(repo, "config", "core.fsmonitor", "'%s'" % script)
        self.write(repo, {".gitattributes": "*.txt diff=evil\n", "a.txt": "b\n"})
        changes.collect([repo])
        self.assertFalse(flag.exists())


class SignalTest(Sandbox):
    def changed(self, before, after):
        repo = self.repo(before)
        record = baseline.capture([repo])
        for name in set(before) - set(after):
            os.unlink(str(repo / name))
        self.write(repo, after)
        return changes.collect([repo], record)

    def test_weakened_tests(self):
        """Scenario 17."""
        old = "def test_total():\n    assert total() == 10\n    assert tax() == 2\n\ndef test_b():\n    assert b()\n"
        new = "import pytest\n\ndef test_total():\n    total()\n\n@pytest.mark.skip\ndef test_b():\n    assert b()\n"
        result = self.changed({"tests/test_a.py": old, "tests/test_gone.py": "def test_x():\n    assert 1\n"}, {"tests/test_a.py": new})
        self.assertLessEqual({"assertions_removed", "tests_skipped"}, signal_kinds(files_of(result)["tests/test_a.py"]))
        self.assertIn("test_removed", signal_kinds(files_of(result)["tests/test_gone.py"]))
        self.assertIn("tests removed, weakened or skipped", [r["factor"] for r in result["risk"]["reasons"]])

    def test_changed_default_and_removed_function(self):
        result = self.changed({"app/list.py": "PAGE_SIZE = 20\n\ndef show():\n    pass\n\ndef legacy():\n    pass\n"},
                              {"app/list.py": "PAGE_SIZE = 50\n\ndef show():\n    pass\n"})
        details = {s["kind"]: s["detail"] for s in files_of(result)["app/list.py"]["signals"]}
        self.assertEqual(details["value_changed"], "PAGE_SIZE: 20 -> 50")
        self.assertEqual(details["functions_removed"], "legacy")

    def test_formatting_only(self):
        result = self.changed({"a.py": "def f(a,b):\n  return a+b\n"}, {"a.py": "def f(a, b):\n    return a + b\n"})
        self.assertIn("formatting_only", signal_kinds(files_of(result)["a.py"]))

    def test_one_line_can_be_high_risk(self):
        """Scenario 16, and: file count alone never decides the risk."""
        result = self.changed({"app/orders.py": "x = 1\nif user.is_admin:\n    show()\n", "tests/test_o.py": "assert 1\n"},
                              {"app/orders.py": "x = 1\nif True:\n    show()\n", "tests/test_o.py": "assert 1\n"})
        self.assertEqual(result["risk"]["level"], "HIGH")
        self.assertIn("authentication or authorization", result["risk"]["reasons"][0]["factor"])
        many = self.tmp / "many"
        many.mkdir()
        docs = {"docs/%d.md" % n: "text\n" for n in range(30)}
        self.write(many, {})
        repo = self.repo({}, "docs-repo")
        record = baseline.capture([repo])
        self.write(repo, docs)
        self.assertEqual(changes.collect([repo], record)["risk"]["level"], "LOW")

    def test_secrets_never_reach_the_output(self):
        """Scenario 20."""
        result = self.changed({"a.py": "x = 1\n"}, {"a.py": "x = 1\nAPI_KEY = 'q8f7Zk2LmN90xYt'\n"})
        entry = files_of(result)["a.py"]
        self.assertIn("possible_secret", signal_kinds(entry))
        self.assertNotIn("q8f7Zk2LmN90xYt", str(result) + changes.bounded_diff(result, "a.py"))

    def test_dependency_and_pipeline_files(self):
        result = self.changed({"a": "a"}, {"a": "a", "package.json": "{}", "package-lock.json": "{}", ".github/workflows/ci.yml": "on: push\n",
                                           "database/migrations/1_x.php": "Schema::table()", "Dockerfile": "FROM x"})
        kinds = {p: signal_kinds(f) for p, f in files_of(result).items()}
        for path, kind in (("package.json", "dependency_manifest"), ("package-lock.json", "lockfile"), (".github/workflows/ci.yml", "ci_cd"),
                           ("database/migrations/1_x.php", "migration"), ("Dockerfile", "infrastructure")):
            self.assertIn(kind, kinds[path])


if __name__ == "__main__":
    unittest.main()
