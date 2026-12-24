"""Verification runs: create, store reviewer submissions, assemble the final report model."""
from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path
from typing import Dict, List, Optional

from . import baseline as baselines
from . import changes, evidence, stack
from .fingerprint import sha256_file
from .redact import redact, redact_tree
from .schema import require_valid
from .signals import LEVELS
from .util import (ProveItError, check_id, create_exclusive, dump_json, new_id, now_iso, read_json,
                   secure_mkdir, state_dir, write_json)
from .verdict import compute, file_labels

SLOTS = {"intent": "intent", "synthesis": "synthesis", "review-requirements": "review", "review-scope": "review",
         "review-functional": "review", "review-regression": "review"}
SEVERITY = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"]
STATE_RANK = ["confirmed", "potential", "unverified", "pre_existing"]
# Worst first. A claimed failure outranks a claimed pass until it is adjudicated.
STATUS_RANK = ["FAIL", "PARTIAL", "BLOCKED", "UNVERIFIED", "PASS", "NOT_APPLICABLE"]


def runs_dir() -> Path:
    return state_dir() / "runs"


def run_path(run_id: str) -> Path:
    path = runs_dir() / check_id(run_id, "run id")
    if not (path / "run.json").is_file():
        raise ProveItError("no such run: %s" % run_id)
    return path


def recent(paths=None) -> List[Dict]:
    """Runs newest first, optionally only those that cover one of the given paths."""
    wanted = None if paths is None else {str(root) for root in baselines.roots_for(paths)}
    found = []
    for file in runs_dir().glob("*/run.json"):
        try:
            run = read_json(file)
        except ProveItError:
            continue
        if wanted is None or wanted & set(run["roots"]):
            found.append((run["created_at"], file.stat().st_mtime_ns, dict(run, reported=(file.parent / "report.json").is_file())))
    return [item[2] for item in sorted(found, key=lambda i: i[:2], reverse=True)]


def create(paths, mode: str = "auto", baseline_id: Optional[str] = None, ref: Optional[str] = None,
           task: Optional[str] = None, spec: Optional[str] = None, lang: str = "en", session: str = "",
           visual: bool = False, focus: Optional[str] = None, demonstration: bool = False) -> Dict:
    paths = list(paths) or ["."]
    chosen, selection = None, {"reason": "comparison with %s requested" % ref if ref else "disabled",
                               "ambiguous": False, "alternatives": []}
    if baseline_id and baseline_id != "none":
        chosen = baselines.load(baseline_id)
        selection["reason"] = "selected explicitly"
    elif not ref and baseline_id != "none":
        picked = baselines.select(baselines.roots_for(paths), session)
        chosen = picked.pop("baseline")
        selection = picked
    spec_info = None
    if spec:
        if not Path(spec).is_file():
            raise ProveItError("spec file not found: %s" % spec)
        spec_info = {"path": str(Path(spec).resolve()), "sha256": sha256_file(Path(spec))}
    if chosen and len(paths) == 1:
        # A multi-repository baseline is reviewed as a whole.
        listed = [r["root"] for r in chosen["repositories"] if Path(r["root"]).is_dir()]
        if any(str(root) in listed for root in baselines.roots_for(paths)):
            paths = listed
    change_set = changes.collect(paths, chosen, ref)
    roots = [r["root"] for r in change_set["repositories"]]
    risk = change_set.pop("risk")
    record = {
        "schema_version": "1.0", "created_at": now_iso(), "session_id": session,
        "requested_mode": mode, "mode": risk["recommended_mode"] if mode == "auto" else mode,
        "demonstration": demonstration, "visual": visual, "language": lang, "task": redact(task or (chosen or {}).get("task") or "")[0],
        "focus": redact(focus or "")[0], "spec": spec_info, "ref": ref, "roots": roots,
        "baseline": {"id": (chosen or {}).get("id"), "created_at": (chosen or {}).get("created_at"),
                     "selection": selection},
        "risk": risk, "workspace_id": change_set["workspace_id"],
        "stack": {root: stack.detect(root) for root in roots},
    }
    for _ in range(5):
        run_id = new_id(record["task"] or Path(roots[0]).name)
        if create_exclusive(runs_dir() / run_id / "run.json", dump_json(dict(id=run_id, **record))):
            secure_mkdir(evidence.folder(runs_dir() / run_id))
            write_json(runs_dir() / run_id / "changes.json", change_set)
            return dict(id=run_id, **record)
    raise ProveItError("could not allocate a run id")


