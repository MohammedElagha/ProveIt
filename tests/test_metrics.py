"""The five verification metrics: definitions, verdict effect, provenance and rendering."""
import json
import unittest

from helpers import Sandbox, finding, model, proof, requirement
from proveit_lib import evidence, metrics, report, runs
from proveit_lib.util import ProveItError, read_json, write_json
from proveit_lib.verdict import compute
from test_runs import PY, RunCase


def req(rid="R001", status="PASS", refs=("E001",), method="execution", **extra):
    return dict(requirement(rid, method), **dict(dict(status=status, evidence_ids=list(refs), implementation=[], integration=[], gaps=[], notes=""), **extra))


def check(cid="FC-01", **extra):
    return dict({"id": cid, "name": "Tests", "kind": "unit", "status": "passed", "basis": "executed", "evidence_ids": ["E001"]}, **extra)


def run(**extra):
    data = model(**extra)
    data["verdict"] = compute(data)
    return data["verdict"], data["metrics"], data


def rules(verdict):
    return [r["rule"] for r in verdict["reasons"]]


SCOPE = check("SC-01", kind="manual", basis="inspected", reviewer="scope", evidence_ids=["E009"])
DIFF = proof("E009", execution_status="inspected", outcome="not_applicable", origin="captured", type="code_inspection", observed="", paths=["a.py"])


