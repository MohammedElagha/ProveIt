"""Derive the decision-oriented view shared by every output format."""
from __future__ import annotations

from typing import Dict, List

from .i18n import Words
from .verdict import OUT_OF_SCOPE, advisory, live_findings, optional_question


def metric_rows(metrics: Dict, words: Words) -> List:
    """(key, result, details) for each metric, in a fixed order."""
    rows = []
    for key, states in (("claim_precision", ("verified", "contradicted", "unsupported")),
                        ("evidence_coverage", ("full", "partial", "missing")),
                        ("behavioral_verification", ("passed", "failed", "not_tested")),
                        ("execution_provenance", ("verifiable", "stale", "unrelated", "unverifiable")),
                        ("unsupported_claims", ("critical", "high", "medium", "low"))):
        item = metrics[key]
        share = item.get("percent", item["total"])
        result = str(share) if "percent" not in item else words("undefined") if isinstance(share, str) else "%g%%" % share
        rows.append((key, result, " · ".join("%s: %d" % (words.value(s.upper()), item[s]) for s in states)))
    return rows


def ruling(item: Dict, words: Words) -> str:
    """Why a finding or requirement was decided differently, what it was before and what the decision rests on."""
    found = item.get("adjudication")
    if not found:
        return ""
    parts = [words.fixed(found["rationale"])]
    if found.get("refused"):
        parts.append(words("refused", words.fixed(found["refused"])))
    if found.get("original_state"):
        before = [words.value(v) for v in (found.get("original_severity"), found["original_state"]) if v]
        parts.append(words("originally", words.comma.join(before + ([words.value(found["original_policy_class"])] if found.get("original_policy_class") else []) + found.get("original_evidence_ids", []))))
    if found.get("evidence_ids"):
        parts.append(words("rests_on", words.comma.join(found["evidence_ids"])))
    if found.get("history"):
        steps = [words.comma.join([words.value(h[k]) for k in ("severity", "state", "policy_class", "status") if k in h] + [words.fixed(h["rationale"])] * ("rationale" in h) + h.get("evidence_ids", [])) for h in found["history"]]
        parts.append(words("earlier_versions", "; ".join(s for s in steps if s)))
    return " · ".join(parts)


def metric_notes(model: Dict, words: Words) -> Dict[str, List]:
    """What needs attention behind the numbers, the same in every format: {problems: [claim lines], notes: [(label, text)]}."""
    metrics = model["metrics"]
    problems = []
    for c in metrics["unsupported_claims"]["items"]:
        refs = [r for r in dict.fromkeys(c["requirement_ids"] + c["refs"] + c["related_claims"]) if r != c["id"]]
        problems.append({"id": c["id"], "status": c["status"], "severity": c["severity"], "claim": c["claim"],
                         "text": words.fixed(c["missing_evidence"]), "refs": refs})
    notes = []
    origin, found = metrics["execution_provenance"], metrics["claim_precision"].get("extraction")
    if origin["issues"]:
        notes.append((words("execution_provenance"), "; ".join("%s %s%s" % (
            i["evidence_id"], words.value(i["status"]), " (%s)" % ", ".join(i["missing"]) if i["missing"] else "") for i in origin["issues"])))
    if origin.get("superseded"):
        notes.append((words("earlier_failure"), "; ".join("%s → %s (%s)" % (i["evidence_id"], i["superseded_by"], i["requirement_id"]) for i in origin["superseded"])))
    if model.get("dependencies"):
        notes.append((words("dependencies"), "; ".join("%s %s: %s%s" % (
            d["id"], d["name"], words.value(d["status"].upper()), " (%s)" % ", ".join(d["requirement_ids"]) if d["requirement_ids"] else "") for d in model["dependencies"])))
    if found:
        where = found["sources"]
        text = words("not_searched") if not found["searched"] else ". ".join((
            words("found_line", found["total"], found["ambiguous"], found["linked"], found["automatic"], found["dismissed"], found["open"]),
            words("found_where", where.get("files", 0), where.get("commits", 0), where.get("messages", 0))))
        notes.append((words("claims_found"), " ".join([text.rstrip(".") + "."] + [words.fixed(t) for t in found["limitations"]])))
        notes += [("%s %s" % (words("dismissed"), d["id"]), "%s — %s" % (d["claim"], d["rationale"])) for d in found["dismissals"]]
    return {"problems": problems, "notes": notes}


