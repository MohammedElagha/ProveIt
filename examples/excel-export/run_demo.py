#!/usr/bin/env python3
"""End-to-end demonstration with a synthetic project.

Real: the Git repository, baseline, change detection, risk, command execution, generated
workbook, hashes, verdict and reports. Scripted: the reviewer documents, which stand in for
AI reviewers. So this shows the machinery, not the reasoning quality of an AI reviewer.

Usage: python3 run_demo.py [--lang en|ar] [--out DIR]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[1] / "scripts"
REQUEST = ("Add an Excel export to the orders list. It must export all orders that match the active filter, across all "
           "pages. Customer names can be Arabic. Don't change how the list itself behaves.")


def run(*command, cwd, ok=(0,), data=None):
    done = subprocess.run([str(c) for c in command], cwd=str(cwd), input=data, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, encoding="utf-8")
    if done.returncode not in ok:
        raise SystemExit("%s\n%s" % (command, done.stdout))
    return done.stdout


def texts(lang):
    return json.loads((HERE / ("review.%s.json" % lang)).read_text(encoding="utf-8"))


def demo(lang, work):
    """Run the scenario in `work` and return the run directory."""
    project, state = work / "orders-app", work / "state"
    os.environ["PROVEIT_STATE_DIR"] = str(state)
    tool = [sys.executable, SCRIPTS / "proveit.py"]
    recorder = [sys.executable, SCRIPTS / "proveit_exec.py"]
    shutil.copytree(str(HERE / "before"), str(project), ignore=shutil.ignore_patterns("__pycache__"))
    (project / ".gitignore").write_text("__pycache__/\n")
    git = ["git", "-c", "user.name=Demo", "-c", "user.email=demo@example.com", "-c", "commit.gpgsign=false"]
    run("git", "init", "-q", cwd=project)
    run(*git, "add", ".", cwd=project)
    run(*git, "commit", "-q", "-m", "Orders list", cwd=project)
    run(*tool, "baseline", "capture", "--stdin", cwd=project, data=json.dumps({"task": "Excel export", "request": REQUEST}))

    # "The AI agent" implements the task. shutil.copy sets new modification times, as real edits do;
    # preserved times plus an equal file size would hide the edit from Git.
    shutil.copytree(str(HERE / "after"), str(project), dirs_exist_ok=True, copy_function=shutil.copy,
                    ignore=shutil.ignore_patterns("__pycache__"))

    out = run(*tool, "start", "--lang", lang, "--demo", cwd=project)
    run_id = out.split("run: ", 1)[1].split("\n", 1)[0]
    text = texts(lang)
    run(*tool, "put", "--run", run_id, "--name", "intent", cwd=project, data=json.dumps(text["intent"]))
    common = [*recorder, "--run", run_id, "--synthetic"]
    title = text["evidence"]
    workbook = work / "orders.xlsx"
    # Copies keep the location of this checkout out of the recorded evidence.
    shutil.copy(str(HERE / "check_export.py"), str(work))
    shutil.copytree(str(HERE / "before"), str(work / "base"))
    check = ["python3", "-B", work / "check_export.py"]
    run(*common, "--title", title[0], "--type", "test_output", "--req", "R001", "--", "python3", "-B", "-m",
        "unittest", "-v", "tests.test_listing", "tests.test_export", cwd=project)
    run(*common, "--title", title[1], "--req", "R001", "--req", "R004", "--", *check, "content", workbook, cwd=project)
    run(*common, "--title", title[2], "--req", "R002", "--", *check, "filter", workbook, cwd=project)
    run(*common, "--title", title[3], "--type", "comparison", "--req", "R003", "--", *check, "complete", workbook, cwd=project, ok=(1,))
    probe = "from orders.listing import list_orders; n = len(list_orders()['rows']); print('rows on page 1:', n); raise SystemExit(n != 20)"
    run(*common, "--title", title[4], "--req", "R005", "--cwd", work / "base", "--", "python3", "-B", "-c", probe, cwd=project)
    run(*common, "--title", title[5], "--req", "R005", "--", "python3", "-B", "-c", probe, cwd=project, ok=(1,))
    run(*tool, "evidence", "--run", run_id, "--title", title[6], "--type", "generated_file", "--status", "executed", "--synthetic",
        "--req", "R001", "--file", workbook, "--outcome", "matched",
        "--input", "status=paid", "--expected", "an .xlsx workbook", "--observed", "%d bytes, opened by check_export.py" % workbook.stat().st_size, cwd=project)
    run(*tool, "diff", "--run", run_id, "--record", cwd=project)  # E008, which the scope check cites
    for name in ("requirements", "scope", "functional", "regression"):
        document = dict(text[name], reviewer=name, independent=False)
        run(*tool, "put", "--run", run_id, "--name", "review-" + name, cwd=project, data=json.dumps(document))
    run(*tool, "put", "--run", run_id, "--name", "synthesis", cwd=project, data=json.dumps(text["synthesis"]))
    print(run(*tool, "report", "--run", run_id, cwd=project))
    return state / "runs" / run_id


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lang", choices=["en", "ar"], default="en")
    parser.add_argument("--out", help="copy the finished report and evidence to this new directory")
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="proveit-demo-"))
    folder = demo(args.lang, work)
    if args.out:
        shutil.copytree(str(folder), args.out, ignore=lambda d, names: [n for n in names if n.startswith(("run.", "changes.", "claims.", "hashes.", "review-", "intent", "synthesis")) or
                                                                       (Path(d).name == "evidence" and n.endswith(".json"))])
        shutil.rmtree(str(work))
        printed = Path(args.out) / "report.txt"  # drop the path of the removed working directory
        printed.write_text(printed.read_text(encoding="utf-8").replace(str(folder), "."), encoding="utf-8")
    else:
        print("Files are in %s" % work)


if __name__ == "__main__":
    main()
