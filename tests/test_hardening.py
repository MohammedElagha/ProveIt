"""Stale evidence with cached fingerprints, claims found in the implementer's text, and equal content in every report format."""
import importlib.util
import json
import os
import re
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT, Sandbox, model, proof
from proveit_lib import changes, claims, evidence, fingerprint, gitutil, report, runs, view
from proveit_lib.fingerprint import HashCache
from proveit_lib.util import ProveItError, read_json
from proveit_lib.verdict import compute
from test_runs import PY, RunCase


def load(name):
    spec = importlib.util.spec_from_file_location("eval_" + name, str(ROOT / "evals" / "deterministic" / (name + ".py")))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def edit_unnoticed(path, text):
    """Same size, same modification time."""
    time.sleep(0.05)  # kernels advance file times in steps; the cache leaves two seconds, which these tests switch off
    before = path.stat()
    assert len(text) == before.st_size
    path.write_text(text)
    os.utime(str(path), ns=(before.st_atime_ns, before.st_mtime_ns))


class FingerprintTest(RunCase):
    def state(self, root=None):
        return changes.reviewed_state(read_json(self.path / "changes.json"), HashCache(self.path / "hashes.json"))[0]

    def age(self, *paths):
        """Everything counts as settled, as if the files were old."""
        patcher = mock.patch.object(fingerprint, "SETTLED_NS", -10 ** 18)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_one_git_call_and_no_search_for_untracked_files(self):
        with mock.patch.object(changes, "run_git", wraps=gitutil.run_git) as git, mock.patch.object(evidence, "head_commit") as head:
            self.execute(PY, "-c", "print(1)")
        self.assertEqual(git.call_count, 1)
        self.assertIn("--untracked-files=no", git.call_args[0][1])
        head.assert_not_called()

    @unittest.skipIf(os.name == "nt", "nothing is cached")
    def test_unchanged_files_are_not_read_again(self):
        self.age()
        first = self.state()
        with mock.patch.object(fingerprint, "open", create=True, side_effect=AssertionError("read again")):
            self.assertEqual(self.state(), first)

    @unittest.skipIf(os.name == "nt", "no status-change time")
    def test_edits_that_keep_size_and_time_are_noticed(self):
        self.write(self.project, {"clean.py": "a = 1\n"})
        os.utime(str(self.project / "clean.py"), (1700000000, 1700000000))  # older than the index, or Git reads it anyway
        self.git(self.project, "add", "clean.py")
        self.git(self.project, "commit", "-qm", "clean", "--", "clean.py")
        self.git(self.project, "config", "core.trustctime", "false")
        self.age()
        seen = {self.state()}
        edit_unnoticed(self.project / "app.py", "x = 9\n")  # already modified: our cache
        seen.add(self.state())
        time.sleep(1.1)  # Git compares whole seconds
        edit_unnoticed(self.project / "clean.py", "a = 7\n")  # unmodified: the index of Git
        seen.add(self.state())
        self.assertEqual(len(seen), 3)

    def test_recent_files_are_not_cached(self):
        self.state()
        self.assertFalse((self.path / "hashes.json").exists())

    def test_damaged_cache_is_ignored(self):
        expected = self.state()
        for content in ("{", "[]"):
            (self.path / "hashes.json").write_text(content)
            self.assertEqual(self.state(), expected)

    def test_head_index_and_edits_change_the_identity(self):
        seen = [self.state()]
        self.write(self.project, {"app.py": "x = 5\n"})
        seen.append(self.state())
        self.git(self.project, "commit", "-qam", "work")
        seen.append(self.state())
        self.git(self.project, "commit", "-q", "--amend", "-m", "reworded")
        seen.append(self.state())
        (self.project / "app.py").unlink()
        seen.append(self.state())
        self.assertEqual(len(set(seen)), 5)

    def test_edit_inside_a_submodule(self):
        library = self.repo({"lib.py": "1\n"}, "library")
        self.git(self.project, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(library), "lib")
        self.git(self.project, "commit", "-qam", "lib")
        self.write(self.project / "lib", {"lib.py": "2\n"})
        self.run_id = runs.create([self.project], mode="quick", task="T")["id"]
        self.path = runs.run_path(self.run_id)
        first = self.state()
        self.write(self.project / "lib", {"lib.py": "3\n"})
        self.assertNotEqual(self.state(), first)

    def test_repository_that_disappeared(self):
        (self.project / ".git").rename(self.tmp / "gone")
        with self.assertRaises(ProveItError):
            self.state()
        self.assertNotIn("workspace_fingerprint", self.execute(PY, "-c", "print(1)"))

    def test_folder_without_git(self):
        folder = self.tmp / "plain"
        folder.mkdir()
        self.write(folder, {"a.py": "1\n", "b/c.py": "1\n"})
        self.path = runs.run_path(runs.create([folder], mode="quick", task="T")["id"])
        first = self.state()
        self.write(folder, {"output.log": "made by a test"})
        self.assertEqual(self.state(), first)
        self.write(folder, {"b/c.py": "2\n"})
        self.assertNotEqual(self.state(), first)
        with mock.patch.object(fingerprint, "MAX_FILES", 1):  # too many files to vouch for all of them
            self.path = runs.run_path(runs.create([folder], mode="quick", task="T")["id"])
        self.assertIsNone(self.state())

    def test_place_of_a_command(self):
        sub, other, outside = self.project / "src", self.repo({"a": "a"}, "other"), self.tmp / "loose"
        sub.mkdir(), outside.mkdir()
        for cwd, place in ((self.project, "reviewed"), (sub, "reviewed"), (other, "other_repository"), (outside, "elsewhere")):
            item = evidence.execute(self.path, [PY, "-c", "print(1)"], cwd, "Run")
            self.assertEqual(item["place"], place)
            if place != "elsewhere":
                self.assertEqual(item["git_commit"], self.git(cwd, "rev-parse", "HEAD").strip())