def _merge(stored: Dict, part: Dict) -> Dict:
    """Add a part to a stored document: lists grow, items with a known id are replaced, other fields are overwritten."""
    result = dict(stored)
    for key, value in part.items():
        if isinstance(value, list) and isinstance(result.get(key), list):
            ids = {item["id"] for item in value if isinstance(item, dict) and isinstance(item.get("id"), str)}
            value = [item for item in result[key] if not (isinstance(item, dict) and item.get("id") in ids)] + value
        result[key] = value
    return result


def put(run_id: str, slot: str, document, merge: bool = False) -> Path:
    """Validate and store a structured document. Text is redacted before it is written."""
    if slot not in SLOTS:
        raise ProveItError("unknown document %r (use %s)" % (slot, ", ".join(SLOTS)))
    path = run_path(run_id)
    if merge and isinstance(document, dict) and (path / (slot + ".json")).is_file():
        document = _merge(read_json(path / (slot + ".json")), document)
    require_valid(document, SLOTS[slot])
    if slot.startswith("review-"):
        if document["reviewer"] != slot[len("review-"):]:
            raise ProveItError("reviewer %r cannot submit %s" % (document["reviewer"], slot))
        for field in ("findings", "checks"):
            taken = {item["id"] for other in SLOTS if other.startswith("review-") and other != slot
                     and (path / (other + ".json")).is_file()
                     for item in read_json(path / (other + ".json")).get(field, [])}
            clash = taken & {item["id"] for item in document.get(field, [])}
            if clash:
                raise ProveItError("%s ids already used by another reviewer: %s" % (field, ", ".join(sorted(clash))))
    known = {p.stem for p in evidence.folder(path).glob("E*.json")}
    missing = sorted(set(_evidence_refs(document)) - known)
    if missing:
        raise ProveItError("unknown evidence ids: %s" % ", ".join(missing))
    write_json(path / (slot + ".json"), redact_tree(document))
    return path / (slot + ".json")


def _evidence_refs(value) -> List[str]:
    if isinstance(value, dict):
        own = list(value.get("evidence_ids", []))
        return own + [ref for key, item in value.items() if key != "evidence_ids" for ref in _evidence_refs(item)]
    if isinstance(value, list):
        return [ref for item in value for ref in _evidence_refs(item)]
    return []


def _optional(path: Path) -> Dict:
    return read_json(path) if path.is_file() else {}


def _merge_requirement(req: Dict, claims: List, adjudication: Optional[Dict], conflicts: List[Dict]) -> Dict:
    merged = dict(req, status="UNVERIFIED", evidence_ids=[], implementation=[], integration=[], gaps=[],
                  notes="", assessed_by={})
    for reviewer, claim in claims:
        merged["assessed_by"][reviewer] = claim["status"]
        for field in ("evidence_ids", "implementation", "integration", "gaps"):
            merged[field] += [v for v in claim.get(field, []) if v not in merged[field]]
        if claim.get("notes"):
            merged["notes"] = "\n".join(x for x in (merged["notes"], claim["notes"]) if x)
    # "I could not check" does not contradict a reviewer who did check.
    firm = {c["status"] for _, c in claims if c["status"] != "UNVERIFIED"}
    if firm:
        merged["status"] = min(firm, key=STATUS_RANK.index)
    if adjudication:
        merged["status"] = adjudication["status"]
        merged["adjudication"] = {"rationale": adjudication["rationale"], "claims": merged["assessed_by"]}
        merged["evidence_ids"] += [e for e in adjudication.get("evidence_ids", []) if e not in merged["evidence_ids"]]
        if adjudication["status"] == "NOT_APPLICABLE" and not merged["notes"]:
            merged["notes"] = adjudication["rationale"]
    elif len(firm) > 1:
        conflicts.append({"requirement_id": req["id"], "statuses": sorted(firm)})
    return merged


