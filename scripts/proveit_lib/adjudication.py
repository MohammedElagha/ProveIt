"""When may a recorded problem be dismissed or downgraded? Only with evidence that holds; a rationale is not enough."""
from __future__ import annotations

import os
from typing import Callable, Dict, List, Optional

from .verdict import BLOCKING, PRECEDENCE, RANK, finding_rule, usable_evidence

SEVERITY = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"]
STATE_RANK = ["confirmed", "potential", "unverified", "pre_existing"]
NO_EVIDENCE = "No evidence was cited."
NOT_EXECUTED = "The cited evidence is no successful recorded execution."
NOT_CURRENT = "The cited evidence is stale, comes from elsewhere or cannot be verified."
NOT_RELATED = "The cited evidence was not recorded for this item."
SAME_EVIDENCE = "The cited evidence is what the finding itself is based on."
WITHDRAWN = "The reviewer withdrew or softened this after submitting it."
_SAYS_NOTHING = {"true", "echo", "printf", ":", "sleep", "exit"}


def objection(cited: List[Dict], origin: Callable, item_id: str, executed: bool = True, own=(), linked: str = "about_ids") -> str:
    """Why the cited evidence does not justify a better result, or "" if one item does."""
    reason = NO_EVIDENCE
    for proof in cited:
        command = proof.get("command") or []
        if proof["id"] in own:
            reason = SAME_EVIDENCE
        elif not usable_evidence(proof, executed) or (executed and proof.get("outcome") != "matched") or (
                command and os.path.basename(command[0]) in _SAYS_NOTHING):
            reason = NOT_EXECUTED
        elif origin(proof)["status"] != "VERIFIABLE":
            reason = NOT_CURRENT
        elif item_id not in proof.get(linked, []):
            reason = NOT_RELATED
        else:
            return ""
    return reason


def level(finding: Dict) -> int:
    rule = finding_rule(finding)
    return PRECEDENCE.index(rule[1]) if rule else len(PRECEDENCE)


def softens(old: Dict, new: Dict) -> bool:
    """Does the new version of a finding that affects the verdict say less than the old one?"""
    return level(old) < len(PRECEDENCE) and (
        level(new) > level(old) or SEVERITY.index(new["severity"]) > SEVERITY.index(old["severity"]) or STATE_RANK.index(new["state"]) > STATE_RANK.index(old["state"]))


def update_finding(finding: Dict, update: Dict, evidence: Dict[str, Dict], origin: Callable, history=()) -> None:
    """Apply one update of the synthesis. Parts that need evidence and lack it are refused; everything stays on record."""
    cited = [evidence[i] for i in update.get("evidence_ids", []) if i in evidence]
    before = dict(finding)
    earlier = finding.get("adjudication") or {}
    record = {"rationale": update["rationale"], "original_state": earlier.get("original_state", finding["state"]),
              "original_severity": earlier.get("original_severity", finding["severity"]), "original_policy_class": earlier.get("original_policy_class", finding.get("policy_class")), "evidence_ids": update.get("evidence_ids", []),
              "original_evidence_ids": list(finding.get("evidence_ids", [])), "accepted": True}
    finding.update({k: update[k] for k in ("duplicate_of", "resolution") if k in update})
    for field in ("severity", "state", "policy_class"):
        if field in update:
            values = {field: update[field]}
            if field == "policy_class":
                values["policy_reason"] = update["rationale"]
            changed = dict(before, **values)
            changed.pop("policy_refused", None)
            why = objection(cited, origin, finding["id"], own=before.get("evidence_ids", [])) if softens(before, changed) else ""
            if why:
                record.update(accepted=False, refused=why)
            else:
                finding.update(values)
    if record["accepted"] and cited and "policy_class" not in update and finding["state"] in ("potential", "unverified") \
            and finding["severity"] in ("LOW", "INFO") and finding.get("policy_class") in BLOCKING and {"state", "severity"} & set(update):
        # Evidence refuted the problem, so the class that was given to it does not hold either.
        finding.pop("policy_class")
        finding["policy_refuted"] = True
    if earlier.get("refused") and record["accepted"] and not cited and "duplicate_of" not in update:
        record.update(accepted=False, refused=earlier["refused"])
    others = [h for h in list(earlier.get("history", [])) + list(history) if h]
    if others:
        record["history"] = others
    finding["adjudication"] = record


def _summary(item: Dict) -> Dict:
    return {k: item[k] for k in ("severity", "state", "policy_class", "status", "basis", "evidence_ids", "rationale", "duplicate_of") if k in item}


def _worst(versions: List[Dict], worse: Callable) -> Optional[Dict]:
    kept = None
    for item in versions:
        if kept is None or worse(item, kept):
            kept = item
    return kept


def restore(earlier: List[Dict], current: Dict, evidence: Dict[str, Dict], origin: Callable, methods: Dict[str, bool]) -> Dict:
    """A review with every finding, status and failed check that was dropped or softened later without evidence.

    earlier: the documents this review replaced, oldest first. methods: {requirement: whether it needs an execution}.
    """
    result = dict(current)

    def versions(field):
        out: Dict[str, List[Dict]] = {}
        for document in earlier:
            for item in document.get(field, []):
                out.setdefault(item["id"], []).append(item)
        return out

    def settle(field, worse, why):
        items = {i["id"]: i for i in current.get(field, [])}
        for ident, known in versions(field).items():
            old, new = _worst(known, worse), items.get(ident)
            if new is not None and not worse(old, new):
                continue
            refused = why(old, new) if new is not None else NO_EVIDENCE
            record = {"rationale": WITHDRAWN, "evidence_ids": (new or {}).get("evidence_ids", []), "accepted": not refused, "history": [_summary(k) for k in known]}
            if field == "findings":
                record.update(original_state=old["state"], original_severity=old["severity"], original_policy_class=old.get("policy_class"), original_evidence_ids=old.get("evidence_ids", []))
            if refused:
                record["refused"] = refused
            items[ident] = dict(old if refused else new, adjudication=record)
        if field in current or items:
            result[field] = list(items.values())

    cited = lambda item: [evidence[i] for i in item.get("evidence_ids", []) if i in evidence]
    settle("findings", lambda a, b: softens(a, b), lambda old, new: objection(cited(new), origin, new["id"], own=old.get("evidence_ids", [])))
    settle("assessments", lambda a, b: a["status"] in ("FAIL", "PARTIAL", "BLOCKED") and RANK.index(a["status"]) < RANK.index(b["status"]),
           lambda old, new: objection(cited(new), origin, new["id"], methods.get(new["id"], True), linked="requirement_ids"))
    counts = lambda c: c["status"] == "failed" and c["basis"] == "executed" and c.get("required", True) and not c.get("pre_existing_failure")
    settle("checks", lambda a, b: counts(a) and not counts(b),
           lambda old, new: "" if any(usable_evidence(e, True) and origin(e)["status"] == "VERIFIABLE" for e in cited(new)) else NOT_EXECUTED if cited(new) else NO_EVIDENCE)
    return result
