"""Sensitive data redaction. Best effort: it lowers exposure, it is not a guarantee."""
from __future__ import annotations

import re
from pathlib import PurePosixPath

MASK = "[REDACTED:%s]"

_KEYWORDS = (
    r"pass(?:word|wd|phrase)?|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|"
    r"client[_-]?secret|auth(?:orization)?(?![a-z])|credential|session[_-]?id|cookie|dsn|signing[_-]?key"
)

_RULES = [
    ("private-key", re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,4096}\.[A-Za-z0-9_-]{8,8192}\.[A-Za-z0-9_-]*")),
    ("aws-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")),
    ("api-key", re.compile(r"\b(?:sk|pk|rk)[-_](?:live|test|ant|proj)[-_][A-Za-z0-9_-]{8,}")),
    ("api-key", re.compile(r"\bsk-[A-Za-z0-9]{20,}")),
    ("google-key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}")),
    ("slack-token", re.compile(r"\bxox[abeoprs]-[A-Za-z0-9-]{10,}")),
    ("gitlab-token", re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}")),
]
_BEARER = re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9+/._~=-]{8,}", re.I)
_URL_CRED = re.compile(r"\b([a-z][a-z0-9+.-]{0,30}://)([^\s/@:]{0,256}):([^\s/@]{1,512})@", re.I)
# key = value, "key": "value", KEY=value. The value may be quoted. Matching starts at the keyword
# and every repetition is bounded, so long unbroken output cannot cause quadratic matching.
_ASSIGN = re.compile(
    r"(?P<key>(?:" + _KEYWORDS + r")[A-Za-z0-9_.-]{0,64}[\"']?)"
    r"(?P<sep>\s{0,8}(?:=>|:=|=(?!=)|:(?!:))\s{0,8})"
    r"(?P<val>\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|[^\s,;&\"']+)", re.I)
# --password value, --api-key value
_OPTION_NAME = r"--?[A-Za-z0-9-]{0,40}(?:" + _KEYWORDS + r")[A-Za-z0-9-]{0,40}"
_OPTION = re.compile(r"(?<![\w-])(?P<key>" + _OPTION_NAME + r")(?P<sep>[ \t]{1,8})(?P<val>\"[^\"\n]*\"|'[^'\n]*'|[^\s\"'-][^\s\"']{3,})", re.I)
_OPTION_ONLY = re.compile(_OPTION_NAME, re.I)
_PLACEHOLDER = re.compile(r"[A-Z][A-Z_]*|<.*|\[.*|\$.*")
# Code, not a secret: tokens[i], Optional[str], user.token, password_hash
_CODE = re.compile(r"[A-Za-z_][\w.]*\[.*|[A-Za-z_]+(?:[._][A-Za-z_]+)+[)\]:]*|(?:" + _KEYWORDS + r")s?[)\]:]*", re.I)
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@(?:[A-Za-z0-9-]{1,63}\.){1,8}[A-Za-z]{2,24}\b")
_CARD = re.compile(r"(?<![\d.-])\d(?:[ -]?\d){12,18}(?![\d.-])")
_PHONE = re.compile(r"(?<![\w+])\+\d{1,3}[ -]?\(?\d{1,4}\)?(?:[ -]?\d{2,4}){2,4}(?!\w)")
_HARMLESS = re.compile(
    r"^[\"']?(?:|true|false|null|none|undefined|\d{1,4}|\*+|x+|\[REDACTED.*|"
    r"\$\{?[\w.:-]+\}?|<[^>]*>|(?:str|string|int|bool|bytes|any)\b.*|"
    r"(?:self|this|os|env|process|config|request|req|settings)[.(\[].*|[\w.]+\(.*)[\"']?$", re.I)


def _luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        number = int(char)
        if index % 2:
            number = number * 2 - 9 if number > 4 else number * 2
        total += number
    return total % 10 == 0


def redact(text: str, personal: bool = True):
    """Return (redacted_text, {kind: count})."""
    counts: dict = {}

    def mark(kind: str) -> str:
        counts[kind] = counts.get(kind, 0) + 1
        return MASK % kind

    for kind, pattern in _RULES:
        text = pattern.sub(lambda m, k=kind: mark(k), text)
    text = _BEARER.sub(lambda m: "%s %s" % (m.group(1), mark("credential")), text)
    text = _URL_CRED.sub(lambda m: "%s%s@" % (m.group(1), mark("credential")), text)

    def assign(match):
        value = match.group("val")
        if _HARMLESS.match(value) or _CODE.fullmatch(value) or value.lower() in ("bearer", "basic"):
            return match.group(0)
        quote = value[0] if value[0] in "\"'" else ""
        return match.group("key") + match.group("sep") + quote + mark("secret") + quote

    def option(match):
        if _PLACEHOLDER.fullmatch(match.group("val")):
            return match.group(0)
        return match.group("key") + match.group("sep") + mark("secret")

    text = _ASSIGN.sub(assign, text)
    text = _OPTION.sub(option, text)
    if personal:
        text = _EMAIL.sub(lambda m: m.group(0) if m.group(0).lower().endswith(
            ("@example.com", "@example.org", "@example.net", ".test", ".invalid"))
            else mark("email"), text)
        text = _CARD.sub(lambda m: mark("card") if _luhn(re.sub(r"\D", "", m.group(0)))
                         else m.group(0), text)
        text = _PHONE.sub(lambda m: mark("phone"), text)
    return text, counts


def redact_command(command):
    """Redact an argument list, including a secret that is its own argument after an option."""
    shown = []
    for index, word in enumerate(command):
        secret = index and _OPTION_ONLY.fullmatch(command[index - 1]) and not word.startswith("-")
        shown.append(MASK % "secret" if secret else redact(word)[0])
    return shown


def redact_tree(value):
    """Redact every string inside a JSON-like structure. Keys are kept."""
    if isinstance(value, str):
        return redact(value)[0]
    if isinstance(value, list):
        return [redact_tree(item) for item in value]
    if isinstance(value, dict):
        return {key: redact_tree(item) for key, item in value.items()}
    return value


def strip_url_credentials(url: str) -> str:
    return re.sub(r"^([a-z][a-z0-9+.-]*://)[^/@]*@", r"\1", url, flags=re.I)


_SENSITIVE_NAMES = re.compile(
    r"^(?:\.env(?:\..*)?|.*\.(?:pem|key|p12|pfx|jks|keystore|kdbx|ppk)|id_(?:rsa|dsa|ecdsa|ed25519)|"
    r"\.netrc|\.npmrc|\.pypirc|\.pgpass|\.htpasswd|credentials(?:\..*)?|secrets?(?:\.(?:ya?ml|json|toml|txt))?|"
    r"service[-_]?account.*\.json|auth\.json)$", re.I)
_SAMPLE = re.compile(r"\.(?:example|sample|dist|template|test)$", re.I)


def is_sensitive_path(path: str) -> bool:
    parts = PurePosixPath(path.replace("\\", "/")).parts
    if not parts or _SAMPLE.search(parts[-1]):
        return False
    return bool(_SENSITIVE_NAMES.match(parts[-1])) or any(p in (".ssh", ".aws", ".gnupg") for p in parts[:-1])
