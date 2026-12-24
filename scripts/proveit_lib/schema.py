"""Validator for the JSON Schema subset used in schemas/ (no third-party packages)."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import List

from .util import ProveItError

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "schemas"
_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


@lru_cache(maxsize=None)
def load(name: str) -> dict:
    return json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))


def _is_type(value, name: str) -> bool:
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, _TYPES[name])


def _check(value, schema: dict, where: str, errors: List[str]) -> None:
    if "$ref" in schema:
        name, _, pointer = schema["$ref"].partition("#")
        target = load(name)
        for part in pointer.strip("/").split("/"):
            target = target[part]
        return _check(value, target, where, errors)
    wanted = schema.get("type")
    if wanted:
        names = wanted if isinstance(wanted, list) else [wanted]
        if not any(_is_type(value, n) for n in names):
            errors.append("%s: expected %s" % (where, " or ".join(names)))
            return
    if "enum" in schema and value not in schema["enum"]:
        errors.append("%s: %r is not one of %s" % (where, value, ", ".join(schema["enum"])))
    if isinstance(value, str):
        if len(value.strip()) < schema.get("minLength", 0):
            errors.append("%s: must not be empty" % where)
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append("%s: %r does not match %s" % (where, value, schema["pattern"]))
    elif isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            _check(item, schema["items"], "%s[%d]" % (where, index), errors)
    elif isinstance(value, dict):
        props = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                errors.append("%s: missing %r" % (where, name))
        for name, item in value.items():
            if name in props:
                _check(item, props[name], "%s.%s" % (where, name), errors)
            elif schema.get("additionalProperties") is False:
                errors.append("%s: unknown field %r" % (where, name))


def validate(value, kind: str) -> List[str]:
    """Return a list of problems (empty when valid)."""
    errors: List[str] = []
    _check(value, load(kind + ".schema.json"), kind, errors)
    if isinstance(value, dict) and not errors:
        for field in ("requirements", "assessments", "findings", "checks"):
            ids = [item["id"] for item in value.get(field, []) if isinstance(item, dict) and "id" in item]
            for dup in sorted({i for i in ids if ids.count(i) > 1}):
                errors.append("%s.%s: duplicate id %s" % (kind, field, dup))
    return errors


def require_valid(value, kind: str) -> None:
    errors = validate(value, kind)
    if errors:
        more = "" if len(errors) <= 15 else "\n  ... and %d more" % (len(errors) - 15)
        raise ProveItError("invalid %s document:\n  %s%s" % (kind, "\n  ".join(errors[:15]), more))
