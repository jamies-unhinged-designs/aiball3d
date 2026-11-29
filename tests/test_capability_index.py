# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure-Python regression tests for aiball3d.capability_index."""

import ast
import importlib
import inspect
import json
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from aiball3d import capability_index as cap


def _module_source_path(module_name: str) -> Path:
    parts = module_name.split(".")
    py_path = REPO_ROOT.joinpath(*parts).with_suffix(".py")
    if py_path.is_file():
        return py_path
    init_path = REPO_ROOT.joinpath(*parts, "__init__.py")
    if init_path.is_file():
        return init_path
    raise AssertionError(f"Module source not found for {module_name}")


def _ast_required_args(module_name: str, callable_name: str) -> tuple[str, ...]:
    path = _module_source_path(module_name)
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    func_node = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == callable_name:
            func_node = node
            break
        if isinstance(node, ast.ClassDef) and node.name == callable_name:
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == "__init__":
                    func_node = item
                    break
            if func_node is not None:
                break
    if func_node is None:
        raise AssertionError(f"{module_name}.{callable_name} not found in AST")

    args = func_node.args
    pos_args = list(args.posonlyargs) + list(args.args)
    if pos_args and pos_args[0].arg == "self":
        pos_args = pos_args[1:]
    num_required_pos = len(pos_args) - len(args.defaults)
    required = [a.arg for a in pos_args[:num_required_pos]]
    for kw, default in zip(args.kwonlyargs, args.kw_defaults):
        if default is None:
            required.append(kw.arg)
    return tuple(required)


def _runtime_required_args(target) -> tuple[str, ...]:
    sig = inspect.signature(target)
    required = []
    for name, param in sig.parameters.items():
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        if param.default is inspect.Parameter.empty:
            required.append(name)
    return tuple(required)


class CapabilityIndexTests(unittest.TestCase):
    def test_tools_index_targets_and_required_args_match_source(self):
        self.assertGreaterEqual(len(cap.TOOLS_INDEX), 14)
        seen_ids = set()
        for entry in cap.TOOLS_INDEX:
            tool_id = entry["id"]
            self.assertNotIn(tool_id, seen_ids)
            seen_ids.add(tool_id)

            doc_path = REPO_ROOT / entry["doc_ref"]
            self.assertTrue(doc_path.is_file(), f"Missing doc_ref {entry['doc_ref']}")

            module_name = entry["module"]
            callable_name = entry["callable"]
            ast_req = _ast_required_args(module_name, callable_name)
            self.assertEqual(
                tuple(entry["required_args"]),
                ast_req,
                f"Required args mismatch (AST) for {module_name}.{callable_name}",
            )
            try:
                mod = importlib.import_module(module_name)
            except ModuleNotFoundError as exc:
                self.assertEqual(exc.name, "bpy")
            else:
                target = getattr(mod, callable_name)
                self.assertTrue(callable(target))
                self.assertEqual(
                    tuple(entry["required_args"]),
                    _runtime_required_args(target),
                    f"Required args mismatch (runtime) for {module_name}.{callable_name}",
                )

    def test_all_skills_and_prompt_categories_are_indexed(self):
        repo_skills = {
            p.relative_to(REPO_ROOT).as_posix()
            for p in (REPO_ROOT / "skills").glob("*/SKILL.md")
        }
        indexed_skills = {entry["path"] for entry in cap.SKILLS_INDEX}
        self.assertEqual(indexed_skills, repo_skills)
        for entry in cap.SKILLS_INDEX:
            self.assertTrue((REPO_ROOT / entry["path"]).is_file())
            self.assertTrue(entry["use_when"])

        accounted_prompt_files: set[Path] = set()
        for entry in cap.PROMPT_GROUPS_INDEX:
            rel = entry["path"]
            target = REPO_ROOT / rel
            self.assertTrue(target.exists(), f"Missing prompt path: {rel}")
            if "vocabulary" in entry:
                vocab = REPO_ROOT / entry["vocabulary"]
                self.assertTrue(vocab.is_file())
                accounted_prompt_files.add(vocab.resolve())
            if target.is_file():
                accounted_prompt_files.add(target.resolve())
            else:
                entries = entry.get("entries", ())
                self.assertTrue(entries)
                for stem in entries:
                    md_file = target / f"{stem}.md"
                    self.assertTrue(md_file.is_file(), f"Missing indexed prompt {md_file}")
                    accounted_prompt_files.add(md_file.resolve())

        repo_prompt_files = {p.resolve() for p in (REPO_ROOT / "prompts").rglob("*.md")}
        self.assertEqual(accounted_prompt_files, repo_prompt_files)

    def test_query_capability_index_pagination_filters_and_compact_size(self):
        full = cap.get_capability_index()
        encoded_full = json.dumps(full)
        self.assertLess(len(encoded_full.encode("utf-8")), 12288)

        page0 = cap.query_capability_index(offset=0, limit=10)
        self.assertEqual(len(page0["items"]), 10)
        self.assertEqual(page0["next_offset"], 10)
        self.assertLess(len(json.dumps(page0).encode("utf-8")), 5120)

        # Gather all pages cleanly.
        collected = list(page0["items"])
        offset = page0["next_offset"]
        while offset is not None:
            nxt = cap.query_capability_index(offset=offset, limit=10)
            collected.extend(nxt["items"])
            offset = nxt["next_offset"]
        self.assertEqual(len(collected), page0["total"])

        for section, expected_len in (
            ("tools", len(cap.TOOLS_INDEX)),
            ("skills", len(cap.SKILLS_INDEX)),
            ("prompts", len(cap.PROMPT_GROUPS_INDEX)),
        ):
            res = cap.query_capability_index(name=section, limit=50)
            self.assertEqual(res["section"], section)
            self.assertEqual(res["total"], expected_len)
            self.assertIsNone(res["next_offset"])

        exact_tool = cap.query_capability_index(name="mesh_audit")
        self.assertEqual(exact_tool["item"]["module"], "aiball3d.mesh_audit")
        self.assertIn("bpy.data.objects", exact_tool["item"]["hint"])
        self.assertIn("not names", exact_tool["item"]["hint"])

        crop_tool = cap.query_capability_index(name="image_crop")
        self.assertEqual(crop_tool["item"]["module"], "aiball3d.image_crop")
        self.assertEqual(tuple(crop_tool["item"]["required_args"]), ("image_path", "out_dir"))
        split_tool = cap.query_capability_index(name="split_sheet")
        self.assertEqual(split_tool["item"]["module"], "aiball3d.image_crop")

        exact_skill = cap.query_capability_index(name="S6")
        self.assertEqual(exact_skill["item"]["id"], "astra-operations")
        crop_skill = cap.query_capability_index(name="CROP")
        self.assertEqual(crop_skill["item"]["id"], "image-cropping")
        self.assertEqual(cap.query_capability_index(name="image-cropping")["item"]["alias"], "CROP")

        exact_prompt = cap.query_capability_index(name="03_furniture_props")
        self.assertEqual(exact_prompt["item"]["id"], "from_claude_categories")

        with self.assertRaises(ValueError):
            cap.query_capability_index(name="does_not_exist")
        with self.assertRaises(ValueError):
            cap.query_capability_index(limit=51)
        with self.assertRaises(ValueError):
            cap.query_capability_index(offset=-1)


if __name__ == "__main__":
    unittest.main()
