"""Findings can only be dismissed with evidence, and conclusions depend on what was declared."""
import os
import shutil
import sys
import unittest
from unittest import mock

import test_runs
from helpers import EXEC, finding, requirement
from proveit_lib import dependencies, report, runs
from proveit_lib.adjudication import NO_EVIDENCE, NOT_CURRENT, NOT_EXECUTED, NOT_RELATED, SAME_EVIDENCE
from proveit_lib.util import ProveItError, read_json

PY = sys.executable


class DismissalTest(test_runs.RunCase):
    def setUp(self):
        super().setUp()
        self.execute(PY, "-c", "print(1)", requirements=["R001"])
        self.intent()

    def fresh(self):
        shutil.rmtree(str(self.path / "history"), True)  # otherwise the finding of the previous case still counts
        (self.path / "review-functional.json").exists() and (self.path / "review-functional.json").unlink()

    def settle(self, update=None, **options):
        self.fresh()
        self.reviews(findings=[finding(**options)])
        self.put("synthesis", finding_updates=[dict({"id": "FUN-001", "rationale": "Not a problem"}, **update)] if update else [])
        model = runs.assemble(self.run_id)
        return model["verdict"]["overall"], next(f for f in model["findings"] if f["id"] == "FUN-001"), model

    def test_words_alone_change_nothing(self):
        for change in ({"severity": "LOW"}, {"state": "potential"}, {"state": "pre_existing"}, {"state": "unverified", "severity": "INFO"}, {"severity": "HIGH", "state": "potential"}):
            with self.subTest(change):
                overall, found, model = self.settle(change)
                self.assertEqual((overall, found["severity"], found["state"]), ("FAIL", "HIGH", "confirmed"))
                self.assertEqual((found["adjudication"]["accepted"], found["adjudication"]["refused"], found["adjudication"]["rationale"]), (False, NO_EVIDENCE, "Not a problem"))
                self.assertIn("adjudication_unsupported", {r["rule"] for r in model["verdict"]["reasons"]})
        self.assertEqual(self.settle({"severity": "LOW"}, severity="MEDIUM", state="potential")[0], "NEEDS_REVIEW")

    def test_only_evidence_that_examines_the_finding_counts(self):
        good = self.execute(PY, "-c", "print(2)", about=["FUN-001"])["id"]
        cases = {"E001": NOT_RELATED, self.execute(PY, "-c", "raise SystemExit(1)", about=["FUN-001"])["id"]: NOT_EXECUTED,
                 self.execute("echo", "fine", about=["FUN-001"])["id"]: NOT_EXECUTED}
        for ident, reason in cases.items():
            overall, found, _ = self.settle({"state": "potential", "severity": "LOW", "evidence_ids": [ident]})
            self.assertEqual((overall, found["adjudication"]["refused"]), ("FAIL", reason), ident)
        change = {"state": "potential", "severity": "LOW", "evidence_ids": [good]}
        self.assertEqual(self.settle(change, evidence_ids=[good])[1]["adjudication"]["refused"], SAME_EVIDENCE)
        overall, found, model = self.settle(change, evidence_ids=["E001"])
        self.assertEqual((overall, found["severity"], found["state"]), ("PASS", "LOW", "potential"))
        self.assertEqual({k: found["adjudication"][k] for k in ("original_severity", "original_state", "original_evidence_ids", "evidence_ids", "accepted")},
                         {"original_severity": "HIGH", "original_state": "confirmed", "original_evidence_ids": ["E001"], "evidence_ids": [good], "accepted": True})
        self.write(self.project, {"app.py": "x = 3\n"})
        self.assertEqual(self.settle(change)[1]["adjudication"]["refused"], NOT_CURRENT)

    def test_a_written_note_is_not_an_execution(self):
        self.cli("evidence", "--run", self.run_id, "--title", "Read it", "--type", "code_inspection", "--status", "inspected", "--text-stdin", data="looks fine")
        self.assertEqual(self.settle({"severity": "LOW", "evidence_ids": ["E002"]})[1]["adjudication"]["refused"], NOT_EXECUTED)

    def test_changes_that_need_no_evidence(self):
        self.assertEqual(self.settle({"severity": "INFO"}, severity="LOW")[1]["severity"], "INFO")
        self.assertEqual(self.settle({"severity": "CRITICAL"})[1]["severity"], "CRITICAL")
        scope = dict(category="scope", classification=["OPTIONAL"], severity="MEDIUM")
        self.assertEqual(self.settle({"resolution": {"status": "approved", "source": "user: keep it"}}, **scope)[0], "PASS")
        self.assertEqual(self.settle({"resolution": {"status": "approved", "source": "user: keep it"}})[0], "FAIL")  # a defect cannot be waived

    def test_making_a_finding_advisory_needs_evidence(self):
        good = self.execute(PY, "-c", "print(3)", about=["FUN-001"])["id"]
        change = {"policy_class": "OUT_OF_SCOPE_EDGE_CASE"}
        for options in ({"severity": "MEDIUM"}, {"severity": "LOW", "policy_class": "MATERIAL_RISK", "policy_reason": "The import form sends it"}):
            overall, found, _ = self.settle(change, evidence_ids=["E001"], **options)
            self.assertEqual((overall, found["adjudication"]["refused"], found.get("policy_class")), ("NEEDS_REVIEW", NO_EVIDENCE, "MATERIAL_RISK"))
            overall, found, _ = self.settle(dict(change, evidence_ids=[good]), evidence_ids=["E001"], **options)
            self.assertEqual((overall, found["policy_class"], found["policy_reason"]), ("PASS", "OUT_OF_SCOPE_EDGE_CASE", "Not a problem"))
        self.assertEqual(self.settle(dict(change, evidence_ids=[good]), evidence_ids=["E001"], severity="HIGH")[0], "FAIL")
        noted = dict(severity="LOW", policy_class="OPTIONAL_IMPROVEMENT", policy_reason="Nicer")
        self.assertEqual(self.settle({"policy_class": "MATERIAL_RISK"}, **noted)[0], "NEEDS_REVIEW")  # stricter needs no evidence

    def test_unsupported_advisory_is_rejected_and_resubmission_hides_nothing(self):
        self.fresh()
        note = dict(severity="MEDIUM", policy_class="OPTIONAL_IMPROVEMENT", policy_reason="Nicer", evidence_ids=["E001"])
        for bad in (dict(evidence_ids=[]), dict(policy_reason=" "), dict(severity="HIGH")):
            with self.assertRaisesRegex(ProveItError, "FUN-001: |policy_reason"):
                self.reviews(findings=[finding(**dict(note, **bad))])
        self.reviews(findings=[finding(severity="MEDIUM")])
        self.put("review-functional", findings=[finding(**note)])
        self.assertEqual(runs.assemble(self.run_id)["verdict"]["overall"], "NEEDS_REVIEW")

    def test_merged_findings_keep_the_class_that_weighs_more(self):
        edge = dict(policy_class="OUT_OF_SCOPE_EDGE_CASE", policy_reason="Nobody sends it", evidence_ids=["E001"])
        risk = dict(policy_class="MATERIAL_RISK", policy_reason="The form sends it", evidence_ids=["E001"])
        for one, two, overall in ((edge, risk, "NEEDS_REVIEW"), (risk, edge, "NEEDS_REVIEW"), (edge, {}, "NEEDS_REVIEW"), ({}, edge, "NEEDS_REVIEW"), (edge, edge, "PASS")):
            self.fresh()
            self.reviews(findings=[finding(severity="MEDIUM", **one), finding("FUN-002", severity="MEDIUM", **two)])
            self.put("synthesis", finding_updates=[{"id": "FUN-002", "duplicate_of": "FUN-001", "rationale": "Same"}],
                     decisions=[{"question": "Reject it?", "resolved": False, "finding_ids": ["FUN-001", "FUN-002"]}])
            self.assertEqual(runs.assemble(self.run_id)["verdict"]["overall"], overall, (one, two))

    def test_merging_into_an_approved_finding_hides_nothing(self):
        approved = {"id": "SCO-001", "resolution": {"status": "approved", "source": "user: keep it"}, "rationale": "Approved"}
        kept = finding("SCO-001", category="scope", classification=["OPTIONAL"], severity="LOW", files=["a.py"])
        for extra, overall in (({}, "FAIL"), (dict(category="scope", classification=["OPTIONAL"], severity="LOW", files=["b.py"]), "NEEDS_REVIEW"),
                               (dict(category="scope", classification=["OPTIONAL"], severity="LOW", files=["a.py"]), "PASS")):
            self.fresh()
            self.reviews(findings=[kept, finding(**extra)])
            self.put("synthesis", finding_updates=[approved, {"id": "FUN-001", "duplicate_of": "SCO-001", "rationale": "same"}])
            self.assertEqual(runs.assemble(self.run_id)["verdict"]["overall"], overall, extra)

    def test_a_second_submission_cannot_withdraw_silently(self):
        self.reviews(findings=[finding()])
        for later in ([], [finding(severity="LOW")], [finding(state="pre_existing")]):
            self.put("review-functional", findings=later)
            self.assertEqual(runs.softened(self.run_id, "review-functional"), ["FUN-001"])
            model = runs.assemble(self.run_id)
            self.assertEqual((model["verdict"]["overall"], model["findings"][0]["severity"]), ("FAIL", "HIGH"))
        good = self.execute(PY, "-c", "print(2)", about=["FUN-001"])["id"]
        self.put("review-functional", findings=[finding(severity="LOW", evidence_ids=[good])])
        model = runs.assemble(self.run_id)
        self.assertEqual((model["verdict"]["overall"], runs.softened(self.run_id, "review-functional")), ("PASS", []))
        self.assertEqual(model["findings"][0]["adjudication"]["history"][0]["severity"], "HIGH")
        self.put("review-functional", findings=[finding("REG-001", category="regression")])
        self.put("synthesis", finding_updates=[{"id": "FUN-001", "duplicate_of": "REG-001", "rationale": "Renumbered"}])
        self.assertEqual([f["id"] for f in runs.assemble(self.run_id)["findings"] if not f.get("duplicate_of")], ["REG-001"])

    def test_a_failed_status_or_check_cannot_be_withdrawn_either(self):
        self.reviews("FAIL", ())
        self.put("review-requirements", assessments=[{"id": "R001", "status": "NOT_APPLICABLE", "notes": "Not needed"}])
        self.assertEqual(runs.assemble(self.run_id)["requirements"][0]["status"], "FAIL")
        self.put("review-requirements", assessments=[{"id": "R001", "status": "PASS", "evidence_ids": ["E001"]}])
        self.assertEqual(runs.assemble(self.run_id)["verdict"]["overall"], "PASS")
        check = {"id": "FC-01", "name": "Check", "kind": "unit", "status": "failed", "basis": "executed"}
        self.put("review-functional", checks=[check])
        for later in ([], [dict(check, required=False)], [dict(check, pre_existing_failure=True)]):
            self.put("review-functional", checks=later)
            self.assertEqual(runs.assemble(self.run_id)["verdict"]["overall"], "FAIL")
        self.put("review-functional", checks=[dict(check, status="passed", evidence_ids=["E001"])])
        self.assertEqual(runs.assemble(self.run_id)["verdict"]["overall"], "PASS")

    def test_requirements_are_not_declared_inapplicable_by_words(self):
        self.intent(requirement(), requirement("R002"))
        self.reviews()
        ruling = {"requirement_id": "R002", "status": "NOT_APPLICABLE", "rationale": "Not needed"}
        self.put("synthesis", adjudications=[ruling])
        model = runs.assemble(self.run_id)
        self.assertEqual((model["requirements"][1]["status"], model["requirements"][1]["adjudication"]["refused"]), ("UNVERIFIED", NO_EVIDENCE))
        self.put("synthesis", adjudications=[dict(ruling, evidence_ids=["E001"])])
        self.assertEqual(runs.assemble(self.run_id)["requirements"][1]["adjudication"]["refused"], NOT_RELATED)
        ident = self.execute(PY, "-c", "print(2)", requirements=["R002"])["id"]
        self.put("synthesis", adjudications=[dict(ruling, evidence_ids=[ident])])
        found = runs.assemble(self.run_id)["requirements"][1]
        self.assertEqual((found["status"], [h["rationale"] for h in found["adjudication"]["history"]]), ("NOT_APPLICABLE", ["Not needed"] * 2))

    def test_reports_show_the_original_and_the_reason(self):
        model = self.settle({"severity": "LOW"})[2]
        for language, words in (("en", ("NOT ACCEPTED: No evidence was cited.", "Originally: HIGH, confirmed")), ("ar", ("لم يُقبل", "في الأصل"))):
            data = dict(model, language=language)
            for text in (report.markdown(data), report.html_report(data)):
                self.assertTrue(all(w in text for w in words), language)


