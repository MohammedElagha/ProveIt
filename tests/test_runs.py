"""Runs, evidence capture, submissions, merging, arguments and automation."""
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

from helpers import CLI, EXEC, Sandbox, finding, requirement
from proveit_lib import arguments, document, evidence, runs, schema
from proveit_lib.util import ProveItError, read_json

PY = sys.executable


class RunCase(Sandbox):
    def setUp(self):
        super().setUp()
        self.project = self.repo({"app.py": "x = 1\n"})
        self.write(self.project, {"app.py": "x = 2\n"})
        self.run_id = runs.create([self.project], mode="quick", task="Task")["id"]
        self.path = runs.run_path(self.run_id)

    def execute(self, *command, **options):
        return evidence.execute(self.path, list(command), self.project, options.pop("title", "Run"), **options)

    def put(self, name, bare=False, **document):
        if name.startswith("review-"):
            document = dict({"reviewer": name[7:], "independent": False, "findings": []}, **document)
            if name == "review-scope" and "checks" not in document:
                document["checks"] = [self.scope_check()]
            if not bare:  # most tests are not about the policy class
                document["findings"] = [dict({"policy_class": "OPTIONAL_IMPROVEMENT" if f.get("severity") in ("LOW", "INFO") else "MATERIAL_RISK", "policy_reason": "A caller is affected"}, **f)
                                        if f.get("category") != "scope" and f.get("state") != "pre_existing" else f for f in document["findings"]]
        return runs.put(self.run_id, name, document)

    def scope_check(self, **extra):
        """An honest check: it cites the diff, or says that nothing changed."""
        check = {"id": "SC-01", "name": "Explained", "kind": "manual", "status": "passed", "basis": "inspected"}
        if any(r["files"] for r in read_json(self.path / "changes.json")["repositories"]):
            check["evidence_ids"] = [self.cli("diff", "--run", self.run_id, "--record").split()[2]]
        else:
            check.update(status="not_applicable", notes="No file changed")
        return dict(check, **extra)

    def intent(self, *requirements):
        self.put("intent", task="Task", request="Do it", sources=["conversation"], requirements=list(requirements or [requirement()]))

    def reviews(self, status="PASS", evidence_ids=("E001",), findings=()):
        self.put("review-requirements", assessments=[{"id": "R001", "status": status, "evidence_ids": list(evidence_ids)}])
        self.put("review-functional", findings=list(findings))
        self.put("review-scope", change_classification=[{"paths": ["app.*"], "classification": ["REQUESTED"], "reason": "R001"}])


class ScopeEvidenceTest(RunCase):
    def check(self, *refs, **extra):
        return dict({"id": "SC-01", "name": "Explained", "kind": "manual", "status": "passed", "basis": "inspected", "evidence_ids": list(refs)}, **extra)

    def test_one_call_records_every_changed_file(self):
        self.write(self.project, {"b.py": "y = 1\n"})
        self.run_id = runs.create([self.project], mode="quick", task="Task")["id"]
        out = self.cli("diff", "--run", self.run_id, "--record")
        self.assertTrue(out.startswith("recorded as E001"))
        item = read_json(runs.run_path(self.run_id) / "evidence" / "E001.json")
        self.assertEqual((sorted(item["paths"]), item["execution_status"], item["type"]), (["app.py", "b.py"], "inspected", "code_inspection"))
        self.assertIn("+x = 2", out)
        self.cli("diff", "--run", self.run_id, "--path", "app.py")
        self.assertEqual(len(evidence.load_all(runs.run_path(self.run_id))), 1)  # looking again records nothing

    def test_passed_checks_must_cite_evidence(self):
        self.execute(PY, "-c", "print(1)")
        self.cli("diff", "--run", self.run_id, "--record")
        with self.assertRaisesRegex(ProveItError, "no required scope check"):
            self.put("review-scope", checks=[self.check(required=False)])
        for bad in (self.check(), self.check("E001")):
            with self.assertRaisesRegex(ProveItError, "SC-01 passed without evidence.*--record"):
                self.put("review-scope", checks=[bad])
        self.put("review-scope", checks=[self.check("E002")])
        with self.assertRaisesRegex(ProveItError, "FC-01 passed without evidence"):
            self.put("review-functional", checks=[self.check(id="FC-01")])
        self.put("review-functional", checks=[self.check(id="FC-01", required=False), self.check(id="FC-02", status="not_run")])

    def test_a_scope_review_needs_a_scope_check(self):
        for bad, why in (([], "no required scope check"), ([self.check(status="failed", basis="executed", pre_existing_failure=True)], "no required scope check"),
                         ([self.check(status="not_applicable", notes="Trivial")], "although files changed")):
            with self.assertRaisesRegex(ProveItError, why + ".*--record"):
                self.put("review-scope", checks=bad)
        self.put("review-scope", checks=[self.check(status="not_run")])  # honest, and the verdict stays open

    def test_not_applicable_needs_a_reason_and_no_change(self):
        """A deliverable that is no code: nothing changed in the folder, with or without Git."""
        plain = self.tmp / "documents"
        self.write(plain, {"letter.txt": "Dear all\n"})
        for folder in (plain, self.repo({"letter.txt": "Dear all\n"}, name="clean")):
            self.run_id = runs.create([folder], mode="quick", task="Task")["id"]
            self.path = runs.run_path(self.run_id)
            with self.assertRaisesRegex(ProveItError, "without an explanation"):
                self.put("review-scope", checks=[self.check(status="not_applicable", notes=" ")])
            self.intent()
            proof = evidence.execute(self.path, [PY, "-c", "print(open('letter.txt').read())"], folder, "Letter", expect_text=["Dear"], requirements=["R001"])["id"]
            self.put("review-requirements", assessments=[{"id": "R001", "status": "PASS", "evidence_ids": [proof]}])
            self.put("review-functional")
            self.put("review-scope", change_classification=[])
            self.assertEqual(runs.assemble(self.run_id)["verdict"]["overall"], "PASS")


