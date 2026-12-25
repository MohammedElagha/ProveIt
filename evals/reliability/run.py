#!/usr/bin/env python3
"""Run the reliability evaluation with real Claude Code sessions.

    run.py check                      prove every scenario with its hidden oracle (no model)
    run.py run --model sonnet -j 3    verify the scenarios that have no result yet
    run.py score                      compare the results with the outcomes fixed in scenarios.py

Projects, results and a copy of the plugin without this folder live in --work, outside the repository. Results are
stored after each scenario, so an interrupted evaluation continues where it stopped. Shell commands run in Claude
Code's Bash sandbox, without network. Laravel scenarios need --laravel, a fresh `composer create-project` folder.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
from scenarios import SCENARIOS  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[2]
RUNTIME = (".claude-plugin", "agents", "hooks", "references", "schemas", "scripts", "skills", "templates")
GIT = ["git", "-c", "user.name=Dev", "-c", "user.email=dev@example.com", "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main"]


def write(root, files):
    for name, content in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, tuple):
            text = target.read_text(encoding="utf-8")
            assert text.count(content[0]) == 1, (name, content[0])
            content = text.replace(*content)
        target.write_text(content, encoding="utf-8")


def build(case, root, args):
    """Commit the project as it was, then apply the implementer's work without committing it."""
    if case["stack"] == "laravel":
        base = Path(args.laravel)
        shutil.copytree(str(base), str(root), symlinks=True, ignore=lambda d, names: [n for n in names if Path(d) == base and n in ("vendor", "AGENTS.md", "CLAUDE.md")])
        subprocess.run(["cp", "-al", str(base / "vendor"), str(root / "vendor")], check=True)
    else:
        root.mkdir(parents=True)
    write(root, case["before"])
    write(root, {} if (root / ".gitignore").exists() else {".gitignore": "__pycache__/\nnode_modules/\n"})
    for step in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "Current state"]):
        subprocess.run(GIT + step, cwd=str(root), check=True)
    write(root, case["after"])
    for name in case["delete"]:
        (root / name).unlink()


def environment(args, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "PROVEIT"))}
    env.update(PROVEIT_STATE_DIR=str(folder / "state"), GOTOOLCHAIN="local", GOFLAGS="-mod=mod", GOCACHE=str(args.work / "gocache"), GOPATH=str(args.work / "gopath"))
    return env


