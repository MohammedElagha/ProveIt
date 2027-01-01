"""Five verification metrics, derived from the report model that the verdict uses.

Pure functions: no model call, no command, no file access. Undefined percentages are "N/A".
See references/verdict-rules.md for the definitions.
"""
from __future__ import annotations

import re
from typing import Dict, List

from .adjudication import objection
from .claims import same
from .verdict import NEEDS_EXECUTION, SEVERE, live_findings, usable_evidence

NA = "N/A"
SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
NOT_BEHAVIOR = ("static", "build")  # check kinds that observe no runtime behavior
_TESTING = ("unit", "integration", "e2e")
CONTRADICTED = "Recorded results contradict this claim."
NO_DIFF = "No current recorded diff of the change is linked to this scope check."
_RUNS = _TESTING + ("api", "browser", "reconciliation", "benchmark")  # check kinds that claim observed behavior
SHARED = "A failed run or check covers several requirements and does not show which one failed."
STALE = "The supporting evidence is stale or unrelated to the reviewed code."
_CONTEXT = ("command", "cwd", "expected", "input", "run_id", "workspace_fingerprint")
_REQUIRED = {"executed": ("command", "exit_code", "cwd", "sha256"), "inspected": ()}


def percent(part: int, whole: int):
    """Rounded down, so that only a complete result reads 100."""
    return part * 1000 // whole / 10 if whole else NA


def _tally(names, values) -> Dict:
    values = list(values)
    return {name.lower(): values.count(name) for name in names}


def origin(item: Dict, run_id: str, process: Dict) -> Dict:
    """Classify where one evidence item comes from. Missing facts are listed, never filled in."""
    now, then = process.get("workspace_fingerprint"), item.get("workspace_fingerprint")
    started, made = process.get("started_at"), item.get("artifact_modified_at")
    depends = item.get("dependency_state") or {}
    status, missing = "VERIFIABLE", []
    if (item.get("run_id") and item["run_id"] != run_id) or item.get("place") == "other_repository":
        status = "UNRELATED"
    elif (now and then and now != then) or (not then and started and item["timestamp"] < started) or depends.get("changed"):
        status = "STALE"
    elif started and made and made < started and item["execution_status"] == "executed":
        status = "STALE"  # output that existed before this review cannot be the result of an execution in it
    else:
        fields = _REQUIRED.get(item["execution_status"], ()) + ("timestamp", "run_id", "workspace_fingerprint")
        missing = [f for f in fields if (f not in item if f == "exit_code" else not item.get(f))]
        missing += ["place"] if item.get("place") == "elsewhere" else []
        missing += ["dependencies"] if depends.get("unknown") else []
        if missing or item.get("integrity") == "failed":
            status = "UNVERIFIABLE"
    return {"status": status, "missing": missing}


