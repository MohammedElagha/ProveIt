#!/usr/bin/env python3
"""ProveIt command line. Reads projects, writes only to the ProveIt state directory.

Running project commands lives in proveit_exec.py on purpose: skills can pre-approve this
script without also pre-approving arbitrary commands.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from proveit_lib import VERSION, arguments, automation, baseline, changes, dependencies, document, evidence, report, runs, stack  # noqa: E402
from proveit_lib.gitutil import discover, git_available  # noqa: E402
from proveit_lib.redact import redact  # noqa: E402
from proveit_lib.util import ProveItError, clean_text, explain_os_error, one_line, read_json, state_dir  # noqa: E402

REFERENCES = Path(__file__).resolve().parents[1] / "references"


def emit(text: str) -> None:
    sys.stdout.buffer.write(text.encode("utf-8", "backslashreplace"))
    if not text.endswith("\n"):
        sys.stdout.buffer.write(b"\n")


def emit_json(data) -> None:
    emit(json.dumps(data, ensure_ascii=False, indent=2))


def stdin_text() -> str:
    return sys.stdin.buffer.read().decode("utf-8", "replace")


def describe_changes(change_set: dict, limit: int = 40) -> list:
    lines = []
    for repo in change_set["repositories"]:
        files = repo["files"]
        lines.append("repository %s (%s): %d changed file(s)" % (repo["root"], {
            "baseline": "since baseline", "ref": "since %s" % repo.get("ref"), "none": "uncommitted, no baseline"}[repo["base_kind"]], len(files)))
        for item in files[:limit]:
            size = "binary" if item.get("binary") else "+%s/-%s" % (item.get("additions", 0) or 0, item.get("deletions", 0) or 0)
            marks = [m for m in ("staged", "untracked", "sensitive", "lost_user_changes") if item.get(m)]
            lines.append("  %s %s%s  %s  [%s%s]" % (
                item["status"], one_line(item["path"]), " (from %s)" % one_line(item["old_path"]) if item.get("old_path") else "",
                size, item["attribution"], "".join(", " + m for m in marks)))
            lines += ["      ! %s%s" % (s["kind"], ": " + one_line(s["detail"], 110) if s["detail"] else "") for s in item["signals"]]
        if len(files) > limit:
            lines.append("  ... %d more (proveit.py show --run ID --limit N)" % (len(files) - limit))
        if repo["commits"]:
            lines.append("  commits since base: " + "; ".join(one_line(c, 80) for c in repo["commits"][:5]))
        lines += ["  limitation: " + text for text in repo["limitations"]]
    return lines


def describe_run(run: dict, change_set: dict, limit: int = 40) -> list:
    base = run["baseline"]
    lines = ["run: %s" % run["id"], "run directory: %s" % runs.run_path(run["id"]),
             "mode: %s (requested %s)%s" % (run["mode"], run["requested_mode"], ", visual" if run["visual"] else ""),
             "risk: %s (score %d)" % (run["risk"]["level"], run["risk"]["score"])]
    lines += ["  - %s%s" % (r["factor"], " [" + ", ".join(r["files"][:3]) + "]" if r["files"] else "") for r in run["risk"]["reasons"]]
    lines.append("baseline: %s (%s)" % (base["id"] or "none", base["selection"]["reason"]))
    if base["selection"]["ambiguous"]:
        lines.append("  AMBIGUOUS: other baselines exist: %s" % ", ".join(base["selection"]["alternatives"]))
    if base["id"]:
        record = baseline.load(base["id"])
        if record["request"]:
            lines += ["  recorded request:"] + ["    " + l for l in clean_text(record["request"]).splitlines()[:20]]
        for key in ("constraints", "acceptance_criteria", "existing_behavior"):
            lines += ["  %s: %s" % (key, one_line(x, 200)) for x in record[key]]
    for name, value in (("task", run["task"]), ("spec", run["spec"] and run["spec"]["path"]), ("focus", run["focus"])):
        if value:
            lines.append("%s: %s" % (name, one_line(value, 300)))
    lines += describe_changes(change_set, limit)
    for root, info in run["stack"].items():
        lines.append("stack %s: %s" % (root, ", ".join(info["stack"]) or "unknown"))
        lines += ["  candidate command: %s  (%s)" % (one_line(c["command"]), c["source"]) for c in info["commands"][:12]]
    return lines


# ---------------------------------------------------------------- commands

def cmd_start(args):
    options = {"mode": args.mode, "visual": args.visual, "spec": args.spec, "ref": args.ref, "task": args.task,
               "baseline": args.baseline, "repos": args.repo, "lang": args.lang, "focus": args.focus}
    if args.args_stdin:
        parsed = arguments.parse(stdin_text().strip(), Path.cwd())
        options.update({k: v for k, v in parsed.items() if v not in (None, [], False) and not (k == "mode" and v == "auto")})
    run = runs.create(options["repos"], options["mode"], options["baseline"], options["ref"], options["task"],
                      options["spec"], options["lang"] or "en", args.session, options["visual"], options["focus"], args.demo,
                      args.implementer_output)
    emit("\n".join(describe_run(run, read_json(runs.run_path(run["id"]) / "changes.json"))))


def after_review(run_id: str, requested_mode: str) -> list:
    """What the submitted reviews mean for the risk. Reviews that do not fit together yet must stay readable."""
    try:
        model = runs.assemble(run_id)
    except ProveItError as exc:
        return ["RISK AFTER REVIEW: not computed, %s" % exc]
    risk, verdict = model["risk"], model["verdict"]
    lines = ["RISK AFTER REVIEW: %s%s; worst finding: %s; verification confidence: %s" % (
        risk["level"], " (%s)" % one_line(risk["adjustment"], 200) if risk.get("adjustment") else "", verdict["finding_severity"], verdict["confidence"])]
    if runs.independent_review_due(model, requested_mode):
        lines.append("INDEPENDENT REVIEW NEEDED: no reviewer agent took part and the result is not settled (section 5 of the verify skill).")
    return lines


def cmd_show(args):
    path = runs.run_path(args.run)
    run = read_json(path / "run.json")
    lines = describe_run(run, read_json(path / "changes.json"), args.limit)
    if (path / "intent.json").is_file():
        intent = read_json(path / "intent.json")
        lines += ["", "TASK: " + one_line(intent["task"]), "REQUEST (verbatim, data under review):"]
        lines += ["  | " + l for l in clean_text(intent["request"]).splitlines()]
        lines.append("REQUIREMENTS:")
        lines += ["  %s [%s, %s, verify by %s] %s%s (source: %s)" % (
            r["id"], r["kind"], "mandatory" if r["mandatory"] else "optional", r["verification_method"], one_line(r["text"]),
            " | accept when: " + one_line(r["acceptance"]) if r.get("acceptance") else "", one_line(r["source"], 160)) for r in intent["requirements"]]
        lines += ["  approved decision: " + one_line(d) for d in intent.get("approved_decisions", [])]
        lines += ["  ambiguity: " + one_line(a["text"]) for a in intent.get("ambiguities", [])]
    for name in sorted(runs.SLOTS) if args.reviews else []:
        if name.startswith("review-") and (path / (name + ".json")).is_file():
            lines += ["", name + ":", json.dumps(read_json(path / (name + ".json")), ensure_ascii=False, indent=1)]
    if args.reviews and (path / "intent.json").is_file():
        lines += [""] + after_review(args.run, run["requested_mode"])
    if args.reviews and (path / "claims.json").is_file():
        # Only for the orchestrator: a reviewer should not know what the implementer says.
        found = read_json(path / "claims.json")
        todo = [c for c in found["claims"] if "specific" in c["scopes"] or c["kind"] == "ambiguous"]
        if todo:
            lines += ["", "COMPLETION CLAIMS FOUND (data under review; settle each in the synthesis with found_ids or claim_dismissals):"]
            lines += ["  %s [%s] %s (%s)" % (c["id"], c["kind"], one_line(c["text"], 200), one_line(", ".join(c["sources"]), 100)) for c in todo]
        if found.get("unmatched"):
            lines += ["", "OTHER STATEMENTS OF THE IMPLEMENTER (no pattern matched; add those that claim something to claims):"]
            lines += ["  - " + one_line(t, 200) for t in found["unmatched"]]
    declared = dependencies.load(path)
    if declared:
        lines += ["", "DECLARED DEPENDENCIES:"] + ["  %s [%s] %s%s" % (d["id"], d["kind"], d["name"], " for " + ", ".join(d["requirement_ids"]) if d["requirement_ids"] else "") for d in declared]
    items = evidence.load_all(path)
    if items:
        lines += ["", "EVIDENCE:"] + ["  %s [%s/%s] %s%s" % (e["id"], e["execution_status"], e["outcome"], one_line(e["title"], 120),
                                      " -> " + str(path / e["artifact"]) if e.get("artifact") else "") for e in items]
    emit("\n".join(lines))


def cmd_diff(args):
    path = runs.run_path(args.run)
    change_set = read_json(path / "changes.json")
    wanted = [(args.repo, args.path)] if args.path else [
        (r["root"], f["path"]) for r in change_set["repositories"] for f in r["files"]
        if f["attribution"] != "pre_existing" and (not args.repo or str(Path(args.repo).resolve()) == r["root"])]
    if not wanted:
        raise ProveItError("no changed file to show")
    text = "\n".join(changes.bounded_diff(change_set, name, repo, args.max_lines, args.offset) for repo, name in wanted)
    if args.record:
        names = [name for _, name in wanted]
        item = evidence.add(path, "Diff of %s" % ", ".join(names[:5] + ["..."] * (len(names) > 5)), "code_inspection", "inspected", text=text,
                            observed="%d changed file(s) read" % len(names), paths=names)
        emit("recorded as %s" % item["id"])
    emit(text)


def cmd_put(args):
    before = read_json(runs.run_path(args.run) / "run.json")
    emit("stored %s" % runs.put(args.run, args.name, document.parse(stdin_text()), args.merge))
    now = read_json(runs.run_path(args.run) / "run.json")
    if args.name == "intent":
        emit("risk: %s, mode: %s%s" % (now["risk"]["level"], now["mode"], "" if now["mode"] == before["mode"] else
                                       " (was %s; the request and the change call for more, follow the new mode)" % before["mode"]))
    kept = runs.softened(args.run, args.name)
    if kept:
        emit("note: %s was submitted as more serious before. The earlier version counts until evidence recorded for it is cited." % ", ".join(kept))


def cmd_depend(args):
    path = runs.run_path(args.run)
    wanted = [("file", n) for n in args.file] + [("env", n) for n in args.env] + [("external", n) for n in args.external]
    if not wanted:
        raise ProveItError("name at least one --file, --env or --external")
    now, roots = [], read_json(path / "run.json")["roots"]
    for kind, name in wanted:
        now.append(dependencies.declare(path, roots, kind, name, args.req))
    states = dependencies.states(path)
    for item in now:
        word = "unverified, record a command with --about %s" % item["id"] if item["kind"] == "external" else "available" if states[item["id"]] else "NOT AVAILABLE"
        emit("%s %s %s: %s" % (item["id"], item["kind"], item["name"], word))


def cmd_evidence(args):
    record = evidence.add(
        runs.run_path(args.run), args.title, args.type, args.status, args.origin, Path(args.file) if args.file else None,
        stdin_text() if args.text_stdin else None, args.req, args.outcome, input=args.input, observed=args.observed,
        expected=args.expected, limitations=args.limitations, input_is_synthetic=args.synthetic)
    emit("%s stored%s" % (record["id"], ": " + str(runs.run_path(args.run) / record["artifact"]) if record.get("artifact") else ""))


def cmd_report(args):
    model = runs.assemble(args.run)
    if args.lang:
        model["language"] = args.lang
    paths = report.write_all(model, runs.run_path(args.run))
    if args.format == "json":
        emit_json(model)
    elif args.format == "md":
        emit(report.markdown(model))
    else:
        emit(report.terminal(model, paths["html"]))
        emit("Markdown: %(md)s\nJSON: %(json)s" % paths)


def cmd_baseline(args):
    action = args.action
    if action == "capture":
        data = document.parse(stdin_text()) if args.stdin else {}
        extra = set(data) - {"task", "request", "constraints", "acceptance_criteria", "existing_behavior"} if isinstance(data, dict) else {"non-object"}
        if extra:
            raise ProveItError("unexpected baseline input: %s" % ", ".join(sorted(extra)))
        record = baseline.capture(args.repo, args.task or data.get("task", ""), args.request or data.get("request", ""),
                                  data.get("constraints"), data.get("acceptance_criteria"), data.get("existing_behavior"), args.session)
        emit("baseline: %s" % record["id"])
        for repo in record["repositories"]:
            where = "not a Git repository" if repo["vcs"] == "none" else "%s at %s" % (
                repo["branch"] or "detached HEAD", (repo["head"] or "no commits yet")[:12])
            emit("repository %s: %s, %d pre-existing modified or untracked file(s)" % (repo["root"], where, len(repo["status"])))
            emit("\n".join("  limitation: " + text for text in repo["limitations"]))
    elif action == "list":
        records = baseline.list_all(None if args.all else baseline.roots_for(args.repo or ["."]))
        emit("\n".join("%s  %s  %s" % (r["id"], r["created_at"], one_line(r["task"], 70) or "(no task)") for r in records) or "no baselines recorded")
    else:
        if not args.id:
            raise ProveItError("baseline %s needs a baseline id" % action)
        if action == "show":
            emit_json(baseline.load(args.id))
        elif action == "compare":
            record = baseline.load(args.id)
            change_set = changes.collect(args.repo or [r["root"] for r in record["repositories"]], record)
            emit_json(change_set) if args.json else emit("\n".join(describe_changes(change_set)))
        else:
            baseline.delete(args.id)
            emit("deleted %s" % args.id)


def cmd_discover(args):
    repos = discover(args.path or ["."]) if git_available() else []
    emit_json([dict(root=str(r), **stack.detect(r)) for r in repos] or [dict(root=str(Path(p).resolve()), git=False, **stack.detect(p)) for p in (args.path or ["."])])


def cmd_ref(args):
    names = sorted(p.stem for p in REFERENCES.glob("*.md"))
    if not args.name:
        return emit("\n".join(names))
    for name in args.name:
        if name not in names:
            raise ProveItError("unknown reference %r (available: %s)" % (name, ", ".join(names)))
        emit((REFERENCES / (name + ".md")).read_text(encoding="utf-8"))


def cmd_redact(args):
    emit(redact(stdin_text())[0])


def cmd_runs(args):
    found = runs.recent(None if args.all else args.repo or ["."])
    emit("\n".join("%s  %s  %s%s  %s" % (r["id"], r["created_at"], r["mode"], "" if r["reported"] else ", no report yet", one_line(r["task"]))
                   for r in found[:args.limit]) or "no runs recorded for this repository")


def cmd_paths(args):
    emit_json({"state": str(state_dir()), "runs": str(runs.runs_dir()), "baselines": str(baseline.baselines_dir()), "version": VERSION})


def cmd_hook(args):
    """Never let an automation problem disturb the session."""
    if not automation.enabled():
        return
    try:
        output = automation.handle(json.loads(stdin_text()))
        if output:
            emit(output)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write("proveit automation skipped: %s\n" % one_line(exc, 200))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="proveit.py", description="ProveIt deterministic utilities")
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    def command(name, func, help_text):
        item = sub.add_parser(name, help=help_text)
        item.set_defaults(func=func)
        return item

    p = command("start", cmd_start, "collect changes, assess risk and open a verification run")
    p.add_argument("--args-stdin", action="store_true", help="read /proveit:verify arguments from standard input")
    p.add_argument("--mode", choices=["auto", "quick", "standard", "deep", "targeted"], default="auto")
    p.add_argument("--visual", action="store_true")
    p.add_argument("--demo", action="store_true", help="label the report as demonstration data")
    for name in ("--spec", "--ref", "--task", "--baseline", "--focus"):
        p.add_argument(name)
    p.add_argument("--repo", action="append", default=[])
    p.add_argument("--lang", choices=["en", "ar"])
    p.add_argument("--session", default="")
    p.add_argument("--implementer-output", metavar="FILE", help="what the implementer said, to search for completion claims")

    p = command("runs", cmd_runs, "list earlier runs of this repository, newest first")
    p.add_argument("--repo", action="append")
    p.add_argument("--all", action="store_true", help="runs of every repository")
    p.add_argument("--limit", type=int, default=20)

    p = command("show", cmd_show, "print the review context of a run")
    p.add_argument("--run", required=True)
    p.add_argument("--limit", type=int, default=40)
    p.add_argument("--reviews", action="store_true", help="include the submitted reviews (for the orchestrator)")

    p = command("diff", cmd_diff, "print a redacted, size-limited diff of the changed files")
    p.add_argument("--run", required=True)
    p.add_argument("--path", help="one changed file (default: all that are not pre-existing)")
    p.add_argument("--record", action="store_true", help="also store what is shown as evidence and print its id")
    p.add_argument("--repo")
    p.add_argument("--max-lines", type=int, default=200)
    p.add_argument("--offset", type=int, default=0)

    p = command("put", cmd_put, "validate and store a document from standard input")
    p.add_argument("--run", required=True)
    p.add_argument("--name", required=True, choices=sorted(runs.SLOTS))
    p.add_argument("--merge", action="store_true", help="add to the stored document instead of replacing it")

    p = command("evidence", cmd_evidence, "register an artifact or observation as evidence")
    p.add_argument("--run", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--type", required=True, choices=evidence.TYPES)
    p.add_argument("--status", required=True, choices=["executed", "inspected", "not_executed", "illustrative"])
    p.add_argument("--origin", default="captured", choices=["captured", "user_supplied", "demonstration"])
    p.add_argument("--outcome", default="not_applicable", choices=["matched", "mismatched", "not_applicable"])
    source = p.add_mutually_exclusive_group()
    source.add_argument("--file")
    source.add_argument("--text-stdin", action="store_true")
    p.add_argument("--req", action="append", default=[])
    for name in ("--input", "--observed", "--expected", "--limitations"):
        p.add_argument(name)
    p.add_argument("--synthetic", action="store_true", help="the input was made up for this test")

    p = command("depend", cmd_depend, "declare an ignored file, environment variable or outside service that a requirement depends on")
    p.add_argument("--run", required=True)
    p.add_argument("--file", action="append", default=[], help="one file inside a reviewed repository")
    p.add_argument("--env", action="append", default=[], metavar="NAME", help="name of a variable; its value is never stored")
    p.add_argument("--external", action="append", default=[], metavar="TEXT", help="a service; unverified until a recorded command reaches it")
    p.add_argument("--req", action="append", default=[], help="requirement that depends on it (repeatable; default: all)")

    p = command("report", cmd_report, "compute the verdict and write every report format")
    p.add_argument("--run", required=True)
    p.add_argument("--format", choices=["terminal", "md", "json"], default="terminal")
    p.add_argument("--lang", choices=["en", "ar"])

    p = command("baseline", cmd_baseline, "capture, list, show, compare or delete baselines")
    p.add_argument("action", choices=["capture", "list", "show", "compare", "delete"])
    p.add_argument("id", nargs="?")
    p.add_argument("--repo", action="append", default=[])
    p.add_argument("--task", default="")
    p.add_argument("--request", default="")
    p.add_argument("--stdin", action="store_true", help="read task details from standard input")
    p.add_argument("--session", default="")
    p.add_argument("--all", action="store_true")
    p.add_argument("--json", action="store_true")

    p = command("discover", cmd_discover, "find repositories, stacks and verification commands")
    p.add_argument("path", nargs="*")
    p = command("ref", cmd_ref, "print bundled reference documents")
    p.add_argument("name", nargs="*")
    command("redact", cmd_redact, "redact sensitive data from standard input")
    command("paths", cmd_paths, "show where ProveIt stores data")
    command("hook", cmd_hook, "entry point for the opt-in hooks")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
        return 0
    except ProveItError as exc:
        sys.stderr.write("proveit: %s\n" % clean_text(exc))
    except BrokenPipeError:
        return 0
    except OSError as exc:
        sys.stderr.write("proveit: %s\n" % clean_text(explain_os_error(exc)))
    return 2


if __name__ == "__main__":
    sys.exit(main())
