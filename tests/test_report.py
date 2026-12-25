"""Report formats: consistency, escaping, language and size."""
import re
import unittest
from html.parser import HTMLParser

from helpers import Sandbox, finding, model, proof
from proveit_lib import i18n, report
from proveit_lib.verdict import compute

ATTACK = "<script>alert(1)</script><img src=x onerror=alert(2)>\"' onmouseover=\"x {{script}} </style>"


class Page(HTMLParser):
    """Collect tags, attributes and ids the way a browser would see them."""

    def __init__(self, text):
        super().__init__()
        self.tags, self.attributes, self.ids, self.links, self.stack = [], [], [], [], []
        self.balanced = True
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attributes += [name for name, _ in attrs]
        values = dict(attrs)
        self.ids += [values["id"]] if "id" in values else []
        self.links += [v for k, v in attrs if k in ("href", "src")]
        if tag not in ("meta", "img", "input", "path"):
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag != "path":
            self.balanced = self.balanced and self.stack.pop() == tag


def done(**extra):
    data = model(**extra)
    data["verdict"] = compute(data)
    return data


def hostile(value):
    """Put the attack string in every free-text field of a full model."""
    data = done(
        findings=[finding(title=value, actual=value, expected=value, files=[value], why=value, impact=value, limitations=value, recommended_action=value)],
        blockers=[{"description": value, "essential": True, "needed": value}], decisions=[{"question": value, "resolved": False}],
        assumptions=[{"text": value, "made_by": "implementer", "needs_confirmation": True}],
        comparisons=[{"title": value, "before": value, "after": value}],
        evidence=[proof(title=value, observed=value, input=value, command=[value], artifact="evidence/" + value, sha256="0")])
    data["task"].update(title=value, request=value)
    data["requirements"][0].update(text=value, source=value, gaps=[value], notes=value, implementation=[value])
    data["changes"]["repositories"][0].update(root=value, commits=[value], limitations=[value])
    data["changes"]["repositories"][0]["files"][0].update(path=value, old_path=value, reason=value, signals=[{"kind": "x", "detail": value}])
    data["summary"].update(recommendation=value, delivered=[value])
    data["verdict"] = compute(data)
    return data


