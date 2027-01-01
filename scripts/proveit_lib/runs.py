"""Verification runs: create, store reviewer submissions, assemble the final report model."""
from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path
from typing import Dict, List, Optional

from . import baseline as baselines
from . import adjudication, changes, claims, dependencies, evidence, signals, stack
from .adjudication import SEVERITY, STATE_RANK
from .fingerprint import HashCache, sha256_file
from .redact import is_sensitive_path, redact, redact_tree
from .schema import require_valid
from .signals import LEVELS
from .util import (ID_RE, ProveItError, check_id, create_exclusive, dump_json, new_id, now_iso, read_json,
                   secure_mkdir, state_dir, write_json)
from .metrics import origin as origin_of
from .verdict import NEEDS_EXECUTION, RANK, check_policy, compute, file_labels, live_findings, needs_class, advisory, policy_gap, scope_gap

SLOTS = {"intent": "intent", "synthesis": "synthesis", "review-requirements": "review", "review-scope": "review",
         "review-functional": "review", "review-regression": "review"}
MODES = ["quick", "standard", "deep"]
SAID_LIMIT = 512 * 1024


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
           visual: bool = False, focus: Optional[str] = None, demonstration: bool = False,
           said: Optional[str] = None) -> Dict:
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
    change_set = changes.collect(paths, chosen, ref, task or (chosen or {}).get("request") or (chosen or {}).get("task") or "")
    roots = [r["root"] for r in change_set["repositories"]]
    risk = change_set.pop("risk")
    statements = _statements(change_set, said, session, (chosen or {}).get("id"))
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
            write_json(runs_dir() / run_id / "claims.json", statements)
            return dict(id=run_id, **record)
    raise ProveItError("could not allocate a run id")


def _statements(change_set: Dict, said: Optional[str], session: str, baseline_id: Optional[str]) -> Dict:
    """Completion claims from the change itself, a file with the implementer's words, and the messages the Stop hook saw."""
    found = [r.pop("claims", {}) for r in change_set["repositories"]]
    groups, others = [g for f in found for g in f.get("groups", [])], []
    sources = {"files": sum(f.get("files", 0) for f in found), "commits": sum(f.get("commits", 0) for f in found), "messages": 0}
    if said:
        file = Path(said)
        if not file.is_file() or is_sensitive_path(str(file.resolve())) or file.stat().st_size > SAID_LIMIT:
            raise ProveItError("cannot read the implementer's statement (a text file of at most %d KB): %s" % (SAID_LIMIT >> 10, said))
        words = file.read_text(encoding="utf-8", errors="replace").splitlines()
        groups.append(claims.find(words, "message", message=True))
        others += claims.unmatched(words)
        sources["messages"] += 1
    marker = state_dir() / "sessions" / (session + ".json")
    if session and baseline_id and ID_RE.match(session) and marker.is_file():
        state = read_json(marker)
        if state.get("baseline") == baseline_id and "claims" in state:
            groups.append(state["claims"])
            others += state.get("unmatched", [])
            sources["messages"] += state.get("messages", 0)
    result = claims.combine(groups, others)
    limits = [text for f in found for text in f.get("limitations", [])]
    if any(not f for f in found) or not found:
        limits.append("Without a baseline or Git, changed text cannot be searched for completion claims.")
    if not sources["messages"]:
        limits.append("No message of the implementer was available to the script.")
    if result["not_listed"]:
        limits.append("%d more completion claims were found but not listed." % result["not_listed"])
    if result["unmatched"]:
        limits.append("Other statements of the implementer matched no pattern and were left to the reviewer.")
    return dict(result, sources=sources, limitations=limits)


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
    if slot.startswith("review-"):
        _require_support(path, slot, document)
        _require_class(path, document["findings"])
        recorded = {e["id"]: e for e in evidence.load_all(path)} if any(f.get("policy_class") for f in document["findings"]) else {}
        for finding in document["findings"]:
            gap = policy_gap(finding, recorded)
            if gap:
                raise ProveItError("%s: %s Give policy_reason and evidence_ids that show it, or use a class that counts" % (finding["id"], gap))
    document, target = dependencies.mask(path)(redact_tree(document)), path / (slot + ".json")
    if slot != "intent" and target.is_file():
        before = read_json(target)
        if before != document:  # nothing that was submitted disappears
            secure_mkdir(path / "history")
            number = 1
            while not create_exclusive(path / "history" / ("%s-%03d.json" % (slot, number)), dump_json(dict(before, replaced_at=now_iso()))):
                number += 1
    write_json(target, document)
    if slot == "intent":
        _route(path, document)
    return target


