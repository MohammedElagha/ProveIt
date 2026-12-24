"""Parse the free-form argument text of /proveit:verify."""
from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import Dict, List

from .gitutil import discover, git_available, resolve_commit
from .util import ProveItError

MODES = ("quick", "standard", "deep")
USAGE = ("[quick|standard|deep] [visual] [against <spec-file|branch|commit>] [--task \"...\"] "
         "[--baseline <id>|none] [--repo <path>]... [--lang en|ar]")


def _target(value: str, cwd: Path, repos: List[str]) -> Dict[str, str]:
    path = Path(value).expanduser()
    path = path if path.is_absolute() else cwd / path
    is_file = path.is_file()
    commit = None
    if git_available() and not value.startswith(("-", "/", "./", "../", "~")):
        places = [p if p.is_absolute() else cwd / p for p in (Path(r).expanduser() for r in repos or ["."])]
        commit = next(filter(None, (resolve_commit(r, value) for r in discover([p for p in places if p.is_dir()] or [cwd]))), None)
    if is_file and commit:
        raise ProveItError("%r is both a file and a git reference. Write ./%s for the file or "
                           "refs/heads/%s for the branch." % (value, value, value))
    if is_file:
        return {"spec": str(path.resolve())}
    if commit:
        return {"ref": value}
    raise ProveItError("'against %s': no such file, branch or commit" % value)


def parse(text: str, cwd: Path) -> Dict:
    result: Dict = {"mode": "auto", "visual": False, "spec": None, "ref": None, "task": None,
                    "baseline": None, "repos": [], "lang": None, "focus": None}
    try:
        # An apostrophe inside a word ("don't") is text, not a quote.
        tokens = [t.replace("\ue000", "'") for t in shlex.split(re.sub(r"(?<=\w)'(?=\w)", "\ue000", text))]
    except ValueError:
        raise ProveItError("unbalanced quotes in arguments. Usage: %s" % USAGE)
    focus, targets, index = [], [], 0
    options = {"--task": "task", "--baseline": "baseline", "--lang": "lang", "--repo": "repos"}
    while index < len(tokens):
        token = tokens[index]
        index += 1
        name, eq, inline = token.partition("=")
        if name in options:
            if eq:
                value = inline
            elif index < len(tokens):
                value = tokens[index]
                index += 1
            else:
                raise ProveItError("%s needs a value. Usage: %s" % (name, USAGE))
            if name == "--repo":
                result["repos"].append(value)
            else:
                result[options[name]] = value
        elif token.startswith("--"):
            raise ProveItError("unknown option %s. Usage: %s" % (token, USAGE))
        elif token in MODES and not focus:
            if result["mode"] not in ("auto", token):
                raise ProveItError("choose one of quick, standard or deep")
            result["mode"] = token
        elif token == "visual" and not focus:
            result["visual"] = True
        elif token == "against":
            if index >= len(tokens):
                raise ProveItError("'against' needs a spec file, branch or commit. Usage: %s" % USAGE)
            targets.append(tokens[index])
            index += 1
        else:
            focus.append(token)
    for target in targets:
        for key, value in _target(target, cwd, result["repos"]).items():
            if result[key]:
                raise ProveItError("'against' was given two %s targets" % ("spec" if key == "spec" else "git"))
            result[key] = value
    if result["lang"] not in (None, "en", "ar"):
        raise ProveItError("--lang must be en or ar")
    if result["ref"] and result["baseline"] not in (None, "none"):
        raise ProveItError("use either 'against <git reference>' or --baseline, not both")
    result["focus"] = " ".join(focus) or None
    return result
