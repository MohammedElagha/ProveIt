"""Read structured documents: JSON, or a small YAML subset.

Claude Code refuses to pre-approve shell commands that contain a brace followed by a quote, so JSON
in a heredoc would need a permission prompt every time. The subset avoids braces altogether:

  key: text            keys are lowercase words with underscores
  key: "quoted"        double quotes follow JSON rules, single quotes are literal
  key: [R001, R002]    lists on one line, [] for an empty list
  key: |               literal block; > joins the lines
  - item               lists of text or of mappings
  # comment            only on a line of its own

A more deeply indented line continues the text above it. `true` and `false` are booleans; everything
else, numbers included, is text. Anchors, tags and inline mappings are not supported.
"""
from __future__ import annotations

import json
import re
from typing import List, Tuple

from .util import ProveItError

_KEY = re.compile(r"^([a-z][a-z0-9_]*):(?:\s+(.*))?$")


def parse(text: str):
    if text.lstrip()[:1] in ("{", "["):
        try:
            return json.loads(text)
        except ValueError as exc:
            raise ProveItError("not valid JSON: %s" % exc)
    reader = _Reader(text)
    if not reader.more():
        raise ProveItError("the document is empty")
    value = reader.block(reader.peek()[0])
    if reader.more():
        reader.fail("unexpected indentation")
    return value


class _Reader:
    def __init__(self, text: str):
        self.lines: List[Tuple[int, str, int]] = []
        for number, raw in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
            stripped = raw.lstrip(" ")
            if stripped.startswith("\t"):
                raise ProveItError("line %d: indent with spaces, not tabs" % number)
            self.lines.append((len(raw) - len(stripped), stripped.rstrip(), number))
        self.at = 0

    def fail(self, message: str):
        number = self.lines[min(self.at, len(self.lines) - 1)][2]
        raise ProveItError("line %d: %s" % (number, message))

    def more(self) -> bool:
        while self.at < len(self.lines) and (not self.lines[self.at][1] or self.lines[self.at][1].startswith("#")):
            self.at += 1
        return self.at < len(self.lines)

    def peek(self) -> Tuple[int, str, int]:
        return self.lines[self.at]

    def block(self, indent: int):
        return self.items(indent) if self._is_item(self.peek()[1]) else self.mapping(indent)

    @staticmethod
    def _is_item(text: str) -> bool:
        return text == "-" or text.startswith("- ")

    def items(self, indent: int) -> list:
        result = []
        while self.more() and self.peek()[0] == indent and self._is_item(self.peek()[1]):
            _, text, number = self.peek()
            rest = text[1:].lstrip()
            if not rest:
                self.at += 1
                if not self.more() or self.peek()[0] <= indent:
                    self.fail("empty list item")
                result.append(self.block(self.peek()[0]))
            elif _KEY.match(rest):
                # "- key: value" opens a mapping indented to the key.
                inner = indent + len(text) - len(rest)
                self.lines[self.at] = (inner, rest, number)
                result.append(self.mapping(inner))
            else:
                self.at += 1
                result.append(self.scalar(rest, indent))
        return result

    def mapping(self, indent: int) -> dict:
        result = {}
        while self.more() and self.peek()[0] == indent and not self._is_item(self.peek()[1]):
            match = _KEY.match(self.peek()[1])
            if not match:
                self.fail("expected 'key: value'")
            key, rest = match.group(1), (match.group(2) or "").strip()
            if key in result:
                self.fail("duplicate key %r" % key)
            self.at += 1
            if rest:
                result[key] = self.scalar(rest, indent)
            elif self.more() and (self.peek()[0] > indent or (self.peek()[0] == indent and self._is_item(self.peek()[1]))):
                start = self.peek()
                nested = self._is_item(start[1]) or _KEY.match(start[1])
                self.at += 0 if nested else 1
                result[key] = self.block(start[0]) if nested else self.scalar(start[1], indent)
            else:
                result[key] = ""
        if self.more() and self.peek()[0] > indent:
            self.fail("unexpected indentation")
        return result

    def scalar(self, text: str, indent: int):
        if text in ("|", ">", "|-", ">-"):
            return self.literal(indent, text[0] == ">")
        while self.at < len(self.lines) and self.lines[self.at][1] and self.lines[self.at][0] > indent:
            text += " " + self.lines[self.at][1]
            self.at += 1
        if text in ("true", "false"):
            return text == "true"
        if text.startswith("[") and text.endswith("]"):
            return [self.quoted(part) for part in self.split(text[1:-1])]
        return self.quoted(text)

    def literal(self, indent: int, fold: bool) -> str:
        lines, base = [], None
        while self.at < len(self.lines) and (not self.lines[self.at][1] or self.lines[self.at][0] > indent):
            depth, text, _ = self.lines[self.at]
            base = depth if base is None and text else base
            lines.append(" " * max(depth - (base or 0), 0) + text if text else "")
            self.at += 1
        return (" " if fold else "\n").join(lines).strip("\n ")

    @staticmethod
    def quoted(text: str) -> str:
        if len(text) > 1 and text[0] == text[-1] == '"':
            try:
                return json.loads(text, strict=False)
            except ValueError:
                return text
        if len(text) > 1 and text[0] == text[-1] == "'":
            return text[1:-1].replace("''", "'")
        return text

    @staticmethod
    def split(text: str) -> List[str]:
        parts = re.findall(r'\s*("(?:[^"\\]|\\.)*"|\'(?:[^\']|\'\')*\'|[^,]+?)\s*(?:,|$)', text)
        return [part for part in parts if part.strip()]
