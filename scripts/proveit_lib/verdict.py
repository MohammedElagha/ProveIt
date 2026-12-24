"""Deterministic verdict rules. See references/verdict-rules.md for the prose version.

compute() first corrects claims that evidence does not support, then applies the rules.
Precedence: FAIL > BLOCKED > NEEDS_REVIEW > PASS.
"""
from __future__ import annotations

import os
import re
from collections import Counter
from typing import Dict, List

PRECEDENCE = ["FAIL", "BLOCKED", "NEEDS_REVIEW"]
RECOMMENDATION = {"PASS": "APPROVE", "NEEDS_REVIEW": "HOLD", "BLOCKED": "HOLD", "FAIL": "REJECT"}
MATERIAL = ("CRITICAL", "HIGH", "MEDIUM")
SEVERE = ("CRITICAL", "HIGH")
OUT_OF_SCOPE = {"OPTIONAL", "UNRELATED", "DESTRUCTIVE", "UNKNOWN"}
REVIEWS = {"quick": ("requirements", "scope", "functional"),
           "standard": ("requirements", "scope", "functional", "regression"),
           "deep": ("requirements", "scope", "functional", "regression")}
NEEDS_EXECUTION = ("execution", "test", "reconciliation")


def usable_evidence(item: Dict, executed_only: bool) -> bool:
    """Can this evidence item support a PASS?"""
    if item.get("integrity") == "failed" or item.get("outcome") == "mismatched":
        return False
    if item["execution_status"] == "executed" and not (item.get("observed") or "").strip():
        return False
    allowed = ("executed",) if executed_only else ("executed", "inspected")
    return item.get("execution_status") in allowed


def normalise(model: Dict) -> None:
    """Downgrade unsupported claims in place, recording why."""
    evidence = {e["id"]: e for e in model.get("evidence", [])}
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
    """Findings that count. A regression merged into another kind of finding still counts as a regression."""
    kinds = {f["id"]: f["category"] for f in model.get("findings", [])}
    return [f for f in model.get("findings", []) if not f.get("duplicate_of")
            or (f["category"] == "regression" and kinds.get(f["duplicate_of"]) != "regression")]


def _approved(finding: Dict) -> bool:
    return finding["category"] == "scope" and (finding.get("resolution") or {}).get("status") == "approved"


def _reasons(model: Dict) -> List[Dict]:
    out: List[Dict] = []

    def add(rule, level, text, refs=(), subject=""):
        out.append({"rule": rule, "level": level, "text": text, "subject": subject, "refs": list(refs)})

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
    if not [r for r in mandatory if r["status"] != "NOT_APPLICABLE"]:
        add("no_requirements", "NEEDS_REVIEW", "No applicable mandatory requirement was identified, so completion cannot be confirmed.")

    for item in live_findings(model):
        severity, state, fid, title = item["severity"], item["state"], item["id"], item["title"]
        if state == "pre_existing" or _approved(item):
            continue
        outside = OUT_OF_SCOPE & set(item.get("classification", []))
        if state == "confirmed" and item["category"] == "regression" and severity in MATERIAL:
            add("confirmed_regression", "FAIL", "%s confirmed regression: %s" % (fid, title), [fid], title)
        elif state == "confirmed" and severity in SEVERE:
            rule = "scope_violation" if item["category"] == "scope" else "confirmed_defect"
            add(rule, "FAIL", "%s %s: %s" % (fid, severity, title), [fid], title)
        elif item["category"] == "scope" and outside:
            add("unrequested_change", "NEEDS_REVIEW", "%s unrequested change: %s" % (fid, title), [fid], title)
        elif severity in MATERIAL or (state == "confirmed" and item["category"] == "regression"):
            word = "finding" if state == "confirmed" else "potential issue"
            add("open_finding", "NEEDS_REVIEW", "%s %s: %s" % (fid, word, title), [fid], title)

    for check in model.get("checks", []):
        cid, required = check["id"], check.get("required", True)
        if check.get("pre_existing_failure"):
            continue
        if check["status"] == "failed":
            fatal = required and check["basis"] == "executed"
            add("failed_check", "FAIL" if fatal else "NEEDS_REVIEW", "%s failed: %s" % (cid, check["name"]), [cid], check["name"])
        elif required and check["status"] != "passed":
            add("check_incomplete", "NEEDS_REVIEW", "%s did not complete (%s): %s" % (cid, check["status"], check["name"]), [cid], check["name"])
        elif required and check.get("downgrade_reason"):
            add("check_unsupported", "NEEDS_REVIEW", "%s has no recorded execution: %s" % (cid, check["name"]), [cid], check["name"])

    for blocker in model.get("blockers", []):
        add("blocker", "BLOCKED" if blocker["essential"] else "NEEDS_REVIEW", blocker["description"], blocker.get("requirement_ids", []), blocker["description"])
    for decision in model.get("decisions", []):
        if not decision["resolved"]:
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
    against = {e["id"] for e in model.get("evidence", []) if e.get("outcome") == "mismatched"}
    claims = [r for r in requirements if r["status"] == "PASS"] + [c for c in model.get("checks", []) if c["status"] == "passed"]
    for claim in claims:
        for ref in sorted(against & set(claim.get("evidence_ids", []))):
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


def _scope_reasons(model: Dict, add) -> None:
    """Every changed file must be classified, and out-of-scope files need a finding."""
    cited = {re.sub(r":\d+(?:-\d+)?$", "", path) for f in model.get("findings", []) if f["category"] == "scope"
             for path in f.get("files", [])}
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
    """Normalise the model in place and return the verdict block."""
    normalise(model)
    reasons = sorted(_reasons(model), key=lambda r: PRECEDENCE.index(r["level"]))
    overall = reasons[0]["level"] if reasons else "PASS"
    applicable = [r for r in model.get("requirements", []) if r["status"] != "NOT_APPLICABLE"]
    run = [c for c in model.get("checks", []) if c["basis"] == "executed" and c["status"] in ("passed", "failed")]
    live = live_findings(model)
    return {"overall": overall, "recommendation": RECOMMENDATION[overall], "reasons": reasons, "counts": {
        "requirements_passed": sum(r["status"] == "PASS" for r in applicable),
        "requirements_total": len(applicable),
        "checks_passed": sum(c["status"] == "passed" for c in run), "checks_executed": len(run),
        "checks_total": len(model.get("checks", [])),
        "unexpected_changes": sum(f["category"] == "scope" and f["state"] != "pre_existing" and not _approved(f)
                                  and bool(OUT_OF_SCOPE & set(f.get("classification", []))) for f in live),
        "regressions_confirmed": sum(f["category"] == "regression" and f["state"] == "confirmed" for f in live),
        "regressions_potential": sum(f["category"] == "regression" and f["state"] in ("potential", "unverified") for f in live),
        "evidence": len(model.get("evidence", []))}}
