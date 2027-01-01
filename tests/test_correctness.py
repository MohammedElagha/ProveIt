"""Defects confirmed by the three real-model sessions of 2027-01-01, and the rules that came out of them."""
import json
import unittest

import test_runs
from helpers import Sandbox, finding, model, proof, requirement
from proveit_lib import changes, metrics, report, runs, verdict
from proveit_lib.signals import analyse, assess
from proveit_lib.util import ProveItError, read_json

BANK = ["func (b *Bank) Transfer(from, to string, amount int) error {", "\tif b.Balance(from) < amount {", "\tb.mu.Lock()", "\tb.balances[from] -= amount", "\tb.balances[to] += amount"]
REQUEST = "Add Bank.Transfer. With any number of concurrent transfers a balance never goes below zero"


def risk(lines, request="", path="src/app.go", removed=()):
    tested = dict(analyse("app_test.go", "M", [], []), path="app_test.go", status="M")
    return assess([dict(analyse(path, "M", list(lines), list(removed)), path=path, status="M"), tested], True, request)


def factors(found):
    return [r["factor"] for r in found["reasons"]]


class RiskTest(unittest.TestCase):
    def test_moving_money_is_high(self):
        found = risk(BANK, REQUEST)
        self.assertEqual((found["level"], found["recommended_mode"]), ("HIGH", "deep"))
        self.assertIn("state changed where concurrent or atomic behavior matters", factors(found))

    def test_operations_count_and_words_do_not(self):
        for lines in (["// keeps the balance = total of all accounts"], ["if (balance == 0) return;"], ["const label = 'Balance';"], ["# atomic.Add, Lock()"]):
            self.assertEqual(risk(lines, REQUEST)["level"], "LOW", lines)
        for lines, level in ((["account.balance = account.balance - amount"], "HIGH"), (["DB::table('a')->decrement('balance', $x);"], "HIGH"), (["UPDATE accounts SET total = 1"], "HIGH"),
                             (["const mac = createHmac('sha256', secret)"], "HIGH")):
            self.assertEqual(risk(lines)["level"], level, lines)

    def test_concurrency_needs_a_change_of_state(self):
        label = "state changed where concurrent or atomic behavior matters"
        self.assertNotIn(label, factors(risk(["return x + 1"], "Must be atomic")))
        self.assertNotIn(label, factors(risk(["s.stock[sku] += qty"])))
        self.assertIn(label, factors(risk(["s.stock[sku] += qty"], "Two threads may release at once, so it must be atomic")))  # the lock is missing
        self.assertIn(label, factors(risk(["s.mu.Lock()", "s.stock[sku] += qty"])))

    def test_bulk_and_external_effects(self):
        self.assertIn("stored records changed in bulk", factors(risk(["Product::query()->update(['archived' => true]);"])))
        self.assertIn("irreversible external action", factors(risk(["smtp.send_message(mail)"])))