def _route(path: Path, intent: Dict) -> None:
    """Assess the risk again now that the request is known. It can only rise, and with it the mode, unless the user chose one."""
    run = read_json(path / "run.json")
    words = "\n".join([run["task"], intent["request"]] + [r["text"] for r in intent["requirements"]])
    found, risk, stated = changes.assess(read_json(path / "changes.json")["repositories"], words), dict(run["risk"]), intent.get("risk")
    if (LEVELS.index(found["level"]), found["score"]) > (LEVELS.index(risk["level"]), risk["score"]):
        risk = found
    if stated and LEVELS.index(stated["level"]) > LEVELS.index(risk["level"]):
        factor = "stated by the coordinator: %s" % stated["reason"]
        risk.update(level=stated["level"], recommended_mode=signals.MODE_FOR[stated["level"]],
                    reasons=risk["reasons"] + [{"factor": factor, "weight": 0, "critical": False, "files": []}])
    mode = run["mode"]
    if run["requested_mode"] == "auto":
        mode = max(mode, risk["recommended_mode"], key=MODES.index)
    if risk != run["risk"] or mode != run["mode"]:
        write_json(path / "run.json", dict(run, risk=risk, mode=mode))


def _reassess(run: Dict, findings: List[Dict], override: Optional[Dict]) -> Dict:
    """The risk of the task after the review. Confirmed harm raises it; a model may raise it further, and lower it only
    while neither a critical domain nor a confirmed finding stands against that."""
    first = run["risk"]["level"]
    floor = signals.finding_floor([f for f in findings if not advisory(f)])
    level, notes = signals.highest(first, floor["level"]), []
    if level != first:
        notes.append("raised from %s: confirmed by %s" % (first, ", ".join(floor["ids"][:5])))
    if override and override["level"] != level:
        up = LEVELS.index(override["level"]) > LEVELS.index(level)
        if up or not (floor["ids"] or any(r["critical"] for r in run["risk"]["reasons"])):
            notes.append("%s from %s: %s" % ("raised" if up else "lowered", level, override["reason"]))
            level = override["level"]
        else:
            notes.append("kept at %s, %s was not accepted: %s" % (level, override["level"], override["reason"]))
    return dict(run["risk"], level=level, **(dict(computed_level=first, adjustment="; ".join(notes)) if notes else {}))


def independent_review_due(model: Dict, requested_mode: str) -> bool:
    """MEDIUM risk or more calls for reviewer agents, unless the user chose the mode. If the result is FAIL anyway,
    a second opinion would only cost tokens."""
    return requested_mode not in ("quick", "targeted") and model["claims_found"] is not None and model["risk"]["level"] != "LOW" \
        and model["verdict"]["overall"] != "FAIL" and not any(r["independent"] for r in model["process"]["reviewers"])


def _require_class(path: Path, findings: List[Dict]) -> None:
    if not (path / "claims.json").is_file():
        return  # a run made by 1.0.x
    bare = [f["id"] for f in findings if needs_class(f)]
    if bare:
        raise ProveItError("%s: give policy_class and policy_reason. Only findings of category scope or state pre_existing go without, "
                           "and a duplicate needs its own class too (see contracts)" % ", ".join(bare))
    old = [f["id"] for f in findings if f["state"] == "pre_existing" and not f.get("evidence_ids") and not f.get("files")]
    if old:
        raise ProveItError("%s: pre_existing takes a finding out of the verdict, so show it with evidence_ids or files" % ", ".join(old))


