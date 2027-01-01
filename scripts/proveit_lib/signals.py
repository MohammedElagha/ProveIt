"""Deterministic signals and risk assessment.

Signals point reviewers at places worth checking. They are not findings and never
decide a verdict on their own.
"""
from __future__ import annotations

import re
from typing import Dict, List

from .redact import redact

_TEST = re.compile(r"(?:^|/)(?:tests?|specs?|__tests__|e2e|cypress)(?:/|$)|(?:^|/)test_[^/]*$|"
                   r"[._-](?:test|spec)\.[^/]+$|_test\.\w+$|Test\.(?:php|java|kt|cs)$")
_DOC = re.compile(r"\.(?:md|rst|txt|adoc)$|(?:^|/)docs?/", re.I)
_PATHS = [
    ("lockfile", re.compile(r"(?:^|/)(?:package-lock\.json|yarn\.lock|pnpm-lock\.yaml|composer\.lock|go\.sum|"
                            r"poetry\.lock|Pipfile\.lock|uv\.lock|Cargo\.lock|Gemfile\.lock)$")),
    ("dependency_manifest", re.compile(r"(?:^|/)(?:package\.json|composer\.json|go\.mod|pyproject\.toml|"
                                       r"requirements[^/]*\.txt|Pipfile|Cargo\.toml|Gemfile|pom\.xml|build\.gradle(?:\.kts)?)$")),
    ("ci_cd", re.compile(r"(?:^|/)(?:\.github/workflows/|\.gitlab-ci|Jenkinsfile|\.circleci/|azure-pipelines|bitbucket-pipelines)")),
    ("infrastructure", re.compile(r"(?:^|/)(?:Dockerfile|docker-compose|compose\.ya?ml|k8s/|kubernetes/|helm/|terraform/|ansible/|nginx)|\.tf$", re.I)),
    ("environment", re.compile(r"(?:^|/)(?:\.env[^/]*|config/[^/]+|settings\.py|appsettings[^/]*\.json)$")),
    ("migration", re.compile(r"(?:^|/)(?:migrations?|alembic|prisma)/|\.sql$", re.I)),
    ("generated_artifact", re.compile(r"(?:^|/)(?:dist|build|coverage|\.next|__pycache__|node_modules|target)/|\.min\.(?:js|css)$|\.map$|\.pyc$|\.log$")),
    ("shared_code", re.compile(r"(?:^|/)(?:shared|common|core|lib|libs|utils?|helpers?|middleware|base)(?:/|\.\w+$)", re.I)),
]
_FUNC = re.compile(
    r"^\s*(?:(?:export|default|public|private|protected|static|final|abstract|async|override)\s+)*"
    r"(?:def|func|function|class|interface|trait|fn)\s*(?:\([^)]*\)\s*)?\*?\s*([A-Za-z_]\w*)")
_CONST = re.compile(
    r"(?<![\w.-])([A-Za-z_][\w.-]{0,80})[\"']?\s*(?::\s*\w+\s*)?(?:=>|:=|=|:)\s*(-?\d+(?:\.\d+)?|true|false|\"[^\"]{0,40}\"|'[^']{0,40}')", re.I)
_CONST_NAME = re.compile(r"default|limit|size|max|min|timeout|ttl|rate|page|threshold|retr|enabled|disabled|count", re.I)
_ASSERT = re.compile(r"\bassert\w*\b|\bexpect\s*\(|->assert|\bt\.(?:Error|Fatal)|require\.\w+\(|\.should\b", re.I)
_SKIP = re.compile(r"@(?:unittest\.)?skip|pytest\.mark\.(?:skip|xfail)|\b(?:it|test|describe)\.(?:skip|todo)\b|"
                   r"\bx(?:it|describe|test)\s*\(|markTest(?:Skipped|Incomplete)|\bt\.Skip|@Disabled|@Ignore")
