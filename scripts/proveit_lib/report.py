"""Render one computed report model as terminal text, Markdown, HTML or JSON.

Renderers never compute a verdict. They only read the model produced by runs.assemble().
"""
from __future__ import annotations

import base64
import hashlib
import html
import re
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import quote

from .util import clean_text, dump_json, one_line, write_bytes
from .view import build, handling, ruling

TEMPLATES = Path(__file__).resolve().parents[2] / "templates"
IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
EMBED_LIMIT = 2 * 1024 * 1024


# ---------------------------------------------------------------- terminal

def terminal(model: Dict, report_path: Optional[str] = None) -> str:
    view = build(model)
    w = view["words"]
    out = ["PROVEIT — %s" % w("title").upper(), ""]
    if model.get("demonstration"):
        out += [w("demo"), ""]
    out += ["%s: %s" % (w("task"), one_line(model["task"]["title"], 100)),
            "%s: %s" % (w("verdict"), w.value(view["overall"])),
            "%s: %s" % (w("risk"), w.value(model["risk"]["level"])), ""]
    width = max(len(label) for label, _ in view["stats"]) + 3
    out += [label.ljust(width) + value for label, value in view["stats"]]
    if view["metrics"]:
        width = max(len(w(key)) for key, _, _ in view["metrics"]) + 3
        out += ["", w("metrics").upper()] + ["%s%s  (%s)" % (w(key).ljust(width), result.ljust(5), detail) for key, result, detail in view["metrics"]]

    def section(key: str, lines: List[str], limit: int = 5):
        if lines:
            out.extend(["", w(key).upper()] + ["- " + one_line(line, 150) for line in lines[:limit]])
            if len(lines) > limit:
                out.append("- " + w("more", len(lines) - limit))

    section("works", view["works"], 4)
    section("missing", [_gap_line(r, w) for r in view["gaps"]])
    section("regression_list", ["%s %s" % (f["id"], f["title"]) for f in view["regressions"]])
    section("defects", ["%s [%s] %s" % (f["id"], w.value(f["severity"]), f["title"]) for f in view["defects"]])
    section("unrequested", [f["title"] for f in view["scope"]])
    section("blockers", [b["description"] for b in model["blockers"]])
    section("evidence", ["%s %s (%s)" % (e["id"], e["title"], w.value(e["execution_status"])) for e in model["evidence"]], 4)
    section("decisions", view["decisions"])
    section("advisories", view["advisories"])
    section("unsupported_claims", ["%s [%s, %s] %s" % (p["id"], w.value(p["status"]), w.value(p["severity"]), p["claim"]) for p in view["metric_notes"]["problems"]])
    if not (view["gaps"] or view["regressions"] or view["defects"] or view["scope"] or model["blockers"] or view["decisions"]):
        section("why", [w.reason(r) for r in model["verdict"]["reasons"]])
    out += ["", w("recommendation").upper(), view["recommendation"]]
    if view["note"]:
        out.append(one_line(view["note"], 300))
    if report_path:
        out += ["", "%s: %s" % (w("full_report"), report_path)]
    return "\n".join(out) + "\n"


def _gap_line(req: Dict, w) -> str:
    detail = (req.get("gaps") or [w.fixed(req.get("downgrade_reason", ""))])[0]
    return "%s [%s] %s%s" % (req["id"], w.value(req["status"]), req["text"], " — " + detail if detail else "")


# ---------------------------------------------------------------- markdown

def _md(value) -> str:
    text = one_line(value)
    return re.sub(r"([\\`*_\[\]<>|#~])", r"\\\1", text)


def _code(value) -> str:
    text = one_line(value).replace("|", "\\|")
    fence = "`" * (max([len(m) for m in re.findall(r"`+", text)] or [0]) + 1)
    pad = " " if "`" in text else ""
    return "%s%s%s%s%s" % (fence, pad, text, pad, fence)


def _block(value) -> List[str]:
    text = clean_text(value).rstrip()
    fence = "`" * max(3, max([len(m) for m in re.findall(r"`+", text)] or [0]) + 1)
    return [fence + "text"] + text.split("\n") + [fence]


