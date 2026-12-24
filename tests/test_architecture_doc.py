# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# docs/architecture.md groups every module of lib/devkit by responsibility and cites functions as `module.function`.
# These tests compare the page with the code, so a module that is added, moved, or removed, and a function that is
# renamed, changes the page in the same branch. Run: python3 -m unittest tests.test_architecture_doc
import ast
import collections
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "lib" / "devkit"
PAGE = ROOT / "docs" / "architecture.md"
DIAGRAM = ROOT / "docs" / "diagrams" / "architecture-components.json"

# Modules the page names before the branch that adds them is merged. Empty this list at that merge.
COMING = ("flow", "flowdocs", "topics", "asfound", "redrun", "mutants")

FILE_TYPES = {"py", "json", "jsonl", "md"}  # `config.json` is a file, not a function


def modules() -> set:
    """Every module of lib/devkit, a package (visual) as one."""
    return {f.stem for f in LIB.glob("*.py") if f.stem != "__init__"} | {f.parent.name for f in LIB.glob("*/__init__.py")}


def groups(text: str) -> dict:
    """The table under "## Components" -> {group name: [the modules its last column names]}."""
    section = re.search(r"^## Components\b.*?(?=^## |\Z)", text, re.M | re.S).group(0)
    out = {}
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        name = re.fullmatch(r"\*\*(.+)\*\*", cells[0])
        if name:
            out[name.group(1)] = re.findall(r"`(\w+)`", cells[-1])
    return out


def cited(text: str) -> set:
    """The (module, function) pairs the page cites as `module.function`."""
    pairs = set(re.findall(r"`([a-z]+)\.([A-Za-z_]\w*)`", text))
    return {(m, f) for m, f in pairs if m in modules() and f not in FILE_TYPES}


class ArchitecturePage(unittest.TestCase):
    def setUp(self):
        self.text = PAGE.read_text()
        self.groups = groups(self.text)

    def test_every_module_is_in_exactly_one_group(self):
        named = collections.Counter(m for ms in self.groups.values() for m in ms)
        there = modules()
        self.assertEqual(sorted(there - set(named)), [], "modules in no group of docs/architecture.md")
        self.assertEqual(sorted(m for m, n in named.items() if n > 1), [], "modules named more than once")
        self.assertEqual(sorted(set(named) - there - set(COMING)), [], "the page names modules that do not exist")

    def test_the_coming_list_holds_only_modules_not_in_the_tree(self):
        self.assertEqual(sorted(modules() & set(COMING)), [], "these are merged: take them out of COMING")

    def test_the_diagram_draws_the_groups_of_the_table(self):
        drawn = [n["label"] for n in json.loads(DIAGRAM.read_text())["nodes"]]
        self.assertEqual(sorted(drawn), sorted(self.groups))

    def test_every_cited_function_exists(self):
        pairs = cited(self.text)
        self.assertGreater(len(pairs), 20, "the page cites its claims as `module.function`")
        gone = []
        for module, name in sorted(pairs):
            tree = ast.parse((LIB / f"{module}.py").read_text())
            defs = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
            defs |= {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
            if name not in defs:
                gone.append(f"{module}.{name}")
        self.assertEqual(gone, [])


if __name__ == "__main__":
    unittest.main()