class _Facts:
    """Links between evidence, requirements and checks, computed once."""

    def __init__(self, model: Dict):
        self.model, self.process = model, model.get("process", {})
        self.evidence = {e["id"]: e for e in model.get("evidence", [])}
        self.requirements = {r["id"]: r for r in model.get("requirements", [])}
        self.checks = [c for c in model.get("checks", []) if not c.get("pre_existing_failure")]
        self.findings = live_findings(model)
        self.strict = model.get("claims_found") is not None  # runs made by 1.0.x keep the rules they were made with
        self.origin = {i: origin(e, model.get("run_id"), self.process) for i, e in self.evidence.items()}

    def current(self, item: Dict) -> bool:
        # Recorded for the present code and with the present state of everything that was declared
        found = self.origin[item["id"]]
        return found["status"] not in ("STALE", "UNRELATED") and "dependencies" not in found["missing"]

    def cited(self, item: Dict) -> List[Dict]:
        return [self.evidence[i] for i in item.get("evidence_ids", []) if i in self.evidence]

    # ---- contradictions

    def blame(self, named: List[str], rid: str) -> str:
        """What a failure recorded for the requirements `named` says about one of them, or about one that cites it:
        "against", "unclear" (it may have been this one) or "elsewhere" (another requirement accounts for it)."""
        others = [r for r in named if r != rid]
        if not others:
            return "against"
        known = [self.requirements[r]["status"] for r in others if r in self.requirements]
        accounted = "FAIL" in known or "PARTIAL" in known
        if rid not in named:
            return "elsewhere" if accounted or len(others) == 1 else "unclear"
        own = any(rid in e.get("requirement_ids", []) and e.get("outcome") == "matched" and usable_evidence(e, True) and self.current(e)
                  for e in self.evidence.values())
        return "elsewhere" if accounted and own else "unclear"

    def _check_blame(self, check: Dict, rid: str) -> str:
        """A check can cover several requirements. Each failed run in it speaks for those it was recorded for."""
        named = check.get("requirement_ids", [])
        runs = [e for e in self.cited(check) if e.get("outcome") == "mismatched"] if len(named) > 1 else []
        found = [self.blame(e.get("requirement_ids") or named, rid) for e in runs] or [self.blame(named, rid)]
        return min(found, key=("against", "unclear", "elsewhere").index)

    def failures(self, req: Dict) -> Dict[str, List[str]]:
        """Ids of failed runs and checks around one requirement, by what they say about it."""
        rid, out = req["id"], {"against": [], "unclear": [], "elsewhere": []}
        for e in self.cited(req):
            if e.get("outcome") == "mismatched":
                out[self.blame(e.get("requirement_ids", []), rid)].append(e["id"])
        for e in self._hidden_failures(req):
            out[self.blame(e["requirement_ids"], rid)].append(e["id"])
        for c in self.failed_checks(rid):
            out[self._check_blame(c, rid)].append(c["id"])
        return out

    def _hidden_failures(self, req: Dict) -> List[Dict]:
        """Failed runs recorded for a requirement that no reviewer cited, repeated successfully or adjudicated."""
        return [e for e in self.evidence.values()
                if req["id"] in e.get("requirement_ids", []) and e["id"] not in req.get("evidence_ids", [])
                and e["execution_status"] == "executed" and e.get("outcome") == "mismatched" and self.current(e)
                and not self.superseding(e, req["id"]) and not self._weighed(e, req)]

    def superseding(self, failed: Dict, rid: str) -> str:
        """Id of a later success of the same check on the same code for the same requirement, or "".

        Everything that defines the check has to be recorded and equal. A masked value hides a possible difference.
        """
        if any(not failed.get(k) for k in _CONTEXT if k != "input") or "[REDACTED" in " ".join(failed["command"]):
            return ""
        items = list(self.evidence.values())
        for later in items[items.index(failed) + 1:]:
            if later.get("outcome") == "matched" and usable_evidence(later, True) and later["origin"] == failed["origin"] == "proveit_exec" \
                    and rid in later.get("requirement_ids", []) and later["timestamp"] >= failed["timestamp"] and self.current(later) \
                    and all(later.get(k) == failed.get(k) for k in _CONTEXT + ("git_commit", "place", "input_is_synthetic")):
                return later["id"]
        return ""

    def _weighed(self, failed: Dict, req: Dict) -> bool:
        """An adjudication outweighs a failed run only if it names the run and cites evidence that holds."""
        ruling = req.get("adjudication") or {}
        proof = [self.evidence[i] for i in ruling.get("evidence_ids", []) if i in self.evidence]
        return bool(re.search(r"\b%s\b" % re.escape(failed["id"]), ruling.get("rationale", ""))) and not objection(
            proof, lambda e: self.origin[e["id"]], req["id"], req.get("verification_method") in NEEDS_EXECUTION, linked="requirement_ids")

    def failed_checks(self, rid: str) -> List[Dict]:
        return [c for c in self.checks if rid in c.get("requirement_ids", []) and c["status"] == "failed" and c["basis"] == "executed"]

    def against(self, req: Dict) -> List[str]:
        """Ids of recorded facts that contradict the claim that this requirement is met."""
        rid = req["id"]
        return self.failures(req)["against"] + [f["id"] for f in self.findings if rid in f.get("requirement_ids", []) and f["state"] == "confirmed"
                      and f["severity"] in SEVERE and f["category"] != "scope"]