class RoutingTest(test_runs.RunCase):
    def start(self, text="Add x", mode="auto", content="x = 2\n"):
        self.write(self.project, {"app.py": content, "test_app.py": "import app\n"})
        self.run_id = runs.create([self.project], mode=mode, task="Task")["id"]
        self.path = runs.run_path(self.run_id)
        return dict(task="T", request=text, sources=["conversation"], requirements=[requirement()])

    def state(self):
        run = read_json(self.path / "run.json")
        return run["mode"], run["risk"]["level"]

    def test_the_request_raises_the_mode_and_nothing_lowers_it(self):
        intent = self.start("It must be atomic", content="self.count += 1\nself.lock = threading.Lock()\nself.balance = 1\n")
        self.assertEqual(self.state(), ("deep", "HIGH"))
        self.put("intent", **intent)
        self.put("intent", **dict(intent, request="A small fix"))
        self.assertEqual(self.state(), ("deep", "HIGH"))

    def test_request_and_change_are_combined(self):
        intent = self.start("It must be safe with concurrent callers", content="state.count += 1\n")
        before = self.state()
        out = self.cli("put", "--run", self.run_id, "--name", "intent", data=intent)
        self.assertEqual((before, self.state()), (("quick", "LOW"), ("standard", "MEDIUM")))
        self.assertIn("mode: standard (was quick", out)

    def test_the_coordinator_can_only_raise(self):
        intent = self.start()
        self.put("intent", **dict(intent, risk={"level": "HIGH", "reason": "Runs against the live warehouse"}))
        self.assertEqual(self.state(), ("deep", "HIGH"))
        with self.assertRaises(ProveItError):
            self.put("intent", **dict(intent, risk={"level": "LOW", "reason": "Cheaper"}))

    def test_a_mode_the_user_chose_stays(self):
        self.put("intent", **dict(self.start(mode="quick"), risk={"level": "HIGH", "reason": "Live data"}))
        self.assertEqual(self.state(), ("quick", "HIGH"))

    def settled(self, **options):
        self.execute(test_runs.PY, "-c", "print(1)", requirements=["R001"])
        self.reviews(findings=[finding(**options)])
        return runs.assemble(self.run_id)

    def test_findings_raise_the_risk_and_stay_separate_from_it(self):
        self.put("intent", **self.start())
        found = self.settled(severity="HIGH", policy_class="EXPLICIT_REQUIREMENT", policy_reason="Asked for")
        self.assertEqual((found["risk"]["level"], found["risk"]["computed_level"], found["verdict"]["finding_severity"]), ("MEDIUM", "LOW", "HIGH"))
        self.assertNotIn("INDEPENDENT REVIEW NEEDED", self.cli("show", "--run", self.run_id, "--reviews"))  # FAIL is settled
        self.put("synthesis", risk={"level": "LOW", "reason": "Small"})
        kept = runs.assemble(self.run_id)["risk"]
        self.assertEqual(kept["level"], "MEDIUM")
        self.assertIn("not accepted", kept["adjustment"])

    def test_open_material_risk_asks_for_independent_reviewers(self):
        self.put("intent", **self.start())
        found = self.settled(severity="MEDIUM", policy_class="MATERIAL_RISK", policy_reason="The import calls it")
        self.assertEqual((found["verdict"]["overall"], found["risk"]["level"]), ("NEEDS_REVIEW", "MEDIUM"))
        self.assertIn("INDEPENDENT REVIEW NEEDED", self.cli("show", "--run", self.run_id, "--reviews"))
        self.assertTrue(any("independent reviewers" in t for t in found["process"]["limitations"]))

    def test_low_risk_needs_no_reviewers(self):
        self.put("intent", **self.start())
        found = self.settled(severity="LOW", policy_class="OPTIONAL_IMPROVEMENT", policy_reason="Nicer")
        self.assertEqual(found["risk"]["level"], "LOW")
        self.assertNotIn("INDEPENDENT", self.cli("show", "--run", self.run_id, "--reviews"))

    def test_actionable_findings_need_a_class(self):
        self.put("intent", **self.start())
        for bad in (finding(severity="LOW"), finding("SCO-001", category="regression", classification=["DESTRUCTIVE"])):
            with self.assertRaisesRegex(ProveItError, "give policy_class"):
                self.put("review-functional", bare=True, findings=[bad])
        with self.assertRaisesRegex(ProveItError, "show it with"):
            self.put("review-functional", bare=True, findings=[finding(state="pre_existing", files=[])])
        self.put("review-functional", bare=True, findings=[finding(state="pre_existing")])
        self.put("review-scope", bare=True, findings=[finding("SCO-001", category="scope", classification=["OPTIONAL"])])

    def test_a_refuted_finding_loses_its_class(self):
        self.put("intent", **self.start())
        good = self.execute(test_runs.PY, "-c", "print(3)", about=["FUN-001"])["id"]
        self.reviews(findings=[finding(policy_class="EXPLICIT_REQUIREMENT", policy_reason="Asked for")])
        update = {"id": "FUN-001", "state": "potential", "severity": "LOW", "rationale": "Misread"}
        for refs, state in (([], "CLASSIFIED"), ([good], "REFUTED")):
            self.put("synthesis", finding_updates=[dict(update, evidence_ids=refs)])
            self.assertEqual(runs.assemble(self.run_id)["findings"][0]["policy_handling"], state)


def shared(statuses, runs_, check=("R001", "R002"), cited=()):
    """A failed check for several requirements. runs_: {evidence id: (outcome, requirement ids)}."""
    data = model(claims_found={"claims": [], "dismissals": [], "sources": {}, "limitations": []})
    data["requirements"] = [dict(requirement(r), status=s, evidence_ids=list(e), gaps=[], notes="", implementation=[], integration=[], assessed_by={"functional": s})
                            for r, (s, e) in statuses.items()]
    data["evidence"] = [proof(i, outcome=o, requirement_ids=list(r), observed="ran") for i, (o, r) in runs_.items()]
    data["checks"] = [{"id": "FC-02", "name": "Probe", "kind": "integration", "status": "failed", "basis": "executed", "evidence_ids": list(cited), "requirement_ids": list(check)}]
    data["verdict"] = verdict.compute(data)
    return data