def _require_support(path: Path, slot: str, document: Dict) -> None:
    """A passed check that can carry a verdict has to cite evidence, and a scope check, which is mandatory, the recorded diff."""
    scope = slot == "review-scope"
    gap = scope_gap(document.get("checks", []), read_json(path / "changes.json")["repositories"]) if scope and (path / "claims.json").is_file() else ""
    if gap:
        raise ProveItError("%s Submit a check SC-01 that cites the diff recorded with `proveit.py diff --run %s --record`. Only if no file "
                           "changed, use status: not_applicable and explain it in notes" % (gap, path.name))
    passed = [c for c in document.get("checks", []) if c["status"] == "passed" and (scope or c.get("required", True))]
    diffs = {e["id"] for e in evidence.load_all(path) if e.get("paths")} if scope and passed else set()
    bare = [c["id"] for c in passed if not (diffs & set(c.get("evidence_ids", [])) if scope else c.get("evidence_ids"))]
    if bare:
        raise ProveItError("%s passed without evidence. %s" % (", ".join(bare), (
            "Run `proveit.py diff --run %s --record` once and cite the id it prints in evidence_ids" % path.name) if scope else
            "Cite what shows it in evidence_ids, or set required: false if the verdict must not rest on it"))


def _earlier(path: Path, slot: str) -> List[Dict]:
    """The versions of a document that were replaced, oldest first."""
    return [read_json(p) for p in sorted((path / "history").glob(slot + "-[0-9]*.json"), key=lambda p: (len(p.stem), p.stem))]


def softened(run_id: str, slot: str) -> List[str]:
    """Ids whose earlier version still counts, because the new one is milder or gone and cites no evidence that holds."""
    path = run_path(run_id)
    if not slot.startswith("review-") or not (path / "history").is_dir():
        return []
    items, origin, _, _ = _evidence(path, read_json(path / "run.json"), read_json(path / "changes.json"))
    methods = {r["id"]: r["verification_method"] in NEEDS_EXECUTION for r in _optional(path / "intent.json").get("requirements", [])}
    review = adjudication.restore(_earlier(path, slot), read_json(path / (slot + ".json")), {e["id"]: e for e in items}, origin, methods)
    return [i["id"] for field in ("findings", "assessments", "checks") for i in review.get(field, []) if (i.get("adjudication") or {}).get("refused")]


def _evidence(path: Path, run: Dict, change_set: Dict):
    """(evidence, function that classifies the origin of an item, process facts, declared dependencies)"""
    cache = HashCache(path / "hashes.json")
    try:
        changed = changes.workspace_id(run["roots"]) != run["workspace_id"]
        reviewed = changes.reviewed_state(change_set, cache)[0]
    except ProveItError:
        changed, reviewed = True, None
    process = {"workspace_changed": changed, "workspace_fingerprint": reviewed, "started_at": run.get("created_at")}
    items, declared = evidence.load_all(path), dependencies.load(path)
    now = dependencies.states(path)
    dependencies.annotate(declared, items, now)
    origin = lambda item: origin_of(item, path.name, process)
    return items, origin, process, dependencies.status(declared, items, now, lambda e: origin(e)["status"] == "VERIFIABLE")


def _evidence_refs(value) -> List[str]:
    if isinstance(value, dict):
        own = list(value.get("evidence_ids", []))
        return own + [ref for key, item in value.items() if key != "evidence_ids" for ref in _evidence_refs(item)]
    if isinstance(value, list):
        return [ref for item in value for ref in _evidence_refs(item)]
    return []


def _optional(path: Path) -> Dict:
    return read_json(path) if path.is_file() else {}