def settle(model: Dict) -> None:
    """A requirement cannot stay PASS while recorded results contradict it or leave open whether it failed."""
    if model.get("claims_found") is None:
        return  # runs made by 1.0.x keep the rules they were made with
    facts, changes = _Facts(model), []
    for req in facts.requirements.values():
        if req["status"] == "PASS":
            against = facts.against(req)
            if against or facts.failures(req)["unclear"]:
                changes.append((req, CONTRADICTED if against else SHARED))
    for req, reason in changes:  # all are judged by the statuses the reviewers gave
        req.update(claimed_status="PASS", status="UNVERIFIED", downgrade_reason=reason)


def _claims(facts: _Facts) -> List[Dict]:
    """Every recorded statement that something is complete, with its classification."""
    out, by_req = [], {}

    def add(ident, kind, text, status, severity, missing="", reqs=(), refs=()):
        out.append({"id": ident, "kind": kind, "claim": text, "status": status, "severity": severity,
                    "missing_evidence": missing, "requirement_ids": list(reqs), "refs": list(refs)})
        return status

    def lacking(linked, executed):
        if not linked:
            return "No evidence is linked to this claim."
        good = [e for e in linked if usable_evidence(e, executed)]
        if not good:
            return "No linked evidence shows a successful execution." if executed else "The linked evidence does not support this claim."
        return "" if any(map(facts.current, good)) else STALE

    for req in facts.requirements.values():
        rid, status = req["id"], req["status"]
        said = "PASS" in [status, req.get("claimed_status")] + list(req.get("assessed_by", {}).values())
        if not said or status == "NOT_APPLICABLE":
            continue
        against, severity = facts.against(req), "CRITICAL" if req.get("mandatory", True) else "MEDIUM"
        gap = lacking(facts.cited(req), req.get("verification_method") in NEEDS_EXECUTION)
        if status in ("FAIL", "PARTIAL"):
            result = ("CONTRADICTED", "The requirement was found not to be fully met.")
        elif against:
            result = ("CONTRADICTED", CONTRADICTED)
        elif facts.failures(req)["unclear"]:
            result = ("UNSUPPORTED", SHARED)
        elif gap or status != "PASS":
            result = ("UNSUPPORTED", gap or "The review could not confirm this claim.")
        else:
            result = ("VERIFIED", "")
        by_req[rid] = add(rid, "requirement", req["text"], result[0], severity, result[1], [rid], against)

    for check in facts.checks:
        if check["status"] != "passed":
            continue
        linked, ran = facts.cited(check), check["basis"] == "executed" or bool(check.get("downgrade_reason"))
        against = [e["id"] for e in linked if e.get("outcome") == "mismatched"]
        gap = lacking(linked, ran) or ("" if check["basis"] != "inferred" else "The linked evidence does not support this claim.")
        if facts.strict and check.get("reviewer") == "scope" and not gap and not any(
                e.get("paths") and usable_evidence(e, False) and facts.current(e) for e in linked):
            gap = NO_DIFF  # a passing test says nothing about what else was changed
        severity = "LOW" if not check.get("required", True) else "HIGH" if ran or against or facts.strict else "MEDIUM"
        status = "CONTRADICTED" if against else "UNSUPPORTED" if gap else "VERIFIED"
        add(check["id"], "check", check["name"], status, severity, "Recorded results contradict this claim." if against else gap,
            check.get("requirement_ids", []), against)

    seen = set()
    for number, claim in enumerate(facts.model.get("claims", []), 1):
        key = " ".join(claim["text"].lower().split())
        if key in seen:
            continue
        seen.add(key)
        reqs, linked = claim.get("requirement_ids", []), facts.cited(claim)
        targets = [facts.requirements[r] for r in reqs if r in facts.requirements]
        against = [e["id"] for e in linked if e.get("outcome") == "mismatched"]
        against += [r["id"] for r in targets if r["status"] in ("FAIL", "PARTIAL") or by_req.get(r["id"]) == "CONTRADICTED"]
        if against:
            status, gap = "CONTRADICTED", "Recorded results contradict this claim."
        elif reqs and not all(by_req.get(r) == "VERIFIED" for r in reqs):
            status, gap = "UNSUPPORTED", "The review could not confirm this claim."
        else:
            gap = lacking(linked, False) if linked or not reqs else ""
            status = "UNSUPPORTED" if gap else "VERIFIED"
        mandatory = any(r.get("mandatory", True) for r in targets)
        add("C%03d" % number, "statement", claim["text"], status, "CRITICAL" if mandatory else "MEDIUM" if targets else "HIGH", gap, reqs, against)

    for claim, route in _reconcile(facts.model):
        if route in ("linked", "dismissed"):
            continue
        refs, reqs, against = claim["sources"], [], []
        if route == "automatic":
            results = []
            if "requirements" in claim["scopes"]:
                reqs = list(by_req) + [r["id"] for r in facts.requirements.values() if r["id"] not in by_req and r["status"] != "NOT_APPLICABLE"]
                against += [r for r in reqs if by_req.get(r) == "CONTRADICTED" or facts.requirements[r]["status"] in ("FAIL", "PARTIAL")]
                results.append(bool(reqs) and all(by_req.get(r) == "VERIFIED" for r in reqs))
            if "tests" in claim["scopes"]:
                passed, failed = _test_runs(facts)
                against += failed
                results.append(passed)
            status = "CONTRADICTED" if against else "VERIFIED" if all(results) else "UNSUPPORTED"
            gap = {"CONTRADICTED": "Recorded results contradict this claim.", "VERIFIED": ""}.get(status, "The review could not confirm this claim.")
            severity = "HIGH"
        else:
            status, severity = "UNSUPPORTED", "HIGH" if claim["kind"] == "explicit" else "MEDIUM"
            gap = "The review did not assess this statement." if severity == "HIGH" else "The statement is hedged or limited, and the review did not assess it."
        add(claim["id"], "found", claim["text"], status, severity, gap, reqs, against + ([] if status == "VERIFIED" else refs))
    return out


