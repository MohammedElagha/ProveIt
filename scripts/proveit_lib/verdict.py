"""Deterministic verdict rules. See references/verdict-rules.md for the prose version.

compute() first corrects claims that evidence does not support, then applies the rules.
Precedence: FAIL > BLOCKED > NEEDS_REVIEW > PASS.
"""
from __future__ import annotations

import os
import re
from collections import Counter
from typing import Dict, List, Optional

PRECEDENCE = ["FAIL", "BLOCKED", "NEEDS_REVIEW"]
RECOMMENDATION = {"PASS": "APPROVE", "NEEDS_REVIEW": "HOLD", "BLOCKED": "HOLD", "FAIL": "REJECT"}
# Worst first. A claimed failure outranks a claimed pass until it is adjudicated.
RANK = ["FAIL", "PARTIAL", "BLOCKED", "UNVERIFIED", "PASS", "NOT_APPLICABLE"]
MATERIAL = ("CRITICAL", "HIGH", "MEDIUM")
SEVERE = ("CRITICAL", "HIGH")
OUT_OF_SCOPE = {"OPTIONAL", "UNRELATED", "DESTRUCTIVE", "UNKNOWN"}
REVIEWS = {"quick": ("requirements", "scope", "functional"),
           "standard": ("requirements", "scope", "functional", "regression"),
           "deep": ("requirements", "scope", "functional", "regression")}
# What a finding means for the verdict. Its severity only says how bad the effect is.
BLOCKING = ("EXPLICIT_REQUIREMENT", "NECESSARY_IMPLICIT_REQUIREMENT", "VERIFIED_REGRESSION", "MATERIAL_RISK", "MATERIAL_AMBIGUITY")
ADVISORY = ("OUT_OF_SCOPE_EDGE_CASE", "OPTIONAL_IMPROVEMENT")
NEEDS_EXECUTION = ("execution", "test", "reconciliation")


def usable_evidence(item: Dict, executed_only: bool) -> bool:
    """Can this evidence item support a PASS?"""
    if item.get("integrity") == "failed" or item.get("outcome") == "mismatched":
        return False
    if item["execution_status"] == "executed" and not (item.get("observed") or "").strip():
        return False
    allowed = ("executed",) if executed_only else ("executed", "inspected")
    return item.get("execution_status") in allowed


def policy_gap(finding: Dict, evidence: Optional[Dict[str, Dict]] = None) -> str:
    """Why the policy class of a finding is not accepted, or "". An advisory class has to be shown, because it lifts the
    finding out of the verdict. Without `evidence` only the finding itself is looked at."""
    if not finding.get("policy_class"):
        return ""
    if not (finding.get("policy_reason") or "").strip():
        return "The policy class has no justification."
    if finding["policy_class"] not in ADVISORY:
        return ""
    regression = finding["category"] == "regression"
    if finding["severity"] in SEVERE:
        return "A finding of HIGH or CRITICAL severity cannot be advisory."
    if finding["severity"] == "MEDIUM" and (finding["category"] == "security" or (regression and finding["state"] == "confirmed")):
        return "A security finding or confirmed regression of MEDIUM severity cannot be advisory."
    if evidence is None:
        return ""
    linked = [evidence[i] for i in finding.get("evidence_ids", []) if i in evidence]
    if any(e.get("outcome") == "mismatched" for e in linked):
        return "A cited run did not match its expectation, so the finding cannot be advisory."
    if any(usable_evidence(e, regression) for e in linked) or (finding.get("files") and not regression and finding["severity"] in ("LOW", "INFO")):
        return ""
    return "No recorded evidence supports the advisory class."


def check_policy(findings: List[Dict], evidence: Dict[str, Dict]) -> None:
    """Record in place which policy classes are refused. Such a finding counts as if it had no class."""
    for finding in findings:
        finding.pop("policy_refused", None)
        gap = policy_gap(finding, evidence)
        if gap:
            finding["policy_refused"] = gap


def advisory(finding: Dict) -> bool:
    return finding.get("policy_class") in ADVISORY and not finding.get("policy_refused") and not policy_gap(finding)


def optional_question(decision: Dict, findings: List[Dict]) -> bool:
    """A question that is only about advisory findings. The user may answer it; the verdict does not wait for it."""
    known = {f["id"]: f for f in findings}
    about = [known.get(i) for i in decision.get("finding_ids", [])]
    homes = [f and known.get(f.get("duplicate_of"), f) for f in about]
    return bool(about) and all(f and advisory(f) for f in homes) and not any(finding_rule(f) for f in about + homes)