def _merge_requirement(req: Dict, claims: List, ruling: Optional[Dict], conflicts: List[Dict], cited: List[Dict], origin, history: List[Dict]) -> Dict:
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
        merged["status"] = min(firm, key=RANK.index)
    withdrawn = [c["adjudication"] for _, c in claims if c.get("adjudication")]
    refused = next((w["refused"] for w in withdrawn if w.get("refused")), "")
    if ruling:
        # Better than what the reviewers found, or not applicable although nobody could check it: that takes evidence.
        better = RANK.index(ruling["status"]) > min(map(RANK.index, firm)) if firm else ruling["status"] == "NOT_APPLICABLE"
        refused = adjudication.objection(cited, origin, req["id"], req["verification_method"] in NEEDS_EXECUTION, linked="requirement_ids") if better else ""
        merged["adjudication"] = {"rationale": ruling["rationale"], "claims": merged["assessed_by"], "evidence_ids": ruling.get("evidence_ids", []),
                                  "original_state": merged["status"], "accepted": not refused}
        history = history + [h for w in withdrawn for h in w["history"]]
        if not refused:
            merged["status"] = ruling["status"]
            merged["evidence_ids"] += [e for e in ruling.get("evidence_ids", []) if e not in merged["evidence_ids"]]
            if ruling["status"] == "NOT_APPLICABLE" and not merged["notes"]:
                merged["notes"] = ruling["rationale"]
    elif withdrawn:
        merged["adjudication"] = {"rationale": withdrawn[0]["rationale"], "claims": merged["assessed_by"], "original_state": merged["status"],
                                  "evidence_ids": withdrawn[0]["evidence_ids"], "accepted": not refused}
        history = history + [h for w in withdrawn for h in w["history"]]
    if "adjudication" in merged:
        if refused:
            merged["adjudication"]["refused"] = refused
        if history:
            merged["adjudication"]["history"] = history
    if not ruling and len(firm) > 1:
        conflicts.append({"requirement_id": req["id"], "statuses": sorted(firm)})
    return merged