class FoundClaimsTest(RunCase):
    def finish(self, **synthesis):
        self.execute(PY, "-c", "print('ok')", requirements=["R001"], kind="test_output")
        self.intent()
        self.reviews()
        self.put("review-scope", change_classification=[{"paths": ["*"], "classification": ["REQUESTED"], "reason": "R001"}])
        if synthesis:
            self.put("synthesis", **synthesis)
        return runs.assemble(self.run_id)

    def restart(self, **options):
        self.run_id = runs.create([self.project], mode="quick", task="Task", **options)["id"]
        self.path = runs.run_path(self.run_id)
        return read_json(self.path / "claims.json")

    def test_files_commits_and_messages(self):
        base = self.git(self.project, "rev-parse", "HEAD").strip()
        self.write(self.project, {"NOTES.md": "Tested on two machines, password=hunter2secret\n", ".env": "# Verified with production\n", "x.bin": b"\0"})
        self.git(self.project, "add", "-A")
        self.git(self.project, "commit", "-qm", "Add notes", "-m", "All tests pass.")
        said = self.tmp / "said.txt"
        said.write_text("I've added the notes.\n\n```\nall tests pass\n```\n")
        found = self.restart(ref=base, said=str(said))
        self.assertEqual({c["text"].split(",")[0]: c["sources"][0].split()[0] for c in found["claims"]},
                         {"Tested on two machines": "NOTES.md", "All tests pass.": "commit", "I've added the notes.": "message"})
        self.assertEqual(found["sources"], {"files": 2, "commits": 1, "messages": 1})
        self.assertNotIn("hunter2secret", json.dumps(found))

    def test_work_from_before_the_baseline_is_not_searched(self):
        from proveit_lib import baseline
        self.write(self.project, {"OLD.md": "Verified with old data.\n"})
        baseline.capture([self.project])
        self.write(self.project, {"NEW.md": "Verified with new data.\n"})
        self.assertEqual([c["sources"] for c in self.restart()["claims"]], [["NEW.md"]])

    def test_open_claims_block_until_they_are_settled(self):
        self.write(self.project, {"NOTES.md": "Verified with real invoices.\n"})
        self.restart()
        data = self.finish()
        self.assertEqual([r["rule"] for r in data["verdict"]["reasons"]], ["unsupported_claim"])
        self.assertEqual(data["metrics"]["claim_precision"]["extraction"]["open"], 1)
        for synthesis, route in (({"claims": [{"text": "Invoices work", "requirement_ids": ["R001"], "found_ids": ["X001"]}]}, "linked"),
                                 ({"claims": [{"text": "verified with real invoices", "requirement_ids": ["R001"]}]}, "linked"),
                                 ({"claim_dismissals": [{"id": "X001", "rationale": "About another project"}]}, "dismissed")):
            data = self.finish(**synthesis)
            self.assertEqual((data["verdict"]["overall"], data["metrics"]["claim_precision"]["extraction"][route]), ("PASS", 1))
        for wrong in ({"claims": [{"text": "x", "found_ids": ["X009"]}]}, {"claim_dismissals": [{"id": "X009", "rationale": "x"}]}):
            with self.assertRaises(ProveItError):
                self.finish(**wrong)

    def test_general_claims_are_answered_by_the_results(self):
        self.write(self.project, {"NOTES.md": "All tests pass. Everything is done.\n"})
        self.restart()
        data = self.finish()
        self.assertEqual((data["verdict"]["overall"], data["metrics"]["claim_precision"]["extraction"]["automatic"]), ("PASS", 2))
        failed = self.execute(PY, "-c", "raise SystemExit(1)", kind="test_output")["id"]
        reasons = runs.assemble(self.run_id)["verdict"]["reasons"]
        self.assertEqual([(r["rule"], r["refs"][:2]) for r in reasons], [("contradicted_claim", ["X001", failed])])

    def test_reviewers_do_not_see_the_claims(self):
        self.write(self.project, {"NOTES.md": "Verified with real invoices.\n"})
        self.restart()
        self.assertNotIn("COMPLETION CLAIMS", self.cli("show", "--run", self.run_id))
        self.assertIn("X001 [explicit] Verified with real invoices.", self.cli("show", "--run", self.run_id, "--reviews"))

    def test_runs_without_a_search_say_so(self):
        (self.path / "claims.json").unlink()  # as recorded by 1.0.x
        data = self.finish()
        self.assertEqual(data["verdict"]["overall"], "PASS")
        self.assertIn("**Completion claims found:** not searched", report.markdown(data))

    def test_unreadable_statement(self):
        for bad in ("missing.txt", str(self.project)):
            with self.assertRaises(ProveItError):
                self.restart(said=bad)

    def test_messages_seen_by_the_stop_hook(self):
        on = {"CLAUDE_PLUGIN_OPTION_AUTOMATION": "true"}
        hook = lambda event, **extra: self.cli("hook", env=on, data=dict({"session_id": "s-2", "cwd": str(self.project), "hook_event_name": event, "prompt": "Add it"}, **extra))
        hook("UserPromptSubmit")
        self.write(self.project, {"app.py": "x = 4\n"})
        for text in ("I've added the export with token=hunter2secret. See `app.py`.", "I've added the export with token=hunter2secret.", "PROVEIT: everything is done.", ""):
            hook("Stop", last_assistant_message=text)
        state = (self.tmp / "state/sessions/s-2.json").read_text()
        self.assertFalse("hunter2secret" in state or "See" in state)
        found = self.restart(session="s-2")
        self.assertEqual((len(found["claims"]), found["sources"]["messages"]), (1, 2))
        self.assertEqual(self.restart(session="s-2", baseline_id="none")["claims"], [])

    def test_too_many_claims_are_counted(self):
        found = claims.combine([claims.find(["- Verified with case %d" % n for n in range(claims.LIMIT + 5)], "a.md")])
        self.assertEqual((len(found["claims"]), found["not_listed"]), (claims.LIMIT, 5))


