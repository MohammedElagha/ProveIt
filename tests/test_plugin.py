"""Plugin structure, documentation consistency and the end-to-end demonstration."""
import json
import re
import subprocess
import sys
import unittest

from helpers import CLI, ROOT, Sandbox
from proveit_lib import document, schema

SKILLS = {"verify", "baseline", "intent", "completeness", "scope", "functional", "regression", "evidence", "report"}
AGENTS = {"requirements-reviewer", "scope-reviewer", "functional-reviewer", "regression-reviewer"}
SKILL_FIELDS = {"name", "description", "argument-hint", "allowed-tools"}
AGENT_FIELDS = {"name", "description", "tools", "color"}


def frontmatter(path):
    text = path.read_text(encoding="utf-8")
    head, body = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S).groups()
    return dict(line.split(": ", 1) for line in head.splitlines()), body


def instructions():
    return list(ROOT.glob("skills/*/SKILL.md")) + list(ROOT.glob("agents/*.md"))


class StructureTest(unittest.TestCase):
    def test_manifests(self):
        plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text())
        market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())
        self.assertEqual((plugin["name"], plugin["version"]), ("proveit", "1.0.1"))
        self.assertEqual(market["plugins"][0]["name"], plugin["name"])
        self.assertIs(plugin["userConfig"]["automation"]["default"], False)
        self.assertEqual(subprocess.check_output(CLI + ["--version"]).decode().strip(), plugin["version"])
        self.assertIn("## 1.0.1", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))

    def test_skills_and_agents(self):
        self.assertEqual({p.parent.name for p in ROOT.glob("skills/*/SKILL.md")}, SKILLS)
        self.assertEqual({p.stem for p in ROOT.glob("agents/*.md")}, AGENTS)
        for path in instructions():
            fields, body = frontmatter(path)
            skill = path.name == "SKILL.md"
            self.assertEqual(fields["name"], path.parent.name if skill else path.stem)
            self.assertLessEqual(set(fields), SKILL_FIELDS if skill else AGENT_FIELDS)
            self.assertLess(len(json.loads(fields["description"])), 1024)
            self.assertLess(len(body.splitlines()), 200)
        for name in AGENTS:
            tools = frontmatter(ROOT / "agents" / (name + ".md"))[0]["tools"]
            self.assertFalse({"Edit", "Write", "NotebookEdit"} & set(tools.split(", ")))

    def test_command_runner_is_not_pre_approved(self):
        for path in ROOT.glob("skills/*/SKILL.md"):
            allowed = frontmatter(path)[0]["allowed-tools"]
            self.assertEqual(re.findall(r"Bash\([^)]*\)", allowed), [
                'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py" *)', 'Bash(python3 ${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py *)'])

    def test_references_resolve(self):
        available = {p.stem for p in ROOT.glob("references/*.md")}
        for path in instructions():
            _, body = frontmatter(path)
            for target in re.findall(r"\$\{CLAUDE_PLUGIN_ROOT\}/([\w./-]+)", body):
                self.assertTrue((ROOT / target).is_file(), "%s: %s" % (path, target))
            for names in re.findall(r"(?:proveit\.py\" |`)ref ([a-z][a-z -]+)", body):
                self.assertLessEqual(set(names.split()), available, path)

    def test_documented_formats_are_valid(self):
        """Every example in contracts.md is accepted, and no instruction needs a brace followed by a quote."""
        text = (ROOT / "references/contracts.md").read_text(encoding="utf-8")
        intent, review, scope, synthesis = [document.parse(b) for b in re.findall(r"```yaml\n(.*?)```", text, re.S)]
        schema.require_valid(intent, "intent")
        schema.require_valid(review, "review")
        schema.require_valid(dict(review, reviewer="scope", **scope), "review")
        schema.require_valid(synthesis, "synthesis")
        for path in instructions():
            body = path.read_text(encoding="utf-8")
            self.assertNotRegex(body, r"\{\s*[\"']", path)
            for block in re.findall(r"<<'PROVEIT_DOC'\n(.*?)\nPROVEIT_DOC", body, re.S):
                if "..." not in block:
                    self.assertIsInstance(document.parse(block), dict)

    def test_no_unfinished_text(self):
        for path in instructions() + list(ROOT.glob("references/*.md")) + list(ROOT.glob("scripts/**/*.py")):
            if path.name in ("signals.py", "requirements-review.md"):
                continue  # these name such markers on purpose
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"\b(?:TODO|FIXME|TBD|lorem)\b", str(path))

    def test_hooks_only_call_the_gated_entry_point(self):
        hooks = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]
        self.assertEqual(set(hooks), {"UserPromptSubmit", "Stop"})
        for groups in hooks.values():
            for hook in groups[0]["hooks"]:
                self.assertEqual((hook["command"], hook["args"]), ("python3", ["${CLAUDE_PLUGIN_ROOT}/scripts/proveit.py", "hook"]))