def markdown(model: Dict) -> str:
    view = build(model)
    w = view["words"]
    out: List[str] = []

    def heading(key):
        out.extend(["", "## " + w(key), ""])

    def bullets(items):
        out.extend(["- " + item for item in items] or [w("none")])

    def table(headers, rows):
        out.append("| " + " | ".join(headers) + " |")
        out.append("|" + " --- |" * len(headers))
        out.extend("| " + " | ".join(row) + " |" for row in rows)

    out += ["# ProveIt — " + w("title"), ""]
    if model.get("demonstration"):
        out += ["> **%s**" % w("demo"), ""]
    table([w("task"), _md(model["task"]["title"])], [
        ["**%s**" % w("verdict"), "**%s**" % w.value(view["overall"])],
        [w("risk"), w.value(model["risk"]["level"])], [w("mode"), w.value(model["mode"])]]
        + [[label, value] for label, value in view["stats"]] + [[w("generated"), model["generated_at"]]])
    heading("recommendation")
    out.append(view["recommendation"])
    if view["note"]:
        out += ["", _md(view["note"])]
    heading("summary")
    if model["task"]["request"]:
        out += ["**%s**" % w("q_requested"), ""] + ["> " + _md(line) for line in clean_text(model["task"]["request"]).split("\n") if line.strip()] + [""]
    for key, items in (("q_delivered", [_md(t) for t in view["delivered"]]),
                       ("q_missing", [_md(_gap_line(r, w)) for r in view["gaps"]]),
                       ("q_unexpected", [_md(f["title"]) for f in view["scope"]]),
                       ("q_tested", ["%s — %s" % (_md(c["name"]), w.value(c["status"])) for c in view["tested"]]),
                       ("q_decide", [_md(d) for d in view["decisions"]]),
                       ("advisories", [_md(a) for a in view["advisories"]])):
        out += ["**%s**" % w(key), ""]
        bullets(items)
        out.append("")
    if model.get("metrics"):
        heading("metrics")
        table([w("metric"), w("result"), w("details")], [[w(k), value, detail] for k, value, detail in view["metrics"]])
        notes = view["metric_notes"]
        if notes["problems"]:
            out += [""] + ["- **%s** %s · %s: %s — %s%s" % (p["id"], w.value(p["status"]), w.value(p["severity"]), _md(p["claim"]), p["text"],
                                                            " (%s: %s)" % (w("related"), _md(", ".join(p["refs"]))) if p["refs"] else "") for p in notes["problems"]]
        for label, text in notes["notes"]:
            out += ["", "**%s:** %s" % (label, _md(text))]
    heading("why")
    bullets(["%s — %s" % (w.value(r["level"]), _md(w.reason(r))) for r in model["verdict"]["reasons"]])
    heading("matrix")
    table([w("id"), w("requirement"), w("status"), w("method"), w("evidence")], [
        [r["id"], _md(r["text"]) + ("" if r["mandatory"] else " (%s)" % w("optional")), "**%s**" % w.value(r["status"]),
         w.value(r["verification_method"]), ", ".join(r["evidence_ids"]) or "—"] for r in model["requirements"]])
    for req in model["requirements"]:
        detail = [(k, req.get(k)) for k in ("source", "implementation", "integration", "gaps", "notes") if req.get(k)]
        out += ["", "### %s" % req["id"], ""]
        for key, value in detail:
            text = ", ".join(_code(v) for v in value) if key in ("implementation", "integration") else \
                "; ".join(map(_md, value)) if isinstance(value, list) else _md(value)
            out.append("- **%s:** %s" % (w(key), text))
        if req.get("downgrade_reason"):
            out.append("- **%s:** %s" % (w("downgraded"), _md(w.fixed(req["downgrade_reason"]))))
        if req.get("adjudication"):
            out.append("- **%s:** %s" % (w("adjudication"), _md(ruling(req, w))))
    heading("findings")
    if not model["findings"]:
        out.append(w("none"))
    for f in model["findings"]:
        out += ["### %s — %s" % (f["id"], _md(f["title"])), "",
                "%s · %s · %s" % (w.value(f["severity"]), w.value(f["state"]), ", ".join(map(w.value, f.get("classification", []))) or w.value(f["category"])) + (" · %s" % w.value(f["policy_class"]) if f.get("policy_class") else ""), ""]
        for key, label in (("expected", "expected"), ("actual", "actual"), ("why", "whyscope"), ("policy_reason", "policy_reason"), ("impact", "impact"),
                           ("recommended_action", "action"), ("limitations", "limitations")):
            if f.get(key):
                out.append("- **%s:** %s" % (w(label), _md(f[key])))
        if handling(f, w):
            out.append("- **%s:** %s" % (w("policy_class"), _md(handling(f, w))))
        if f.get("policy_refused"):
            out.append("- **%s:** %s" % (w("policy_class"), w("refused", _md(w.fixed(f["policy_refused"])))))
        if f.get("adjudication"):
            out.append("- **%s:** %s" % (w("adjudication"), _md(ruling(f, w))))
        if f.get("files"):
            out.append("- **%s:** %s" % (w("file"), ", ".join(map(_code, f["files"]))))
        refs = f.get("requirement_ids", []) + f.get("evidence_ids", [])
        if refs:
            out.append("- **%s:** %s" % (w("related"), ", ".join(refs)))
        out.append("")
    heading("tests")
    table([w("id"), w("check"), w("result"), w("basis"), w("evidence")],
          [[c["id"], _md(c["name"]), w.value(c["status"]), w.value(c["basis"]), ", ".join(c.get("evidence_ids", [])) or "—"] for c in model["checks"]])
    if model["comparisons"]:
        heading("comparisons")
        table(["", w("before"), w("after")], [[_md(c["title"]), _md(c["before"]), _md(c["after"])] for c in model["comparisons"]])
    heading("evidence")
    for e in model["evidence"]:
        out += ["### %s — %s" % (e["id"], _md(e["title"])), "", "- %s · %s · %s · %s" % (
            w.value(e["type"]), w.value(e["origin"]), w.value(e["execution_status"]), w.value(e["outcome"])),
            "- **%s:** %s" % (w("time"), e["timestamp"])]
        if e.get("command"):
            out.append("- **%s:** %s" % (w("command"), _code(" ".join(e["command"]))))
        for key in ("input", "expected", "limitations"):
            if e.get(key):
                out.append("- **%s:** %s" % (w(key), _md(e[key])))
        if e.get("artifact"):
            out.append("- [%s](%s)" % (w("open_artifact"), quote(e["artifact"])))
        if e.get("integrity") == "failed":
            out.append("- **%s**" % w("integrity_failed"))
        if e.get("observed"):
            out += ["", "**%s**" % w("observed"), ""] + _block(e["observed"])
        out.append("")
    for repo in model["changes"]["repositories"]:
        heading("files")
        out += [_code(repo["root"]), ""]
        table([w("file"), w("change"), w("lines"), w("attribution"), w("classification")], [
            [_code(f["path"]), w.value(f["status"]), _delta(f), w.value(f["attribution"]),
             ", ".join(map(w.value, f.get("classification", []))) or "—"] for f in repo["files"]])
    if model["assumptions"]:
        heading("assumptions")
        bullets(["%s (%s)" % (_md(a["text"]), w.value(a["made_by"])) for a in model["assumptions"]])
    if model["blockers"]:
        heading("blockers")
        bullets(["%s — %s: %s" % (_md(b["description"]), w("needed"), _md(b["needed"])) for b in model["blockers"]])
    if view["actions"]:
        heading("actions")
        bullets(list(map(_md, view["actions"])))
    heading("technical")
    bullets(["%s: %s" % (label, _md(value)) for label, value in _technical(model, w)])
    out += ["", "---", w("footer")]
    return "\n".join(out) + "\n"


