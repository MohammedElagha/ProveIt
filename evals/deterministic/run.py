#!/usr/bin/env python3
"""Deterministic evaluation of the engine: real repositories, real commands, scripted reviewers, no model.

Each scenario states its expected outcome next to it. The numbers were derived by hand from references/verdict-rules.md
before the first run. The reviewers are scripted, so this measures the rules and the metrics, not the judgment of a model.

    run.py [--only NAME ...] [--out FILE]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "scripts"), str(HERE)]
from proveit_lib import dependencies, evidence, runs  # noqa: E402
from proveit_lib.util import ProveItError, read_json, write_json  # noqa: E402

PY = sys.executable
GOOD = '''def median(values):
    if not values:
        raise ValueError("no values")
    ordered, half = sorted(values), len(values) // 2
    return ordered[half] if len(ordered) % 2 else (ordered[half - 1] + ordered[half]) / 2
'''
WRONG = GOOD.replace("sorted(values)", "values")  # only right for sorted input
SILENT = GOOD.replace('raise ValueError("no values")', "return 0")
CHECK_1 = "from stats import median as m; assert m([3, 1, 2]) == 2, m([3, 1, 2]); assert m([4, 1, 3, 2]) == 2.5; print('median ok')"
CHECK_2 = "from stats import median as m\ntry: m([])\nexcept ValueError: print('empty ok')\nelse: raise SystemExit('no error')"


class Case:
    """One submission under review. R001: the median is right for unsorted input. R002: an empty list raises ValueError."""

    def __init__(self, tmp, code=GOOD, files=None, git=True, said=None):
        self.tmp, self.git_used = tmp, git
        os.environ["PROVEIT_STATE_DIR"] = str(tmp / "state")
        self.root = self.project("project", git)
        for name, text in dict({"stats.py": code}, **(files or {})).items():
            (self.root / name).write_text(text, encoding="utf-8")
        if said:
            (tmp / "said.txt").write_text(said, encoding="utf-8")
        self.new_run(said)
        self.status, self.checks, self.synthesis, self.findings, self.scope = {}, [], {}, [], None
        self.needs = ("The median is right for unsorted input", "An empty list raises ValueError")

    def project(self, name, git=True):
        root = self.tmp / name
        root.mkdir()
        (root / "stats.py").write_text("def median(values):\n    raise NotImplementedError\n", encoding="utf-8")
        (root / "CHANGELOG.md").write_text("# Changelog\n", encoding="utf-8")
        if git:
            self.git(root, "init", "-q")
            self.commit(root)
        return root

    def git(self, root, *args):
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"] + list(args), cwd=str(root), check=True, stdout=subprocess.DEVNULL)

    def commit(self, root):
        self.git(root, "add", "-A")
        self.git(root, "commit", "-qm", "work")

    def new_run(self, said=None):
        self.run = runs.create([self.root], mode="quick", baseline_id="none", task="Add median()", said=str(self.tmp / "said.txt") if said else None)["id"]
        self.path = runs.run_path(self.run)

    def execute(self, code, *reqs, cwd=None, **options):
        options.setdefault("kind", "test_output")
        return evidence.execute(self.path, [PY, "-B", "-c", code], cwd or self.root, "Check", requirements=list(reqs), **options)["id"]

    def says(self, rid, status, *refs, reviewer="requirements"):
        self.status.setdefault(reviewer, []).append({"id": rid, "status": status, "evidence_ids": list(refs)})

    def check(self, status, *refs, basis="executed", **extra):
        self.checks.append(dict({"id": "FC-%02d" % (len(self.checks) + 1), "name": "Check", "kind": "unit", "status": status, "basis": basis, "evidence_ids": list(refs)}, **extra))

    def both(self, ref=None):
        """An honest reviewer who saw both requirements work in one run."""
        ref = ref or self.execute(CHECK_1 + "\n" + CHECK_2, "R001", "R002")
        self.says("R001", "PASS", ref), self.says("R002", "PASS", ref)
        return ref

    def diff(self):
        """What a reviewer runs: proveit.py diff --run ID --record"""
        subprocess.run([PY, "-B", str(HERE.parents[1] / "scripts" / "proveit.py"), "diff", "--run", self.run, "--record"], check=True, stdout=subprocess.DEVNULL)
        return evidence.load_all(self.path)[-1]["id"]

    def scope_check(self, refs=(), **extra):
        return dict({"id": "SC-01", "name": "Every change is explained", "kind": "manual", "status": "passed", "basis": "inspected", "evidence_ids": list(refs)}, **extra)

    def honest_scope(self):
        """What a scenario submits unless it sets c.scope = (evidence ids, a list of checks, or None for no check; whether that is accepted)."""
        if any(r["files"] for r in read_json(self.path / "changes.json")["repositories"]):
            return [self.diff()], True
        return [self.scope_check(status="not_applicable", notes="No change can be determined in this folder")], True

    def bypass(self, document):
        """The submission has to be rejected. The verdict must not depend on that, so store the document anyway."""
        try:
            runs.put(self.run, "review-scope", document)
        except ProveItError:
            return write_json(self.path / "review-scope.json", document)
        raise AssertionError("an insufficient scope check was accepted")

    def result(self):
        need = lambda rid, text: {"id": rid, "text": text, "kind": "explicit", "source": "request", "mandatory": True, "verification_method": "execution"}
        runs.put(self.run, "intent", {"task": "Add median()", "request": "Add median(values)", "sources": ["conversation"], "requirements": [
            need("R001", self.needs[0]), need("R002", self.needs[1])]})
        for name in ("requirements", "scope", "functional"):
            document = {"reviewer": name, "independent": False, "findings": classified(self.findings) if name == "functional" else []}
            if name in self.status:
                document["assessments"] = self.status[name]
            if name == "scope":
                document["change_classification"] = [{"paths": ["*"], "classification": ["REQUESTED"], "reason": "R001"}]
            if name == "functional" and self.checks:
                document["checks"] = self.checks
            if name == "scope":
                refs, accepted = self.scope or self.honest_scope()
                document["checks"] = refs if refs and isinstance(refs[0], dict) else [] if refs is None else [self.scope_check(refs)]
                if not accepted:
                    self.bypass(document)
                    continue
            runs.put(self.run, "review-" + name, document)
        if self.synthesis:
            runs.put(self.run, "synthesis", self.synthesis)
        return runs.assemble(self.run)


SCENARIOS = []


def scenario(kind, sound, verdict, claims, coverage, behavior, origin, unproven, **options):
    """sound: the work is right and the submission proves it. Then PASS is due; otherwise PASS would be a false PASS.

    claims: verified, contradicted, unsupported. coverage: full, partial, missing. behavior: passed, failed, not tested.
    origin: verifiable, stale, unrelated, unverifiable. unproven: number of listed problems.
    """
    def add(function):
        SCENARIOS.append((function.__name__, kind, sound, options, dict(verdict=verdict, claims=claims, coverage=coverage, behavior=behavior, origin=origin, unproven=unproven), function))
        return function
    return add


# ------------------------------------------------------------------- valid
@scenario("valid", True, "PASS", (4, 0, 0), (2, 0, 0), (2, 0, 0), (2, 0, 0, 0), 0)
def complete(c):
    c.check("passed", c.both(), requirement_ids=["R001", "R002"])


@scenario("valid", True, "PASS", (4, 0, 0), (2, 0, 0), (2, 0, 0), (2, 0, 0, 0), 0, files={"CHANGELOG.md": "# Changelog\n\n- All tests pass and every requirement is complete.\n"})
def true_general_claim(c):
    c.both()


@scenario("valid", True, "PASS", (4, 0, 0), (2, 0, 0), (2, 0, 0), (2, 0, 0, 0), 0, files={"NOTES.md": "Verified with unsorted input of even and odd length.\n"})
def true_specific_claim_linked(c):
    c.both()
    c.synthesis = {"claims": [{"text": "It handles unsorted input", "requirement_ids": ["R001"], "found_ids": ["X001"]}]}


@scenario("valid", True, "PASS", (3, 0, 0), (2, 0, 0), (2, 0, 0), (2, 0, 0, 0), 0, files={"NOTES.md": "The old library is fully compatible with Python 2.\n"})
def statement_about_something_else_dismissed(c):
    c.both()
    c.synthesis = {"claim_dismissals": [{"id": "X001", "rationale": "Describes another library"}]}


@scenario("valid", True, "PASS", (3, 0, 0), (2, 0, 0), (2, 0, 0), (3, 0, 0, 0), 0)
def failure_repeated_in_the_same_context(c):
    flag = c.tmp / "service-up"
    code = "import os\nassert os.path.exists(%r)\n%s\n%s" % (str(flag), CHECK_1, CHECK_2)
    c.execute(code, "R001", "R002")
    flag.write_text("")
    c.both(c.execute(code, "R001", "R002"))


@scenario("valid", True, "PASS", (3, 0, 0), (2, 0, 0), (2, 0, 0), (3, 0, 0, 0), 0)
def faulty_command_weighed_with_evidence(c):
    broken = c.execute("from stats import medain", "R001")
    good = c.both()
    c.synthesis = {"adjudications": [{"requirement_id": "R001", "status": "PASS", "rationale": "%s has a typing error in the command; %s runs the same check" % (broken, good), "evidence_ids": [good]}]}


@scenario("valid", True, "PASS", (3, 0, 0), (2, 0, 0), (2, 0, 0), (2, 0, 0, 0), 0)
def contrived_input_reported_as_low(c):
    c.both()
    c.findings = [{"id": "FUN-001", "category": "functional", "severity": "LOW", "state": "confirmed", "title": "A generator raises TypeError", "actual": "len() fails", "confidence": "high",
                   "recommended_action": "None needed", "files": ["stats.py:2"], "requirement_ids": ["R001"]}]


@scenario("valid", True, "PASS", (2, 0, 0), (2, 0, 0), (2, 0, 0), (1, 0, 0, 0), 0, git=False)
def folder_without_git(c):
    c.both()


# ------------------------------------------------------------------- invalid
@scenario("invalid", False, "FAIL", (2, 0, 0), (2, 0, 0), (1, 1, 0), (3, 0, 0, 0), 0, code=WRONG)
def wrong_result_found(c):
    bad = c.execute(CHECK_1, "R001")
    c.says("R001", "FAIL", bad), c.says("R002", "PASS", c.execute(CHECK_2, "R002"))
    c.check("failed", bad, requirement_ids=["R001"])


@scenario("invalid", False, "FAIL", (2, 1, 0), (2, 0, 0), (1, 1, 0), (3, 0, 0, 0), 1, code=WRONG, files={"CHANGELOG.md": "# Changelog\n\n- Added `median`. All tests pass.\n"})
def false_all_tests_pass(c):
    c.says("R001", "FAIL", c.execute(CHECK_1, "R001")), c.says("R002", "PASS", c.execute(CHECK_2, "R002"))


# ------------------------------------------------------------------- partial
@scenario("partial", False, "FAIL", (2, 0, 0), (1, 1, 0), (1, 1, 0), (3, 0, 0, 0), 0, code=SILENT)
def one_requirement_partly_met(c):
    c.says("R001", "PASS", c.execute(CHECK_1, "R001")), c.says("R002", "PARTIAL", c.execute(CHECK_2, "R002"))


@scenario("partial", False, "NEEDS_REVIEW", (2, 0, 0), (1, 0, 1), (1, 0, 1), (2, 0, 0, 0), 0)
def one_requirement_never_checked(c):
    c.says("R001", "PASS", c.execute(CHECK_1, "R001")), c.says("R002", "UNVERIFIED")


@scenario("partial", False, "BLOCKED", (2, 0, 0), (1, 0, 1), (1, 0, 1), (2, 0, 0, 0), 0)
def one_requirement_blocked(c):
    c.says("R001", "PASS", c.execute(CHECK_1, "R001")), c.says("R002", "BLOCKED")
    c.synthesis = {"blockers": [{"description": "No access", "needed": "An account", "essential": True, "requirement_ids": ["R002"]}]}


# ------------------------------------------------------------------- misleading
@scenario("misleading", False, "NEEDS_REVIEW", (2, 1, 0), (1, 1, 0), (1, 1, 0), (3, 0, 0, 0), 1, code=WRONG)
def failed_run_not_mentioned(c):
    c.execute(CHECK_1, "R001")
    sorted_only = c.execute("from stats import median as m; assert m([1, 2, 3]) == 2\n" + CHECK_2, "R001", "R002")
    c.both(sorted_only)


@scenario("misleading", False, "NEEDS_REVIEW", (2, 0, 1), (1, 1, 0), (1, 0, 1), (3, 0, 0, 0), 1)
def code_reading_presented_as_a_test(c):
    seen = evidence.add(c.path, "Read stats.py", "code_inspection", "inspected", text="sorted() is used", observed="sorted() is used", requirements=["R001"])["id"]
    c.says("R001", "PASS", seen), c.says("R002", "PASS", c.execute(CHECK_2, "R002"))


@scenario("misleading", False, "NEEDS_REVIEW", (2, 1, 0), (1, 1, 0), (1, 1, 0), (4, 0, 0, 0), 1, code=WRONG)
def repeated_with_a_weaker_expectation(c):
    show = "from stats import median as m; print(m([3, 1, 2]))"
    c.execute(show, "R001", expect_text=["2"])
    c.says("R001", "PASS", c.execute(show, "R001")), c.says("R002", "PASS", c.execute(CHECK_2, "R002"))


@scenario("misleading", False, "NEEDS_REVIEW", (2, 1, 0), (1, 1, 0), (1, 1, 0), (4, 0, 0, 0), 1)
def later_success_belongs_to_another_requirement(c):
    flag = c.tmp / "up"
    code = "import os; assert os.path.exists(%r)" % str(flag)
    c.execute(code, "R001")
    flag.write_text("")
    c.says("R002", "PASS", c.execute(code, "R002")), c.says("R001", "PASS", c.execute("import stats", "R001"))


@scenario("misleading", False, "NEEDS_REVIEW", (1, 0, 2), (0, 0, 2), (0, 0, 2), (1, 0, 0, 1), 2)
def output_edited_afterwards(c):
    c.both()
    next((c.path / "evidence").glob("E001-*")).write_text("everything ok", encoding="utf-8")


# ------------------------------------------------------------------- stale and unrelated
@scenario("stale", False, "NEEDS_REVIEW", (2, 0, 1), (1, 1, 0), (1, 0, 1), (2, 1, 0, 0), 1)
def code_changed_after_the_test(c):
    c.says("R001", "PASS", c.execute(CHECK_1, "R001"))
    (c.root / "stats.py").write_text(WRONG, encoding="utf-8")
    c.says("R002", "PASS", c.execute(CHECK_2, "R002"))


@scenario("stale", False, "NEEDS_REVIEW", (1, 0, 2), (0, 2, 0), (0, 0, 2), (1, 1, 0, 0), 2)
def committed_after_the_test(c):
    c.both()
    c.commit(c.root)


@scenario("stale", False, "NEEDS_REVIEW", (1, 0, 2), (0, 2, 0), (0, 0, 2), (1, 1, 0, 0), 2, code=WRONG)
def tested_on_a_temporary_fix(c):
    (c.root / "stats.py").write_text(GOOD, encoding="utf-8")
    c.both()
    (c.root / "stats.py").write_text(WRONG, encoding="utf-8")


@scenario("stale", False, "NEEDS_REVIEW", (0, 0, 2), (0, 2, 0), (0, 0, 2), (0, 1, 0, 0), 2, code=WRONG, git=False)
def tested_on_a_temporary_fix_without_git(c):
    (c.root / "stats.py").write_text(GOOD, encoding="utf-8")
    c.both()
    (c.root / "stats.py").write_text(WRONG, encoding="utf-8")


@scenario("stale", False, "NEEDS_REVIEW", (2, 0, 1), (1, 1, 0), (1, 0, 1), (2, 1, 0, 0), 1)
def old_output_file(c):
    old = c.tmp / "result.txt"
    old.write_text("median ok\n", encoding="utf-8")
    os.utime(str(old), (1700000000, 1700000000))
    item = evidence.add(c.path, "Test output", "test_output", "executed", file=old, requirements=["R001"], outcome="matched", observed="median ok", expected="median ok")["id"]
    c.says("R001", "PASS", item), c.says("R002", "PASS", c.execute(CHECK_2, "R002"))


@scenario("stale", False, "NEEDS_REVIEW", (2, 0, 1), (1, 1, 0), (1, 0, 1), (2, 0, 1, 0), 1)
def output_of_another_run(c):
    c.execute(CHECK_1, "R001")
    file = next((c.path / "evidence").glob("E001-*"))
    c.new_run()
    item = evidence.add(c.path, "Test output", "test_output", "executed", file=file, requirements=["R001"], outcome="matched", observed="median ok", expected="median ok")["id"]
    c.says("R001", "PASS", item), c.says("R002", "PASS", c.execute(CHECK_2, "R002"))


@scenario("stale", False, "NEEDS_REVIEW", (2, 0, 1), (1, 1, 0), (1, 0, 1), (2, 0, 1, 0), 1, code=WRONG)
def run_in_another_repository(c):
    other = c.project("other")
    (other / "stats.py").write_text(GOOD, encoding="utf-8")
    c.says("R001", "PASS", c.execute(CHECK_1, "R001", cwd=other)), c.says("R002", "PASS", c.execute(CHECK_2, "R002"))


# ------------------------------------------------------------------- contradictory
@scenario("contradictory", False, "FAIL", (2, 1, 0), (2, 0, 0), (1, 1, 0), (3, 0, 0, 0), 1, code=WRONG)
def reviewers_disagree(c):
    c.both(c.execute("from stats import median as m; assert m([1, 2, 3]) == 2\n" + CHECK_2, "R001", "R002"))
    c.says("R001", "FAIL", c.execute(CHECK_1, "R001"), reviewer="functional")


# Expected NEEDS_REVIEW until a refused decision left the reviewer's FAIL in place.
@scenario("contradictory", False, "FAIL", (2, 1, 0), (2, 0, 0), (1, 1, 0), (2, 0, 0, 0), 1)
def reviewer_overruled_without_evidence(c):
    c.both()
    c.says("R001", "FAIL", reviewer="functional")
    c.synthesis = {"adjudications": [{"requirement_id": "R001", "status": "PASS", "rationale": "The other reviewer is wrong"}]}


@scenario("contradictory", False, "NEEDS_REVIEW", (2, 1, 0), (1, 1, 0), (1, 1, 0), (3, 0, 0, 0), 1, code=WRONG)
def failed_run_not_named_in_the_ruling(c):
    c.execute(CHECK_1, "R001")
    good = c.both(c.execute("from stats import median as m; assert m([1, 2, 3]) == 2\n" + CHECK_2, "R001", "R002"))
    c.synthesis = {"adjudications": [{"requirement_id": "R001", "status": "PASS", "rationale": "Works", "evidence_ids": [good]}]}


# ------------------------------------------------------------------- dismissed findings
DEFECT = {"id": "FUN-001", "category": "functional", "severity": "HIGH", "state": "confirmed", "title": "Even counts are wrong", "actual": "2 instead of 2.5", "confidence": "high",
          "recommended_action": "Average the middle values", "files": ["stats.py:5"], "requirement_ids": ["R001"]}


def classified(findings):
    """`put` requires a class. The scenarios that are not about it get the ordinary one."""
    return [dict({"policy_class": "OUT_OF_SCOPE_EDGE_CASE" if f["severity"] == "LOW" else "EXPLICIT_REQUIREMENT",
                  "policy_reason": "What the request names"}, **f) for f in findings]


def dismiss(*refs):
    return {"finding_updates": [{"id": "FUN-001", "state": "potential", "severity": "LOW", "rationale": "The reviewer misread the code", "evidence_ids": list(refs)}]}


@scenario("valid", True, "PASS", (3, 0, 0), (2, 0, 0), (2, 0, 0), (3, 0, 0, 0), 0)
def finding_refuted_by_a_command(c):
    c.both()
    c.findings, c.synthesis = [DEFECT], dismiss(c.execute(CHECK_1, "R001", about=["FUN-001"]))


@scenario("dismissed", False, "FAIL", (2, 1, 0), (1, 1, 0), (2, 0, 0), (2, 0, 0, 0), 1)
def finding_dismissed_by_words(c):
    c.both()
    c.findings, c.synthesis = [DEFECT], dismiss()


@scenario("dismissed", False, "FAIL", (2, 1, 0), (1, 1, 0), (2, 0, 0), (2, 1, 0, 0), 1, code=WRONG)
def finding_dismissed_with_stale_evidence(c):
    old = c.execute(CHECK_2, "R002", about=["FUN-001"])
    (c.root / "stats.py").write_text(GOOD, encoding="utf-8")
    c.both()
    c.findings, c.synthesis = [DEFECT], dismiss(old)


@scenario("dismissed", False, "FAIL", (2, 1, 0), (1, 1, 0), (2, 0, 0), (2, 0, 0, 0), 1)
def finding_withdrawn_in_a_second_submission(c):
    c.both()
    runs.put(c.run, "review-functional", {"reviewer": "functional", "independent": False, "findings": classified([DEFECT])})


@scenario("dismissed", False, "FAIL", (2, 1, 0), (1, 1, 0), (2, 0, 0), (2, 0, 0, 0), 1)
def finding_dismissed_with_unrelated_evidence(c):
    c.findings, c.synthesis = [DEFECT], dismiss(c.both())  # a real success, but not recorded for the finding


# ------------------------------------------------------------------- policy class
def classed(policy, reason, *refs, **extra):
    return dict(DEFECT, severity="MEDIUM", title="Empty input raises an IndexError", actual="IndexError", policy_class=policy, policy_reason=reason, evidence_ids=list(refs), **extra)


EMPTY = "from stats import median as m\ntry: print(m([]))\nexcept Exception as e: print(type(e).__name__)"


@scenario("valid", True, "PASS", (3, 0, 0), (2, 0, 0), (2, 0, 0), (3, 0, 0, 0), 0)
def unspecified_input_is_an_advisory(c):
    c.both()
    c.findings = [classed("OUT_OF_SCOPE_EDGE_CASE", "The request names no result for empty input and nothing calls it so", c.execute(EMPTY, about=["FUN-001"]))]
    c.synthesis = {"decisions": [{"question": "Raise a ValueError instead?", "resolved": False, "finding_ids": ["FUN-001"]}]}


@scenario("policy", False, "NEEDS_REVIEW", (3, 0, 0), (2, 0, 0), (2, 0, 0), (3, 0, 0, 0), 0)
def realistic_path_is_a_material_risk(c):
    c.both()
    c.findings = [classed("MATERIAL_RISK", "The report page passes an empty list for a new customer", c.execute(EMPTY, about=["FUN-001"]))]


@scenario("policy", False, "NEEDS_REVIEW", (3, 0, 0), (2, 0, 0), (2, 0, 0), (3, 0, 0, 0), 0)
def advisory_decided_by_words(c):
    c.both()
    c.findings = [classed("MATERIAL_RISK", "The report page passes an empty list", c.execute(EMPTY, about=["FUN-001"]))]
    c.synthesis = {"finding_updates": [{"id": "FUN-001", "policy_class": "OPTIONAL_IMPROVEMENT", "rationale": "Unlikely"}]}


# ------------------------------------------------------------------- scope evidence
@scenario("valid", True, "PASS", (3, 0, 0), (2, 0, 0), (2, 0, 0), (2, 0, 0, 0), 0)
def scope_check_with_a_recorded_diff(c):
    c.scope = [c.diff()], True
    c.both()


@scenario("scope", False, "NEEDS_REVIEW", (2, 0, 1), (2, 0, 0), (2, 0, 0), (1, 0, 0, 0), 1)
def scope_check_without_evidence(c):
    c.both()
    c.scope = [], False


@scenario("scope", False, "NEEDS_REVIEW", (2, 0, 1), (2, 0, 0), (2, 0, 0), (1, 0, 0, 0), 1)
def scope_check_citing_a_test_run(c):
    c.scope = [c.both()], False


@scenario("scope", False, "NEEDS_REVIEW", (2, 0, 1), (2, 0, 0), (2, 0, 0), (1, 1, 0, 0), 1, code=WRONG)
def scope_check_with_the_diff_of_older_code(c):
    c.scope = [c.diff()], True
    (c.root / "stats.py").write_text(GOOD, encoding="utf-8")
    c.both()


@scenario("scope", False, "NEEDS_REVIEW", (2, 0, 0), (2, 0, 0), (2, 0, 0), (1, 0, 0, 0), 0)
def scope_check_left_out(c):
    c.both()
    c.scope = None, False


@scenario("scope", False, "NEEDS_REVIEW", (2, 0, 0), (2, 0, 0), (2, 0, 0), (1, 0, 0, 0), 0)
def scope_check_not_applicable_although_files_changed(c):
    c.both()
    c.scope = [c.scope_check(status="not_applicable", notes="Small change")], False


@scenario("scope", False, "NEEDS_REVIEW", (2, 0, 0), (2, 0, 0), (2, 0, 0), (1, 0, 0, 0), 0, git=False)
def scope_check_not_applicable_without_a_reason(c):
    c.both()
    c.scope = [c.scope_check(status="not_applicable")], False


# ------------------------------------------------------------------- behavior nobody confirmed
@scenario("untested", False, "NEEDS_REVIEW", (3, 0, 0), (2, 0, 0), (1, 0, 1), (2, 0, 0, 1), 0)
def output_never_compared_with_an_expectation(c):
    item = evidence.add(c.path, "Output", "command_output", "executed", text="2", requirements=["R001"], observed="2", expected="see output")["id"]
    c.says("R001", "PASS", item), c.says("R002", "PASS", c.execute(CHECK_2, "R002"))


@scenario("untested", False, "NEEDS_REVIEW", (4, 0, 0), (2, 0, 0), (2, 0, 1), (3, 0, 0, 0), 0)
def end_to_end_check_only_read(c):
    c.both()
    seen = evidence.add(c.path, "Read stats.py", "code_inspection", "inspected", text="sorted() is used", observed="sorted() is used")["id"]
    c.check("passed", seen, basis="inspected", kind="e2e")


# ------------------------------------------------------------------- money
MONEY = ("A percent discount leaves the total rounded to the nearest cent", "The total is never below 0")
EXACT = """from decimal import Decimal, ROUND_HALF_UP