def assemble(run_id: str) -> Dict:
    """Merge everything recorded for a run into one report model with a computed verdict."""
    path = run_path(run_id)
    run, change_set = read_json(path / "run.json"), read_json(path / "changes.json")
    intent, synthesis = _optional(path / "intent.json"), _optional(path / "synthesis.json")
    reviews = [read_json(path / (s + ".json")) for s in SLOTS if s.startswith("review-") and (path / (s + ".json")).is_file()]
    items = evidence.load_all(path)
    limitations = list(synthesis.get("limitations", []))
    if not intent:
        limitations.append("No requirements were recorded for this run.")

    known = {r["id"] for r in intent.get("requirements", [])}
    adjudications = {a["requirement_id"]: a for a in synthesis.get("adjudications", [])}
    stray = {a["id"] for r in reviews for a in r.get("assessments", [])} | set(adjudications)
    if stray - known:
        raise ProveItError("assessments refer to unknown requirements: %s" % ", ".join(sorted(stray - known)))
    conflicts: List[Dict] = []
    requirements = [_merge_requirement(
        req, [(r["reviewer"], a) for r in reviews for a in r.get("assessments", []) if a["id"] == req["id"]],
        adjudications.get(req["id"]), conflicts) for req in intent.get("requirements", [])]

    findings = [dict(f, reviewer=r["reviewer"]) for r in reviews for f in r["findings"]]
    by_id = {f["id"]: f for f in findings}
    for update in synthesis.get("finding_updates", []):
        finding = by_id.get(update["id"])
        if not finding or (update.get("duplicate_of") and update["duplicate_of"] not in by_id):
            raise ProveItError("finding update refers to an unknown finding: %s" % update["id"])
        finding["adjudication"] = {"rationale": update["rationale"], "original_state": finding["state"],
                                   "original_severity": finding["severity"]}
        finding.update({k: update[k] for k in ("state", "severity", "duplicate_of", "resolution") if k in update})
    for finding in findings:
        target, hops = finding, 0
        while target.get("duplicate_of") and hops <= len(findings):
            target, hops = by_id[target["duplicate_of"]], hops + 1
        if hops > len(findings):
            raise ProveItError("duplicate_of forms a loop at %s" % finding["id"])
        if target is not finding:
            # Merging must never soften a result: the kept finding takes the worst severity and state.
            finding["duplicate_of"] = target["id"]
            target["severity"] = min(target["severity"], finding["severity"], key=SEVERITY.index)
            target["state"] = min(target["state"], finding["state"], key=STATE_RANK.index)
            for field in ("evidence_ids", "files"):
                target[field] = target.get(field, []) + [v for v in finding.get(field, []) if v not in target.get(field, [])]
    findings.sort(key=lambda f: (f["state"] == "pre_existing", SEVERITY.index(f["severity"]), f["id"]))

    risk = dict(run["risk"])
    override = synthesis.get("risk")
    if override and override["level"] != risk["level"]:
        verb = "raised" if LEVELS.index(override["level"]) > LEVELS.index(risk["level"]) else "lowered"
        risk.update(level=override["level"], computed_level=run["risk"]["level"],
                    adjustment="%s from %s: %s" % (verb, run["risk"]["level"], override["reason"]))
    try:
        changed = changes.workspace_id(run["roots"]) != run["workspace_id"]
    except ProveItError:
        changed = True
    rules = [c for r in reviews for c in r.get("change_classification", [])]
    labels = file_labels(change_set["repositories"])
    for repo in change_set["repositories"]:
        for item in repo["files"]:
            names = labels[repo["root"], item["path"]]
            rule = next((c for c in rules if any(fnmatchcase(n, p) for n in names for p in c["paths"])), None)
            if rule:
                item.update(classification=rule["classification"], reason=rule["reason"])
    slim = [dict(r, files=[{k: v for k, v in f.items() if k != "domains"} for f in r["files"]])
            for r in change_set["repositories"]]
    model = {
        "schema_version": "1.0", "run_id": run_id, "generated_at": now_iso(), "language": run["language"],
        "demonstration": bool(run.get("demonstration")), "mode": run["mode"],
        "task": {"title": intent.get("task") or run["task"] or "Unspecified task", "request": intent.get("request", ""),
                 "sources": intent.get("sources", []), "objective": intent.get("objective", ""),
                 "approved_decisions": intent.get("approved_decisions", [])},
        "summary": {"delivered": synthesis.get("delivered", []),
                    "recommendation": synthesis.get("recommendation", "")},
        "risk": risk, "requirements": requirements, "findings": findings,
        "checks": [dict(c) for r in reviews for c in r.get("checks", [])], "evidence": items,
        "blockers": synthesis.get("blockers", []), "decisions": synthesis.get("decisions", []),
        "assumptions": intent.get("assumptions", []) + synthesis.get("assumptions", []),
        "ambiguities": intent.get("ambiguities", []), "comparisons": synthesis.get("comparisons", []),
        "conflicts": conflicts, "baseline": run["baseline"],
        "changes": {"repositories": slim, "ref": run["ref"]},
        "process": {
            "reviewers": [{"name": r["reviewer"], "independent": r["independent"]} for r in reviews],
            "reviewed": [r["reviewer"] for r in reviews], "workspace_changed": changed,
            "limitations": limitations + ["%s: %s" % (r["reviewer"], text) for r in reviews for text in r.get("limitations", [])]},
    }
    model["verdict"] = compute(model)
    require_valid(_strip_checks(model), "report")
    return model


def _strip_checks(model: Dict) -> Dict:
    """The report adds bookkeeping to checks that the submission schema does not know."""
    return dict(model, checks=[{k: v for k, v in c.items() if k != "downgrade_reason"} for c in model["checks"]])