class DependencyTest(test_runs.RunCase):
    def setUp(self):
        super().setUp()
        self.write(self.project, {".gitignore": "*.ini\n.env*\n", "local.ini": "a=1\n", ".env.test": "KEY=topsecretvalue\n"})
        self.run_id = runs.create([self.project], mode="quick", task="Task")["id"]
        self.path = runs.run_path(self.run_id)
        self.intent()

    def declare(self, *args):
        return self.cli("depend", "--run", self.run_id, *args)

    def outcome(self):
        ident = self.execute(PY, "-c", "print(1)", requirements=["R001"])["id"]
        return ident

    def assembled(self, ident):
        self.reviews(evidence_ids=[ident])
        self.put("review-scope", change_classification=[{"paths": ["*"], "classification": ["REQUESTED"], "reason": "R001"}])
        return runs.assemble(self.run_id)

    def overall(self, ident):
        return self.assembled(ident)["verdict"]["overall"]

    def test_an_ignored_file_makes_evidence_stale(self):
        for name in ("local.ini", ".env.test"):
            self.assertIn("available", self.declare("--file", name, "--req", "R001"))
        ident = self.outcome()
        self.assertEqual(self.overall(ident), "PASS")
        self.write(self.project, {".env.test": "KEY=othersecretvalue\n"})
        model = self.assembled(ident)
        self.assertEqual(model["verdict"]["overall"], "NEEDS_REVIEW")
        self.assertIn((ident, "STALE"), [(i["evidence_id"], i["status"]) for i in model["metrics"]["execution_provenance"]["issues"]])
        (self.project / "local.ini").unlink()
        model = self.assembled(self.outcome())
        self.assertEqual((model["requirements"][0]["status"], model["dependencies"][0]["status"]), ("UNVERIFIED", "unavailable"))
        self.assertIn("dependency_unverified", {r["rule"] for r in model["verdict"]["reasons"]})

    def test_evidence_from_before_the_declaration_has_to_be_repeated(self):
        ident = self.outcome()
        self.assertEqual(self.overall(ident), "PASS")
        self.declare("--file", "local.ini", "--req", "R002")
        self.assertEqual(self.overall(ident), "PASS")  # concerns another requirement
        self.declare("--file", "local.ini", "--req", "R001")
        model = self.assembled(ident)
        self.assertEqual((model["verdict"]["overall"], model["metrics"]["execution_provenance"]["issues"][0]["missing"]), ("NEEDS_REVIEW", ["dependencies"]))
        self.assertEqual(self.overall(self.outcome()), "PASS")

    def test_variables_are_compared_but_never_stored(self):
        with mock.patch.dict(os.environ, {"DEMO_HOST": "db.internal.example"}):
            self.declare("--env", "DEMO_HOST")
            ident = self.execute(PY, "-c", "import os; print(os.environ['DEMO_HOST'])", requirements=["R001"], expect_text=["db.internal.example"])["id"]
            self.assertEqual(self.overall(ident), "PASS")
            self.put("review-functional", limitations=["The host db.internal.example was used"])
            report.write_all(runs.assemble(self.run_id), self.path)
        with mock.patch.dict(os.environ, {"DEMO_HOST": "elsewhere"}):
            self.assertEqual(self.overall(ident), "NEEDS_REVIEW")
        self.assertEqual(self.assembled(ident)["dependencies"][0]["status"], "unavailable")
        for file in (p for p in self.path.rglob("*") if p.is_file()):
            self.assertNotIn(b"db.internal.example", file.read_bytes(), file.name)
        digest = read_json(self.path / "evidence" / (ident + ".json"))["dependencies"]["D001"]
        self.assertNotIn(digest, (self.path / "report.json").read_text(encoding="utf-8"))

    def test_a_secret_file_leaves_no_plain_hash(self):
        import hashlib
        self.declare("--file", ".env.test")
        with mock.patch("proveit_lib.fingerprint.SETTLED_NS", -10 ** 12):  # as if the file were old enough for the cache
            self.outcome()
        plain = hashlib.sha256(b"KEY=topsecretvalue\n").hexdigest().encode()
        for file in (p for p in self.path.rglob("*") if p.is_file()):
            self.assertNotIn(plain, file.read_bytes(), file.name)
            self.assertNotIn(b"topsecretvalue", file.read_bytes(), file.name)

    def test_a_service_needs_a_command_that_reached_it(self):
        self.assertIn("unverified", self.declare("--external", "payment sandbox", "--req", "R001"))
        ident = self.outcome()
        self.assertEqual(self.assembled(ident)["dependencies"][0]["status"], "unverified")
        self.assertEqual(self.overall(ident), "NEEDS_REVIEW")
        self.cli("--run", self.run_id, "--title", "Ping", "--about", "D001", "--", PY, "-c", "print('200')", script=EXEC, cwd=self.project)
        self.assertEqual(self.overall(ident), "PASS")
        self.execute(PY, "-c", "raise SystemExit(1)", about=["D001"])
        self.assertEqual(self.assembled(ident)["dependencies"][0]["status"], "unavailable")

    def test_only_single_files_inside_the_project_and_bare_names(self):
        outside = self.tmp / "outside.txt"
        outside.write_text("x")
        (self.project / "link.ini").symlink_to(outside)
        (self.project / "folder").mkdir()
        for args in (("--file", str(outside)), ("--file", "../outside.txt"), ("--file", "link.ini"), ("--file", "folder"), ("--env", "NAME=hunter2value"), ()):
            text = self.cli("depend", "--run", self.run_id, *args, code=2)
            self.assertNotIn("hunter2value", text)
        self.assertEqual(dependencies.load(self.path), [])
        self.declare("--file", "local.ini")
        self.declare("--file", "local.ini")
        self.assertEqual(len(dependencies.load(self.path)), 1)

    def test_nothing_declared_changes_nothing(self):
        record = self.execute(PY, "-c", "print(1)")
        self.assertNotIn("dependencies", record)
        self.assertEqual(sorted(p.name for p in self.path.iterdir() if p.is_dir()), ["evidence"])