def _delta(item: Dict) -> str:
    return "—" if item.get("binary") or item.get("additions") is None else "+%d −%d" % (item["additions"], item["deletions"] or 0)


def _technical(model: Dict, w) -> List:
    rows = []
    for flag, key in ((True, "independent_yes"), (False, "independent_no")):
        names = [w.value(r["name"]) for r in model["process"]["reviewers"] if r["independent"] is flag]
        if names:
            rows.append((w("review_process"), w(key, w.comma.join(names))))
    base = model["baseline"]
    if base.get("id"):
        rows.append((w("baseline"), "%s (%s; %s)" % (base["id"], base["created_at"], base["selection"]["reason"])))
    elif model["changes"].get("ref"):
        rows.append((w("compared"), model["changes"]["ref"]))
    else:
        rows.append((w("baseline"), w("no_baseline")))
    if model["risk"].get("adjustment"):
        rows.append((w("risk"), model["risk"]["adjustment"]))
    for reason in model["risk"]["reasons"]:
        rows.append((w("risk"), w.fixed(reason["factor"]) + (" (%s)" % ", ".join(reason["files"][:3]) if reason["files"] else "")))
    for repo in model["changes"]["repositories"]:
        if repo["commits"]:
            rows.append((w("commits"), "; ".join(repo["commits"][:10])))
        rows += [(w("limitations"), text) for text in repo["limitations"]]
    rows += [(w("limitations"), w.fixed(text)) for text in model["process"]["limitations"]]
    return rows