class MetricsTest(unittest.TestCase):
    def test_everything_proven(self):
        verdict, found, _ = run()
        self.assertEqual(verdict["overall"], "PASS")
        self.assertEqual([found[k]["percent"] for k in ("claim_precision", "evidence_coverage", "behavioral_verification")], [100, 100, 100])
        self.assertEqual(found["unsupported_claims"], {"total": 0, "critical": 0, "high": 0, "medium": 0, "low": 0, "items": []})

    def test_empty_input_is_undefined_and_not_a_pass(self):
        verdict, found, _ = run(requirements=[], checks=[], evidence=[])
        self.assertEqual({v.get("percent", "N/A") for v in found.values()}, {"N/A"})
        self.assertEqual(verdict["overall"], "NEEDS_REVIEW")

    def test_percentages_never_round_up_to_complete(self):
        self.assertEqual((metrics.percent(1999, 2000), metrics.percent(2, 3), metrics.percent(0, 4)), (99.9, 66.6, 0))

    def test_unsupported_claim(self):
        verdict, found, _ = run(requirements=[req(refs=())])
        item, = found["unsupported_claims"]["items"]
        self.assertEqual((item["status"], item["severity"], item["requirement_ids"]), ("UNSUPPORTED", "CRITICAL", ["R001"]))
        self.assertEqual((verdict["overall"], rules(verdict)), ("NEEDS_REVIEW", ["requirement_unverified"]))  # no second reason
        self.assertEqual(found["evidence_coverage"]["requirements"], {"R001": "MISSING"})

    def test_contradicted_claim(self):
        verdict, found, _ = run(requirements=[req(status="FAIL", assessed_by={"requirements": "PASS", "functional": "FAIL"})],
                                evidence=[proof(outcome="mismatched")], checks=[])
        self.assertEqual((verdict["overall"], found["claim_precision"]["contradicted"]), ("FAIL", 1))
        self.assertEqual(found["behavioral_verification"]["results"], {"R001": "FAILED"})
        self.assertEqual(found["evidence_coverage"]["requirements"], {"R001": "FULL"})  # the failure is proven

    def test_a_failure_nobody_claimed_is_not_a_claim(self):
        self.assertEqual(run(requirements=[req(status="FAIL")], checks=[])[1]["claim_precision"]["percent"], "N/A")

    def test_false_pass_from_an_uncited_failed_run(self):
        failed = proof("E002", outcome="mismatched", requirement_ids=["R001"], command=["t"], cwd="/r")
        verdict, found, _ = run(evidence=[proof(), failed])
        self.assertEqual((verdict["overall"], rules(verdict)), ("NEEDS_REVIEW", ["contradicted_claim"]))
        self.assertEqual(verdict["reasons"][0]["refs"], ["R001", "E002"])
        self.assertEqual(found["behavioral_verification"]["failed"], 1)

    def test_a_repeated_run_counts_only_in_the_same_context(self):
        context = dict(command=["t"], cwd="/r", run_id="demo", workspace_fingerprint="w", git_commit="c", place="reviewed", requirement_ids=["R001"])
        failed, again = proof("E001", outcome="mismatched", **context), proof("E002", **context)
        overall = lambda *items, **extra: run(evidence=list(items), requirements=[req(refs=[items[-1]["id"]], **extra)], checks=[check(evidence_ids=[items[-1]["id"]])],
                                              process=dict(model()["process"], workspace_fingerprint="w"))
        verdict, found, _ = overall(failed, again)
        self.assertEqual(verdict["overall"], "PASS")
        self.assertEqual(found["execution_provenance"]["superseded"], [{"evidence_id": "E001", "requirement_id": "R001", "superseded_by": "E002"}])
        self.assertEqual(overall(again, failed)[0]["overall"], "NEEDS_REVIEW")  # the failure came last
        for change in (dict(command=["u"]), dict(cwd="/x"), dict(expected="exit code 1"), dict(input="other"), dict(git_commit="d"), dict(requirement_ids=["R002"]),
                       dict(origin="captured"), dict(input_is_synthetic=True), dict(workspace_fingerprint=None), dict(timestamp="2025-12-31T23:59:59Z")):
            with self.subTest(change):
                self.assertEqual(rules(overall(failed, dict(again, **change))[0]), ["contradicted_claim"])
        self.assertEqual(rules(overall(dict(failed, command=["t", "[REDACTED:secret]"]), dict(again, command=["t", "[REDACTED:secret]"]))[0]), ["contradicted_claim"])

    def test_an_adjudication_must_name_the_failed_run_and_cite_evidence(self):
        where = dict(requirement_ids=["R001"], command=["t"], cwd="/r", exit_code=0, sha256="0", run_id="demo", workspace_fingerprint="w")
        failed, good = proof("E001", outcome="mismatched", **where), proof("E002", **where)
        for rationale, refs, overall in (("E001 is a wrong command", ["E002"], "PASS"), ("wrong command", ["E002"], "NEEDS_REVIEW"), ("E001 is wrong", [], "NEEDS_REVIEW"),
                                         ("E0011 is wrong", ["E002"], "NEEDS_REVIEW")):
            weighed = req(refs=["E002"], adjudication={"rationale": rationale, "claims": {"requirements": "PASS"}, "evidence_ids": refs})
            self.assertEqual(run(evidence=[failed, dict(good, command=["u"])], requirements=[weighed], checks=[check(evidence_ids=["E002"])])[0]["overall"], overall, rationale)

    def test_partial_evidence(self):
        found = run(requirements=[req(), req("R002", refs=["E002"]), req("R003", "PARTIAL")], evidence=[proof(), proof("E002", execution_status="inspected")])[1]
        self.assertEqual(found["evidence_coverage"]["requirements"], {"R001": "FULL", "R002": "PARTIAL", "R003": "PARTIAL"})
        self.assertEqual(found["evidence_coverage"]["percent"], 33.3)

    def test_code_reading_is_never_a_behavior_result(self):
        read = proof("E002", execution_status="inspected", outcome="matched")
        found = run(requirements=[req(refs=["E002"]), req("R002", "FAIL", ["E002"]), req("R003", refs=["E002"], method="inspection")],
                    evidence=[read], checks=[check(basis="inspected", evidence_ids=[]), check("FC-02", kind="static")])[1]
        self.assertEqual(found["behavioral_verification"]["results"], {"R001": "NOT_TESTED", "R002": "NOT_TESTED", "FC-01": "NOT_TESTED"})

    def test_not_applicable_and_pre_existing_are_left_out(self):
        found = run(requirements=[req(), req("R002", "NOT_APPLICABLE", (), notes="No API")],
                    checks=[check(status="failed", pre_existing_failure=True)])[1]
        self.assertEqual((found["evidence_coverage"]["total"], found["behavioral_verification"]["results"]), (1, {"R001": "PASSED"}))

    def test_confirmed_defect_contradicts(self):
        found = run(findings=[finding(requirement_ids=["R001"])])[1]
        self.assertEqual(found["unsupported_claims"]["items"][0]["refs"], ["FUN-001"])

    def test_statements_of_the_implementer(self):
        said = [{"text": "Export works", "requirement_ids": ["R001"]}, {"text": "export  WORKS"}, {"text": "Runs in production"}]
        verdict, found, _ = run(claims=said)
        self.assertEqual((found["claim_precision"]["verified"], found["claim_precision"]["unsupported"]), (3, 1))
        self.assertEqual((verdict["overall"], rules(verdict)), ("NEEDS_REVIEW", ["unsupported_claim"]))
        self.assertEqual(run(claims=said[:2])[0]["overall"], "PASS")
        broken = run(claims=[{"text": "Fast", "evidence_ids": ["E002"]}], evidence=[proof(), proof("E002", outcome="mismatched")])
        self.assertEqual(rules(broken[0]), ["contradicted_claim"])

    def test_one_problem_is_reported_once(self):
        found = run(requirements=[req(refs=())], checks=[check(evidence_ids=[], requirement_ids=["R001"])],
                    claims=[{"text": "Done", "requirement_ids": ["R001"]}])[1]
        item, = found["unsupported_claims"]["items"]
        self.assertEqual((found["claim_precision"]["unsupported"], item["related_claims"]), (3, ["FC-01", "C001"]))

    def test_minor_unsupported_check_does_not_block(self):
        verdict, found, _ = run(checks=[check(basis="inspected", evidence_ids=[])])
        self.assertEqual((verdict["overall"], found["unsupported_claims"]["medium"]), ("PASS", 1))

    def test_required_checks_without_evidence_block_since_1_1(self):
        bare = check(basis="inspected", evidence_ids=[])
        verdict, found, _ = run(checks=[bare, SCOPE], evidence=[proof(), DIFF], claims_found={})
        self.assertEqual((verdict["overall"], rules(verdict), found["unsupported_claims"]["high"]), ("NEEDS_REVIEW", ["unsupported_claim"], 1))
        self.assertEqual(run(checks=[dict(bare, required=False), SCOPE], evidence=[proof(), DIFF], claims_found={})[0]["overall"], "PASS")

    def test_scope_checks_need_a_recorded_diff(self):
        seen = proof("E002", execution_status="inspected", outcome="not_applicable", origin="captured", type="code_inspection", observed="")
        scope = check("SC-01", kind="manual", basis="inspected", reviewer="scope", evidence_ids=["E002"])
        verdict, found, _ = run(checks=[scope], evidence=[proof(), dict(seen, paths=["a.py"])], claims_found={})
        self.assertEqual((verdict["overall"], found["behavioral_verification"]["results"]), ("PASS", {"R001": "PASSED"}))
        for ref in ("E001", "E002"):
            verdict = run(checks=[dict(scope, evidence_ids=[ref])], evidence=[proof(), seen], claims_found={})[0]
            self.assertEqual((verdict["overall"], rules(verdict)), ("NEEDS_REVIEW", ["unsupported_claim"]), ref)

    def test_a_missing_scope_check_cannot_pass(self):
        unchanged = {"ref": None, "repositories": [dict(model()["changes"]["repositories"][0], files=[])]}
        own = {"ref": None, "repositories": [dict(r, files=[dict(f, attribution="pre_existing") for f in r["files"]]) for r in model()["changes"]["repositories"]]}
        away = dict(SCOPE, status="not_applicable", evidence_ids=[], notes="Nothing changed")
        for checks, changes, expected in (([check()], None, "NEEDS_REVIEW"), ([check(), dict(SCOPE, required=False)], None, "NEEDS_REVIEW"), ([check(), SCOPE], None, "PASS"),
                                          ([away], None, "NEEDS_REVIEW"), ([check()], unchanged, "NEEDS_REVIEW"), ([dict(away, notes="")], unchanged, "NEEDS_REVIEW"),
                                          ([away], unchanged, "PASS"), ([away], own, "PASS")):
            verdict = run(checks=checks, evidence=[proof(), DIFF], claims_found={}, **({"changes": changes} if changes else {}))[0]
            self.assertEqual((verdict["overall"], rules(verdict)), (expected, [] if expected == "PASS" else ["scope_check_missing"]), (checks, changes))
        self.assertEqual(run()[0]["overall"], "PASS")  # a run made by 1.0.x
        partial = dict(model()["process"], reviewed=["functional"])
        self.assertNotIn("scope_check_missing", rules(run(mode="targeted", process=partial, claims_found={})[0]))
        self.assertIn("check_incomplete", rules(run(checks=[check(status="not_applicable"), SCOPE], evidence=[proof(), DIFF], claims_found={})[0]))

    def test_behavior_without_a_confirming_run_cannot_pass(self):
        shown = proof(outcome="not_applicable")
        verdict, found, _ = run(evidence=[shown, DIFF], checks=[SCOPE], claims_found={})
        self.assertEqual((verdict["overall"], rules(verdict), found["behavioral_verification"]["not_tested"]), ("NEEDS_REVIEW", ["behavior_unverified"], 1))
        self.assertEqual(run(requirements=[req(), req("R002", refs=["E002"], mandatory=False)], checks=[SCOPE], evidence=[proof(), proof("E002", outcome="not_applicable"), DIFF], claims_found={})[0]["overall"], "PASS")

    def test_a_missing_part_is_untested_and_not_a_failure(self):
        self.assertEqual(run(requirements=[req(status="PARTIAL")], checks=[])[1]["behavioral_verification"]["results"], {"R001": "NOT_TESTED"})
        self.assertEqual(run(requirements=[req(status="PARTIAL")], checks=[], evidence=[proof(outcome="mismatched")])[1]["behavioral_verification"]["results"], {"R001": "FAILED"})

    def test_provenance_states(self):
        full = dict(command=["t"], exit_code=0, cwd="/r", sha256="0", run_id="demo", workspace_fingerprint="w")
        process = dict(model()["process"], workspace_fingerprint="w", started_at="2025-12-31T00:00:00Z")
        for change, status in ((dict(full), "VERIFIABLE"), (dict(full, workspace_fingerprint="old"), "STALE"), (dict(full, run_id="other"), "UNRELATED"),
                               (dict(full, integrity="failed"), "UNVERIFIABLE"), ({}, "UNVERIFIABLE"), (dict(timestamp="2025-01-01T00:00:00Z"), "STALE")):
            verdict, found, _ = run(evidence=[proof(**change)], process=process)
            self.assertEqual(found["execution_provenance"][status.lower()], 1, change)
            if status in ("STALE", "UNRELATED"):
                self.assertEqual((verdict["overall"], rules(verdict)[0]), ("NEEDS_REVIEW", "unsupported_claim"))
        self.assertEqual(run()[0]["overall"], "PASS")  # runs recorded by 1.0.x stay valid
        self.assertEqual(run()[1]["execution_provenance"]["issues"][0]["missing"][:2], ["command", "exit_code"])
        self.assertEqual(run(evidence=[proof(), proof("E002")])[1]["execution_provenance"]["unrelated"], 1)

    def test_reports_in_both_languages(self):
        data = run(claims=[{"text": "Runs | everywhere"}])[2]
        text = report.markdown(data)
        self.assertIn("| Evidence coverage | 100% | FULL: 1", text)
        self.assertIn("Runs \\| everywhere", text)
        data["language"] = "ar"
        arabic = report.markdown(data)
        self.assertIn("## مقاييس التحقق", arabic)
        section = arabic.split("## مقاييس التحقق")[1].split("\n## ")[0]
        self.assertNotRegex(section, "UNSUPPORTED|Evidence|claim")
        self.assertIn("| N/A |", report.markdown(run(requirements=[], checks=[], evidence=[])[2]))
        del data["metrics"]
        self.assertNotIn("مقاييس", report.markdown(data))  # a 1.0.x report still renders

    def test_every_fixed_text_is_translated(self):
        import inspect
        import re
        from proveit_lib import i18n
        used = set(re.findall(r'"((?:No|The|Recorded) [^"]+\.)"', inspect.getsource(metrics)))
        self.assertGreater(len(used), 5)
        self.assertEqual(used - set(i18n.AR_FIXED), set())
        self.assertLessEqual({"unsupported_claim", "contradicted_claim"}, set(i18n.AR_RULES))


