# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev flow check <spec>`: the trace from each acceptance criterion of a spec to the tests that name it.
Run: python3 -m unittest tests.test_flow_trace

The fixtures build their criterion ids from parts (`cid`), so this file names no id that no devkit spec defines and
no bare id: the trace reads devkit's own tests too."""
import contextlib
import io
import json
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import cli, flowdocs, plans  # noqa: E402

A_C = "A" + "C"
ROOT = Path(__file__).resolve().parents[1]


def cid(key, n):
    """A criterion id, built so that the source of this file does not hold it."""
    return f"{key}-{A_C}-{n}"


def spec_text(key, *criteria, field=True):
    """A spec of devkit's template with its key in the `- Key:` field and one checklist item per criterion."""
    items = "\n".join(f"- [ ] {c}" for c in criteria)
    keyline = f"- Key: {key}\n\n" if field else ""
    return (f"---\nid: P-1\ntitle: Lockers\nkind: spec\n---\n## Summary\n\nLockers.\n\n## Acceptance criteria\n\n"
            f"{keyline}{items}\n\n## Metrics\n\nNone.\n\n## Changelog\n\n- v1 · {cid(key, 77)} was dropped\n")


class TraceCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.specs = self.dir / "plans"
        self.repo = self.dir / "repo"
        (self.repo / "tests").mkdir(parents=True)
        self.specs.mkdir()

    def spec(self, text, name="lockers.md"):
        f = self.specs / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        return f

    def write_test(self, text, name="tests/test_lockers.py"):
        f = self.repo / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        return f

    def trace(self, f):
        return flowdocs.report(f, tests=self.repo, specs=self.specs)

    def states(self, f):
        return {e["criterion"]: e["state"] for e in self.trace(f)["trace"]}

    def dev(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = cli.main(["flow", "check", *map(str, args)])
            except SystemExit as e:  # the parser refuses an option it does not know
                rc = e.code
        return rc, out.getvalue(), err.getvalue()


class UntracedAndUnknownTests(TraceCase):
    """PRAC-AC-82: a criterion no test names, and an id in the tests no spec defines, are findings."""

    def test_prac_ac_82_a_criterion_no_test_names_is_untraced_and_the_check_exits_1(self):
        f = self.spec(spec_text("SHOP", f"{cid('SHOP', 1)} Given a code, then it opens",
                                f"{cid('SHOP', 2)} Given a wrong code, then it stays shut"))
        self.write_test(f"def test_opens():\n    \"\"\"{cid('SHOP', 1)}: the locker opens.\"\"\"\n")
        rc, out, err = self.dev(f, "--tests", self.repo)
        self.assertEqual(rc, 1, out + err)
        self.assertIn(f"{cid('SHOP', 2)} has no test that names it", out)
        self.assertNotIn(f"{cid('SHOP', 1)} has no test", out)
        self.assertEqual(self.states(f), {cid("SHOP", 1): "traced", cid("SHOP", 2): "untraced"})

    def test_prac_ac_82_an_id_in_the_tests_that_no_spec_defines_is_unknown_with_its_place(self):
        f = self.spec(spec_text("SHOP", f"{cid('SHOP', 1)} Given a code, then it opens"))
        self.write_test("\nimport x\n\n"
                       f"def test_opens():\n    # {cid('SHOP', 1)}\n    pass\n\n"
                       f"def test_closes():\n    \"\"\"{cid('SHOP', 9)}: shut.\"\"\"\n")
        r = self.trace(f)
        unknown = [e for e in r["trace"] if e["state"] == "unknown"]
        self.assertEqual(unknown, [{"criterion": cid("SHOP", 9), "state": "unknown",
                                    "tests": [{"path": "tests/test_lockers.py", "line": 9}]}])
        self.assertIn(f"{cid('SHOP', 9)} (tests/test_lockers.py:9) is defined by no spec of the project",
                      r["findings"])

    def test_prac_ac_82_an_id_another_spec_of_the_project_defines_is_known(self):
        f = self.spec(spec_text("SHOP", f"{cid('SHOP', 1)} Given a code, then it opens"))
        self.spec(f"## Acceptance criteria\n\n{cid('PAY', 4)} (R2) Refunds\n  Given a payment\n", "pay/spec.md")
        self.write_test(f"def test_opens_{cid('SHOP', 1)}(): pass\n# {cid('PAY', 4)}\n")
        r = self.trace(f)
        self.assertEqual(r["findings"], [])
        self.assertNotIn("unknown", {e["state"] for e in r["trace"]})

    def test_prac_ac_82_a_bare_id_is_a_warning_and_alone_exits_0(self):
        f = self.spec(spec_text("SHOP", f"{cid('SHOP', 1)} Given a code, then it opens"))
        self.write_test(f"def test_opens():\n    \"\"\"{cid('SHOP', 1)} and {A_C}-3.\"\"\"\n\n"
                       f"def test_{A_C.lower()}4_shuts(): pass\n"
                       f"def test_{A_C.lower()}_5_jams(): pass  # {A_C.lower()}_6; the {A_C.lower()}3 codec\n")
        rc, out, err = self.dev(f, "--tests", self.repo)
        self.assertEqual(rc, 0, out + err)
        self.assertIn(f"tests/test_lockers.py:2 names a bare {A_C}-3", out)
        self.assertIn(f"tests/test_lockers.py:4 names a bare {A_C}-4", out)
        trace = self.trace(f)["trace"]
        self.assertEqual([e["criterion"] for e in trace if e["state"] == "bare"],
                         [f"{A_C}-3", f"{A_C}-4", f"{A_C}-5", f"{A_C}-6"])
        self.assertEqual([e["criterion"] for e in trace if e["state"] != "bare"], [cid("SHOP", 1)])

    def test_prac_ac_82_json_lists_each_criterion_with_its_tests_and_state(self):
        f = self.spec(spec_text("SHOP", f"{cid('SHOP', 1)} Given a code, then it opens",
                                f"{cid('SHOP', 2)} Given a wrong code, then it stays shut"))
        self.write_test(f"def test_a():\n    pass\n# {cid('SHOP', 1)}\ndef test_b(): pass\n")
        self.write_test(f"it('{cid('SHOP', 1)}: opens', () => {{}})\n", "web/src/lockers.spec.ts")
        rc, out, err = self.dev(f, "--tests", self.repo, "--json")
        self.assertEqual(rc, 1, err)
        doc = json.loads(out)["documents"][0]
        self.assertEqual(doc["file"], str(f))
        self.assertEqual(doc["trace"][0], {"criterion": cid("SHOP", 1), "state": "traced", "tests": [
            {"path": "tests/test_lockers.py", "line": 3}, {"path": "web/src/lockers.spec.ts", "line": 1}]})
        self.assertEqual(doc["trace"][1], {"criterion": cid("SHOP", 2), "state": "untraced", "tests": []})
        self.assertEqual(doc["findings"], [f"{cid('SHOP', 2)} has no test that names it"])

    def test_prac_ac_82_only_test_files_count_and_folders_of_dependencies_are_skipped(self):
        f = self.spec(spec_text("SHOP", f"{cid('SHOP', 1)} Given a code, then it opens"))
        (self.repo / "lib").mkdir()
        (self.repo / "lib" / "lockers.py").write_text(f"# {cid('SHOP', 1)}\n")
        self.write_test(f"// {cid('SHOP', 1)}\n", "node_modules/pkg/test/a.test.js")
        self.write_test(f"# {cid('SHOP', 1)}\n", ".venv/tests/test_lockers.py")
        self.assertEqual(self.states(f), {cid("SHOP", 1): "untraced"})
        self.assertEqual(flowdocs.trace_line(self.trace(f)), "SHOP: 0 of 1 criteria traced · 1 untraced")

    def test_prac_ac_82_the_default_test_root_is_the_repository_of_the_current_folder(self):
        f = self.spec(spec_text("SHOP", f"{cid('SHOP', 1)} Given a code, then it opens"))
        self.write_test(f"def test_opens(): pass  # {cid('SHOP', 1)}\n")
        (self.repo / ".git").mkdir()  # git is not run: the folder is found by its .git
        (self.repo / "tests" / "deep").mkdir()
        old = os.getcwd()
        os.chdir(self.repo / "tests" / "deep")
        self.addCleanup(os.chdir, old)
        rc, out, err = self.dev(f)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("1 of 1 criteria traced", out)


class IdFormTests(TraceCase):
    """PRAC-AC-82: the forms a test names a criterion in, and the ids that only look like one."""

    def test_prac_ac_82_an_id_traces_only_its_own_criterion_never_a_longer_number(self):
        f = self.spec(spec_text("SHOP", *(f"{cid('SHOP', n)} Given {n}" for n in ("1", "12", "4", "4b"))))
        self.write_test(f"# {cid('SHOP', 12)}\n# {cid('SHOP', '4b')}\n# X{cid('SHOP', 1)}\n# {cid('SHOP', 1)}0\n")
        self.assertEqual(self.states(f), {cid("SHOP", 1): "untraced", cid("SHOP", 12): "traced",
                                          cid("SHOP", 4): "untraced", cid("SHOP", "4b"): "traced",
                                          cid("XSHOP", 1): "unknown", cid("SHOP", 10): "unknown"})

    def test_prac_ac_82_a_test_name_with_underscores_names_its_criterion(self):
        f = self.spec(spec_text("SHOP", f"{cid('SHOP', 15)} Given a", f"{cid('SHOP', '43b')} Given b",
                                f"{cid('SHOP', 7)} Given c"))
        self.write_test(f"def test_rejects_shop_{A_C.lower()}_15_and_more(): pass\n"
                       f"def test_shop_{A_C.lower()}_43b(): pass\n"
                       f"def test_shop_{A_C.lower()}7_x(): pass\n")  # no underscore before the number: no id
        self.assertEqual(self.states(f), {cid("SHOP", 15): "traced", cid("SHOP", "43b"): "traced",
                                          cid("SHOP", 7): "untraced"})

    def test_prac_ac_82_any_key_and_number_is_found_wherever_the_test_names_it(self):
        """A seeded property: an id written in either form, between any separators, is found exactly."""
        rnd = random.Random(82)
        letters, alnum = "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        for _ in range(300):
            key = rnd.choice(letters) + "".join(rnd.choice(alnum) for _ in range(rnd.randint(1, 11)))
            if key == "TEST":
                continue
            n = str(rnd.randint(1, 999)) + rnd.choice(["", "", "b"])
            want = cid(key, n)
            form = want if rnd.random() < 0.5 else f"{key.lower()}_{A_C.lower()}_{n}"
            text = rnd.choice([" ", "(", "\"", "'", "#", ": ", "\t", "["]) + form + rnd.choice(
                [" ", ")", "\"", "',", ":", "\n", "]", "_x"])
            self.assertEqual([i for i, _ in flowdocs.named_ids(text)], [want], text)

    def test_prac_ac_82_a_key_states_in_front_matter_a_field_or_the_heading(self):
        criterion = f"{cid('SHOP', 1)} Given a code\n- [ ] {cid('PAY', 1)} Given a coin"
        for text in (spec_text("SHOP", criterion).replace("kind: spec\n", "kind: spec\nkey: SHOP\n").replace(
                "- Key: SHOP\n", ""), spec_text("SHOP", criterion),
                spec_text("SHOP", criterion, field=False).replace("## Acceptance criteria", "## Acceptance criteria (key SHOP)")):
            with self.subTest(text=text[:80]):
                r = self.trace(self.spec(text))
                self.assertEqual(r["key"], "SHOP")
                self.assertEqual([e["criterion"] for e in r["trace"]], [cid("SHOP", 1)])

    def test_prac_ac_82_a_spec_without_a_key_or_with_another_specs_key_is_named(self):
        two = self.spec(spec_text("SHOP", f"{cid('SHOP', 1)} a", f"{cid('PAY', 1)} b", field=False))
        r = self.trace(two)
        self.assertIn("Key: state the spec's key in its “- Key:” field (the KEY of KEY-AC-<n>, such as SHOP)",
                      r["findings"])
        self.assertEqual((r["key"], r["trace"]), ("", []))
        self.spec(spec_text("SHOP", f"{cid('SHOP', 3)} c"), "other.md")
        mine = self.spec(spec_text("SHOP", f"{cid('SHOP', 1)} a"))
        self.assertIn("Key: SHOP is also the key of other.md", self.trace(mine)["findings"])
        bad = self.spec(spec_text("shop", f"{cid('SHOP', 1)} a"))
        self.assertIn("Key: “shop” is not a key: 2 to 12 upper-case letters and digits, a letter first",
                      self.trace(bad)["findings"])

    def test_prac_ac_82_without_a_stated_key_the_one_key_of_the_criteria_is_the_key(self):
        f = self.spec(spec_text("SHOP", f"{cid('SHOP', 1)} Given a code", f"{cid('SHOP', 2)} Given a coin", field=False))
        self.write_test(f"# {cid('SHOP', 2)}\n")
        r = self.trace(f)
        self.assertEqual((r["key"], r["findings"]), ("SHOP", [f"{cid('SHOP', 1)} has no test that names it"]))

    def test_prac_ac_82_a_spec_that_cannot_be_read_is_named_and_not_traced(self):
        r = self.trace(self.specs / "gone.md")
        self.assertEqual(r, {"findings": ["cannot be read: No such file or directory"], "warnings": [], "trace": [],
                             "key": ""})

    def test_prac_ac_82_a_spec_whose_criteria_have_no_id_is_named(self):
        f = self.spec(spec_text("SHOP", "Given a code, then it opens"))
        self.assertEqual(self.trace(f)["findings"], ["Acceptance criteria: no criterion has an id SHOP-AC-<n>"])

    def test_prac_ac_82_a_spec_is_traced_only_when_the_tests_are_given(self):
        f = self.spec(spec_text("SHOP", f"{cid('SHOP', 1)} Given a code"))
        self.assertEqual(flowdocs.check(f), [])
        self.assertEqual(flowdocs.check(f, tests=self.repo, specs=self.specs),
                         [f"{cid('SHOP', 1)} has no test that names it"])


class DeferredTests(TraceCase):
    """PRAC-AC-83: a criterion of a later release is deferred, never untraced."""

    def test_prac_ac_83_a_criterion_of_the_second_release_or_later_is_deferred(self):
        f = self.spec(spec_text("SHOP", f"{cid('SHOP', 1)} Given a code (second release)",
                                f"{cid('SHOP', 2)} Given a coin (third release), then it pays",
                                f"{cid('SHOP', 3)} Given a card (first release)",
                                f"{cid('SHOP', 4)} Given a note (second release)"))
        self.write_test(f"# {cid('SHOP', 4)}\n")
        rc, out, err = self.dev(f, "--tests", self.repo)
        self.assertEqual(self.states(f), {cid("SHOP", 1): "deferred", cid("SHOP", 2): "deferred",
                                          cid("SHOP", 3): "untraced", cid("SHOP", 4): "traced"})
        self.assertEqual(rc, 1, out + err)
        self.assertNotIn(f"{cid('SHOP', 1)} has no test", out)
        self.assertIn(f"{cid('SHOP', 3)} has no test that names it", out)
        self.assertIn("SHOP: 1 of 4 criteria traced · 1 untraced · 2 deferred", out)

    def test_prac_ac_83_the_marker_counts_on_the_lines_of_its_criterion_only(self):
        text = (f"---\nkind: spec\n---\n## Acceptance criteria\n\n- Key: SHOP\n\n"
                f"{cid('SHOP', 1)} (R1) Opens\n  Given a code (second release)\n  Then it opens\n\n"
                f"{cid('SHOP', 2)} (R2) Shuts\n  Given nothing\n\nThe rest is in the second release (second release).\n")
        self.assertEqual(self.states(self.spec(text)), {cid("SHOP", 1): "deferred", cid("SHOP", 2): "untraced"})


class TemplateTests(TraceCase):
    """PRAC-AC-84: the spec template and the functional-analysis skill carry the id rule and the "Check it live"
    line, and a spec from `dev plan new --kind spec` has the `key` field the trace reads."""

    def test_prac_ac_84_dev_plan_new_spec_writes_a_key_field_the_trace_reads(self):
        path = plans.new("acme/lockers-trace", "Lockers", kind="spec")
        text = path.read_text()
        self.assertRegex(text, r"(?m)^- Key: _")
        r = flowdocs.report(path, tests=self.repo, specs=path.parent)
        self.assertIn("Key: state the spec's key in its “- Key:” field (the KEY of KEY-AC-<n>, such as SHOP)",
                      r["findings"])
        filled = text.replace(next(ln for ln in text.splitlines() if ln.startswith("- Key: ")), "- Key: SHOP")
        filled = filled.replace("## Metrics", f"- [ ] {cid('SHOP', 1)} Given a code\n\n## Metrics")
        path.write_text(filled)
        self.assertEqual(flowdocs.report(path, tests=self.repo, specs=path.parent)["findings"],
                         [f"{cid('SHOP', 1)} has no test that names it"])

    def test_prac_ac_84_the_template_and_the_skill_state_the_id_rule_and_a_check_it_live_line_per_slice(self):
        template = (ROOT / "templates" / "plans" / "spec.md").read_text()
        skill = (ROOT / "plugin" / "skills" / "functional-analysis" / "SKILL.md").read_text()
        for name, text in (("template", template), ("skill", skill)):
            with self.subTest(name):
                self.assertIn("<KEY>-AC-<n>", text)
                self.assertIn("Check it live", text)
        self.assertRegex(template, r"(?m)^\| Slice \| Criteria \| Check it live \|$")
        self.assertNotRegex(skill, r"(?<![\w-])AC-\d")  # the skill's examples carry a key


if __name__ == "__main__":
    unittest.main()