def _reconcile(model: Dict) -> List:
    """(found claim, route) with route linked, dismissed, automatic or open. Nothing is dropped."""
    found = model.get("claims_found") or {}
    dismissed = {d["id"] for d in found.get("dismissals", [])}
    recorded = model.get("claims", [])
    covered = {i for c in recorded for i in c.get("found_ids", [])}
    out = []
    for claim in found.get("claims", []):
        if claim["id"] in covered or any(same(claim["text"], c["text"]) for c in recorded):
            route = "linked"
        elif claim["id"] in dismissed:
            route = "dismissed"
        else:
            # "All tests pass" and "everything is done" have one meaning that the recorded results answer.
            route = "automatic" if claim["kind"] == "explicit" and "specific" not in claim["scopes"] else "open"
        out.append((claim, route))
    return out


def _extraction(model: Dict) -> Dict:
    """How the statements found by the script were settled, and where it looked."""
    found = model.get("claims_found")
    routes = _reconcile(model)
    kinds = [r for _, r in routes]
    reasons = {d["id"]: d["rationale"] for d in (found or {}).get("dismissals", [])}
    return {"searched": bool(found), "percent": percent(len(kinds) - kinds.count("open"), len(kinds)), "total": len(kinds),
            "explicit": sum(c["kind"] == "explicit" for c, _ in routes), "ambiguous": sum(c["kind"] == "ambiguous" for c, _ in routes),
            **{r: kinds.count(r) for r in ("linked", "automatic", "dismissed", "open")},
            "sources": (found or {}).get("sources", {}), "limitations": (found or {}).get("limitations", []),
            "dismissals": [{"id": c["id"], "claim": c["text"], "rationale": reasons[c["id"]]} for c, r in routes if r == "dismissed"]}


