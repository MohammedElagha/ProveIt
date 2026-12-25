"""Shared helpers: errors, state directory, atomic writes, ids, text safety."""
from __future__ import annotations

import errno
import json
import os
import re
import secrets
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")


class ProveItError(Exception):
    """An expected failure that should be shown to the user without a traceback."""


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def state_dir() -> Path:
    """Local state root, outside any reviewed repository by default."""
    override = os.environ.get("PROVEIT_STATE_DIR")
    if override:
        base = Path(override).expanduser()
    elif os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"]) / "proveit"
    else:
        xdg = os.environ.get("XDG_STATE_HOME")
        base = (Path(xdg) if xdg else Path.home() / ".local" / "state") / "proveit"
    return base.absolute()


def explain_os_error(exc: OSError) -> str:
    """The error text, with a way out when the state directory cannot be written."""
    text = str(exc)
    if exc.errno in (errno.EROFS, errno.EACCES, errno.EPERM) and exc.filename:
        state, target = state_dir(), Path(os.fsdecode(exc.filename)).absolute()
        if target == state or state in target.parents or target in state.parents:
            text += (". ProveIt stores its runs in %s. If Claude Code's Bash sandbox is on, add that folder to "
                     "sandbox.filesystem.allowWrite in the settings, or set PROVEIT_STATE_DIR to a writable folder." % state)
    return text


def secure_mkdir(path: Path) -> Path:
    """Create a directory (and missing parents) readable only by the owner."""
    missing = []
    current = path
    while not current.exists():
        missing.append(current)
        current = current.parent
    for item in reversed(missing):
        try:
            item.mkdir(mode=0o700)
        except FileExistsError:
            pass
    return path


def slugify(text: str, limit: int = 32) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")[:limit].strip("-")
    return slug or "task"


def new_id(label: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return "%s-%s-%s" % (stamp, slugify(label), secrets.token_hex(3))


def check_id(value: str, kind: str = "id") -> str:
    if not ID_RE.match(value or "") or ".." in value:
        raise ProveItError("invalid %s: %r" % (kind, value))
    return value


def dump_json(data) -> bytes:
    # Undecodable filename bytes are held as lone surrogates; backslashreplace
    # turns them into valid \udcXX JSON escapes that round-trip.
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False)
    return (text + "\n").encode("utf-8", "backslashreplace")


def write_bytes(path: Path, data: bytes) -> None:
    """Atomic, owner-only write."""
    secure_mkdir(path.parent)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, str(path))
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_json(path: Path, data) -> None:
    write_bytes(path, dump_json(data))


def create_exclusive(path: Path, data: bytes = b"") -> bool:
    """Create a file only if absent. Returns False when someone else won the race."""
    secure_mkdir(path.parent)
    try:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    return True


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ProveItError("not found: %s" % path)
    except (ValueError, OSError) as exc:
        raise ProveItError("cannot read %s: %s" % (path, exc))


_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[@-Z\\-_])")
_BIDI = dict.fromkeys([0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069])


def clean_text(value) -> str:
    """Remove terminal escapes, control characters and bidi overrides from untrusted text."""
    text = "" if value is None else str(value)
    text = _ANSI.sub("", text).translate(_BIDI)
    text = text.encode("utf-8", "replace").decode("utf-8")
    return "".join(c for c in text if c in "\n\t" or (ord(c) >= 32 and not 127 <= ord(c) < 160))


def one_line(value, limit: int = 0) -> str:
    text = " ".join(clean_text(value).split())
    if limit and len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text