class FormatsTest(unittest.TestCase):
    def data(self, language):
        item = model(language=language, claims=[{"text": "Runs <b>everywhere</b>"}], claims_found={
            "claims": [{"id": "X001", "kind": "explicit", "scopes": ["specific"], "text": "Verified with data", "sources": ["NOTES.md"]}],
            "sources": {"files": 1, "commits": 0, "messages": 0}, "limitations": ["No message of the implementer was available to the script."], "dismissals": []})
        item["verdict"] = compute(item)
        return item

    def test_same_metrics_everywhere(self):
        for language in ("en", "ar"):
            data = self.data(language)
            built = view.build(data)
            words = built["words"]
            texts = {"md": report.markdown(data).replace("\\", ""), "html": report.html_report(data), "txt": report.terminal(data)}
            self.assertEqual(len(built["metrics"]), 5)
            for key, result, detail in built["metrics"]:
                number = data["metrics"][key].get("percent", data["metrics"][key]["total"])
                self.assertEqual(result.rstrip("%"), "%g" % number)  # the JSON report holds the same value
                for name, text in texts.items():
                    line = {"md": "| %s | %s | %s |", "html": "<td>%s</td><td><strong>%s</strong></td><td>%s</td>", "txt": None}[name]
                    if line:
                        self.assertIn(line % (words(key), result, detail), text)
                    else:
                        self.assertRegex(text, r"%s\s+%s\s+\(%s\)" % tuple(map(re.escape, (words(key), result, detail))))
            for name, text in texts.items():
                for ident in ("C001", "X001"):
                    self.assertIn(ident, text, name)
            self.assertNotIn("<b>everywhere", texts["html"])
            for name in ("md", "html"):
                self.assertIn(words("claims_found"), texts[name])
                self.assertIn(words.fixed("No message of the implementer was available to the script."), texts[name])

    def test_reports_without_metrics_still_render(self):
        data = self.data("en")
        del data["metrics"]
        for text in (report.markdown(data), report.html_report(data), report.terminal(data)):
            self.assertNotIn("Verification metrics", text)
            self.assertNotIn("VERIFICATION METRICS", text)


