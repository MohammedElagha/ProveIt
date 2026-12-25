"""Sensitive data redaction. Best effort: it lowers exposure, it is not a guarantee."""
from __future__ import annotations

import re
from pathlib import PurePosixPath

MASK = "[REDACTED:%s]"

_KEYWORDS = (
    r"pass(?:word|wd|phrase|code)?|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|account[_-]?key|"
    r"client[_-]?secret|app[_-]?key|auth(?:orization)?(?![a-z])|credential|session[_-]?id|cookie|dsn|signing[_-]?key"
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
    ("npm-token", re.compile(r"\bnpm_[A-Za-z0-9]{30,}")),
    ("sendgrid-key", re.compile(r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}")),
    ("slack-webhook", re.compile(r"\bhttps://hooks\.slack\.com/(?:services|workflows)/[A-Za-z0-9/_-]{8,}")),
    ("gitlab-token", re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}")),
]
_BEARER = re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9+/._~=-]{8,}", re.I)
# Other Authorization schemes: the value runs to the closing quote or the end of the line. Templates are not values.
_SCHEME_NAMES = ("bearer", "basic", "token", "apikey", "api-key", "digest", "negotiate", "ntlm", "hawk")
_SCHEME_HEAD = (r"\b((?:Proxy-)?Authorization[\"']?\s{0,8}(?::|=>|=(?!=))\s{0,8}%s"
                r"(?:Token|Api-?Key|Digest|Negotiate|NTLM|Hawk|AWS4-HMAC-SHA256)[ \t]{1,8})(?![\[{$<%%\"'])")
_SCHEMES = [re.compile(_SCHEME_HEAD % quote + r"[^\n%s]{1,4096}" % quote, re.I) for quote in ("", "'", '"')]
_COOKIE = re.compile(r"\b((?:Set-)?Cookie[\"']?\s{0,8}:\s{0,8}[\"']?)([^\n\"']{1,8192})", re.I)
_COOKIE_VALUE = re.compile(r"(?P<name>[^\s=;]{1,256})=(?P<val>[^;\s]{1,4096})")
_COOKIE_ATTRIBUTE = re.compile(r"path|domain|expires|max-age|samesite|priority|version", re.I)
_CURL_USER = re.compile(r"(\bcurl\b[^\n]{0,500}?\s(?:-u|--user)[ \t=]{0,8}[\"']?[^\s:\"']{1,128}:)([^\s\"'$<\[][^\s\"']{0,512})")
_MYSQL_PASSWORD = re.compile(r"(\b(?:mysql|mysqldump|mysqladmin|mariadb)\b[^\n]{0,500}?\s-p[\"']?)([^\s\"'$<\[][^\s\"']{0,512})")
_URL_CRED = re.compile(r"\b([a-z][a-z0-9+.-]{0,30}://)([^\s/@:]{0,256}):([^\s/@]{1,512})@", re.I)
# key = value, "key": "value", KEY=value. The value may be quoted. Matching starts at the keyword
# and every repetition is bounded, so long unbroken output cannot cause quadratic matching.
_ASSIGN = re.compile(
    r"(?P<key>(?:" + _KEYWORDS + r")[A-Za-z0-9_.-]{0,64}[\"']?)"
    r"(?P<sep>\s{0,8}(?:=>|:=|=(?!=)|:(?!:))\s{0,8})"
    r"(?P<val>\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|[^\s,;&\"']+)", re.I)
# The words of an identifier: dbPassword, DB_PASSWORD and db-password all give db, password.
_NAME_BEFORE = re.compile(r"[A-Za-z0-9_-]{0,64}\Z")
_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
# Words that name a secret, alone or at the end of a run-together name such as dbpassword or authtoken.
_PASSWORD_WORD = re.compile(r"(?:[a-z]*(?:password|passwd|passphrase|passcode|secret)|pass|pwd|pgpass)s?")
_SECRET_WORD = re.compile(r"[a-z]*(?:token|apikey|accesskey|privatekey|signingkey|accountkey|appkey|credential|cookie)s?|auth|authorization|dsn|sessionid")
_SECRET_PAIR = re.compile(r"\b(?:api|access|private|signing|account|app) key\b|\bsession id\b")
_NUMBER = re.compile(r"[+-]?\d[\d_]*(?:\.\d+)?")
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


def _names_a_secret(match) -> str:
    """"password", "other" or "" for the complete identifier around a matched keyword."""
    before = _NAME_BEFORE.search(match.string, max(0, match.start() - 64), match.start()).group(0)
    words = [w.lower() for w in _WORDS.findall(before + match.group("key"))]
    if any(_PASSWORD_WORD.fullmatch(w) for w in words):
        # "PASS: TestLogin" and "pass: 12" are test results.
        return "" if words == ["pass"] and ":" in match.group("sep") and match.group("val")[0] not in "\"'" else "password"
    return "other" if any(_SECRET_WORD.fullmatch(w) for w in words) or _SECRET_PAIR.search(" ".join(words)) else ""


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

    def cookie(match):
        if _COOKIE_ATTRIBUTE.fullmatch(match.group("name")) or match.group("val")[0] in "[{$<":
            return match.group(0)
        return "%s=%s" % (match.group("name"), mark("secret"))

    for kind, pattern in _RULES:
        text = pattern.sub(lambda m, k=kind: mark(k), text)
    text = _BEARER.sub(lambda m: "%s %s" % (m.group(1), mark("credential")), text)
    for pattern in _SCHEMES:
        text = pattern.sub(lambda m: m.group(1) + mark("credential"), text)
    text = _COOKIE.sub(lambda m: m.group(1) + _COOKIE_VALUE.sub(cookie, m.group(2)), text)
    text = _CURL_USER.sub(lambda m: m.group(1) + mark("credential"), text)
    text = _MYSQL_PASSWORD.sub(lambda m: m.group(1) + mark("credential"), text)
    text = _URL_CRED.sub(lambda m: "%s%s@" % (m.group(1), mark("credential")), text)

    def assign(match):
        value, secret = match.group("val"), _names_a_secret(match)
        plain = value.strip("\"',)]}")
        # Only a password can be a bare number; for a token it is a limit or a count.
        if not secret or not re.search(r"\w", plain) or (_NUMBER.fullmatch(plain) and (secret == "other" or "." in plain)):
            return match.group(0)
        # DB_PASSWORD=some_words is an environment or YAML line, not code, so only the harmless forms are kept there.
        environment = match.group("sep") in ("=", ": ", ":") and match.group("key").isupper()
        if _HARMLESS.match(value) or (_CODE.fullmatch(value) and not environment) or value.strip("\"' ").lower() in _SCHEME_NAMES:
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
        before = command[index - 1] if index else ""
        user, colon, password = word.partition(":")
        if _OPTION_ONLY.fullmatch(before) and not word.startswith("-"):
            shown.append(MASK % "secret")
        elif before in ("-u", "--user") and PurePosixPath(command[0]).name == "curl" and password:
            shown.append(user + colon + MASK % "credential")
        else:
            shown.append(redact(word)[0])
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
