"""Verdict rules: precedence and prevention of false PASS verdicts."""
import copy
import unittest

from helpers import finding, model, proof, requirement
from proveit_lib import view
from proveit_lib.verdict import compute, file_labels


def verdict(**extra):
    data = model(**extra)
    result = compute(data)
    result["model"] = data
    return result


def rules(result, level=None):
    return {r["rule"] for r in result["reasons"] if level in (None, r["level"])}


def req(rid="R001", status="PASS", evidence=("E001",), **extra):
    return dict(requirement(rid), status=status, evidence_ids=list(evidence), implementation=[], integration=[], gaps=[], notes="", **extra)


class VerdictTest(unittest.TestCase):
    def test_fully_correct(self):
        """Scenario 1."""
        result = verdict()
        self.assertEqual((result["overall"], result["recommendation"], result["reasons"]), ("PASS", "APPROVE", []))

    def test_missing_and_partial_requirements(self):
        """Scenarios 2 and 3."""
        for status in ("FAIL", "PARTIAL"):
            self.assertEqual(verdict(requirements=[req(), req("R002", status)])["overall"], "FAIL")
            optional = verdict(requirements=[req(), dict(req("R002", status), mandatory=False)])
            self.assertEqual(optional["overall"], "NEEDS_REVIEW")

    def test_precedence(self):
        """Scenario 23: failure, then blocker, then review, then pass."""
        blocker = {"description": "No database", "essential": True, "needed": "DSN"}
        question = {"question": "Keep it?", "resolved": False}
        both = verdict(requirements=[req(status="FAIL")], blockers=[blocker], decisions=[question])
        self.assertEqual(both["overall"], "FAIL")
        self.assertIn("blocker", rules(both), "the blocker stays visible next to the failure")
        self.assertEqual([r["level"] for r in both["reasons"]], ["FAIL", "BLOCKED", "NEEDS_REVIEW"])
        self.assertEqual(verdict(blockers=[blocker], decisions=[question])["overall"], "BLOCKED")
        self.assertEqual(verdict(decisions=[question])["overall"], "NEEDS_REVIEW")
        self.assertEqual(verdict(decisions=[dict(question, resolved=True)])["overall"], "PASS")

    def test_missing_environment(self):
        """Scenario 15."""
        self.assertEqual(verdict(requirements=[req(status="BLOCKED")])["overall"], "BLOCKED")
        optional = {"description": "No browser", "essential": False, "needed": "a browser"}
        self.assertEqual(verdict(blockers=[optional])["overall"], "NEEDS_REVIEW")

    def test_pass_needs_real_evidence(self):
        """Scenario 24."""
        cases = {
            "no evidence": ([], [proof()]), "unknown evidence": (["E009"], [proof()]),
            "only read": (["E001"], [proof(execution_status="inspected")]),
            "mockup": (["E001"], [proof(execution_status="illustrative")]),
            "failed run": (["E001"], [proof(outcome="mismatched")]),
            "altered file": (["E001"], [proof(integrity="failed")]),
        }
        for name, (ids, items) in cases.items():
            with self.subTest(name):
                result = verdict(requirements=[req(evidence=ids)], evidence=items, checks=[])
                self.assertEqual(result["overall"], "NEEDS_REVIEW")
                row = result["model"]["requirements"][0]
                self.assertEqual((row["status"], row["claimed_status"]), ("UNVERIFIED", "PASS"))

    def test_inspection_method_accepts_inspected_evidence(self):
        row = dict(req(), verification_method="inspection")
        items = [proof(), proof("E002", execution_status="inspected")]
        self.assertEqual(verdict(requirements=[dict(row, evidence_ids=["E002"])], evidence=items)["overall"], "PASS")
        self.assertEqual(verdict(requirements=[dict(row, evidence_ids=["E002"])], evidence=[proof(), proof("E002", execution_status="illustrative")])["overall"], "NEEDS_REVIEW")

    def test_unverified_never_passes(self):
        self.assertEqual(verdict(requirements=[req(), req("R002", "UNVERIFIED", [])])["overall"], "NEEDS_REVIEW")
        self.assertEqual(verdict(requirements=[])["overall"], "NEEDS_REVIEW")
        self.assertEqual(verdict(requirements=[dict(req(), mandatory=False)])["overall"], "NEEDS_REVIEW")

    def test_not_applicable_needs_a_reason(self):
        self.assertEqual(verdict(requirements=[req(), req("R002", "NOT_APPLICABLE", [])])["overall"], "NEEDS_REVIEW")
        self.assertEqual(verdict(requirements=[req(), dict(req("R002", "NOT_APPLICABLE", []), notes="No API here")])["overall"], "PASS")
        self.assertEqual(verdict(requirements=[dict(req(status="NOT_APPLICABLE"), notes="why")])["overall"], "NEEDS_REVIEW")

    def test_regressions(self):
        """Scenario 13."""
        reg = finding("REG-001", category="regression", severity="MEDIUM")
        self.assertEqual(verdict(findings=[reg])["overall"], "FAIL")
        self.assertEqual(verdict(findings=[dict(reg, severity="LOW")])["overall"], "NEEDS_REVIEW")
        self.assertEqual(verdict(findings=[dict(reg, state="potential")])["overall"], "NEEDS_REVIEW")
        self.assertEqual(verdict(findings=[dict(reg, state="pre_existing", severity="CRITICAL")])["overall"], "PASS")
        approved = dict(reg, resolution={"status": "approved", "source": "user"})
        self.assertEqual(verdict(findings=[approved])["overall"], "FAIL", "a regression cannot be waived")

    def test_unsupported_confirmation_becomes_potential(self):
        result = verdict(findings=[finding(files=[], severity="CRITICAL")])
        self.assertEqual(result["overall"], "NEEDS_REVIEW")
        self.assertEqual(result["model"]["findings"][0]["state"], "potential")

    def classed(self, policy, reason="The request does not cover it and nothing calls it so", **extra):
        extra = dict({"severity": "MEDIUM", "evidence_ids": ["E001"]}, **extra)
        return finding(extra.pop("fid", "FUN-001"), policy_class=policy, policy_reason=reason, **extra)

    def test_blocking_classes_hold_at_any_severity(self):
        for policy in ("EXPLICIT_REQUIREMENT", "NECESSARY_IMPLICIT_REQUIREMENT", "VERIFIED_REGRESSION", "MATERIAL_RISK", "MATERIAL_AMBIGUITY"):
            for severity in ("MEDIUM", "LOW", "INFO"):
                for state in ("confirmed", "potential"):
                    with self.subTest((policy, severity, state)):
                        self.assertNotEqual(verdict(findings=[self.classed(policy, severity=severity, state=state)])["overall"], "PASS")
        self.assertEqual(verdict(findings=[self.classed("VERIFIED_REGRESSION")])["overall"], "FAIL")
        self.assertEqual(verdict(findings=[self.classed("MATERIAL_RISK", severity="HIGH")])["overall"], "FAIL")
        self.assertEqual(verdict(findings=[self.classed("EXPLICIT_REQUIREMENT", state="pre_existing")])["overall"], "PASS")

    def test_advisory_classes_are_listed_but_do_not_hold(self):
        for policy in ("OUT_OF_SCOPE_EDGE_CASE", "OPTIONAL_IMPROVEMENT"):
            for extra in ({}, {"severity": "LOW", "evidence_ids": []}, {"severity": "LOW", "category": "regression"}):
                with self.subTest((policy, extra)):
                    item = self.classed(policy, **extra)
                    result = verdict(findings=[item])
                    self.assertEqual((result["overall"], result["counts"]["regressions_confirmed"]), ("PASS", 0))
                    self.assertTrue(any(item["title"] in line for line in view.build(dict(result["model"], verdict=result))["advisories"]))

    def test_an_advisory_class_must_be_shown(self):
        edge = "OUT_OF_SCOPE_EDGE_CASE"
        inspected = proof("E002", execution_status="inspected", outcome="not_applicable")
        missed = proof("E003", outcome="mismatched")
        cases = {"no reason": self.classed(edge, " "), "no evidence": self.classed(edge, evidence_ids=[]), "missed": self.classed(edge, evidence_ids=["E001", "E003"]),
                 "high": self.classed(edge, severity="HIGH"), "critical": self.classed(edge, severity="CRITICAL", state="potential"),
                 "security": self.classed(edge, category="security"), "regression": self.classed(edge, category="regression"),
                 "regression only read": self.classed(edge, category="regression", severity="LOW", evidence_ids=["E002"])}
        for name, item in cases.items():
            with self.subTest(name):
                result = verdict(findings=[item], evidence=[proof(), inspected, missed])
                self.assertNotEqual(result["overall"], "PASS")
                self.assertTrue(result["model"]["findings"][0]["policy_refused"])
        self.assertEqual(verdict(findings=[self.classed(edge, evidence_ids=["E002"])], evidence=[proof(), inspected])["overall"], "PASS")

    def test_an_advisory_lifts_no_other_rule(self):
        note = self.classed("OPTIONAL_IMPROVEMENT")
        check = model()["checks"][0]
        for extra in ({"requirements": [req(status="PARTIAL")]}, {"checks": [dict(check, status="failed")]}, {"ambiguities": [{"text": "Which?", "material": True}]},
                      {"findings": [note, finding("FUN-002", severity="MEDIUM")]},
                      {"findings": [dict(note, category="scope", classification=["OPTIONAL"])]}):
            with self.subTest(extra):
                self.assertNotEqual(verdict(**dict({"findings": [note]}, **extra))["overall"], "PASS")

    def test_questions_about_advisories_do_not_hold(self):
        note, risk = self.classed("OUT_OF_SCOPE_EDGE_CASE"), self.classed("MATERIAL_RISK", fid="FUN-002")
        ask = lambda *ids: [{"question": "Reject it?", "resolved": False, "finding_ids": list(ids)}]
        self.assertEqual(verdict(findings=[note], decisions=ask("FUN-001"))["overall"], "PASS")
        for ids in ((), ("FUN-009",), ("FUN-001", "FUN-002")):
            self.assertIn("open_decision", rules(verdict(findings=[note, risk], decisions=ask(*ids))), ids)
        self.assertIn("open_decision", rules(verdict(findings=[dict(note, evidence_ids=[])], decisions=ask("FUN-001"))))

    def test_scope(self):
        """Scenarios 4, 5, 6, 16: unrequested, unrelated, destructive and unauthorized changes."""
        extra = finding("SCO-001", category="scope", severity="LOW", classification=["OPTIONAL"])
        self.assertEqual(verdict(findings=[extra])["overall"], "NEEDS_REVIEW")
        self.assertEqual(verdict(findings=[dict(extra, classification=["UNRELATED"], severity="MEDIUM")])["overall"], "NEEDS_REVIEW")
        removed = dict(extra, classification=["DESTRUCTIVE"], severity="HIGH")
        self.assertEqual(verdict(findings=[removed])["overall"], "FAIL")
        approved = dict(removed, resolution={"status": "approved", "source": "user: ok"})
        self.assertEqual(verdict(findings=[approved])["overall"], "PASS")
        self.assertEqual(verdict(findings=[dict(removed, resolution={"status": "rejected", "source": "user: no"})])["overall"], "FAIL")

    def test_changed_files_must_be_classified(self):
        data = model()
        entry = data["changes"]["repositories"][0]["files"][0]
        del entry["classification"]
        self.assertIn("unclassified_change", rules(compute(copy.deepcopy(data))))
        entry["attribution"] = "pre_existing"
        self.assertEqual(compute(copy.deepcopy(data))["overall"], "PASS")
        entry.update(attribution="since_baseline", classification=["UNRELATED"])
        self.assertIn("unrequested_change", rules(compute(copy.deepcopy(data))))
        data["findings"] = [finding("SCO-001", category="scope", severity="LOW", classification=["UNRELATED"], files=["a.py:10-12"],
                                    resolution={"status": "approved", "source": "user"})]
        self.assertEqual(compute(copy.deepcopy(data))["overall"], "PASS")

    def test_checks(self):
        """Scenario 14."""
        check = model()["checks"][0]
        self.assertEqual(verdict(checks=[dict(check, status="failed")])["overall"], "FAIL")
        self.assertEqual(verdict(checks=[dict(check, status="failed", pre_existing_failure=True)])["overall"], "PASS")
        self.assertEqual(verdict(checks=[dict(check, status="failed", required=False)])["overall"], "NEEDS_REVIEW")
        self.assertEqual(verdict(checks=[dict(check, status="not_run", required=False)])["overall"], "PASS")
        for status in ("error", "skipped", "not_run"):
            self.assertEqual(verdict(checks=[dict(check, status=status)])["overall"], "NEEDS_REVIEW")
        self.assertIn("check_unsupported", rules(verdict(checks=[dict(check, evidence_ids=[])])))

    def test_incomplete_or_stale_reviews(self):
        process = model()["process"]
        self.assertIn("incomplete_review", rules(verdict(process=dict(process, reviewed=["requirements", "scope", "functional"]))))
        self.assertEqual(verdict(mode="quick", process=dict(process, reviewed=["requirements", "scope", "functional"]))["overall"], "PASS")
        self.assertIn("stale_review", rules(verdict(process=dict(process, workspace_changed=True))))
        self.assertIn("targeted_scope", rules(verdict(mode="targeted", process=dict(process, reviewed=["scope"]))))

    def test_other_review_items(self):
        for extra, rule in ((dict(assumptions=[{"text": "UTC", "made_by": "implementer", "needs_confirmation": True}]), "assumption"),
                            (dict(ambiguities=[{"text": "Which?", "material": True}]), "ambiguity"),
                            (dict(conflicts=[{"requirement_id": "R001", "statuses": ["FAIL", "PASS"]}]), "reviewer_conflict"),
                            (dict(evidence=[proof(), proof("E002", integrity="failed")]), "evidence_integrity")):
            result = verdict(**extra)
            self.assertEqual((result["overall"], rules(result)), ("NEEDS_REVIEW", {rule}))

    def test_duplicates_count_once(self):
        twin = dict(finding("REQ-001", category="requirement"), duplicate_of="FUN-001")
        result = verdict(findings=[finding(), twin])
        self.assertEqual(len(result["reasons"]), 1)

    def test_contradicting_evidence_is_not_ignored(self):
        result = verdict(evidence=[proof(), proof("E002", outcome="mismatched")], requirements=[req(evidence=("E001", "E002"))])
        self.assertEqual((result["overall"], [r["rule"] for r in result["reasons"]]), ("NEEDS_REVIEW", ["contradicting_evidence"]))

    def test_same_path_in_two_repositories(self):
        def files(**one):
            return {"repositories": [{"root": "/w/one", "files": [dict({"path": "package.json", "attribution": "since_baseline"}, **one)]},
                                     {"root": "/w/two", "files": [{"path": "package.json", "attribution": "since_baseline"}]}]}
        labels = file_labels(files()["repositories"])
        self.assertEqual(labels["/w/two", "package.json"], ["/w/two/package.json", "two/package.json"])
        result = verdict(changes=files(classification=["REQUESTED"]))
        self.assertEqual([r["refs"] for r in result["reasons"]], [["two/package.json"]])

    def test_merging_cannot_hide_a_regression(self):
        kept = finding("SCO-001", category="scope", severity="LOW", classification=["OPTIONAL"], resolution={"status": "approved", "source": "user"})
        result = verdict(findings=[kept, dict(finding("REG-001", category="regression"), duplicate_of="SCO-001")])
        self.assertEqual((result["overall"], result["counts"]["regressions_confirmed"]), ("FAIL", 1))


if __name__ == "__main__":
    unittest.main()
