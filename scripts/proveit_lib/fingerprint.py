"""File fingerprints that never follow symbolic links and never store file content."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import time
from pathlib import Path
from typing import Dict, Optional, Tuple

from .redact import is_sensitive_path
from .util import ProveItError, read_json, write_bytes

LARGE_BYTES = 32 * 1024 * 1024
SAMPLE = 1024 * 1024
MAX_FILES = 20000
SETTLED_NS = 2 * 10 ** 9  # a file touched more recently could change again without a new timestamp
SKIP_DIRS = {".git", "node_modules", "vendor", ".venv", "venv", "__pycache__", ".tox", "dist",
             "build", ".next", ".cache", "target", ".idea"}


def _is_within(root: Path, path: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


class HashCache:
    """Content hashes of files whose metadata did not change since they were read, kept for one run.

    An entry is only used if device, inode, mode, size, modification and status-change time are all equal. Programs can
    set the modification time but not the status-change time. Windows has no such time, so nothing is cached there.
    """

    def __init__(self, path: Path):
        self.path, self.fresh, self.parents = path, {}, {}
        try:
            stored = read_json(path)
            self.known = stored if isinstance(stored, dict) else {}
        except ProveItError:
            self.known = {}

    @staticmethod
    def _key(info) -> list:
        return [info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns]

    def get(self, full: str, info) -> Optional[Dict]:
        found = self.known.get(full)
        return dict(found[1]) if os.name != "nt" and found and found[0] == self._key(info) else None

    def ident(self, full: str) -> Optional[str]:
        """Identity of a file that is still the one that was read, with a single system call."""
        if full not in self.known:
            return None
        try:
            found = self.get(full, os.lstat(full))
        except OSError:
            return None
        return found["id"] if found else None

    def put(self, full: str, info, entry: Dict) -> None:
        after = os.lstat(full)  # unchanged while it was read, and long enough ago
        if os.name != "nt" and self._key(after) == self._key(info) and time.time_ns() - max(info.st_mtime_ns, info.st_ctime_ns) > SETTLED_NS:
            self.fresh[full] = [self._key(info), entry]

    def save(self) -> None:
        if self.fresh:
            self.known.update(self.fresh)
            self.fresh = {}
            write_bytes(self.path, json.dumps(self.known).encode("ascii"))


def _parent_inside(root: Path, full: Path, cache: Optional[HashCache]) -> bool:
    if cache is None:
        return _is_within(Path(root).resolve(), full.parent.resolve())
    key = (str(root), str(full.parent))
    if key not in cache.parents:
        cache.parents[key] = _is_within(Path(root).resolve(), full.parent.resolve())
    return cache.parents[key]


def fingerprint(root: Path, rel: str, cache: Optional[HashCache] = None) -> Dict:
    """Describe the current on-disk state of root/rel."""
    full = Path(root) / rel
    entry: Dict = {}
    if is_sensitive_path(rel):
        entry["sensitive"] = True
    # A symlinked parent directory could lead outside the repository.
    if not _parent_inside(root, full, cache):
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
    known = cache.get(str(full), info) if cache else None
    if known:
        return dict(entry, **known)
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
    found = dict(kind="file", id=ident, size=info.st_size, binary=b"\0" in first, executable=bool(info.st_mode & 0o111))
    if cache:
        try:
            cache.put(str(full), info, found)
        except OSError:
            pass  # removed in the meantime
    return dict(entry, **found)


def is_placeholder(root: Path, rel: str) -> bool:
    """True for a /dev/null device, which Claude Code's Bash sandbox mounts over protected paths."""
    try:
        info = os.lstat(str(Path(root) / rel))
        return stat.S_ISCHR(info.st_mode) and info.st_rdev == os.stat(os.devnull).st_rdev
    except OSError:
        return False


def walk_files(root: Path, cache: Optional[HashCache] = None) -> Tuple[Dict[str, Dict], bool]:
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
                result[rel] = fingerprint(root, rel, cache)
    return result, False


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(str(path), "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()