class EvidenceTest(RunCase):
    def test_records_the_real_outcome(self):
        good = self.execute(PY, "-c", "print('hello')", expect_text=["hello"], requirements=["R001"])
        self.assertEqual((good["id"], good["outcome"], good["exit_code"], good["origin"]), ("E001", "matched", 0, "proveit_exec"))
        self.assertIn("hello", (self.path / good["artifact"]).read_text())
        self.assertEqual(self.execute(PY, "-c", "raise SystemExit(3)")["outcome"], "mismatched")
        self.assertEqual(self.execute(PY, "-c", "raise SystemExit(3)", expect_exit=3)["outcome"], "matched")
        self.assertEqual(self.execute(PY, "-c", "print('x')", expect_text=["y"])["outcome"], "mismatched")

    def test_no_shell_is_involved(self):
        record = self.execute(PY, "-c", "import sys; print(sys.argv[1])", "$(touch pwned); `id` && true")
        self.assertIn("$(touch pwned)", record["observed"])
        self.assertFalse((self.project / "pwned").exists())

    @unittest.skipIf(os.name == "nt", "process groups")
    def test_timeout_stops_the_process_tree(self):
        code = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c','import time;time.sleep(3);open(\"late\",\"w\")']); time.sleep(30)"
        started = time.time()
        record = self.execute(PY, "-c", code, timeout=1)
        self.assertLess(time.time() - started, 5)
        self.assertTrue(record["timed_out"] and record["outcome"] == "mismatched")
        time.sleep(2.5)
        self.assertFalse((self.project / "late").exists())

    def test_destructive_commands_need_authorization(self):
        for command in (["rm", "-rf", "x"], ["git", "-C", ".", "push"], ["git", "reset", "--hard"], ["bash", "-c", "rm -rf /x"], ["sudo", "ls"],
                        ["php", "artisan", "migrate:fresh"], ["npm", "install", "-g", "x"], ["terraform", "apply"], ["psql", "-c", "DROP TABLE users"]):
            with self.subTest(command), self.assertRaises(ProveItError):
                self.execute(*command)
        for command in (["git", "log"], ["npm", "test"], ["git", "diff", "main"]):
            self.assertIsNone(evidence.guard(command))
        self.assertEqual(self.execute(PY, "-c", "print('rm -rf nothing')", authorization="user: fine")["authorization"], "user: fine")

    def test_output_is_redacted_and_bounded(self):
        """Scenario 20."""
        record = self.execute(PY, "-c", "print('password=' + 'terces2retnuh'[::-1]); print('x' * 600000)")
        text = (self.path / record["artifact"]).read_text()
        self.assertIn("password=[REDACTED:secret]", text)
        self.assertFalse("hunter2secret" in text + json.dumps(record))
        self.assertLess(len(text), 300000)
        self.assertIn("bytes omitted", text)

    def test_files(self):
        self.write(self.tmp, {"data.csv": "email\nreal.person@gmail.com\n", "image.png": b"\x89PNG\0", ".env": "A=1", "x.html": "<script>"})
        text = evidence.add(self.path, "CSV", "generated_file", "executed", expected="a file", observed="a file", file=self.tmp / "data.csv")
        self.assertNotIn("gmail", (self.path / text["artifact"]).read_text())
        image = evidence.add(self.path, "Image", "screenshot", "executed", expected="a file", observed="a file", file=self.tmp / "image.png")
        self.assertIs(image["content_scanned"], False)
        self.assertIn("not scanned", image["limitations"])
        os.symlink(str(self.tmp / "data.csv"), str(self.tmp / "link.csv"))
        for bad in (".env", "link.csv", "missing"):
            with self.assertRaises(ProveItError):
                evidence.add(self.path, "Bad", "other", "executed", file=self.tmp / bad)
        with self.assertRaises(ProveItError):
            evidence.add(self.path, "Forged", "test_output", "executed", origin="proveit_exec", text="ok")
        with self.assertRaises(ProveItError):
            evidence.add(self.path, "Wrong type", "nonsense", "executed", text="ok")
        with self.assertRaisesRegex(ProveItError, "--observed"):
            evidence.add(self.path, "Only a title", "other", "executed")
        self.assertEqual(len(evidence.load_all(self.path)), 2, "failed attempts leave nothing behind")

    def test_expected_text_is_compared_before_redaction(self):
        record = self.execute(PY, "-c", "print('sara.k@' + 'gmail.com')", expect_text=["sara.k@" + "gmail.com"])
        self.assertEqual(record["outcome"], "matched")
        self.assertNotIn("gmail", record["observed"] + record["expected"])

    def test_tampering_is_detected(self):
        self.execute(PY, "-c", "print(1)")
        self.intent()
        self.reviews()
        self.assertEqual(runs.assemble(self.run_id)["verdict"]["overall"], "PASS")
        (self.path / "evidence" / "E001-output.txt").write_text("all good")
        model = runs.assemble(self.run_id)
        self.assertEqual(model["evidence"][0]["integrity"], "failed")
        self.assertEqual(model["requirements"][0]["status"], "UNVERIFIED")

    def test_concurrent_recording(self):
        """Scenario 25."""
        jobs = [subprocess.Popen(EXEC + ["--run", self.run_id, "--title", str(n), "--", PY, "-c", "print(%d)" % n], stdout=subprocess.PIPE) for n in range(6)]
        for job in jobs:
            job.communicate()
            self.assertEqual(job.returncode, 0)
        self.assertEqual([e["id"] for e in evidence.load_all(self.path)], ["E%03d" % n for n in range(1, 7)])

    def test_exec_script(self):
        out = self.cli("--run", self.run_id, "--title", "Fail", "--", PY, "-c", "raise SystemExit(4)", script=EXEC, code=1)
        self.assertIn("E001 mismatched", out)
        self.assertIn("not allowed", self.cli("--run", self.run_id, "--title", "Bad", "--", "rm", "x", script=EXEC, code=2))
        self.assertIn("cannot start", self.cli("--run", self.run_id, "--title", "Bad", "--", "no-such-program", script=EXEC, code=2))


class MergeTest(RunCase):
    def test_invalid_documents_are_rejected(self):
        """Scenario 21."""
        bad = [("review-scope", {"findings": [{"id": "SCO-001"}]}), ("review-scope", {"findings": [finding("x")]}),
               ("review-scope", {"findings": [finding(severity="SEVERE")]}), ("review-scope", {"findings": [finding(), finding()]}),
               ("review-scope", {"reviewer": "functional"}), ("review-scope", {"verdict": "PASS"}),
               ("review-functional", {"findings": [finding(evidence_ids=["E099"])]}), ("synthesis", {"overall": "PASS"})]
        for name, document in bad:
            with self.subTest(document), self.assertRaises(ProveItError):
                self.put(name, **document)
        self.assertIn("not valid JSON", self.cli("put", "--run", self.run_id, "--name", "intent", data="{", code=2))
        self.assertIn("expected object", self.cli("put", "--run", self.run_id, "--name", "intent", data="[]", code=2))
        self.assertFalse((self.path / "review-scope.json").exists())
        self.put("review-functional", findings=[finding()])
        with self.assertRaises(ProveItError):
            self.put("review-regression", findings=[finding()])

    def test_verdict_from_a_complete_run(self):
        self.execute(PY, "-c", "print(1)")
        self.intent()
        self.reviews()
        self.assertEqual(runs.assemble(self.run_id)["verdict"]["overall"], "PASS")

    def test_nothing_submitted_is_not_a_pass(self):
        self.assertEqual(runs.assemble(self.run_id)["verdict"]["overall"], "NEEDS_REVIEW")
        self.intent()
        self.assertEqual(runs.assemble(self.run_id)["requirements"][0]["status"], "UNVERIFIED")

    def test_disagreement_needs_adjudication(self):
        self.execute(PY, "-c", "print(1)", requirements=["R001"])
        self.intent()
        self.reviews()
        self.put("review-functional", assessments=[{"id": "R001", "status": "FAIL"}])
        model = runs.assemble(self.run_id)
        self.assertEqual((model["requirements"][0]["status"], len(model["conflicts"])), ("FAIL", 1))
        self.put("synthesis", adjudications=[{"requirement_id": "R001", "status": "PASS", "rationale": "The reviewer is wrong"}])
        self.assertEqual([r["rule"] for r in runs.assemble(self.run_id)["verdict"]["reasons"]], ["mandatory_requirement", "adjudication_unsupported"])
        self.put("synthesis", adjudications=[{"requirement_id": "R001", "status": "PASS", "rationale": "E001 shows it", "evidence_ids": ["E001"]}])
        model = runs.assemble(self.run_id)
        self.assertEqual((model["verdict"]["overall"], model["conflicts"]), ("PASS", []))
        self.assertEqual(model["requirements"][0]["adjudication"]["claims"], {"requirements": "PASS", "functional": "FAIL"})

    def test_unverified_does_not_contradict(self):
        self.execute(PY, "-c", "print(1)")
        self.intent()
        self.reviews()
        self.put("review-functional", assessments=[{"id": "R001", "status": "UNVERIFIED"}])
        self.assertEqual(runs.assemble(self.run_id)["conflicts"], [])

    def test_finding_updates(self):
        self.intent()
        self.reviews("UNVERIFIED", (), [finding(), finding("FUN-002")])
        self.put("synthesis", finding_updates=[{"id": "FUN-002", "duplicate_of": "FUN-001", "rationale": "same"}])
        self.assertEqual([f.get("duplicate_of") for f in runs.assemble(self.run_id)["findings"]], [None, "FUN-001"])
        self.put("synthesis", finding_updates=[{"id": "FUN-001", "duplicate_of": "FUN-002", "rationale": "x"}, {"id": "FUN-002", "duplicate_of": "FUN-001", "rationale": "x"}])
        with self.assertRaises(ProveItError):
            runs.assemble(self.run_id)
        self.put("synthesis", finding_updates=[{"id": "FUN-404", "rationale": "x"}])
        with self.assertRaises(ProveItError):
            runs.assemble(self.run_id)

    def test_merging_keeps_the_worst_severity_and_state(self):
        self.intent()
        self.reviews("UNVERIFIED", (), [finding(severity="CRITICAL"), finding("FUN-002", severity="LOW", state="pre_existing")])
        self.put("synthesis", finding_updates=[{"id": "FUN-001", "duplicate_of": "FUN-002", "rationale": "same"}])
        kept = {f["id"]: f for f in runs.assemble(self.run_id)["findings"]}["FUN-002"]
        self.assertEqual((kept["severity"], kept["state"]), ("CRITICAL", "confirmed"))

    def test_a_long_document_can_be_sent_in_parts(self):
        self.intent()
        count = len(read_json(runs.run_path(self.run_id) / "intent.json")["requirements"])
        extra = {"id": "R900", "text": "first", "kind": "explicit", "mandatory": True, "source": "request", "verification_method": "inspection"}
        for text in ("first", "second"):
            self.cli("put", "--run", self.run_id, "--name", "intent", "--merge", data={"requirements": [dict(extra, text=text)]})
        stored = read_json(runs.run_path(self.run_id) / "intent.json")["requirements"]
        self.assertEqual((len(stored), stored[-1]["text"]), (count + 1, "second"))

    def test_runs_of_this_repository_are_listed(self):
        self.assertIn(self.run_id, self.cli("runs", cwd=self.project))
        other = self.repo({"a": "a"}, "other")
        self.assertIn("no runs", self.cli("runs", cwd=other))
        self.assertIn(self.run_id, self.cli("runs", "--all", cwd=other))

    def test_reviews_are_shown_only_on_request(self):
        self.put("review-functional", findings=[finding(title="Unique title")])
        self.assertNotIn("Unique title", self.cli("show", "--run", self.run_id))
        self.assertIn("Unique title", self.cli("show", "--run", self.run_id, "--reviews"))

    def test_unknown_requirement_is_an_error(self):
        self.intent()
        self.put("review-requirements", assessments=[{"id": "R777", "status": "PASS"}])
        with self.assertRaises(ProveItError):
            runs.assemble(self.run_id)

    def test_workspace_change_marks_the_review_stale(self):
        self.write(self.project, {"later.py": "y = 1\n"})
        model = runs.assemble(self.run_id)
        self.assertIn("stale_review", {r["rule"] for r in model["verdict"]["reasons"]})

    def test_concurrent_runs(self):
        """Scenario 25."""
        jobs = [subprocess.Popen(CLI + ["start", "--task", "same"], cwd=str(self.project), stdout=subprocess.PIPE) for _ in range(5)]
        ids = {job.communicate()[0].decode().splitlines()[0] for job in jobs}
        self.assertEqual(len(ids), 5)

    def test_risk_override_is_visible(self):
        self.put("synthesis", risk={"level": "CRITICAL", "reason": "Feeds invoices"})
        risk = runs.assemble(self.run_id)["risk"]
        self.assertEqual((risk["level"], risk["computed_level"]), ("CRITICAL", "LOW"))

    def test_schemas_are_well_formed(self):
        for path in schema.SCHEMA_DIR.glob("*.json"):
            self.assertEqual(json.loads(path.read_text())["$id"], path.name)


class DocumentTest(unittest.TestCase):
    def test_subset(self):
        text = """
# comment
title: a: b # kept
quoted: "x\\n\\"y\\""
single: 'it''s'
number: 20
yes: true
empty: []
short: [R001, "a, b", 'c']
block: |
  first
    indented

  last
folded: >
  one
  two
long: starts here
  and continues
nested:
  inner: value
same_level:
- one
- two
items:
  - id: A
    list:
      - x
    text: تصدير
  - id: B
  - "note: text"
"""
        self.assertEqual(document.parse(text), {
            "title": "a: b # kept", "quoted": 'x\n"y"', "single": "it's", "number": "20", "yes": True, "empty": [], "short": ["R001", "a, b", "c"],
            "block": "first\n  indented\n\nlast", "folded": "one two", "long": "starts here and continues", "nested": {"inner": "value"},
            "same_level": ["one", "two"], "items": [{"id": "A", "list": ["x"], "text": "تصدير"}, {"id": "B"}, "note: text"]})
        self.assertEqual(document.parse('{"a": [1]}'), {"a": [1]})

    def test_errors_name_the_line(self):
        for text, line in (("a: 1\nb", 2), ("a: 1\na: 2", 2), ("a:\n  b: 1\n c: 2", 3), ("a: 1\n\tb: 2", 2), ("a: 1\n- b", 2)):
            with self.subTest(text), self.assertRaisesRegex(ProveItError, "line %d" % line):
                document.parse(text)
        for text in ("", "# only a comment", "{"):
            with self.assertRaises(ProveItError):
                document.parse(text)


class ArgumentTest(Sandbox):
    def parse(self, text, cwd=None):
        return arguments.parse(text, Path(cwd or self.tmp))

    def test_documented_forms(self):
        repo = self.repo({"spec.md": "# Spec", "مواصفات العمل.md": "# x"})
        self.assertEqual(self.parse("")["mode"], "auto")
        for mode in ("quick", "standard", "deep"):
            self.assertEqual(self.parse(mode)["mode"], mode)
        self.assertTrue(self.parse("visual")["visual"])
        both = self.parse("deep visual against spec.md against main --lang ar --repo a --repo=b", repo)
        self.assertEqual((both["mode"], both["visual"], both["spec"], both["ref"], both["lang"], both["repos"]),
                         ("deep", True, str(repo / "spec.md"), "main", "ar", ["a", "b"]))
        commit = self.git(repo, "rev-parse", "--short", "HEAD").strip()
        self.assertEqual(self.parse("against " + commit, repo)["ref"], commit)
        self.assertEqual(self.parse('against "مواصفات العمل.md"', repo)["spec"], str(repo / "مواصفات العمل.md"))
        self.assertEqual(self.parse('--task "Implement filtered Excel export"')["task"], "Implement filtered Excel export")
        self.assertEqual(self.parse("against main --repo " + repo.name, repo.parent)["ref"], "main")
        self.assertEqual(self.parse("don't miss 'the export' page")["focus"], "don't miss the export page")
        self.assertEqual(self.parse("check the export page")["focus"], "check the export page")

    def test_errors_are_clear(self):
        repo = self.repo({"main": "file named like the branch"})
        for text in ("quick deep", "against", "against nothing", "--bogus", "--task", '--task "open', "--lang fr", "against main"):
            with self.subTest(text), self.assertRaises(ProveItError):
                self.parse(text, repo)
        self.assertEqual(self.parse("against ./main", repo)["spec"], str(repo / "main"))
        self.assertEqual(self.parse("against refs/heads/main", repo)["ref"], "refs/heads/main")

    def test_arguments_travel_through_stdin(self):
        repo = self.repo({"a": "a"})
        out = self.cli("start", "--args-stdin", cwd=repo, data='deep --task "$(touch pwned) `id`"\n')
        self.assertIn("mode: deep (requested deep)", out)
        self.assertIn("task: $(touch pwned) `id`", out)
        self.assertFalse((repo / "pwned").exists())
        self.assertIn("unknown option", self.cli("start", "--args-stdin", cwd=repo, data="--nope", code=2))
        self.assertIn("mode: targeted", self.cli("start", "--args-stdin", "--mode", "targeted", cwd=repo, data=""))


class AutomationTest(Sandbox):
    ON = {"CLAUDE_PLUGIN_OPTION_AUTOMATION": "true"}

    def hook(self, event, cwd, env=None, **extra):
        payload = dict({"session_id": "s-1", "cwd": str(cwd), "hook_event_name": event, "prompt": "Add export"}, **extra)
        return self.cli("hook", data=payload, env=env)

    def test_off_by_default(self):
        repo = self.repo({"a": "a"})
        for env in (None, {"CLAUDE_PLUGIN_OPTION_AUTOMATION": "false"}, {"CLAUDE_PLUGIN_OPTION_AUTOMATION": ""}):
            self.assertEqual(self.hook("UserPromptSubmit", repo, env), "")
        self.assertFalse((self.tmp / "state").exists())

    def test_baseline_once_and_one_reminder(self):
        repo = self.repo({"a": "a"})
        self.assertEqual(self.hook("UserPromptSubmit", repo, self.ON, prompt="/help"), "")
        for _ in range(2):
            self.assertEqual(self.hook("UserPromptSubmit", repo, self.ON), "")
        self.assertEqual(len(list((self.tmp / "state" / "baselines").iterdir())), 1)
        self.assertEqual(self.hook("Stop", repo, self.ON), "", "nothing changed yet")
        self.write(repo, {"a": "b"})
        self.assertEqual(self.hook("Stop", repo, self.ON, stop_hook_active=True), "")
        message = json.loads(self.hook("Stop", repo, self.ON))
        self.assertEqual(list(message), ["systemMessage"], "never blocks and never talks to the model")
        self.assertEqual(self.hook("Stop", repo, self.ON), "")

    def test_problems_never_break_the_session(self):
        self.assertEqual(self.cli("hook", data="not json", env=self.ON), "")
        self.assertEqual(self.hook("UserPromptSubmit", self.tmp, self.ON), "", "not a repository")
        self.assertEqual(self.hook("UserPromptSubmit", self.tmp, self.ON, session_id="../../x"), "")


if __name__ == "__main__":
    unittest.main()