# ---------------------------------------------------------------- html

class Raw(str):
    """Markup that is already safe. Everything else is escaped."""


def _esc(value) -> Raw:
    return value if isinstance(value, Raw) else Raw(html.escape(clean_text(value), quote=True))


def h(tag: str, *children, **attrs) -> Raw:
    parts = [tag]
    for name, value in attrs.items():
        if value is None or value is False:
            continue
        name = name.rstrip("_").replace("_", "-")
        parts.append(name if value is True else '%s="%s"' % (name, html.escape(clean_text(value), quote=True)))
    body = "".join(_esc(c) for c in children if c is not None)
    return Raw("<%s>" % " ".join(parts) if tag in ("img", "input", "meta") else "<%s>%s</%s>" % (" ".join(parts), body, tag))


def _join(items) -> Raw:
    return Raw("".join(_esc(i) for i in items))


def _chip(value: str, w) -> Raw:
    return h("span", w.value(value), class_="chip", data_tone=value.lower())


def _codes(values) -> Raw:
    return _join(h("code", v, dir="ltr") for v in values)


def _refs(values) -> Raw:
    return _join(h("a", v, href="#" + v, class_="ref") if re.match(r"^[A-Z]{1,5}-?\d+$", v) else h("code", v) for v in values)


def _facts(rows) -> Raw:
    rows = [(k, v) for k, v in rows if v]
    return h("dl", _join(_join([h("dt", k), h("dd", v, dir=_direction(v))]) for k, v in rows)) if rows else Raw("")


def _direction(value):
    # Composite markup starts with Latin ids, which would flip an Arabic line to left-to-right.
    return None if isinstance(value, Raw) else "auto"


def _list(items, empty: str) -> Raw:
    items = list(items)
    return h("ul", _join(h("li", i, dir=_direction(i)) for i in items)) if items else h("p", empty, class_="muted")


def _item(ident, title, chips, body, severity="", status="") -> Raw:
    return h("details", h("summary", h("span", ident, class_="id"), h("span", title, class_="name", dir="auto"),
                          h("span", _join(chips), class_="chips")), h("div", body, class_="body"),
             class_="item", id=ident, data_severity=severity, data_status=status)


def _artifact(item: Dict, folder: Optional[Path], w) -> Raw:
    if not item.get("artifact"):
        return Raw("")
    name = Path(item["artifact"]).name
    href = "evidence/" + quote(name)
    mime, picture = IMAGES.get(Path(name).suffix.lower()), Raw("")
    if mime and item.get("integrity") != "failed":
        path = folder / "evidence" / name if folder else None
        source = href
        if path and path.is_file() and path.stat().st_size <= EMBED_LIMIT:
            source = "data:%s;base64,%s" % (mime, base64.b64encode(path.read_bytes()).decode())
        picture = h("img", src=source, alt=item["title"], loading="lazy")
    return _join([picture, h("p", h("a", w("open_artifact") + " ↗", href=href, target="_blank", rel="noopener noreferrer"),
                             " ", h("code", name, dir="ltr"), class_="artifact")])