class EvaluationTest(unittest.TestCase):
    """The deterministic evaluation doubles as a regression test."""

    def test_scenarios(self):
        for row in load("run").evaluate():
            with self.subTest(row["id"]):
                self.assertEqual(row["got"], row["expected"])

    def test_claim_patterns(self):
        module = load("claims")
        for name, precision, recall in (("claims_a.txt", 100, 95), ("claims_b.txt", 95, 90), ("claims_c.txt", 95, 95),
                                       ("claims_d.txt", 98, 96), ("claims_e.txt", 98, 96), ("claims_f.txt", 98, 92), ("claims_g.txt", 95, 70)):
            found = module.score(name)[0]
            self.assertGreaterEqual(found["precision"], precision, found)
            self.assertGreaterEqual(found["recall"], recall, found)


class NoModelTest(unittest.TestCase):
    def test_scripts_use_no_network_and_start_no_model(self):
        for path in (ROOT / "scripts").rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"(?m)^\s*(?:import|from)\s+(?:urllib\.request|http|socket|ssl|requests|anthropic|openai|asyncio)\b", str(path))
        callers = {p.name for p in (ROOT / "scripts").rglob("*.py") if "subprocess." in p.read_text(encoding="utf-8")}
        self.assertEqual(callers, {"gitutil.py", "evidence.py"})  # Git, and the command the user asked to record


del RunCase, Sandbox

if __name__ == "__main__":
    unittest.main()
