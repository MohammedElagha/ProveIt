"""Opt-in hook behavior. Does nothing unless the user turned the `automation` option on.

UserPromptSubmit: capture one baseline per session, before the first request is worked on.
Stop: remember what Claude said is complete, and show the user one reminder per session when files changed. It never blocks, never
adds text to Claude's context and never starts a verification, so it cannot loop.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from . import baseline, claims
from .changes import collect
from .gitutil import find_root, git_available
from .util import check_id, create_exclusive, read_json, state_dir, write_json


def enabled() -> bool:
    return os.environ.get("CLAUDE_PLUGIN_OPTION_AUTOMATION", "").strip().lower() in ("true", "1", "yes", "on")


def _remember_claims(marker: Path, state: dict, message: str) -> None:
    """Keep the completion claims of Claude's last message for the next verification, not the message itself."""
    if not message or "PROVEIT" in message:  # a ProveIt report is not a statement of the implementer
        return
    known = {claims.key(c["text"]) for c in state.get("claims", [])}
    new = [c for c in claims.find(message[:100000].splitlines(), "message", message=True) if claims.key(c["text"]) not in known]
    others = [t for t in state.get("unmatched", []) + claims.unmatched(message[:100000].splitlines())]
    state.update(unmatched=list(dict.fromkeys(others))[-claims.UNMATCHED_LIMIT:])
    state.update(claims=(state.get("claims", []) + new)[-claims.LIMIT:], messages=state.get("messages", 0) + 1)
    write_json(marker, state)


def handle(payload: dict) -> Optional[str]:
    """Return JSON to print, or None. Only called when automation is enabled."""
    session = check_id(str(payload.get("session_id", "")), "session id")
    cwd = Path(str(payload.get("cwd", ".")))
    if not git_available() or not cwd.is_dir() or not find_root(cwd):
        return None
    marker = state_dir() / "sessions" / (session + ".json")
    event = payload.get("hook_event_name")
    if event == "UserPromptSubmit":
        prompt = str(payload.get("prompt", ""))
        if prompt.lstrip().startswith("/") or not create_exclusive(marker, b"{}"):
            return None
        record = baseline.capture([cwd], task=" ".join(prompt.split())[:80], request=prompt[:8000],
                                  session=session, origin="automation")
        write_json(marker, {"baseline": record["id"], "reminded": False})
        return None
    if event == "Stop" and marker.is_file() and not payload.get("stop_hook_active"):
        state = read_json(marker)
        if not state.get("baseline"):
            return None
        _remember_claims(marker, state, str(payload.get("last_assistant_message") or ""))
        if state.get("reminded"):
            return None
        record = baseline.load(state["baseline"])
        change_set = collect([r["root"] for r in record["repositories"]], record)
        touched = [f for r in change_set["repositories"] for f in r["files"] if f["attribution"] != "pre_existing"]
        if not touched:
            return None
        write_json(marker, dict(state, reminded=True))
        return json.dumps({"systemMessage": "ProveIt: %d file(s) changed since this session's baseline (risk %s). "
                           "Run /proveit:verify when the task is done." % (len(touched), change_set["risk"]["level"])})
    return None