def assemble(run_id: str) -> Dict:
    """Merge everything recorded for a run into one report model with a computed verdict."""
    path = run_path(run_id)
    run, change_set = read_json(path / "run.json"), read_json(path / "changes.json")
    intent, synthesis = _optional(path / "intent.json"), _optional(path / "synthesis.json")
    reviews = [read_json(path / (s + ".json")) for s in SLOTS if s.startswith("review-") and (path / (s + ".json")).is_file()]
    items, origin, process, declared = _evidence(path, run, change_set)
    proofs = {e["id"]: e for e in items}
    methods = {r["id"]: r["verification_method"] in NEEDS_EXECUTION for r in intent.get("requirements", [])}
    reviews = [adjudication.restore(_earlier(path, "review-" + r["reviewer"]), r, proofs, origin, methods) for r in reviews]
    past = _earlier(path, "synthesis")
    limitations = list(synthesis.get("limitations", []))
    if not intent:
        limitations.append("No requirements were recorded for this run.")

    known = {r["id"] for r in intent.get("requirements", [])}
    adjudications = {a["requirement_id"]: a for a in synthesis.get("adjudications", [])}
    stray = {a["id"] for r in reviews for a in r.get("assessments", [])} | set(adjudications)
    if stray - known:
        raise ProveItError("assessments refer to unknown requirements: %s" % ", ".join(sorted(stray - known)))
    unknown = {i for c in synthesis.get("claims", []) for i in c.get("requirement_ids", [])} - known
    if unknown:
        raise ProveItError("claims refer to unknown requirements: %s" % ", ".join(sorted(unknown)))
    found = _optional(path / "claims.json")
    listed = {c["id"] for c in found.get("claims", [])}
    wrong = {i for c in synthesis.get("claims", []) for i in c.get("found_ids", [])} | {d["id"] for d in synthesis.get("claim_dismissals", [])}
    if wrong - listed:
        raise ProveItError("unknown ids of found claims: %s" % ", ".join(sorted(wrong - listed)))
    conflicts: List[Dict] = []
    requirements = [_merge_requirement(
        req, [(r["reviewer"], a) for r in reviews for a in r.get("assessments", []) if a["id"] == req["id"]],
        adjudications.get(req["id"]), conflicts, [proofs[i] for i in adjudications.get(req["id"], {}).get("evidence_ids", []) if i in proofs], origin,
        _changed_rulings(past, "adjudications", "requirement_id", req["id"], adjudications.get(req["id"]))) for req in intent.get("requirements", [])]

    findings = [dict(f, reviewer=r["reviewer"]) for r in reviews for f in r["findings"]]
    check_policy(findings, proofs)
    by_id = {f["id"]: f for f in findings}
    for update in synthesis.get("finding_updates", []):
        finding = by_id.get(update["id"])
        if not finding or (update.get("duplicate_of") and update["duplicate_of"] not in by_id):
            raise ProveItError("finding update refers to an unknown finding: %s" % update["id"])
        adjudication.update_finding(finding, update, proofs, origin, _changed_rulings(past, "finding_updates", "id", update["id"], update))
    check_policy(findings, proofs)
    for finding in findings:
        target, hops = finding, 0
        while target.get("duplicate_of") and hops <= len(findings):
            target, hops = by_id[target["duplicate_of"]], hops + 1
        if hops > len(findings):
            raise ProveItError("duplicate_of forms a loop at %s" % finding["id"])
        if target is not finding:
            # Merging must never soften a result: the kept finding takes the worst severity and state.
            finding["duplicate_of"] = target["id"]
            # The policy class comes from the one that weighs more; a class never replaces a stricter finding without one.
            weight, other = adjudication.level(target), adjudication.level(finding)
            if other < weight or (other == weight and not target.get("policy_class")):
                for field in ("policy_class", "policy_reason", "policy_refused"):
                    target.pop(field, None)
                    if field in finding:
                        target[field] = finding[field]
            target["severity"] = min(target["severity"], finding["severity"], key=SEVERITY.index)
            target["state"] = min(target["state"], finding["state"], key=STATE_RANK.index)
            approved = (target.get("resolution") or {}).get("status") == "approved"
            for field in ("evidence_ids",) if approved else ("evidence_ids", "files"):  # an approval covers the files it was given for
                target[field] = target.get(field, []) + [v for v in finding.get(field, []) if v not in target.get(field, [])]
    findings.sort(key=lambda f: (f["state"] == "pre_existing", SEVERITY.index(f["severity"]), f["id"]))

    risk = _reassess(run, live_findings({"findings": findings}) if found else [], synthesis.get("risk"))
    rules = [c for r in reviews for c in r.get("change_classification", [])]
    labels = file_labels(change_set["repositories"])
    for repo in change_set["repositories"]:
        for item in repo["files"]:
            names = labels[repo["root"], item["path"]]
            rule = next((c for c in rules if any(fnmatchcase(n, p) for n in names for p in c["paths"])), None)
            if rule:
                item.update(classification=rule["classification"], reason=rule["reason"])
    slim = [dict({k: v for k, v in r.items() if not k.startswith("members")}, files=[{k: v for k, v in f.items() if k != "domains"} for f in r["files"]])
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
        "checks": [dict(c, reviewer=r["reviewer"]) for r in reviews for c in r.get("checks", [])], "evidence": items, "dependencies": declared,
        "blockers": synthesis.get("blockers", []), "decisions": synthesis.get("decisions", []),
        "assumptions": intent.get("assumptions", []) + synthesis.get("assumptions", []),
        "ambiguities": intent.get("ambiguities", []), "comparisons": synthesis.get("comparisons", []),
        "claims": synthesis.get("claims", []), "claims_found": dict(found, dismissals=synthesis.get("claim_dismissals", [])) if found else None,
        "conflicts": conflicts, "baseline": run["baseline"],
        "changes": {"repositories": slim, "ref": run["ref"]},
        "process": {
            "reviewers": [{"name": r["reviewer"], "independent": r["independent"]} for r in reviews],
            "reviewed": [r["reviewer"] for r in reviews], **process,
            "limitations": limitations + ["%s: %s" % (r["reviewer"], text) for r in reviews for text in r.get("limitations", [])]},
    }
    model["verdict"] = compute(model)
    if independent_review_due(model, run["requested_mode"]):
        model["process"]["limitations"].append("The risk calls for independent reviewers, but none took part.")
    require_valid(_strip_checks(model), "report")
    return model


def _changed_rulings(past: List[Dict], field: str, key: str, ident: str, current: Optional[Dict]) -> List[Dict]:
    """Earlier decisions of the synthesis about one item that were replaced."""
    out: List[Dict] = []
    for document in past:
        for ruling in document.get(field, []):
            if ruling[key] == ident and ruling != current and ruling not in out:
                out.append(ruling)
    return out


def _strip_checks(model: Dict) -> Dict:
    """The report adds bookkeeping to checks that the submission schema does not know."""
    return dict(model, checks=[{k: v for k, v in c.items() if k not in ("downgrade_reason", "adjudication", "reviewer")} for c in model["checks"]])