_ROUTE = re.compile(
    r"(?:Route::|(?:app|router|api|r|e|mux|bp|server)\.)(?:get|post|put|patch|delete|any|route|HandleFunc|Handle)\s*\(\s*[\"'`]([^\"'`]+)"
    r"|@(?:Get|Post|Put|Patch|Delete|RequestMapping)\w*\(\s*[\"'`]([^\"'`]+)", re.I)
_PLACEHOLDER = re.compile(r"\b(?:TODO|FIXME|XXX|HACK)\b|not[ _]?implemented|NotImplementedError|lorem ipsum|"
                          r"\b(?:dummy|mock|fake|placeholder|sample)[ _-]?(?:data|response|value|result)", re.I)
_DISABLED = re.compile(r"^\s*(?://|#)\s*(?:if|return|await|\$?this|self|[A-Za-z_]\w*\()")

_DOMAINS = [
    ("auth", "authentication or authorization", 3, re.compile(
        r"authoriz|authenticat|permission|\bjwt\b|password|is_?admin|csrf|\broles?\b|access_?control|->can\(|Gate::|oauth", re.I)),
    ("financial", "financial calculation or billing", 3, re.compile(
        r"\b(?:invoice|billing|payment|refund|payout|ledger|tax|vat|discount|currency|subscription)|"
        r"(?:unit|total|net|gross)_?(?:price|amount)", re.I)),
    ("data_deletion", "data deletion", 3, re.compile(
        r"\bDELETE\s+FROM\b|\bDROP\s+(?:TABLE|COLUMN|DATABASE)|\bTRUNCATE\b|forceDelete|deleteMany|\.destroy\(|->delete\(|rmtree|os\.remove|unlink\(", re.I)),
    ("tenant", "multi-tenant data isolation", 3, re.compile(r"tenant_?id|\btenants?\b|withoutGlobalScope|organization_id", re.I)),
]


# Operations, not words: each needs a statement that does it, and comments do not count.
_COMMENT = re.compile(r"^\s*(?://|#(?!\[)|/?\*|--\s|<!--)")
_MONEY_WRITE = re.compile(r"\b\w*(?:balances?|wallet|funds)\w*(?:\[[^\]]*\])*\s*(?:[-+*/]?=(?![=>])|\+\+|--)|"
                          r"(?:increment|decrement)\(\s*['\"]\w*(?:balance|funds)|\bUPDATE\s+\w*(?:accounts?|wallets?|balances?)\b", re.I)
_SIGNATURE = re.compile(r"\bcreateHmac\(|\bhash_hmac\(|\bhmac\.(?:new|New|Equal|compare_digest)\(|\btimingSafeEqual\(|\bhash_equals\(", re.I)
_STATE_WRITE = re.compile(r"\b\w+(?:\.|->)\w+(?:\[[^\]]*\])*\s*(?:[-+*/|&]?=(?![=>])|\+\+|--)|\bUPDATE\s+\w+\s+SET\b|->(?:save|update|increment|decrement)\(", re.I)
_SYNC = re.compile(r"\.R?Lock\(\)|\bsync\.\w|\batomic\.\w|\bsynchronized\b|\bthreading\.\w|\basyncio\.(?:Lock|gather)|\bgo\s+func\b|\bMutex\b|"
                   r"\bFOR\s+UPDATE\b|lockForUpdate|\bDB::transaction\(|\$?transaction\(|\bBEGIN\s+(?:IMMEDIATE|TRANSACTION)")
_BULK_WRITE = re.compile(r"->update\(|\bupdateMany\(|\bUPDATE\s+\w+\s+SET\b|\bbulk_update\(|\bupdate_all\b", re.I)
_EXTERNAL = re.compile(r"\.send_?message\(|\.sendmail\(|\bMail::|\.charges?\.create\(|\bpaymentIntents\.")
_OPERATIONS = [("financial", _MONEY_WRITE), ("auth", _SIGNATURE), ("state_write", _STATE_WRITE), ("synchronized", _SYNC),
               ("bulk_write", _BULK_WRITE), ("external_action", _EXTERNAL)]