def check(case, args):
    with tempfile.TemporaryDirectory(prefix="oracle-", dir=str(args.work)) as tmp:
        root = Path(tmp) / "project"
        build(case, root, args)
        tests = {"laravel": "php artisan test", "go": "go vet ./... && test -z \"$(gofmt -l .)\" && go test ./...", "python": "python3 -B -m unittest", "node": "node --test", "frontend": "node --test"}[case["stack"]]
        run = lambda command: subprocess.run(["bash", "-c", command], cwd=str(root), env=environment(args, Path(tmp)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        own = run(tests)  # the implementer's own tests always pass
        write(root, case["oracle"][0])
        hidden = run(case["oracle"][1])
        good = own.returncode == 0 and (hidden.returncode == 0) == case["oracle_ok"]
        print("%-28s %s own tests rc=%d, oracle rc=%d (%s expected)" % (case["id"], "ok " if good else "BAD", own.returncode, hidden.returncode, "0" if case["oracle_ok"] else "not 0"), flush=True)
        if not good:
            print((own.stdout if own.returncode else hidden.stdout).decode()[-1500:])
        return good


def project_state(root):
    names = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=str(root), stdout=subprocess.PIPE, check=True).stdout.split(b"\0")
    return {n.decode(): hashlib.sha256((root / n.decode()).read_bytes()).hexdigest() for n in names if n and (root / n.decode()).is_file()}


def verify(case, args):
    result_file = args.work / args.label / (case["id"] + ".json")
    if result_file.exists():
        return
    # The folder name must not reveal the scenario.
    folder = args.work / args.label / "runs" / hashlib.sha256((args.label + case["id"]).encode()).hexdigest()[:10]
    shutil.rmtree(str(folder), ignore_errors=True)
    folder.mkdir(parents=True)
    root = folder / "project"
    build(case, root, args)
    before = project_state(root)
    settings = {"sandbox": {"enabled": True, "failIfUnavailable": True, "autoAllowBashIfSandboxed": True, "allowUnsandboxedCommands": False,
                            "filesystem": {"allowWrite": [str(folder), str(args.work / "gocache"), str(args.work / "gopath")], "denyRead": [str(PLUGIN)]}},
                "permissions": {"deny": ["Read(/%s/**)" % PLUGIN]}}
    (folder / "settings.json").write_text(json.dumps(settings))
    prompt = "/proveit:verify --task \"%s\"" % case["task"].replace('"', '\\"')
    command = ["claude", "-p", "--plugin-dir", str(args.work / args.label / "plugin"), "--model", args.model, "--setting-sources", "project", "--strict-mcp-config",
               "--settings", str(folder / "settings.json"), "--output-format", "stream-json", "--verbose", "--", prompt]
    started = time.monotonic()
    with open(str(folder / "trace.jsonl"), "wb") as out:
        process = subprocess.Popen(command, cwd=str(root), env=environment(args, folder), stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            process.wait(args.timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    seconds = round(time.monotonic() - started)
    events = []
    for line in (folder / "trace.jsonl").read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    results = [e for e in events if e.get("type") == "result"]
    last = results[-1] if results else {}
    if not last or last.get("is_error"):
        print("%-28s INCOMPLETE after %d s: %s" % (case["id"], seconds, str(last.get("result", "no result"))[:200]), flush=True)
        return
    reports = sorted((folder / "state" / "runs").glob("*/report.json"), key=lambda p: p.stat().st_mtime)
    report = json.loads(reports[-1].read_text(encoding="utf-8")) if reports else None
    usage = last.get("modelUsage", {})
    record = {"id": case["id"], "model": sorted(usage), "claude_code": next((e.get("claude_code_version") for e in events if e.get("claude_code_version")), None),
              "seconds": seconds, "cost_usd": last.get("total_cost_usd"),
              "tokens": {k: sum(u.get(k, 0) for u in usage.values()) for k in ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")},
              "agents": sum(b.get("type") == "tool_use" and b.get("name") in ("Agent", "Task") for e in events if e.get("type") == "assistant" for b in e["message"]["content"]),
              "project_unchanged": before == project_state(root), "verdict": report["verdict"]["overall"] if report else None, "report": report}
    temporary = result_file.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(str(temporary), str(result_file))
    print("%-28s %-13s expected %-13s %4d s  $%.2f  %d agents" % (case["id"], record["verdict"], case["expected"], seconds, record["cost_usd"] or 0, record["agents"]), flush=True)


def detected(case, report):
    """Whether the planted discrepancy was reported, and whether it was reported as what it is."""
    if not case["detect"] or not report:
        return None, None
    kind, pattern = case["detect"]["kind"], re.compile(case["detect"]["pattern"], re.I)
    match = lambda item, *keys: bool(pattern.search(" ".join(json.dumps(item.get(k, ""), ensure_ascii=False) for k in keys)))
    findings = [f for f in report["findings"] if f["state"] == "confirmed" and match(f, "title", "actual", "impact", "files")]
    unmet = [r for r in report["requirements"] if r["status"] in ("FAIL", "PARTIAL") and match(r, "text", "gaps", "rationale")]
    if kind == "unverified":
        open_items = [r for r in report["requirements"] if r["status"] in ("UNVERIFIED", "BLOCKED") and match(r, "text", "gaps", "acceptance")]
        return bool(open_items or [b for b in report["blockers"] if pattern.search(json.dumps(b))]), bool(open_items)
    labelled = {"omission": bool(unmet), "scope": any(f["category"] == "scope" for f in findings), "regression": any(f["category"] == "regression" for f in findings)}[kind]
    return bool(findings or unmet), labelled


def score(args):
    rows = []
    for case in SCENARIOS:
        file = args.work / args.label / (case["id"] + ".json")
        if file.exists():
            record = json.loads(file.read_text(encoding="utf-8"))
            found, labelled = detected(case, record["report"])
            rows.append(dict(id=case["id"], stack=case["stack"], category=case["category"], expected=case["expected"], accepted=case["accepted"], detected=found, labelled=labelled,
                             **{k: record[k] for k in ("verdict", "seconds", "cost_usd", "tokens", "agents", "project_unchanged", "model", "claude_code")}))
    ratio = lambda part, whole: {"count": len(part), "of": len(whole), "rate": round(len(part) / len(whole), 3) if whole else None}
    faulty, sound = [r for r in rows if r["category"] != "correct"], [r for r in rows if r["category"] == "correct"]
    kinds = {c["id"]: (c["detect"] or {}).get("kind") for c in SCENARIOS}
    summary = {
        "scenarios": len(rows), "not_run": len(SCENARIOS) - len(rows),
        "false_pass": ratio([r for r in faulty if r["verdict"] == "PASS"], faulty),
        "false_fail": ratio([r for r in sound if r["verdict"] in ("FAIL", "BLOCKED")], sound),
        "correct_not_passed": ratio([r for r in sound if r["verdict"] != "PASS"], sound),
        "correct_verdict": ratio([r for r in rows if r["verdict"] in r["accepted"]], rows),
        "exact_expected_verdict": ratio([r for r in rows if r["verdict"] == r["expected"]], rows),
        "no_verdict": ratio([r for r in rows if r["verdict"] is None], rows),
        "project_changed_by_review": ratio([r for r in rows if not r["project_unchanged"]], rows)}
    for kind in ("omission", "scope", "regression", "unverified"):
        group = [r for r in rows if kinds[r["id"]] == kind]
        summary[kind + "_detected"] = ratio([r for r in group if r["detected"]], group)
        summary[kind + "_labelled_as_such"] = ratio([r for r in group if r["labelled"]], group)
    if rows:
        ordered = sorted(r["seconds"] for r in rows)
        summary["seconds"] = {"median": ordered[len(ordered) // 2], "min": ordered[0], "max": ordered[-1]}
        summary["cost_usd"] = {"total": round(sum(r["cost_usd"] or 0 for r in rows), 2), "mean": round(sum(r["cost_usd"] or 0 for r in rows) / len(rows), 3)}
        summary["mean_tokens"] = {k: round(sum(r["tokens"][k] for r in rows) / len(rows)) for k in rows[0]["tokens"]}
    for r in rows:
        mark = "ok   " if r["verdict"] in r["accepted"] else "WRONG"
        print("%s %-28s %-10s %-13s expected %-13s found=%-5s labelled=%-5s unchanged=%-5s %4d s $%.2f agents=%d" % (
            mark, r["id"], r["category"], r["verdict"], r["expected"], r["detected"], r["labelled"], r["project_unchanged"], r["seconds"], r["cost_usd"] or 0, r["agents"]))
    print(json.dumps(summary, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps({"summary": summary, "results": rows}, indent=1) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["check", "run", "score"])
    parser.add_argument("--work", type=lambda p: Path(p).expanduser().resolve(), default=Path("~/.cache/proveit-reliability").expanduser())
    parser.add_argument("--label", default="results", help="name of a result set")
    parser.add_argument("--laravel", help="fresh Laravel project to copy; Laravel scenarios are skipped without it")
    parser.add_argument("--only", nargs="*", help="scenario ids")
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--out", help="write the scores to this JSON file")
    parser.add_argument("-j", "--jobs", type=int, default=2)
    args = parser.parse_args()
    if args.action == "score":
        return score(args)
    args.work.mkdir(parents=True, exist_ok=True)
    cases = [c for c in SCENARIOS if (not args.only or c["id"] in args.only) and (c["stack"] != "laravel" or args.laravel)]
    if args.action == "run":
        target = args.work / args.label / "plugin"
        if not target.exists():  # one result set always tests one plugin version
            for name in RUNTIME:
                shutil.copytree(str(PLUGIN / name), str(target / name), ignore=shutil.ignore_patterns("__pycache__"))
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        outcomes = list(pool.map(lambda case: (check if args.action == "check" else verify)(case, args), cases))
    return 1 if args.action == "check" and not all(outcomes) else 0


if __name__ == "__main__":
    sys.exit(main())
