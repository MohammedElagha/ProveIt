"""What a conclusion depends on besides the reviewed code: ignored files, environment variables and outside services.

Only what was declared is looked at. States are kept as keyed digests with a random key per run, never as content or
values, and the report shows only whether something was available.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from pathlib import Path
from typing import Dict, List

from .fingerprint import fingerprint
from .redact import redact
from .util import ProveItError, clean_text, create_exclusive, one_line, read_json, secure_mkdir, write_json

KINDS = ("file", "env", "external")
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")
MASKED_LENGTH = 6  # replacing shorter values, such as "1" or "true", would destroy unrelated output


def folder(run_dir: Path) -> Path:
    return run_dir / "dependencies"


def load(run_dir: Path) -> List[Dict]:
    return [read_json(p) for p in sorted(folder(run_dir).glob("D*.json")) if p.stat().st_size]


def _place(roots: List[str], name: str) -> Dict:
    """The reviewed repository and the path inside it. Nothing outside is read and links are not followed."""
    bases = [Path(r) for r in roots]
    given = Path(name).expanduser()
    full = [given] if given.is_absolute() else [b / given for b in bases]
    found = []
    for path in full:
        path = path.parent.resolve() / path.name
        base = next((b for b in bases if b.resolve() in path.parents), None)
        if base:
            found.append((base, path.relative_to(base.resolve()).as_posix(), path))
    if not found:
        raise ProveItError("a declared file has to be inside a reviewed repository: %s" % one_line(name))
    present = [f for f in found if os.path.lexists(str(f[2]))] or found
    if len(present) > 1:
        raise ProveItError("several repositories could be meant, give the full path: %s" % one_line(name))
    base, rel, path = present[0]
    if path.is_symlink() or path.is_dir():
        raise ProveItError("declare a single regular file, not a link or a folder: %s" % one_line(name))
    return {"root": str(base), "name": rel}


def declare(run_dir: Path, roots: List[str], kind: str, name: str, requirements: List[str]) -> Dict:
    if kind == "env":
        if not _VARIABLE.fullmatch(name):
            raise ProveItError("give only the name of the variable, never its value")  # the text is not repeated
        entry = {"name": name}
    elif kind == "file":
        entry = _place(roots, name)
    else:
        entry = {"name": redact(one_line(clean_text(name), 200))[0]}
        if not entry["name"]:
            raise ProveItError("an external dependency needs a name")
    entry.update(kind=kind, requirement_ids=sorted(set(requirements)))
    for known in load(run_dir):
        if {k: v for k, v in known.items() if k != "id"} == entry:
            return known
    secure_mkdir(folder(run_dir))
    create_exclusive(folder(run_dir) / "key", os.urandom(32).hex().encode("ascii"))
    number = len(list(folder(run_dir).glob("D*.json"))) + 1
    while not create_exclusive(folder(run_dir) / ("D%03d.json" % number)):
        number += 1
    entry["id"] = "D%03d" % number
    write_json(folder(run_dir) / (entry["id"] + ".json"), entry)
    return entry


def states(run_dir: Path) -> Dict[str, str]:
    """{id: keyed digest of the present state, or "" if it is not there}. Services are left out: only a command can tell."""
    items = load(run_dir)
    if not items:
        return {}
    key, out = (folder(run_dir) / "key").read_bytes(), {}
    for item in items:
        state = None
        if item["kind"] == "env":
            state = os.environ.get(item["name"])
        elif item["kind"] == "file":
            # Read every time: the plain hash of a short secret could be guessed, so it must not enter the cache.
            found = fingerprint(Path(item["root"]), item["name"])
            state = found["id"] if found["kind"] == "file" else None
        else:
            continue
        out[item["id"]] = hmac.new(key, os.fsencode(state), hashlib.sha256).hexdigest()[:16] if state is not None else ""
    return out


def mask(run_dir: Path):
    """A function that removes the values of the declared variables from text, or from every text of a document."""
    values = sorted(((os.environ.get(i["name"]) or "", i["name"]) for i in load(run_dir) if i["kind"] == "env"), key=lambda v: -len(v[0]))
    values = [v for v in values if len(v[0]) >= MASKED_LENGTH]

    def apply(data):
        if isinstance(data, str):
            for value, name in values:
                data = data.replace(value, "[REDACTED:env %s]" % name)
            return data
        if isinstance(data, dict):
            return {k: apply(v) for k, v in data.items()}
        return [apply(v) for v in data] if isinstance(data, list) else data

    return apply if values else lambda data: data


def concerns(item: Dict, requirement_ids: List[str]) -> bool:
    """A dependency without requirements concerns all of them, and so does evidence without requirements."""
    return not item["requirement_ids"] or not requirement_ids or bool(set(item["requirement_ids"]) & set(requirement_ids))


def annotate(items: List[Dict], evidence: List[Dict], now: Dict[str, str]) -> None:
    """Replace the digests in the evidence by what they mean: which dependencies changed since, or were not recorded."""
    for proof in evidence:
        then = proof.pop("dependencies", {})
        relevant = [i["id"] for i in items if i["id"] in now and concerns(i, proof.get("requirement_ids", []))]
        found = {"changed": [i for i in relevant if i in then and then[i] != now[i]], "unknown": [i for i in relevant if i not in then]}
        if found["changed"] or found["unknown"]:
            proof["dependency_state"] = found


def status(items: List[Dict], evidence: List[Dict], now: Dict[str, str], verifiable) -> List[Dict]:
    """Every declared dependency as available, unavailable or unverified. A service needs a command that reached it."""
    out = []
    for item in items:
        if item["id"] in now:
            state = "available" if now[item["id"]] else "unavailable"
        else:
            probes = [e for e in evidence if item["id"] in e.get("about_ids", []) and e["origin"] == "proveit_exec" and verifiable(e)]
            state = "unverified" if not probes else "available" if probes[-1]["outcome"] == "matched" else "unavailable"
        out.append({k: item[k] for k in ("id", "kind", "name", "requirement_ids")})
        out[-1]["status"] = state
    return out