_CONCURRENT_REQUEST = re.compile(r"\batomic|\bconcurren|\brace condition|\bsimultaneous|\bthread[- ]?safe|\bexactly once\b|متزامن|بالتزامن", re.I)


def is_test(path: str) -> bool:
    return bool(_TEST.search(path)) and not _DOC.search(path)


def analyse(path: str, status: str, added: List[str], removed: List[str], whitespace_only: bool = False) -> Dict:
    """Return {'signals': [{kind, detail}], 'domains': [name]} for one changed file."""
    signals, domains = [], set()

    def note(kind, detail=""):
        signals.append({"kind": kind, "detail": redact(detail)[0][:200]})

    leaked = redact("\n".join(added), personal=False)[1]
    # Minified or generated lines carry no reviewable signal beyond their start.
    added, removed = [l[:1000] for l in added], [l[:1000] for l in removed]
    test, doc = is_test(path), bool(_DOC.search(path))
    for kind, pattern in _PATHS:
        if pattern.search(path) and not (kind == "shared_code" and (test or doc)):
            note(kind)
    if status == "D":
        note("test_removed" if test else "documentation_removed" if doc else "file_deleted")
    if whitespace_only:
        note("formatting_only")
    if test:
        lost, gained = sum(bool(_ASSERT.search(l)) for l in removed), sum(bool(_ASSERT.search(l)) for l in added)
        if status != "D" and lost:
            note("assertions_removed" if lost > gained else "assertions_changed", "%d removed, %d added" % (lost, gained))
        skips = [l for l in added if _SKIP.search(l)]
        if skips:
            note("tests_skipped", skips[0].strip())
    elif not doc:
        names = lambda lines: [m.group(1) for m in map(_FUNC.match, lines) if m]
        gone = [n for n in names(removed) if n not in names(added)]
        if gone and status != "D":
            note("functions_removed", ", ".join(gone[:8]))
        old = dict(m for l in removed for m in _CONST.findall(l) if _CONST_NAME.search(m[0]))
        new = dict(m for l in added for m in _CONST.findall(l) if _CONST_NAME.search(m[0]))
        for name in old:
            if name in new and new[name] != old[name]:
                note("value_changed", "%s: %s -> %s" % (name, old[name], new[name]))
        routes = lambda lines: {a or b for l in lines for a, b in _ROUTE.findall(l)}
        before, after = routes(removed), routes(added)
        if before - after:
            note("route_removed", ", ".join(sorted(before - after)[:5]))
        if after - before:
            note("route_added", ", ".join(sorted(after - before)[:5]))
        stubs = [l for l in added if _PLACEHOLDER.search(l)]
        if stubs:
            note("placeholder", stubs[0].strip())
        if sum(bool(_DISABLED.match(l)) for l in added) > sum(bool(_DISABLED.match(l)) for l in removed):
            note("code_commented_out")
        for name, _, _, pattern in _DOMAINS:
            if pattern.search(path) or any(pattern.search(l) for l in added + removed):
                domains.add(name)
        statements = [l for l in added + removed if not _COMMENT.match(l)]
        domains.update(name for name, pattern in _OPERATIONS if any(map(pattern.search, statements)))
    if leaked:
        note("possible_secret", ", ".join(sorted(leaked)))
    return {"signals": signals, "domains": sorted(domains)}