class StatementTest(unittest.TestCase):
    def test_compound_multiline_and_lists(self):
        from proveit_lib import claims
        texts = lambda text, name=None: [c["text"] for c in (claims.in_file(name, text.split("\n")) if name else claims.find(text.split("\n"), "message", True))]
        self.assertEqual(texts("I fixed the filter and all tests pass."), ["I fixed the filter", "all tests pass."])
        self.assertEqual(texts("أضفت زر التصدير وأصلحت خطأ التاريخ."), ["أضفت زر التصدير", "أصلحت خطأ التاريخ."])
        self.assertEqual(texts("Completed:\n- login\n- logout\n\nTo do:\n- fixed header"), ["login", "logout"])
        self.assertEqual(texts("| Task | State |\n|---|---|\n| Login | Done |\n| Logout | Open |"), ["Login — Done"])
        self.assertEqual(texts('def f():\n    """Verified with 500\n    invoices.\n    """\n    x = "all tests pass"', "a.py"), ["Verified with 500 invoices."])
        self.assertEqual(texts("/*\n * All tests\n * pass.\n */\nrun();", "a.js"), ["All tests pass."])

    def test_other_statements_are_kept_for_the_reader(self):
        from proveit_lib import claims
        self.assertEqual(claims.unmatched(["The calendar respects the time zone.", "", "I could not test it.", "", "I fixed it.", "", "Is it ok?"]), ["The calendar respects the time zone."])



if __name__ == "__main__":
    unittest.main()