def normalise(model: Dict) -> None:
    """Downgrade unsupported claims in place, recording why."""
    evidence = {e["id"]: e for e in model.get("evidence", [])}
    check_policy(model.get("findings", []), evidence)
    for req in model.get("requirements", []):
        req.setdefault("status", "UNVERIFIED")
        reason = None
        if req["status"] == "PASS":
            executed = req.get("verification_method") in NEEDS_EXECUTION
            linked = [evidence[i] for i in req.get("evidence_ids", []) if i in evidence]
            if not linked:
                reason = "Claimed PASS without any recorded evidence."
            elif not any(usable_evidence(e, executed) for e in linked):
                reason = ("Claimed PASS, but no linked evidence shows a successful execution."
                          if executed else "Claimed PASS, but the linked evidence does not support it.")
            lacking = [d["id"] for d in model.get("dependencies", []) if d["status"] != "available" and (not d["requirement_ids"] or req["id"] in d["requirement_ids"])]
            if lacking:
                req["dependency_ids"] = lacking
                reason = reason or "Something this requirement depends on was unavailable or not verified."
        elif req["status"] == "NOT_APPLICABLE" and not (req.get("notes") or "").strip():
            reason = "Marked not applicable without an explanation."
        if reason:
            req.update(claimed_status=req["status"], status="UNVERIFIED", downgrade_reason=reason)
    for finding in model.get("findings", []):
        backed = any(i in evidence for i in finding.get("evidence_ids", [])) or finding.get("files")
        if finding["state"] == "confirmed" and not backed:
            finding.update(state="potential", downgrade_reason="Reported as confirmed without evidence or a file reference.")
    for check in model.get("checks", []):
        linked = [evidence[i] for i in check.get("evidence_ids", []) if i in evidence]
        if check["status"] == "passed" and check["basis"] == "executed" and \
                not any(usable_evidence(e, True) for e in linked):
            check.update(basis="inferred", downgrade_reason="No recorded execution supports this check.")


def live_findings(model: Dict) -> List[Dict]:
    """Findings that count. A merged one still does if it is a regression and the kept one is not, or if the user
    approved the kept one: the approval covers only a scope finding about the same files."""
    kept = {f["id"]: f for f in model.get("findings", [])}

    def counts(finding):
        home = kept.get(finding.get("duplicate_of"))
        return not finding.get("duplicate_of") or not home or (finding["category"] == "regression" and home["category"] != "regression") or (
            _approved(home) and not _approved(finding) and (finding["category"] != "scope" or not set(finding.get("files", [])) <= set(home.get("files", []))))

    return [f for f in model.get("findings", []) if counts(f)]


def needs_class(finding: Dict) -> bool:
    """Every finding that someone may have to act on. The scope rules judge scope findings; older problems do not count."""
    return finding["state"] != "pre_existing" and finding["category"] != "scope" and not finding.get("policy_class")


def handling(finding: Dict, live: List[Dict]) -> str:
    """How the verdict treats a finding, the same word in every report format."""
    if finding.get("duplicate_of") and finding not in live:
        return "MERGED"
    if finding["state"] == "pre_existing":
        return "PRE_EXISTING"
    if finding.get("policy_class"):
        return "CLASSIFIED"
    if finding.get("policy_refuted"):
        return "REFUTED"
    return "SCOPE_RULE" if finding["category"] == "scope" else "UNCLASSIFIED"


def _confidence(model: Dict) -> str:
    """How far the verification can be relied on. Independent of how risky the task is and how bad the findings are."""
    process, coverage = model.get("process", {}), model["metrics"]["evidence_coverage"]
    open_items = [r for r in model.get("requirements", []) if r.get("mandatory", True) and r["status"] in ("UNVERIFIED", "BLOCKED")]
    if open_items or coverage["missing"] or not coverage["total"] or process.get("workspace_changed") or model.get("mode") == "targeted":
        return "LOW"
    people = process.get("reviewers", [])
    complete = coverage["full"] == coverage["total"] and not model["metrics"]["unsupported_claims"]["total"]
    return "HIGH" if complete and people and all(r["independent"] for r in people) else "MEDIUM"


def _approved(finding: Dict) -> bool:
    return finding["category"] == "scope" and (finding.get("resolution") or {}).get("status") == "approved"