def _test_runs(facts: _Facts):
    """(a recorded test run passed, ids of recorded test failures)."""
    checks = [c for c in facts.checks if c["kind"] in _TESTING and c["basis"] == "executed"]
    runs = [e for e in facts.evidence.values() if e["type"] == "test_output" and e["execution_status"] == "executed" and facts.current(e)]
    failed = [c["id"] for c in checks if c["status"] == "failed"]
    failed += [e["id"] for e in runs if e.get("outcome") == "mismatched" and not any(facts.superseding(e, r) for r in e.get("requirement_ids", []))]
    return any(usable_evidence(e, True) and e.get("outcome") == "matched" for e in runs), failed


def _group(claims: List[Dict]) -> List[Dict]:
    """One entry per problem: later claims about requirements that are already listed join the first entry."""
    out: List[Dict] = []
    for claim in claims:
        if claim["status"] == "VERIFIED":
            continue
        reqs = set(claim["requirement_ids"])
        home = next((o for o in out if reqs and reqs <= set(o["requirement_ids"]) and o["status"] == claim["status"]), None)
        if home:
            home["related_claims"].append(claim["id"])
            home["severity"] = min(home["severity"], claim["severity"], key=SEVERITIES.index)
            home["refs"] += [r for r in claim["refs"] if r not in home["refs"]]
        else:
            out.append(dict(claim, related_claims=[]))
    return sorted(out, key=lambda c: SEVERITIES.index(c["severity"]))


def _coverage(facts: _Facts) -> Dict:
    levels = {}
    for req in facts.requirements.values():
        status = req["status"]
        if status == "NOT_APPLICABLE":
            continue
        linked, executed = facts.cited(req), req.get("verification_method") in NEEDS_EXECUTION
        # A failure is evidenced by the run that shows it, so a mismatch counts there and only there.
        solid = [e for e in linked if facts.current(e) and usable_evidence(dict(e, outcome="") if status == "FAIL" else e, executed)
                 and (not e.get("requirement_ids") or req["id"] in e["requirement_ids"])]
        settled = status == "FAIL" or (status == "PASS" and not facts.against(req))
        real = [e for e in linked if e["execution_status"] in ("executed", "inspected") and e.get("integrity") != "failed"]
        levels[req["id"]] = "FULL" if solid and settled else "PARTIAL" if real else "MISSING"
    return dict({"percent": percent(list(levels.values()).count("FULL"), len(levels)), "total": len(levels)},
                **_tally(("FULL", "PARTIAL", "MISSING"), levels.values()), requirements=levels)


def _behavior(facts: _Facts) -> Dict:
    """Observed behavior only. Reading code never yields PASSED or FAILED, and neither does a missing part nobody ran."""
    results = {}

    def ran(item, *outcomes):
        return any(e["execution_status"] == "executed" and e.get("integrity") != "failed" and (e.get("observed") or "").strip()
                   and facts.current(e) and (not outcomes or e.get("outcome") in outcomes) for e in facts.cited(item))

    for req in facts.requirements.values():
        rid, status = req["id"], req["status"]
        if req.get("verification_method") not in NEEDS_EXECUTION or status == "NOT_APPLICABLE":
            continue
        if "PASS" in (status, req.get("claimed_status")):
            observed_failure = bool(facts.failures(req)["against"])
        else:
            observed_failure = bool(ran(req, "mismatched") or facts._hidden_failures(req) or facts.failed_checks(rid))
        if observed_failure or (status == "FAIL" and ran(req)):
            results[rid] = "FAILED"
        else:
            results[rid] = "PASSED" if (status == "PASS" or req.get("downgrade_reason") == CONTRADICTED) and ran(req, "matched") else "NOT_TESTED"
    for check in facts.checks:
        if check["kind"] in NOT_BEHAVIOR or check["status"] == "not_applicable" or set(check.get("requirement_ids", [])) & set(results):
            continue  # already counted with its requirement
        executed = check["basis"] == "executed"
        if check.get("reviewer") == "scope" and not executed:
            continue  # reading a diff is no behavior that could have been tested
        if executed and (check["status"] == "failed" or ran(check, "mismatched")):
            results[check["id"]] = "FAILED"
        else:
            results[check["id"]] = "PASSED" if executed and check["status"] == "passed" and ran(check, "matched") else "NOT_TESTED"
    return dict({"percent": percent(list(results.values()).count("PASSED"), len(results)), "total": len(results)},
                **_tally(("PASSED", "FAILED", "NOT_TESTED"), results.values()), results=results)