class ProvenanceRunTest(RunCase):
    def complete(self):
        self.intent()
        self.execute(PY, "-c", "print('ok')", requirements=["R001"])
        self.reviews()

    def test_recorded_facts(self):
        self.complete()
        item = read_json(self.path / "evidence/E001.json")
        self.assertEqual((item["run_id"], item["git_commit"]), (self.run_id, self.git(self.project, "rev-parse", "HEAD").strip()))
        data = runs.assemble(self.run_id)
        self.assertEqual((data["verdict"]["overall"], data["metrics"]["execution_provenance"]["percent"]), ("PASS", 100))
        json.dumps(data)

    def test_code_changed_and_restored_makes_evidence_stale(self):
        self.write(self.project, {"app.py": "x = 3\n"})
        self.complete()
        self.write(self.project, {"app.py": "x = 2\n"})
        data = runs.assemble(self.run_id)
        self.assertFalse(data["process"]["workspace_changed"])
        self.assertEqual([(r["rule"], r["refs"][0]) for r in data["verdict"]["reasons"]], [("unsupported_claim", "R001"), ("unsupported_claim", "SC-01")])

    def test_temporary_files_do_not_make_evidence_stale(self):
        self.write(self.project, {"tmp.log": "x"})
        self.complete()
        (self.project / "tmp.log").unlink()
        self.assertEqual(runs.assemble(self.run_id)["verdict"]["overall"], "PASS")

    def test_evidence_copied_from_another_run(self):
        self.complete()
        file = self.path / "evidence/E001.json"
        write_json(file, dict(read_json(file), run_id="other"))
        self.assertEqual(runs.assemble(self.run_id)["verdict"]["overall"], "NEEDS_REVIEW")

    def test_unknown_origin_stays_unknown(self):
        item = evidence.add(self.path, "Mail", "other", "inspected", "user_supplied", text="ok", observed="ok")
        self.assertFalse({"run_id", "git_commit", "workspace_fingerprint"} & set(item))

    def test_folder_without_git(self):
        folder = self.tmp / "plain"
        folder.mkdir()
        self.write(folder, {"a.py": "1\n"})
        path = runs.run_path(runs.create([folder], mode="quick", task="T")["id"])
        item = evidence.execute(path, [PY, "-c", "print(1)"], folder, "Run")
        self.assertIsNone(item["git_commit"])
        self.assertTrue(item["workspace_fingerprint"])

    def test_claims_in_the_synthesis(self):
        self.complete()
        self.put("synthesis", claims=[{"text": "Works, password=hunter2secret", "requirement_ids": ["R001"]}])
        data = runs.assemble(self.run_id)
        self.assertEqual(data["verdict"]["overall"], "PASS")
        self.assertNotIn("hunter2secret", json.dumps(data))
        self.put("synthesis", claims=[{"text": "Works", "requirement_ids": ["R009"]}])
        with self.assertRaises(ProveItError):
            runs.assemble(self.run_id)


del RunCase, Sandbox  # imported base classes are not collected again

if __name__ == "__main__":
    unittest.main()