def finding_rule(item: Dict):
    """(rule, level) that a finding triggers on its own, or None if it does not affect the verdict."""
    severity, state, policy = item["severity"], item["state"], item.get("policy_class")
    regression = item["category"] == "regression" or policy == "VERIFIED_REGRESSION"
    if state == "pre_existing" or _approved(item):
        return None
    if state == "confirmed" and regression and severity in MATERIAL and not advisory(item):
        return "confirmed_regression", "FAIL"
    if state == "confirmed" and severity in SEVERE:
        return ("scope_violation" if item["category"] == "scope" else "confirmed_defect"), "FAIL"
    if item["category"] == "scope" and OUT_OF_SCOPE & set(item.get("classification", [])):
        return "unrequested_change", "NEEDS_REVIEW"
    if advisory(item):
        return None
    if severity in MATERIAL or policy in BLOCKING or (state == "confirmed" and regression):
        return "open_finding", "NEEDS_REVIEW"
    return None


def _reasons(model: Dict) -> List[Dict]:
    out: List[Dict] = []

    def add(rule, level, text, refs=(), subject=""):
        out.append({"rule": rule, "level": level, "text": text, "subject": subject, "refs": list(refs)})

    evidence = {e["id"]: e for e in model.get("evidence", [])}
    requirements = model.get("requirements", [])
    mandatory = [r for r in requirements if r.get("mandatory", True)]
    for req in requirements:
        status, must, rid = req["status"], req in mandatory, req["id"]
        if status in ("FAIL", "PARTIAL"):
            word = "is not satisfied" if status == "FAIL" else "is only partly implemented"
            add("mandatory_requirement" if must else "optional_requirement",
                "FAIL" if must else "NEEDS_REVIEW", "%s %s: %s" % (rid, word, req["text"]), [rid], req["text"])
        elif status == "BLOCKED":
            add("requirement_blocked", "BLOCKED" if must else "NEEDS_REVIEW",
                "%s could not be verified because of a blocker: %s" % (rid, req["text"]), [rid], req["text"])
        elif status == "UNVERIFIED":
            add("requirement_unverified", "NEEDS_REVIEW", "%s remains unverified: %s" % (rid, req["text"]), [rid], req["text"])
        if (req.get("adjudication") or {}).get("refused"):
            add("adjudication_unsupported", "NEEDS_REVIEW", "A better result for %s was refused: %s" % (rid, req["adjudication"]["refused"]), [rid], req["text"])
    if not [r for r in mandatory if r["status"] != "NOT_APPLICABLE"]:
        add("no_requirements", "NEEDS_REVIEW", "No applicable mandatory requirement was identified, so completion cannot be confirmed.")

    for item in live_findings(model):
        fid, title, found = item["id"], item["title"], finding_rule(item)
        if (item.get("adjudication") or {}).get("refused") and found:
            add("adjudication_unsupported", "NEEDS_REVIEW", "A better result for %s was refused: %s" % (fid, item["adjudication"]["refused"]), [fid], title)
        if found:
            word = {"confirmed_regression": "confirmed regression", "unrequested_change": "unrequested change",
                    "open_finding": "finding" if item["state"] == "confirmed" else "potential issue"}.get(found[0], item["severity"])
            add(found[0], found[1], "%s %s: %s" % (fid, word, title), [fid], title)

    for item in model.get("dependencies", []):
        waiting = [r["id"] for r in requirements if r.get("dependency_ids") and item["id"] in r["dependency_ids"]]
        if waiting:
            add("dependency_unverified", "NEEDS_REVIEW", "%s (%s) was %s, but %s depends on it." % (item["id"], item["name"], item["status"], ", ".join(waiting)),
                [item["id"]] + waiting, item["name"])

    for check in model.get("checks", []):
        cid, required = check["id"], check.get("required", True)
        if check.get("pre_existing_failure"):
            continue
        if check["status"] == "failed":
            fatal = required and check["basis"] == "executed"
            add("failed_check", "FAIL" if fatal else "NEEDS_REVIEW", "%s failed: %s" % (cid, check["name"]), [cid], check["name"])
        elif required and check["status"] == "not_applicable" and check.get("reviewer") == "scope":
            continue  # scope_gap() judges it
        elif required and check["status"] != "passed":
            add("check_incomplete", "NEEDS_REVIEW", "%s did not complete (%s): %s" % (cid, check["status"], check["name"]), [cid], check["name"])
        elif required and check.get("downgrade_reason"):
            add("check_unsupported", "NEEDS_REVIEW", "%s has no recorded execution: %s" % (cid, check["name"]), [cid], check["name"])

    for blocker in model.get("blockers", []):
        add("blocker", "BLOCKED" if blocker["essential"] else "NEEDS_REVIEW", blocker["description"], blocker.get("requirement_ids", []), blocker["description"])
    for decision in model.get("decisions", []):
        if not decision["resolved"] and not optional_question(decision, model.get("findings", [])):
            add("open_decision", "NEEDS_REVIEW", decision["question"], decision.get("finding_ids", []), decision["question"])
    for assumption in model.get("assumptions", []):
        if assumption["needs_confirmation"]:
            add("assumption", "NEEDS_REVIEW", "Unconfirmed assumption: %s" % assumption["text"], (), assumption["text"])
    for text in model.get("ambiguities", []):
        if text["material"]:
            add("ambiguity", "NEEDS_REVIEW", "Ambiguous requirement: %s" % text["text"], (), text["text"])
    for conflict in model.get("conflicts", []):
        add("reviewer_conflict", "NEEDS_REVIEW", "Reviewers disagree on %s (%s) and it was not adjudicated." % (
            conflict["requirement_id"], ", ".join(conflict["statuses"])), [conflict["requirement_id"]], ", ".join(conflict["statuses"]))
    for item in model.get("evidence", []):
        if item.get("integrity") == "failed":
            add("evidence_integrity", "NEEDS_REVIEW", "%s no longer matches its recorded hash." % item["id"], [item["id"]])
    from . import metrics
    facts = metrics._Facts(model)
    against = {e["id"] for e in model.get("evidence", []) if e.get("outcome") == "mismatched"}
    claims = [(r, set(facts.failures(r)["against"])) for r in requirements if "PASS" in (r["status"], r.get("claimed_status"))]
    claims += [(c, against) for c in model.get("checks", []) if c["status"] == "passed"]
    for claim, wrong in claims:
        for ref in sorted(wrong & against & set(claim.get("evidence_ids", []))):
            add("contradicting_evidence", "NEEDS_REVIEW", "%s is reported as passed, but %s did not match its expectation." % (
                claim["id"], ref), [claim["id"], ref], "%s, %s" % (claim["id"], ref))
    process = model.get("process", {})
    if process.get("workspace_changed"):
        add("stale_review", "NEEDS_REVIEW", "The workspace changed after this review started; the results may be out of date.")
    if model.get("mode") == "targeted":
        add("targeted_scope", "NEEDS_REVIEW", "Targeted review only (%s); this is not a complete verification." % (
            ", ".join(process.get("reviewed", [])) or "partial"))
    else:
        missing = [name for name in REVIEWS[model.get("mode", "standard")] if name not in process.get("reviewed", [])]
        if missing:
            add("incomplete_review", "NEEDS_REVIEW", "These reviews were not performed: %s" % ", ".join(missing), (), ", ".join(missing))
    if "scope" in process.get("reviewed", []):
        _scope_reasons(model, add)
        gap = scope_gap([c for c in model.get("checks", []) if c.get("reviewer") == "scope"], model.get("changes", {}).get("repositories", []))
        if gap and model.get("claims_found") is not None:  # runs made by 1.0.x keep the rules they were made with
            add("scope_check_missing", "NEEDS_REVIEW", gap)
    lost = [f["path"] for r in model.get("changes", {}).get("repositories", []) for f in r["files"]
            if f.get("lost_user_changes")]
    if lost:
        add("user_changes_lost", "NEEDS_REVIEW", "Uncommitted work that existed at the baseline is gone or replaced: %s" % ", ".join(lost[:5]), lost[:5])
    return out


