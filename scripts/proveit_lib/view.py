"""Derive the decision-oriented view shared by every output format."""
from __future__ import annotations

from typing import Dict, List

from .i18n import Words
from .verdict import OUT_OF_SCOPE, live_findings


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
        "words": words, "overall": overall,
        "stats": [(words("requirements"), words("n_verified", counts["requirements_passed"], counts["requirements_total"])),
                  (words("checks"), checks),
                  (words("unexpected"), str(counts["unexpected_changes"])),
                  (words("regressions"), regressions),
                  (words("evidence"), words("n_artifacts", counts["evidence"]))],
        "works": [r["text"] for r in model["requirements"] if r["status"] == "PASS"],
        "delivered": delivered, "gaps": gaps, "scope": open_scope,
        "regressions": [f for f in live if f["category"] == "regression" and f["state"] == "confirmed"],
        "defects": [f for f in live if f["category"] not in ("scope", "regression") and f["state"] == "confirmed"
                    and f["severity"] not in ("LOW", "INFO")],
        "tested": [c for c in model["checks"] if c["basis"] == "executed"],
        "decisions": decisions, "actions": actions,
        "recommendation": words("rec_APPROVE" if overall == "PASS" else "rec_" + overall),
        "note": model["summary"].get("recommendation", ""),
    }