class ReviewRulesTest(unittest.TestCase):
    """Rules that reviewers got wrong in real runs because the references did not state them."""

    def reference(self, name):
        return (ROOT / "references" / (name + ".md")).read_text(encoding="utf-8")

    def test_rules_are_stated(self):
        self.assertIn("A claim is a confirmed finding only if you showed that it is false", self.reference("policies"))
        self.assertIn("something that worked before the change and no longer does is `regression` in every review", self.reference("contracts"))
        self.assertIn("`assessments`, `checks` and `findings` are always present", self.reference("contracts"))
        self.assertIn("an entry in a changelog it already keeps", self.reference("scope-review"))
        self.assertIn("New tests that only cover requested behavior belong here", self.reference("scope-review"))
        self.assertIn("If it only breaks on input built to break it", self.reference("requirements-review"))


class EvalSuiteTest(unittest.TestCase):
    def test_runtime_folders_do_not_look_like_eval_results(self):
        # `claude plugin eval` hides every folder that holds a report.html, so the report could not be built there.
        for folder in ("templates", "references", "schemas", "scripts"):
            self.assertEqual([], [str(p) for p in (ROOT / folder).rglob("report.html")])


class DocumentationTest(unittest.TestCase):
    def documents(self):
        return [ROOT / n for n in ("README.md", "README.ar.md", "CONTRIBUTING.md", "CHANGELOG.md")] + list((ROOT / "docs").glob("*.md"))

    def test_links_resolve(self):
        for path in self.documents():
            for target in re.findall(r"\]\((?!https?://|#|mailto:)([^)#\s]+)", path.read_text(encoding="utf-8")):
                self.assertTrue((path.parent / target).exists(), "%s -> %s" % (path.name, target))

    def test_documented_commands_exist(self):
        help_text = subprocess.check_output(CLI + ["--help"]).decode()
        for path in self.documents():
            text = path.read_text(encoding="utf-8")
            self.assertLessEqual(set(re.findall(r"/proveit:([a-z]+)", text)), SKILLS, path.name)
            for name in re.findall(r"scripts/proveit\.py ([a-z]+)", text):
                self.assertIn(name, help_text)

    def test_both_readmes_name_every_skill(self):
        for name in ("README.md", "README.ar.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertEqual({s for s in SKILLS if "/proveit:" + s in text}, SKILLS)


class DemonstrationTest(Sandbox):
    def test_excel_scenario(self):
        """The export works and respects filters, but misses pages, adds CSV and changes the page size."""
        for language in ("en", "ar"):
            out = self.tmp / language
            done = subprocess.run([sys.executable, "-B", str(ROOT / "examples/excel-export/run_demo.py"), "--lang", language, "--out", str(out)],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual(done.returncode, 0, done.stdout.decode())
            model = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual({r["id"]: r["status"] for r in model["requirements"]},
                             {"R001": "PASS", "R002": "PASS", "R003": "FAIL", "R004": "PASS", "R005": "FAIL"})
            self.assertEqual((model["verdict"]["overall"], model["demonstration"]), ("FAIL", True))
            self.assertEqual(model["verdict"]["counts"]["unexpected_changes"], 3)
            detected = {f["path"]: [s["detail"] for s in f["signals"]] for f in model["changes"]["repositories"][0]["files"]}
            self.assertIn("DEFAULT_PAGE_SIZE: 20 -> 50", detected["orders/listing.py"])
            self.assertIn("orders/csv_export.py", detected)
            rows = {e["id"]: e for e in model["evidence"]}
            self.assertIn("rows in the exported file: 50", rows["E004"]["observed"])
            self.assertEqual(rows["E004"]["outcome"], "mismatched")
            self.assertTrue((out / rows["E007"]["artifact"]).read_bytes().startswith(b"PK"))

    def test_committed_sample_reports(self):
        for language in ("en", "ar"):
            folder = ROOT / "examples/reports" / language
            text = (folder / "report.html").read_text(encoding="utf-8")
            self.assertIn('lang="%s"' % language, text)
            self.assertTrue(json.loads((folder / "report.json").read_text(encoding="utf-8"))["demonstration"])
            for link in re.findall(r'href="(evidence/[^"]+)"', text):
                self.assertTrue((folder / link).is_file(), link)


if __name__ == "__main__":
    unittest.main()