def file_labels(repositories: List[Dict]) -> Dict:
    """Names a review may use for each changed file. A path that changed in several repositories needs a prefix."""
    paths = Counter(f["path"] for r in repositories for f in r["files"])
    folders = Counter(os.path.basename(r["root"]) for r in repositories)
    labels = {}
    for repo in repositories:
        folder = os.path.basename(repo["root"])
        for item in repo["files"]:
            names = ["%s/%s" % (repo["root"], item["path"])]
            if paths[item["path"]] == 1:
                names.append(item["path"])
            if folders[folder] == 1:
                names.append("%s/%s" % (folder, item["path"]))
            labels[repo["root"], item["path"]] = names
    return labels


def scope_gap(checks: List[Dict], repositories: List[Dict]) -> str:
    """Why these checks of the scope review are no explicit scope verification, or "". Other rules judge their results."""
    checks = [c for c in checks if c.get("required", True) and not c.get("pre_existing_failure")]
    if any(c["status"] != "not_applicable" for c in checks):
        return ""
    if not checks:
        return "The scope review contains no required scope check."
    if any(f.get("attribution") != "pre_existing" for r in repositories for f in r["files"]):
        return "The scope check is marked not applicable although files changed."
    if not all((c.get("notes") or "").strip() for c in checks):
        return "The scope check is marked not applicable without an explanation."
    return ""


