"""Opt-in hook behavior. Does nothing unless the user turned the `automation` option on.

UserPromptSubmit: capture one baseline per session, before the first request is worked on.
Stop: show the user one reminder per session when files changed. It never blocks, never
adds text to Claude's context and never starts a verification, so it cannot loop.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from . import baseline
from .changes import collect
from .gitutil import find_root, git_available
from .util import check_id, create_exclusive, read_json, state_dir, write_json


def enabled() -> bool:
    return os.environ.get("CLAUDE_PLUGIN_OPTION_AUTOMATION", "").strip().lower() in ("true", "1", "yes", "on")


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
        if not state.get("baseline") or state.get("reminded"):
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
