"""File fingerprints that never follow symbolic links and never store file content."""
from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path
from typing import Dict, Tuple

from .redact import is_sensitive_path

LARGE_BYTES = 32 * 1024 * 1024
SAMPLE = 1024 * 1024
MAX_FILES = 20000
SKIP_DIRS = {".git", "node_modules", "vendor", ".venv", "venv", "__pycache__", ".tox", "dist",
             "build", ".next", ".cache", "target", ".idea"}


def _is_within(root: Path, path: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def fingerprint(root: Path, rel: str) -> Dict:
    """Describe the current on-disk state of root/rel."""
    full = Path(root) / rel
    entry: Dict = {}
    if is_sensitive_path(rel):
        entry["sensitive"] = True
    # A symlinked parent directory could lead outside the repository.
    if not _is_within(Path(root).resolve(), full.parent.resolve()):
        return dict(entry, kind="outside", id="outside")
    try:
        info = os.lstat(str(full))
    except (FileNotFoundError, NotADirectoryError):
        return dict(entry, kind="missing", id="missing")
    except OSError as exc:
        return dict(entry, kind="unreadable", id="unreadable:%s" % exc.errno)
    if stat.S_ISLNK(info.st_mode):
        target = os.readlink(str(full))
        digest = hashlib.sha256(os.fsencode(target)).hexdigest()
        return dict(entry, kind="symlink", id="link:" + digest)
    if stat.S_ISDIR(info.st_mode):
        return dict(entry, kind="directory", id="directory")
    if not stat.S_ISREG(info.st_mode):
        return dict(entry, kind="special", id="special")
    digest = hashlib.sha256()
    try:
        with open(str(full), "rb") as handle:
            first = handle.read(8192)
            handle.seek(0)
            if info.st_size > LARGE_BYTES:
                digest.update(handle.read(SAMPLE))
                handle.seek(-SAMPLE, os.SEEK_END)
                digest.update(handle.read(SAMPLE))
                ident = "partial:%d:%d:%s" % (info.st_size, info.st_mtime_ns, digest.hexdigest())
                entry["partial"] = True
            else:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
                ident = "sha256:" + digest.hexdigest()
    except OSError as exc:
        return dict(entry, kind="unreadable", id="unreadable:%s" % exc.errno)
    return dict(entry, kind="file", id=ident, size=info.st_size, binary=b"\0" in first,
                executable=bool(info.st_mode & 0o111))


def is_placeholder(root: Path, rel: str) -> bool:
    """True for a /dev/null device, which Claude Code's Bash sandbox mounts over protected paths."""
    try:
        info = os.lstat(str(Path(root) / rel))
        return stat.S_ISCHR(info.st_mode) and info.st_rdev == os.stat(os.devnull).st_rdev
    except OSError:
        return False


def walk_files(root: Path) -> Tuple[Dict[str, Dict], bool]:
    """Fingerprint a plain directory (used when Git is unavailable)."""
    result: Dict[str, Dict] = {}
    for current, dirs, files in os.walk(str(root), followlinks=False):
        links = [d for d in dirs if os.path.islink(os.path.join(current, d))]
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and d not in links)
        for name in sorted(files + links):
            if len(result) >= MAX_FILES:
                return result, True
            rel = os.path.relpath(os.path.join(current, name), str(root)).replace(os.sep, "/")
            if not is_placeholder(root, rel):
                result[rel] = fingerprint(root, rel)
    return result, False


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(str(path), "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()
