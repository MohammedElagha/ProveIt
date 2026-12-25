"""Redaction and text cleaning."""
import time
import unittest

import helpers  # noqa: F401  (sets the import path)
from proveit_lib.redact import is_sensitive_path, redact, redact_command
from proveit_lib.signals import analyse
from proveit_lib.util import clean_text, slugify

# Assembled at run time so that no secret-shaped literal is committed.
SECRETS = {
    "password=" + "hunter2secret": "hunter2secret", '{"api_key": "' + "abcd1234efgh" + '"}': "abcd1234efgh",
    "DB_PASSWORD='" + "p@ss word" + "'": "p@ss word", "Authorization: Bearer " + "abc.def.ghijk": "abc.def.ghijk",
    "postgres://app:" + "s3cr3tpw" + "@db/x": "s3cr3tpw", "AKIA" + "A" * 16: "AKIA" + "A" * 16,
    "ghp_" + "a1" * 18: "a1a1a1", "sk-ant-" + "b2" * 12: "b2b2b2", "eyJ" + "a" * 10 + "." + "b" * 10 + "." + "c" * 10: "bbbbbb",
    "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----": "MIIabc",
    "-----BEGIN PRIVATE KEY-----\nMIItruncated": "MIItruncated",
    "mail sara.k@gmail.com now": "sara.k@gmail.com", "card 4111 1111 1111 1111": "1111", "call +970 59 123 4567": "123 4567",
    "Authorization: Token " + "9944b09199c62bcf": "9944b09199c62bcf", '{"Authorization": "ApiKey ' + "VnVhQ2ZHY0JDZGJr" + '", "a": 1}': "VnVhQ2ZHY0JDZGJr",
    'Authorization: Digest username="bob", response="' + "6629fae49393a053" + '"': "6629fae49393a053",
    "Cookie: theme=dark; sid=" + "8f14e45fceea": "8f14e45fceea", "Set-Cookie: app=" + "8f14e45fceea" + "; Path=/": "8f14e45fceea",
    "curl -s -u admin:" + "hunter2secret" + " https://example.com": "hunter2secret", "APP_KEY=base64:" + "q83vEjRWeJCrze8=": "q83vEjRWeJCrze8",
    "DB_PASSWORD=" + "correct_horse_battery": "correct_horse_battery",
    "DB_PASS=" + "hunter2secret": "hunter2secret", 'dbPassword: "' + "abc12345" + '"': "abc12345", "password: " + "12345678": "12345678",
    "authtoken=" + "abc12345xyz": "abc12345xyz", "PASSWORD: " + "correct_horse_battery": "correct_horse_battery", "pwd=" + "hunter2secret": "hunter2secret",
    "npm_" + "a1B2" * 9: "a1B2a1B2", "mysql -u root -p" + "hunter2secret" + " shop": "hunter2secret", "AccountKey=" + "abcd1234efgh==": "abcd1234efgh",
    "https://hooks.slack.com/" + "services/T0001/B0001/abcdEFGH1234": "abcdEFGH1234", "SG." + "a1b2" * 5 + "." + "c3d4" * 10: "c3d4c3d4",
    "mysql --password " + "hunter2secret" + " db": "hunter2secret", "tool --api-key '" + "p@ss word" + "'": "p@ss word",
}


class RedactTest(unittest.TestCase):
    def test_sensitive_values_are_masked(self):
        """Scenario 20."""
        for text, secret in SECRETS.items():
            with self.subTest(text[:12]):
                clean, counts = redact(text)
                self.assertNotIn(secret, clean)
                self.assertTrue(counts)
                self.assertEqual(redact(clean)[0], clean, "redaction is stable")

    def test_ordinary_text_is_kept(self):
        for text in ("token = os.environ['TOKEN']", "password: str", "api_key=${API_KEY}", "secret = None", "max_tokens: 4096",
                     "order 1234567890123 shipped", "user@example.com", "2026-01-01T00:00:00Z", "authorize(user)", "author: Jane",
                     "token = tokens[index]", "if token == \"against\":", "token != value", "password: Optional[str]", "secret = user.password_hash",
                     "tool --password PASSWORD", "headers = {'Authorization': 'Token ' + key}", 'Authorization: Token ${TOKEN}',
                     "curl -u $USER:$PASS https://example.com", "SECRET_KEY = settings.secret_key", "PASSWORD=$DB_PASSWORD", "--token is set", "tool --token <value>"):
            self.assertEqual(redact(text)[0], text)

    def test_words_that_only_contain_a_keyword_are_kept(self):
        for text in ("--- PASS: TestReserve (0.00s)", "PASS: every row matches", "false_pass: 21", '"false_pass": {', "pass_rate: 0.98333",
                     "MAX_TOKENS = 16384", '"tokens": {"input": 288176}', "outputTokens: 13479", "PASSENGER_LIMIT: 50000", "tokenizer: cl100k_base",
                     "compass = north", "secretary: Jane", "bypass: enabled"):
            self.assertEqual(redact(text), (text, {}))

    def test_a_secret_can_be_its_own_argument(self):
        self.assertEqual(redact_command(["mysql", "--password", "abc", "--verbose"]), ["mysql", "--password", "[REDACTED:secret]", "--verbose"])
        self.assertEqual(redact_command(["curl", "-u", "bob:abc", "x"]), ["curl", "-u", "bob:[REDACTED:credential]", "x"])

    def test_long_unbroken_text_is_fast(self):
        started = time.time()
        for piece in ("x", "a.", "token", "eyJ-", "1 ", "http", "a@", "=\"", "password=", "--token ", "--", "Cookie: a=b;", "curl -u ", "Authorization: Token "):
            text = piece * (100000 // len(piece))
            redact(text)
            analyse("src/a.js", "M", [text], [text])
        self.assertLess(time.time() - started, 20)

    def test_sensitive_paths(self):
        for path in (".env", "a/.env.production", "certs/server.pem", "id_rsa", "home/.ssh/config", "secrets.yaml", "credentials.json"):
            self.assertTrue(is_sensitive_path(path), path)
        for path in (".env.example", "src/keys.py", "environment.md", "secret_santa.py"):
            self.assertFalse(is_sensitive_path(path), path)

    def test_control_characters_are_removed(self):
        self.assertEqual(clean_text("a\x1b[31mred\x1b[0m\x07\u202eb\x1b]0;title\x07c"), "aredbc")
        self.assertEqual(clean_text("سطر\nآخر"), "سطر\nآخر")

    def test_slug_is_always_usable(self):
        self.assertEqual(slugify("تصدير"), "task")
        self.assertEqual(slugify("../../Etc Passwd"), "etc-passwd")


if __name__ == "__main__":
    unittest.main()
