"""Keep the prompt pack in step with the code: every path, skill, module and
function it names must exist, and every prompt says who wrote it. Pure Python;
no Blender needed."""

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PROMPTS = REPO_ROOT / "prompts"
INDEX_ONLY = {"README.md", "vocabulary.md"}
REFERENCE_ONLY = {"from_claude/checks.md"}


def _pack():
    return {p.relative_to(PROMPTS).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(PROMPTS.rglob("*.md"))}


def _prompt_files():
    return {k: v for k, v in _pack().items() if k not in INDEX_ONLY}


class PromptPackTests(unittest.TestCase):
    def test_expected_files_exist(self):
        names = set(_pack())
        for name in ("README.md", "vocabulary.md", "from_claude/build_brief.md",
                     "from_claude/checks.md", "from_claude/repair.md",
                     "from_claude/reference_reconstruction.md",
                     "from_claude/staged_large_build.md", "reference_and_build/build_rules.md"):
            self.assertIn(name, names)
        self.assertTrue(any(n.startswith("from_claude/categories/") for n in names))

    def test_every_prompt_has_author_and_text_block(self):
        for name, text in _prompt_files().items():
            with self.subTest(file=name):
                self.assertRegex(text, r"\*\*Author:\*\* \S")
                self.assertEqual(text.count("```") % 2, 0, "unclosed code fence")
                if name not in REFERENCE_ONLY:
                    self.assertIn("```text", text)

    def test_index_lists_every_prompt(self):
        index = (PROMPTS / "README.md").read_text(encoding="utf-8")
        for name in _prompt_files():
            with self.subTest(file=name):
                self.assertIn(f"./{name}", index)

    def test_repo_paths_exist(self):
        pattern = re.compile(r"\b((?:skills|examples|docs|aiball3d|prompts)/[\w./-]+\.(?:md|py))")
        for name, text in _pack().items():
            for rel in pattern.findall(text):
                with self.subTest(file=name, path=rel):
                    self.assertTrue((REPO_ROOT / rel).is_file(), rel)

    def test_relative_links_resolve(self):
        pattern = re.compile(r"\]\((\.{1,2}/[^)#\s]+)")
        for name, text in _pack().items():
            base = (PROMPTS / name).parent
            for rel in pattern.findall(text):
                with self.subTest(file=name, link=rel):
                    self.assertTrue((base / rel).resolve().exists(), rel)

    def test_named_modules_and_functions_exist(self):
        pattern = re.compile(r"\baiball3d\.(\w+)(?:\.(\w+))?")
        for name, text in _pack().items():
            for module, attr in pattern.findall(text):
                with self.subTest(file=name, module=module, attr=attr):
                    path = REPO_ROOT / "aiball3d" / f"{module}.py"
                    if not path.is_file():
                        path = REPO_ROOT / "aiball3d" / module / "__init__.py"
                    self.assertTrue(path.is_file(), module)
                    if attr:
                        source = path.read_text(encoding="utf-8")
                        self.assertRegex(source, rf"(?m)^(?:def|class) {attr}\b")

    def test_readme_links_prompt_pack(self):
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("prompts/README.md", readme)


if __name__ == "__main__":
    unittest.main()