def handling(finding: Dict, words: Words) -> str:
    """One sentence on why a finding without a policy class of its own counts or does not count."""
    how = finding.get("policy_handling", "CLASSIFIED")
    return "" if how == "CLASSIFIED" else words("handling_" + how, finding.get("duplicate_of", ""))


def build(model: Dict) -> Dict:
    words = Words(model["language"])
    counts = model["verdict"]["counts"]
    live = live_findings(model)
    open_scope = [f for f in live if f["category"] == "scope" and f["state"] != "pre_existing"
                  and OUT_OF_SCOPE & set(f.get("classification", []))
                  and (f.get("resolution") or {}).get("status") != "approved"]
    gaps = [r for r in model["requirements"] if r["status"] not in ("PASS", "NOT_APPLICABLE")]
    delivered = model["summary"]["delivered"] or [r["text"] for r in model["requirements"] if r["status"] in ("PASS", "PARTIAL")]
    open_decisions = [d for d in model["decisions"] if not d["resolved"]]
    optional = [d for d in open_decisions if optional_question(d, model["findings"])]
    open_decisions = [d for d in open_decisions if d not in optional]
    covered = {i for d in model["decisions"] for i in d.get("finding_ids", [])}
    decisions = [d["question"] for d in open_decisions]
    decisions += [words("scope_decision", f["title"]) for f in open_scope if f["id"] not in covered]
    decisions += [a["text"] for a in model["assumptions"] if a["needs_confirmation"]]
    regressions = words.comma.join((words("n_confirmed", counts["regressions_confirmed"]),
                              words("n_potential", counts["regressions_potential"])))
    if "regression" not in model["process"]["reviewed"]:
        # Zero would read as "looked for and found none".
        found = counts["regressions_confirmed"] + counts["regressions_potential"]
        regressions = regressions + words.comma + words("no_regression_review") if found else words("no_regression_review")
    checks = words("n_passed", counts["checks_passed"], counts["checks_executed"])
    if counts["checks_total"] > counts["checks_executed"]:
        checks += words.comma + words("n_not_run", counts["checks_total"] - counts["checks_executed"])
    overall = model["verdict"]["overall"]
    actions: List[str] = []
    for finding in live:
        if finding["state"] != "pre_existing" and (finding.get("resolution") or {}).get("status") != "approved" \
                and finding["recommended_action"] not in actions:
            actions.append(finding["recommended_action"])
    actions += [b["needed"] for b in model["blockers"] if b["needed"] not in actions]
    return {
        "words": words, "overall": overall, "metrics": metric_rows(model["metrics"], words) if model.get("metrics") else [],
        "metric_notes": metric_notes(model, words) if model.get("metrics") else {"problems": [], "notes": []},
        "stats": [(words("requirements"), words("n_verified", counts["requirements_passed"], counts["requirements_total"])),
                  (words("checks"), checks),
                  (words("unexpected"), str(counts["unexpected_changes"])),
                  (words("regressions"), regressions),
                  (words("evidence"), words("n_artifacts", counts["evidence"]))]
                 + ([(words("finding_severity"), words("none") if model["verdict"]["finding_severity"] == "NONE" else words.value(model["verdict"]["finding_severity"])),
                     (words("confidence"), words.value(model["verdict"]["confidence"]))] if "confidence" in model["verdict"] else []),
        "works": [r["text"] for r in model["requirements"] if r["status"] == "PASS"],
        "delivered": delivered, "gaps": gaps, "scope": open_scope,
        "regressions": [f for f in live if f["category"] == "regression" and f["state"] == "confirmed" and not advisory(f)],
        "defects": [f for f in live if f["category"] not in ("scope", "regression") and f["state"] == "confirmed"
                    and f["severity"] not in ("LOW", "INFO") and not advisory(f)],
        "advisories": ["%s [%s] %s" % (f["id"], words.value(f["policy_class"]), f["title"]) for f in live if advisory(f) and f["state"] != "pre_existing"]
                      + [d["question"] for d in optional],
        "tested": [c for c in model["checks"] if c["basis"] == "executed"],
        "decisions": decisions, "actions": actions,
        "recommendation": words("rec_APPROVE" if overall == "PASS" else "rec_" + overall),
        "note": model["summary"].get("recommendation", ""),
    }