def _scope_reasons(model: Dict, add) -> None:
    """Every changed file must be classified, and out-of-scope files need a finding. A finding that calls the change out
    of scope also covers them under another category, such as regression, as long as it (or the one it was merged into)
    affects the verdict."""
    known = {f["id"]: f for f in model.get("findings", [])}

    def covers(f):
        return f["category"] == "scope" or (bool(OUT_OF_SCOPE & set(f.get("classification", [])))
                                            and bool(finding_rule(f) or finding_rule(known.get(f.get("duplicate_of"), f))))

    cited = {re.sub(r":\d[\d,:-]*$", "", path) for f in known.values() if covers(f) for path in f.get("files", [])}
    unclassified, uncited = [], []
    repositories = model.get("changes", {}).get("repositories", [])
    labels = file_labels(repositories)
    for repo in repositories:
        for item in repo["files"]:
            names = labels[repo["root"], item["path"]]
            if item.get("attribution") == "pre_existing" or cited & set(names):
                continue
            if not item.get("classification"):
                unclassified.append(names[-1])
            elif OUT_OF_SCOPE & set(item["classification"]):
                uncited.append(names[-1])
    if unclassified:
        add("unclassified_change", "NEEDS_REVIEW", "%d changed file(s) were not classified: %s" % (
            len(unclassified), ", ".join(unclassified[:5])), unclassified[:5], str(len(unclassified)))
    if uncited:
        add("unrequested_change", "NEEDS_REVIEW", "Unrequested change without a finding: %s" % ", ".join(uncited[:5]),
            uncited[:5], ", ".join(uncited[:5]))


def compute(model: Dict) -> Dict:
    """Normalise the model in place, add its metrics and return the verdict block."""
    from . import metrics  # it uses the evidence rules defined here

    normalise(model)
    metrics.settle(model)
    found = _reasons(model)
    model["metrics"] = metrics.collect(model)
    for claim in metrics.blocking(model["metrics"], found, bool(model.get("process", {}).get("workspace_changed"))):
        rule = "contradicted_claim" if claim["status"] == "CONTRADICTED" else "unsupported_claim"
        found.append({"rule": rule, "level": "NEEDS_REVIEW", "subject": claim["claim"],
                      "refs": [claim["id"]] + [r for r in claim["refs"] if r != claim["id"]],
                      "text": "%s claims completion without proof: %s — %s" % (claim["id"], claim["claim"], claim["missing_evidence"])})
    named = {ref for reason in found for ref in reason["refs"]}
    for item in metrics.untested(model):
        if item["id"] not in named:
            text = item.get("text") or item["name"]
            found.append({"rule": "behavior_unverified", "level": "NEEDS_REVIEW", "subject": text, "refs": [item["id"]],
                          "text": "%s is reported as passed, but no recorded run confirmed the behavior: %s" % (item["id"], text)})
    reasons = sorted(found, key=lambda r: PRECEDENCE.index(r["level"]))
    overall = reasons[0]["level"] if reasons else "PASS"
    applicable = [r for r in model.get("requirements", []) if r["status"] != "NOT_APPLICABLE"]
    run = [c for c in model.get("checks", []) if c["basis"] == "executed" and c["status"] in ("passed", "failed")]
    live = live_findings(model)
    for finding in model.get("findings", []):
        finding["policy_handling"] = handling(finding, live)
    counted = [f["severity"] for f in live if f["state"] != "pre_existing" and not _approved(f)]
    worst = min(counted, key=("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO").index) if counted else "NONE"
    return {"overall": overall, "finding_severity": worst, "confidence": _confidence(model), "recommendation": RECOMMENDATION[overall], "reasons": reasons, "counts": {
        "requirements_passed": sum(r["status"] == "PASS" for r in applicable),
        "requirements_total": len(applicable),
        "checks_passed": sum(c["status"] == "passed" for c in run), "checks_executed": len(run),
        "checks_total": len(model.get("checks", [])),
        "unexpected_changes": sum(f["category"] == "scope" and f["state"] != "pre_existing" and not _approved(f)
                                  and bool(OUT_OF_SCOPE & set(f.get("classification", []))) for f in live),
        "regressions_confirmed": sum(f["category"] == "regression" and f["state"] == "confirmed" and not advisory(f) for f in live),
        "regressions_potential": sum(f["category"] == "regression" and f["state"] in ("potential", "unverified") and not advisory(f) for f in live),
        "evidence": len(model.get("evidence", []))}}