LEVELS = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
MODE_FOR = {"LOW": "quick", "MEDIUM": "standard", "HIGH": "deep", "CRITICAL": "deep"}
_SIGNAL_RISK = [
    (("migration",), "database migration or schema change", 3, True),
    (("infrastructure",), "infrastructure change", 2, False),
    (("ci_cd",), "CI/CD change", 1, False),
    (("route_removed", "route_added"), "public API surface changed", 2, False),
    (("shared_code",), "shared code changed", 2, False),
    (("file_deleted", "functions_removed"), "existing code removed", 2, False),
    (("test_removed", "assertions_removed", "tests_skipped"), "tests removed, weakened or skipped", 2, False),
    (("assertions_changed",), "expected values in existing tests changed", 2, False),
    (("value_changed",), "existing configuration or default value changed", 1, False),
    (("dependency_manifest", "lockfile"), "dependencies changed", 1, False),
    (("environment",), "environment configuration changed", 1, False),
    (("possible_secret",), "possible secret in added lines", 3, True),
]


def highest(*levels) -> str:
    return max(levels, key=LEVELS.index)


def finding_floor(findings: List[Dict]) -> Dict:
    """{level, ids}: the task risk that confirmed findings prove at least. Not their severity: a HIGH defect with a
    limited effect raises the risk to MEDIUM. The caller leaves out findings that do not count."""
    found = {}
    for item in findings:
        severe, policy = item["severity"], item.get("policy_class")
        if item["state"] != "confirmed" or severe not in ("CRITICAL", "HIGH", "MEDIUM"):
            continue
        harmful = item["category"] in ("security", "regression") or policy in ("MATERIAL_RISK", "VERIFIED_REGRESSION")
        if severe != "MEDIUM" or harmful:
            found.setdefault("HIGH" if severe == "CRITICAL" or (severe == "HIGH" and harmful) else "MEDIUM", []).append(item["id"])
    level = "HIGH" if "HIGH" in found else "MEDIUM" if found else "LOW"
    return {"level": level, "ids": found.get(level, [])}


def assess(files: List[Dict], reliable_baseline: bool, request: str = "") -> Dict:
    """Transparent additive risk score. Critical domains set a floor of HIGH regardless of size.

    The request counts only together with what the changed code does, so words alone never raise the risk.
    """
    files = [f for f in files if f.get("attribution") != "pre_existing"]
    reasons, score, severe = [], 0, 0

    def add(label, weight, where, critical=False):
        nonlocal score, severe
        score += weight
        severe += critical
        reasons.append({"factor": label, "weight": weight, "critical": critical, "files": where[:5]})

    for name, label, weight, _ in _DOMAINS:
        where = [f["path"] for f in files if name in f.get("domains", [])]
        if where:
            add(label, weight, where, True)
    for kinds, label, weight, critical in _SIGNAL_RISK:
        where = [f["path"] for f in files if any(s["kind"] in kinds for s in f.get("signals", []))]
        if where:
            add(label, weight, where, critical)
    doing = lambda *names: [f["path"] for f in files if set(names) <= set(f.get("domains", []))]
    where = doing("state_write") if _CONCURRENT_REQUEST.search(request) else doing("state_write", "synchronized")
    for label, where in (("state changed where concurrent or atomic behavior matters", where), ("stored records changed in bulk", doing("bulk_write")),
                         ("irreversible external action", doing("external_action"))):
        if where:
            add(label, 2, where)
    source = [f for f in files if not is_test(f["path"]) and not _DOC.search(f["path"])]
    components = {"/".join(f["path"].split("/")[:2]) for f in source if "/" in f["path"]}
    if len(components) > 5:
        add("%d components affected" % len(components), 1, sorted(components))
    if source and not any(is_test(f["path"]) and f["status"] != "D" for f in files):
        add("no test changes accompany the source changes", 1, [f["path"] for f in source])
    if files and not reliable_baseline:
        add("no baseline: change attribution is uncertain", 1, [])
    index = 0 if score <= 2 else 1 if score <= 5 else 2
    if severe:
        index = max(index, 2)
    if severe >= 2 and score >= 8:
        index = 3
    return {"level": LEVELS[index], "score": score, "reasons": reasons,
            "recommended_mode": MODE_FOR[LEVELS[index]]}