def _provenance(facts: _Facts) -> Dict:
    used = {i for group in ("requirements", "checks", "findings", "comparisons", "claims")
            for item in facts.model.get(group, []) for i in item.get("evidence_ids", [])}
    states, issues = [], []
    for ident, item in facts.evidence.items():
        if item["execution_status"] not in _REQUIRED:
            continue  # illustrative or never executed: it has no origin to track
        found = dict(facts.origin[ident])
        if found["status"] != "STALE" and ident not in used and not item.get("requirement_ids") and not item.get("about_ids"):
            found["status"] = "UNRELATED"
        states.append(found["status"])
        if found["status"] != "VERIFIABLE":
            issues.append({"evidence_id": ident, "status": found["status"], "missing": found["missing"]})
    # A failure that no longer counts stays visible.
    repeated = [{"evidence_id": e["id"], "requirement_id": rid, "superseded_by": facts.superseding(e, rid)}
                for e in facts.evidence.values() if e.get("outcome") == "mismatched" for rid in e.get("requirement_ids", []) if facts.superseding(e, rid)]
    return dict({"percent": percent(states.count("VERIFIABLE"), len(states)), "total": len(states)},
                **_tally(("VERIFIABLE", "STALE", "UNRELATED", "UNVERIFIABLE"), states), issues=issues, superseded=repeated)


def collect(model: Dict) -> Dict:
    """All five metrics for a model whose claims were already normalised."""
    facts = _Facts(model)
    claims = _claims(facts)
    states = [c["status"] for c in claims]
    findings = _group(claims)
    return {
        "claim_precision": dict({"percent": percent(states.count("VERIFIED"), len(states)), "total": len(states)},
                                **_tally(("VERIFIED", "CONTRADICTED", "UNSUPPORTED"), states), extraction=_extraction(model)),
        "evidence_coverage": _coverage(facts),
        "behavioral_verification": _behavior(facts),
        "execution_provenance": _provenance(facts),
        "unsupported_claims": dict({"total": len(findings)}, **_tally(SEVERITIES, (c["severity"] for c in findings)), items=findings),
    }


def blocking(metrics: Dict, reasons: List[Dict], workspace_changed: bool) -> List[Dict]:
    """Severe unproven claims that no other verdict reason mentions yet."""
    if workspace_changed:
        known = {STALE}  # stale_review already says so
    else:
        known = set()
    named = {ref for reason in reasons for ref in reason["refs"]}
    return [c for c in metrics["unsupported_claims"]["items"] if c["severity"] in SEVERE and c["missing_evidence"] not in known
            and not named & set([c["id"]] + c["related_claims"] + c["requirement_ids"] + c["refs"])]


def untested(model: Dict) -> List[Dict]:
    """Mandatory requirements and required checks reported as passed although no recorded run confirmed the behavior."""
    if model.get("claims_found") is None:
        return []
    results = model["metrics"]["behavioral_verification"]["results"]
    items = [r for r in model.get("requirements", []) if r.get("mandatory", True) and r["status"] == "PASS"]
    items += [c for c in model.get("checks", []) if c.get("required", True) and c["status"] == "passed" and c["kind"] in _RUNS]
    return [i for i in items if results.get(i["id"]) == "NOT_TESTED"]
