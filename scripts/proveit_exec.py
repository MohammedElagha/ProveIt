#!/usr/bin/env python3
"""Run one project command without a shell and record it as evidence.

Skills never pre-approve this script, so Claude Code's own permission rules decide on each command.
Example: proveit_exec.py --run ID --title "Unit tests" --type test_output --req R001 -- npm test
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from proveit_lib import evidence, runs  # noqa: E402
from proveit_lib.util import ProveItError, clean_text, read_json  # noqa: E402


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command = []
    if "--" in argv:
        index = argv.index("--")
        argv, command = argv[:index], argv[index + 1:]
    p = argparse.ArgumentParser(prog="proveit_exec.py", description=__doc__.splitlines()[0],
                                usage="%(prog)s --run ID --title TITLE [options] -- command [args...]")
    p.add_argument("--run", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--type", default="command_output", choices=evidence.TYPES)
    p.add_argument("--req", action="append", default=[], help="related requirement id (repeatable)")
    p.add_argument("--about", action="append", default=[], metavar="ID", help="finding (FUN-001) or declared dependency (D001) this command examines (repeatable)")
    p.add_argument("--cwd", help="defaults to the reviewed repository")
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("--expected", default="", help="expected behavior in words")
    p.add_argument("--expect-exit", type=int, default=0)
    p.add_argument("--expect-text", action="append", default=[], help="text the output must contain (repeatable)")
    p.add_argument("--input", default="", help="describe the input used")
    p.add_argument("--synthetic", action="store_true", help="the input was made up for this test")
    p.add_argument("--limitations", default="")
    p.add_argument("--user-authorized", default="", metavar="QUOTE", help="the user's own words allowing a refused command")
    args = p.parse_args(argv)
    try:
        path = runs.run_path(args.run)
        cwd = Path(args.cwd or read_json(path / "run.json")["roots"][0])
        record = evidence.execute(path, command, cwd, args.title, args.type, args.req, args.expected, args.expect_exit,
                                  args.expect_text, args.input, args.synthetic, args.timeout, args.user_authorized, args.limitations, args.about)
    except (ProveItError, OSError) as exc:
        sys.stderr.write("proveit: %s\n" % clean_text(exc))
        return 2
    print("%s %s (%d ms)\n%s\nartifact: %s" % (record["id"], record["outcome"], record["duration_ms"], record["observed"], path / record["artifact"]))
    return 0 if record["outcome"] == "matched" else 1


if __name__ == "__main__":
    sys.exit(main())