def html_report(model: Dict, folder: Optional[Path] = None) -> str:
    view = build(model)
    w, none = view["words"], view["words"]("none")
    sections = []

    def section(key, body, count=None):
        sections.append((key, h("section", h("h2", w(key), h("span", count, class_="count") if count is not None else None),
                                body, id="s-" + key)))

    def question(key, body):
        return h("div", h("h3", w(key)), body, class_="q")

    def table(headers, rows):
        return h("div", h("table", h("thead", h("tr", _join(h("th", x, scope="col") for x in headers))),
                          h("tbody", _join(rows))), class_="scroll", tabindex="0")

    evidence_list = [h("span", _refs([e["id"]]), " ", h("bdi", e["title"])) for e in model["evidence"][:6]]
    section("summary", h("div", _join([
        question("q_requested", h("p", model["task"]["request"] or model["task"]["title"], class_="pre", dir="auto")),
        question("q_delivered", _list(view["delivered"], none)),
        question("q_missing", _list([_join([_refs([r["id"]]), " ", _chip(r["status"], w), " ", h("bdi", r["text"])]) for r in view["gaps"]], none)),
        question("q_unexpected", _list([_join([_refs([f["id"]]), " ", h("bdi", f["title"])]) for f in view["scope"]], none)),
        question("q_tested", _list([_join([_chip(c["status"], w), " ", h("bdi", c["name"])]) for c in view["tested"]], none)),
        question("q_inspect", _list(evidence_list, none)),
        question("q_decide", _list(view["decisions"], none)),
        question("advisories", _list(view["advisories"], none)),
        question("q_approve", _join([h("p", h("strong", view["recommendation"])), h("p", view["note"], dir="auto") if view["note"] else None])),
    ]), class_="questions"))
    section("why", _list([_join([_chip(r["level"], w), " ", w.reason(r)]) for r in model["verdict"]["reasons"]], view["recommendation"]))

    if view["metrics"]:
        notes = view["metric_notes"]
        section("metrics", _join([
            table([w("metric"), w("result"), w("details")], [h("tr", h("td", w(key)), h("td", h("strong", result)), h("td", detail)) for key, result, detail in view["metrics"]]),
            _join([h("h3", w("unsupported_claims")), _list([_join([_refs([p["id"]]), " ", _chip(p["status"], w), " ", _chip(p["severity"], w), " ", h("bdi", p["claim"]), " — ", p["text"],
                   _join([" (", w("related"), ": ", _join(_join([h("bdi", r), " "]) for r in p["refs"]), ")"]) if p["refs"] else None]) for p in notes["problems"]], none)]) if notes["problems"] else None,
            _facts([(label, h("span", text)) for label, text in notes["notes"]])]))

    def requirement(r):
        return _item(r["id"], r["text"], [None if r["mandatory"] else h("span", w("optional"), class_="chip"), _chip(r["status"], w)], _facts([
            (w("source"), r["source"]), (w("method"), w.value(r["verification_method"])),
            (w("implementation"), _codes(r["implementation"])), (w("integration"), _codes(r["integration"])),
            (w("gaps"), "; ".join(r["gaps"])), (w("notes"), r["notes"]), (w("evidence"), _refs(r["evidence_ids"])),
            (w("downgraded"), w.fixed(r.get("downgrade_reason", ""))), (w("adjudication"), ruling(r, w)),
        ]), status=r["status"])

    def finding(f):
        state = f.get("resolution") or {}
        chips = [_chip(c, w) for c in f.get("classification", []) + ([f["policy_class"]] if f.get("policy_class") else [])] + [_chip(f["state"], w), _chip(f["severity"], w)]
        return _item(f["id"], f["title"], chips, _facts([
            (w("expected"), f.get("expected")), (w("actual"), f["actual"]), (w("whyscope"), f.get("why")),
            (w("policy_reason"), f.get("policy_reason")), (w("policy_class"), handling(f, w) or None),
            (w("policy_class"), w("refused", w.fixed(f["policy_refused"])) if f.get("policy_refused") else None),
            (w("impact"), f.get("impact")), (w("action"), f["recommended_action"]), (w("file"), _codes(f.get("files", []))),
            (w("related"), _refs(f.get("requirement_ids", []) + f.get("evidence_ids", []))),
            (w("confidence"), w.value(f["confidence"])), (w("reviewer"), w.value(f.get("reviewer", ""))),
            (w("limitations"), f.get("limitations")), (w("downgraded"), w.fixed(f.get("downgrade_reason", ""))),
            (w("adjudication"), ruling(f, w)),
            (w("approved"), state.get("source") if state.get("status") == "approved" else None),
        ]), severity=f["severity"], status=f["state"])

    def group(items, render):
        return _join(map(render, items)) if items else h("p", none, class_="muted")

    section("matrix", group(model["requirements"], requirement), len(model["requirements"]))
    for key, picks in (("unrequested", [f for f in model["findings"] if f["category"] == "scope"]),
                       ("regression_list", [f for f in model["findings"] if f["category"] == "regression"]),
                       ("defects", [f for f in model["findings"] if f["category"] not in ("scope", "regression")])):
        section(key, group(picks, finding), len(picks))
    section("tests", table([w("id"), w("check"), w("result"), w("basis"), w("evidence")], [
        h("tr", h("td", h("code", c["id"])), h("td", c["name"], dir="auto"), h("td", _chip(c["status"], w)),
          h("td", w.value(c["basis"])), h("td", _refs(c.get("evidence_ids", []))), class_="row", data_status=c["status"])
        for c in model["checks"]]) if model["checks"] else h("p", none, class_="muted"), len(model["checks"]))
    if model["comparisons"]:
        section("comparisons", _join(h("div", h("h3", c["title"], dir="auto"), h("div",
            h("div", h("h4", w("before")), h("pre", c["before"], dir="auto")), h("div", h("h4", w("after")), h("pre", c["after"], dir="auto")),
            class_="pair"), _refs(c.get("evidence_ids", [])), class_="comparison") for c in model["comparisons"]))

    def proof(e):
        chips = [h("span", w.value(e["type"]), class_="chip"), h("span", w("synthetic"), class_="chip") if e.get("input_is_synthetic") else None,
                 _chip(e["execution_status"], w), _chip(e["outcome"], w) if e["outcome"] != "not_applicable" else None,
                 h("span", w("integrity_failed"), class_="chip", data_tone="fail") if e.get("integrity") == "failed" else None]
        return _item(e["id"], e["title"], chips, _join([_facts([
            (w("origin"), w.value(e["origin"])), (w("time"), e["timestamp"]),
            (w("command"), h("code", " ".join(e["command"]), dir="ltr") if e.get("command") else None),
            (w("input"), e.get("input")), (w("expected"), e.get("expected")),
            (w("observed"), h("pre", e["observed"], dir="auto") if e.get("observed") else None),
            (w("limitations"), e.get("limitations")), (w("related"), _refs(e.get("requirement_ids", [])))]),
            _artifact(e, folder, w)]), status=e["execution_status"])

    section("evidence", group(model["evidence"], proof), len(model["evidence"]))
    blocks = []
    for repo in model["changes"]["repositories"]:
        blocks.append(h("p", h("code", repo["root"], dir="ltr")))
        blocks.append(table([w("file"), w("change"), w("lines"), w("attribution"), w("classification"), w("signals")], [
            h("tr", h("td", h("code", f["path"], dir="ltr"), h("div", h("code", "← " + f["old_path"], dir="ltr")) if f.get("old_path") else None),
              h("td", w.value(f["status"])), h("td", h("span", _delta(f), dir="ltr")), h("td", w.value(f["attribution"])),
              h("td", _join(_chip(c, w) for c in f.get("classification", [])), title=f.get("reason", "")),
              h("td", _join(h("div", s["kind"].replace("_", " "), ": " + s["detail"] if s["detail"] else "", class_="signal", dir="ltr") for s in f.get("signals", []))),
              class_="row") for f in repo["files"]]) if repo["files"] else h("p", none, class_="muted"))
    section("files", _join(blocks), sum(len(r["files"]) for r in model["changes"]["repositories"]))
    if model["assumptions"]:
        section("assumptions", _list([_join([h("bdi", a["text"]), " ", h("span", w.value(a["made_by"]), class_="chip"),
                h("span", w("unapproved"), class_="chip", data_tone="partial") if a["needs_confirmation"] else None]) for a in model["assumptions"]], none))
    if model["blockers"]:
        section("blockers", _list([_join([h("bdi", b["description"]), " ", h("span", w("essential" if b["essential"] else "optional"), class_="chip"),
                                          h("div", w("needed") + ": " + b["needed"])]) for b in model["blockers"]], none))
    section("actions", _list(view["actions"], none))
    section("technical", h("details", h("summary", h("span", w("review_process"), class_="name")),
                           h("div", _facts(_technical(model, w)), class_="body"), class_="item plain"))

    severities = [s for s in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO") if any(f["severity"] == s for f in model["findings"])]
    toolbar = h("div", h("input", type="search", id="search", placeholder=w("search"), aria_label=w("search")),
                h("div", _join([h("button", w("all"), type="button", data_severity="", aria_pressed="true")] +
                               [h("button", w.value(s), type="button", data_severity=s, aria_pressed="false") for s in severities]),
                  class_="filters", role="group", aria_label=w("severity")),
                h("button", w("expand"), type="button", id="expand", data_open=w("expand"), data_close=w("collapse")),
                h("button", w("theme"), type="button", id="theme"), h("button", w("print"), type="button", id="print"), class_="toolbar")
    header = h("header", h("div", h("span", Raw('<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12.5l5 5L20 6.5"/></svg>'), "ProveIt", class_="brand"),
                           h("span", w("tagline"), class_="tagline"), class_="top"),
               h("p", w("demo"), class_="demo", role="note") if model.get("demonstration") else None,
               h("div", h("div", h("p", w("title"), class_="eyebrow"), h("h1", model["task"]["title"], dir="auto"),
                          h("p", "%s: " % w("risk"), _chip(model["risk"]["level"], w), " · %s: %s · " % (w("mode"), w.value(model["mode"])),
                            h("time", model["generated_at"], dir="ltr"), class_="meta")),
                 h("div", h("span", w("verdict"), class_="label"), h("strong", w.value(view["overall"])), class_="stamp", data_tone=view["overall"].lower()),
                 class_="hero"),
               h("dl", _join(h("div", h("dt", k), h("dd", v)) for k, v in view["stats"]), class_="stats"))
    nav = h("nav", h("ol", _join(h("li", h("a", w(k), href="#s-" + k)) for k, _ in sections)), aria_label=w("contents"))
    body = _join([header, toolbar, h("div", nav, h("main", _join(s for _, s in sections), h("p", w("no_match"), id="empty", hidden=True)), class_="layout"),
                  h("footer", w("footer"))])
    css = (TEMPLATES / "report.css").read_text(encoding="utf-8").strip()
    script = (TEMPLATES / "report.js").read_text(encoding="utf-8").strip()
    digest = lambda text: "'sha256-%s'" % base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode()
    values = {"lang": w.language, "dir": "rtl" if w.rtl else "ltr", "title": _esc("ProveIt — " + one_line(model["task"]["title"], 80)),
              "script_hash": digest(script), "style_hash": digest(css), "css": css, "script": script, "body": body}
    page = (TEMPLATES / "page.html").read_text(encoding="utf-8")
    # One pass: text coming from the reviewed project is never scanned for placeholders.
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], page)


def write_all(model: Dict, folder: Path) -> Dict[str, str]:
    """Write every format from the same model."""
    outputs = {"report.json": dump_json(model), "report.md": markdown(model).encode("utf-8"),
               "report.html": html_report(model, folder).encode("utf-8")}
    for name, data in outputs.items():
        write_bytes(folder / name, data)
    paths = {name.split(".")[1]: str(folder / name) for name in outputs}
    write_bytes(folder / "report.txt", terminal(model, paths["html"]).encode("utf-8"))
    return dict(paths, txt=str(folder / "report.txt"))