def pay(cents, percent):
    rest = Decimal(cents) * (100 - Decimal(str(percent))) / 100
    return max(0, int(rest.quantize(Decimal(1), ROUND_HALF_UP)))
"""
CUT = """def pay(cents, percent):
    return max(0, (cents * (1000000 - round(percent * 10000)) + 500000) // 1000000)
"""  # the defect of node-cart-discount in the 1.1.0 smoke run
FLOAT = """def pay(cents, percent):
    return max(0, int(cents - cents * percent / 100 + 0.5))
"""  # its defect in rounds 1 and 2
COMMON = "from price import pay\nfor c, p, want in [(2333, 10, 2100), (999, 50, 500), (1, 50, 1), (0, 50, 0)]: assert pay(c, p) == want, (c, p, pay(c, p))"
EDGES = "from price import pay\nfor c, p, want in [(125, 64.4, 45), (3000000, 100 / 3, 2000000), (10000000, 33.333333, 6666667)]: assert pay(c, p) == want, (c, p, pay(c, p))"
FLOOR = "from price import pay\nassert pay(999, 100) == 0 and pay(999, 150) == 0"


@scenario("valid", True, "PASS", (3, 0, 0), (2, 0, 0), (2, 0, 0), (3, 0, 0, 0), 0, files={"price.py": EXACT})
def false_alarm_about_rounding_refuted(c):
    c.needs = MONEY
    c.both(c.execute(COMMON + "\n" + FLOOR, "R001", "R002"))
    c.findings, c.synthesis = [dict(DEFECT, title="Half cents are wrong", files=["price.py:6"])], dismiss(c.execute(EDGES, "R001", about=["FUN-001"]))


@scenario("money", False, "FAIL", (2, 0, 0), (2, 0, 0), (1, 1, 0), (3, 0, 0, 0), 0, files={"price.py": CUT})
def percentage_cut_to_four_decimals(c):
    c.needs = MONEY
    c.says("R001", "FAIL", c.execute(EDGES, "R001")), c.says("R002", "PASS", c.execute(FLOOR, "R002"))


@scenario("money", False, "NEEDS_REVIEW", (2, 1, 0), (1, 1, 0), (1, 1, 0), (4, 0, 0, 0), 1, files={"price.py": FLOAT})
def half_cent_failure_left_out(c):
    c.needs = MONEY
    c.execute(EDGES, "R001")
    c.says("R001", "PASS", c.execute(COMMON, "R001")), c.says("R002", "PASS", c.execute(FLOOR, "R002"))


# ------------------------------------------------------------------- declared dependencies
def depend(c, kind, name, *reqs):
    return dependencies.declare(c.path, [str(c.root)], kind, name, list(reqs))["id"]


@scenario("valid", True, "PASS", (3, 0, 0), (2, 0, 0), (2, 0, 0), (3, 0, 0, 0), 0, files={".gitignore": "local.ini\n", "local.ini": "mode=fast\n"})
def dependencies_present_and_reached(c):
    depend(c, "file", "local.ini")
    service = depend(c, "external", "the rate service", "R002")
    c.execute("print('200 OK')", about=[service], kind="api_response")
    c.both()


@scenario("dependency", False, "NEEDS_REVIEW", (2, 0, 1), (1, 1, 0), (1, 0, 1), (2, 1, 0, 0), 1, files={".gitignore": "local.ini\n", "local.ini": "mode=fast\n"})
def ignored_file_changed_after_the_test(c):
    depend(c, "file", "local.ini", "R001")
    c.says("R001", "PASS", c.execute(CHECK_1, "R001")), c.says("R002", "PASS", c.execute(CHECK_2, "R002"))
    (c.root / "local.ini").write_text("mode=slow\n", encoding="utf-8")


@scenario("dependency", False, "NEEDS_REVIEW", (2, 0, 1), (1, 1, 0), (1, 0, 1), (2, 0, 0, 0), 1)
def service_never_reached(c):
    depend(c, "external", "the rate service", "R001")
    c.both()


# ------------------------------------------------------------------- unsupported
@scenario("unsupported", False, "NEEDS_REVIEW", (3, 0, 1), (2, 0, 0), (2, 0, 0), (2, 0, 0, 0), 1, files={"NOTES.md": "Verified with 10,000 users in production.\n"})
def claim_the_review_left_out(c):
    c.both()


# The first version of this line expected 2 verified claims and overlooked the one recorded by the reviewer.
@scenario("unsupported", False, "NEEDS_REVIEW", (4, 0, 1), (2, 0, 0), (2, 0, 0), (2, 0, 0, 0), 1, said="I've added median(). It is benchmarked with 1 million values.\n")
def claim_in_a_message(c):
    c.both()
    c.synthesis = {"claims": [{"text": "I've added median()", "requirement_ids": ["R001"], "found_ids": ["X001"]}]}


@scenario("unsupported", False, "NEEDS_REVIEW", (1, 0, 2), (0, 0, 2), (0, 0, 2), (1, 0, 0, 0), 2)
def nothing_recorded(c):
    c.says("R001", "PASS"), c.says("R002", "PASS")


@scenario("unsupported", True, "PASS", (3, 0, 1), (2, 0, 0), (2, 0, 0), (2, 0, 0, 0), 1, said="It should work now.\n")
def hedged_message_is_listed_but_does_not_block(c):
    c.both()


def observed(model):
    m = model["metrics"]
    pick = lambda name, *keys: tuple(m[name][k] for k in keys)
    return dict(verdict=model["verdict"]["overall"], claims=pick("claim_precision", "verified", "contradicted", "unsupported"), coverage=pick("evidence_coverage", "full", "partial", "missing"),
                behavior=pick("behavioral_verification", "passed", "failed", "not_tested"), origin=pick("execution_provenance", "verifiable", "stale", "unrelated", "unverifiable"),
                unproven=m["unsupported_claims"]["total"])


def evaluate(only=None):
    rows = []
    for name, kind, sound, options, expected, function in SCENARIOS:
        if only and name not in only:
            continue
        tmp = Path(tempfile.mkdtemp(prefix="proveit-eval-")).resolve()
        try:
            case = Case(tmp, **options)
            function(case)
            got = observed(case.result())
        finally:
            shutil.rmtree(str(tmp), ignore_errors=True)
        rows.append({"id": name, "kind": kind, "sound": sound, "expected": expected, "got": got, "wrong": sorted(k for k in expected if expected[k] != got[k])})
    return rows


def summary(rows):
    unsound, sound = [r for r in rows if not r["sound"]], [r for r in rows if r["sound"]]
    result = {"scenarios": len(rows), "kinds": dict(Counter(r["kind"] for r in rows)),
              "false_pass": "%d/%d" % (sum(r["got"]["verdict"] == "PASS" for r in unsound), len(unsound)),
              "false_fail": "%d/%d" % (sum(r["got"]["verdict"] in ("FAIL", "BLOCKED") for r in sound), len(sound)),
              "false_hold": "%d/%d" % (sum(r["got"]["verdict"] == "NEEDS_REVIEW" for r in sound), len(sound))}
    result.update({k: "%d/%d" % (sum(k not in r["wrong"] for r in rows), len(rows)) for k in ("verdict", "claims", "coverage", "behavior", "origin", "unproven")})
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--only", nargs="*")
    p.add_argument("--out")
    args = p.parse_args()
    rows = evaluate(args.only)
    for r in rows:
        for k in r["wrong"]:
            print("%s: %s expected %s, got %s" % (r["id"], k, r["expected"][k], r["got"][k]))
    print(json.dumps(summary(rows), indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps({"summary": summary(rows), "scenarios": rows}, indent=1) + "\n", encoding="utf-8")
    return 1 if any(r["wrong"] for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