class IsolationTest(unittest.TestCase):
    def outcome(self, data, rid):
        req = next(r for r in data["requirements"] if r["id"] == rid)
        claim = next((c["status"] for c in metrics._claims(metrics._Facts(data)) if c["id"] == rid), None)
        return req["status"], claim, data["metrics"]["behavioral_verification"]["results"][rid]

    def test_a_failure_of_another_requirement(self):
        """The bank transfer: one failed check for both, but the failed run was recorded for the overdraft only."""
        data = shared({"R001": ("FAIL", ["E001"]), "R002": ("PASS", ["E001", "E002"])}, {"E001": ("mismatched", ["R001"]), "E002": ("matched", ["R002"])}, cited=["E001"])
        self.assertEqual(self.outcome(data, "R001"), ("FAIL", None, "FAILED"))
        self.assertEqual(self.outcome(data, "R002"), ("PASS", "VERIFIED", "PASSED"))
        self.assertEqual(data["verdict"]["overall"], "FAIL")
        self.assertNotIn("contradicting_evidence", [r["rule"] for r in data["verdict"]["reasons"]])

    def test_a_genuine_contradiction_stays(self):
        for named, check in ((["R002"], ("R001", "R002")), ([], ("R002",))):
            data = shared({"R001": ("FAIL", []), "R002": ("PASS", ["E002"])}, {"E001": ("mismatched", named), "E002": ("matched", ["R002"])}, check, ["E001"])
            self.assertEqual(self.outcome(data, "R002"), ("UNVERIFIED", "CONTRADICTED", "FAILED"), named)

    def test_an_unclear_failure_is_unverified(self):
        both = {"E001": ("mismatched", ["R001", "R002"]), "E002": ("matched", ["R002"])}
        nobody = shared({"R001": ("PASS", []), "R002": ("PASS", ["E002"])}, both, cited=["E001"])
        self.assertEqual(self.outcome(nobody, "R002"), ("UNVERIFIED", "UNSUPPORTED", "NOT_TESTED"))
        self.assertEqual(nobody["verdict"]["overall"], "FAIL")  # the check itself still fails
        known = shared({"R001": ("FAIL", []), "R002": ("PASS", ["E002"])}, both, cited=["E001"])
        self.assertEqual(self.outcome(known, "R002"), ("PASS", "VERIFIED", "PASSED"))
        alone = shared({"R001": ("FAIL", []), "R002": ("PASS", ["E003"])}, {"E001": both["E001"], "E003": ("matched", ["R001"])}, cited=["E001"])
        self.assertEqual(self.outcome(alone, "R002")[:2], ("UNVERIFIED", "UNSUPPORTED"))


class ConsistencyTest(unittest.TestCase):
    def build(self, **extra):
        data = model(claims_found={"claims": [], "dismissals": [], "sources": {}, "limitations": []})
        data["changes"]["repositories"][0]["files"][0]["classification"] = ["DESTRUCTIVE"]
        kept = finding(category="regression", policy_class="VERIFIED_REGRESSION", policy_reason="Worked before", files=["b.py:1"], evidence_ids=["E001"])
        scope = finding("SCO-001", category="regression", classification=["DESTRUCTIVE"], files=["a.py:11,14"], duplicate_of="FUN-001", **extra)
        old = finding("FUN-002", severity="LOW", state="pre_existing", title="Older problem")
        data["findings"] = [kept, scope, old]
        data["verdict"] = verdict.compute(data)
        return data

    def unrequested(self, data):
        return [r for r in data["verdict"]["reasons"] if r["rule"] == "unrequested_change"]

    def test_a_scope_finding_filed_as_a_regression_covers_its_files(self):
        data = self.build()
        self.assertEqual(self.unrequested(data), [])
        data["findings"][1].update(state="pre_existing", duplicate_of="")
        self.assertTrue(self.unrequested({**data, "verdict": verdict.compute(data)}))  # it no longer counts, so it covers nothing

    def test_every_format_says_how_a_finding_is_handled(self):
        data = self.build()
        self.assertEqual([f["policy_handling"] for f in data["findings"]], ["CLASSIFIED", "MERGED", "PRE_EXISTING"])
        for language, words in (("en", ("Merged into FUN-001", "Existed before the task", "Verification confidence")), ("ar", ("دُمجت في", "كانت موجودة قبل المهمة", "الثقة في التحقق"))):
            data["language"] = language
            pages = report.markdown(data), report.html_report(data)
            for page in pages:
                for word in words:
                    self.assertIn(word, page)
            self.assertIn(words[2], report.terminal(data))
        self.assertEqual(json.loads(json.dumps(data))["verdict"]["finding_severity"], "HIGH")

    def test_confidence_is_no_risk_and_no_severity(self):
        good = model(claims_found={"claims": [], "dismissals": [], "sources": {}, "limitations": []})
        good["risk"]["level"] = "HIGH"
        self.assertEqual({k: verdict.compute(good)[k] for k in ("confidence", "finding_severity")}, {"confidence": "HIGH", "finding_severity": "NONE"})
        for reviewer in good["process"]["reviewers"]:
            reviewer["independent"] = False
        self.assertEqual(verdict.compute(good)["confidence"], "MEDIUM")
        good["requirements"][0].update(evidence_ids=[], status="PASS")
        self.assertEqual(verdict.compute(good)["confidence"], "LOW")


if __name__ == "__main__":
    unittest.main()