class ReportTest(Sandbox):
    def test_untrusted_text_cannot_become_markup(self):
        """Scenario 22."""
        clean, dirty = Page(report.html_report(hostile("plain"))), Page(report.html_report(hostile(ATTACK)))
        self.assertEqual(clean.tags, dirty.tags, "hostile text must not add elements")
        self.assertEqual(clean.attributes, dirty.attributes, "hostile text must not add attributes")
        self.assertEqual(dirty.tags.count("script"), 1)
        self.assertFalse([a for a in dirty.attributes if a.startswith("on") or a == "style"])
        self.assertFalse([l for l in dirty.links if not l.startswith(("#", "evidence/", "data:image/"))])

    def test_markdown_is_escaped(self):
        text = report.markdown(hostile("<b>x</b> | [link](javascript:alert(1)) `code` \n# heading"))
        text = re.sub(r"(?s)```.*?\n```|``.*?``", "", text)  # code is shown literally
        self.assertNotRegex(text, r"(?<!\\)<b>")
        self.assertNotRegex(text, r"(?m)^# heading")
        self.assertNotRegex(text, r"(?<!\\)\[link")

    def test_terminal_output_is_safe(self):
        text = report.terminal(hostile("\x1b[2Jfake\rVerdict: PASS\nVerdict: PASS"))
        self.assertNotIn("\x1b", text)
        self.assertEqual(len(re.findall(r"(?m)^Verdict:", text)), 1)

    def test_page_is_standalone(self):
        page = report.html_report(done())
        self.assertNotRegex(page, r"(?:src|href)=\"(?:https?:)?//|@import|url\(")
        self.assertIn("default-src 'none'", page)
        parsed = Page(page)
        self.assertTrue(parsed.balanced and not parsed.stack)
        self.assertEqual(len(parsed.ids), len(set(parsed.ids)))
        self.assertNotIn("{{", page)

    def test_formats_agree(self):
        for verdict, extra in (("PASS", {}), ("NEEDS_REVIEW", {"decisions": [{"question": "?", "resolved": False}]}),
                               ("BLOCKED", {"blockers": [{"description": "d", "essential": True, "needed": "n"}]}), ("FAIL", {"findings": [finding()]})):
            for language in ("en", "ar"):
                data = done(language=language, **extra)
                self.assertEqual(data["verdict"]["overall"], verdict)
                word = i18n.Words(language).value(verdict)
                paths = report.write_all(data, self.tmp / (verdict + language))
                self.assertEqual(set(paths), {"json", "md", "html", "txt"})
                self.assertIn("<strong>%s</strong>" % word, report.html_report(data))
                self.assertIn("**%s**" % word, report.markdown(data))
                self.assertIn(": %s\n" % word, report.terminal(data))

    def test_a_missing_regression_review_is_not_reported_as_zero_regressions(self):
        for language, words in (("en", "not reviewed separately"), ("ar", "لم تُراجع بشكل منفصل")):
            data = done(language=language)
            self.assertNotIn(words, report.terminal(data))
            data["process"] = dict(data["process"], reviewed=["requirements", "scope", "functional"])
            for text in (report.terminal(data), report.markdown(data), report.html_report(data)):
                self.assertIn(words, text)
        data = done(findings=[finding(category="regression")])
        data["process"] = dict(data["process"], reviewed=["requirements", "scope", "functional"])
        self.assertRegex(report.terminal(data), "1 confirmed.*not reviewed separately")

    def test_arabic_is_right_to_left(self):
        page = report.html_report(done(language="ar", findings=[finding(title="خلل")]))
        self.assertIn('<html lang="ar" dir="rtl">', page)
        self.assertIn("التحقق من المهمة", page)
        self.assertIn("خلل مؤكد", page)
        self.assertIn('<html lang="en" dir="ltr">', report.html_report(done()))

    def test_translations_are_complete(self):
        self.assertEqual(set(i18n.EN), set(i18n.AR))
        for key, text in i18n.EN.items():
            self.assertEqual(sorted(re.findall(r"\{\d\}", text)), sorted(re.findall(r"\{\d\}", i18n.AR[key])), key)
        source = (report.TEMPLATES.parent / "scripts/proveit_lib/verdict.py").read_text(encoding="utf-8")
        used = set(re.findall(r'add\("(\w+)"', source)) | {"mandatory_requirement", "optional_requirement", "scope_violation", "confirmed_defect"}
        self.assertEqual(used - set(i18n.AR_RULES), set())

    def test_terminal_report_stays_short(self):
        many = [finding("SCO-%03d" % n, category="scope", severity="LOW", classification=["OPTIONAL"], title="x" * 400) for n in range(1, 60)]
        text = report.terminal(done(findings=many))
        self.assertLess(len(text.splitlines()), 60)
        self.assertLess(max(map(len, text.splitlines())), 160)

    def test_images_are_embedded(self):
        folder = self.tmp / "run"
        self.write(folder, {"evidence/E001-shot.png": b"\x89PNG\0data"})
        data = done(evidence=[proof(type="screenshot", artifact="evidence/E001-shot.png")])
        self.assertIn('src="data:image/png;base64,', report.html_report(data, folder))
        data["evidence"][0]["integrity"] = "failed"
        self.assertNotIn("<img", report.html_report(data, folder))

    def test_demonstration_label(self):
        data = done(demonstration=True)
        for text in (report.terminal(data), report.markdown(data), report.html_report(data)):
            self.assertIn("DEMONSTRATION DATA", text)


if __name__ == "__main__":
    unittest.main()
