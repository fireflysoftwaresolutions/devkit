# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev flow check`: what the documents of the staged flow lack. Run: python3 -m unittest tests.test_flow_docs"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import flowdocs, plans  # noqa: E402

ARCHITECTURE = """- Style: {style}
- State: proposed

## Forces

| Force | Number | Source |
| --- | --- | --- |
| Parcels at peak | 40 a minute | measured, 2026-11-20 |

## Options

| Option | For | Against | Cost to run | Cost to undo |
| --- | --- | --- | --- | --- |
| One application | simple | one release for all | 60 a month | nothing |
| Two services | separate scaling | two deployments | 190 a month | weeks |

## Why this style

| Reason | Measured |
| --- | --- |
{reasons}

## Boundaries and contracts

Orders and lockers, one schema each; an import check in CI.

## Threats

| Entry point | What can go wrong | What stops it |
| --- | --- | --- |
| The pickup code | guessing | five tries |

## What each part can never do

- Lockers never read a customer's address.

## Signs that would justify a split

| Sign | Threshold | What is split first |
| --- | --- | --- |
| Peak | 2,000 a minute | lockers |

## Left out on purpose

- A second region.

## Proven, read, assumed

| Claim | Label | Evidence |
| --- | --- | --- |
| The lock answers in 200 ms | proven | a run on 2026-11-20 |
"""


class DocTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def check(self, kind, body, run=None):
        f = self.dir / f"{kind}.md"
        f.write_text(f"---\nid: P-1\nkind: {kind}\n---\n# Parcel lockers\n\n{body}\n\n## Changelog\n\n- v1 · open\n")
        return flowdocs.check(f, run)

    def architecture(self, style="modular monolith", reasons="| One team | 4 people |", old="", new="", run=None):
        return self.check("architecture", ARCHITECTURE.format(style=style, reasons=reasons).replace(old, new), run)

    def test_a_blank_template_of_each_kind_is_never_complete(self):
        for kind in [k for k in flowdocs.KINDS if k != "map"]:  # dev flow map writes that one
            self.assertNotEqual(self.check(kind, plans.template(kind, "Parcel lockers")), [], kind)

    def test_a_complete_architecture_has_nothing_to_settle(self):
        self.assertEqual(self.architecture(), [])

    def test_an_architecture_names_each_part_it_lacks(self):
        for old, new, want in (("40 a minute", "many", "“Parcels at peak” has no number"),
                               ("| Two services | separate scaling | two deployments | 190 a month | weeks |\n", "",
                                "at least two"),
                               ("| 60 a month | nothing |", "| 60 a month | |", "“One application” has no cost to undo"),
                               ("2,000 a minute", "a lot", "none with a number"),
                               ("- A second region.", "- _…_", "Left out on purpose: empty"),
                               ("Orders and lockers, one schema each; an import check in CI.", "",
                                "Boundaries and contracts: empty"),
                               ("- Style: modular monolith", "- Style: cloud native", "not “cloud native”")):
            self.assertIn(want, " ".join(self.architecture(old=old, new=new)), old)

    def test_microservices_for_one_team_are_challenged_with_the_reason(self):
        found = self.architecture("microservices", "| It scales | |\n| It is modern | everyone does it |")
        self.assertEqual(len(found), 1)
        self.assertIn("two reasons with a measurement, and 0 have one", found[0])
        self.assertIn("modular monolith costs less", found[0])

    def test_microservices_with_two_measured_reasons_pass(self):
        self.assertEqual(self.architecture("microservices", "| Teams that release alone | 5 teams, 30 releases a week |\n"
                                           "| Load | locks 900 a second, orders 2 |"), [])

    def test_nothing_is_called_final_while_a_stage_is_open(self):
        run = {"size": "product", "plan": []}
        found = self.architecture(old="State: proposed", new="State: final", run=run)
        self.assertEqual(found, ["State: it says final, and the Frame stage is open"])
        self.assertEqual(self.architecture(old="State: proposed", new="State: final"), [])
        self.assertEqual(self.check("spec", "- State: aligned", run),
                         ["State: it says aligned, and the Frame stage is open"])

    def test_the_trace_covers_every_rule_with_a_part_or_a_reason(self):
        (self.dir / "spec.md").write_text("| ID | Requirement |\n| --- | --- |\n| R1 | opens |\n| R2 | logs |\n| R3 | bills |\n")
        trace = ("- Spec: spec.md\n\n## Trace\n\n| Rule | Module | Contract | Screen | Test |\n| --- | --- | --- | --- | --- |\n"
                 "| R1 | lockers | POST /open | pickup | AC-1, unit |\n| R2 | audit | none: internal | none | AC-2 |\n"
                 "| R9 | x | x | x | x |\n")
        self.assertEqual(self.check("alignment", trace), [
            "R3 of the spec is not in the trace", "R9 is in the trace and not in the spec",
            "R2 has no screen, and no reason"])

    def test_a_decision_of_the_developer_carries_their_words_and_an_automatic_one_its_reason(self):
        body = ("## Decided by the developer\n\n| Id | Decision | Their words |\n| --- | --- | --- |\n"
                "| U1 | No pilot | \"todos a la vez\" |\n| U2 | Blue | they like it |\n\n## Taken automatically\n\n"
                "| Id | Decision | Class | Reason |\n| --- | --- | --- | --- |\n| A1 | Postgres | take | |\n")
        self.assertEqual(self.check("decisions", body), ["U2 has no words of the developer beside it", "A1 has no reason"])

    def test_a_gate_question_without_an_answer_is_named(self):
        body = ("| Id | Question or finding | Where | Settled by |\n| --- | --- | --- | --- |\n"
                "| Q1 | Who refunds? | API | the clerk (U4) |\n| Q2 | What if the lock is offline? | Lockers | open |\n")
        self.assertEqual(self.check("gate", body), ["Q2 is open: What if the lock is offline?"])

    def test_open_is_open_in_every_way_people_write_it(self):
        head = "| Id | Where | Difference | Settled by |\n| --- | --- | --- | --- |\n"
        for cell in ("abierto", "Pendiente", "open: ask Ana", "OPEN", "por decidir", "", "?", "sin resolver"):
            self.assertEqual(len(self.check("differences", head + f"|X1|a|b|{cell}|")), 1, repr(cell))
        for cell in ("**open**", "still open", "aún abierto", "_pendiente_", "TODO: ask", "open, waits for D7",
                     "open: see Q2", "pending U3's answer", "TODO (Ana)", "not decided", "no decidido",
                     "open until A4 lands"):
            self.assertEqual(len(self.check("differences", head + f"|X1|a|b|{cell}|")), 1, repr(cell))
        for cell in ("the API's name (A4)", "openid names win", "no: both stay, A5", "Open API wins (A3)", "note 3 of A4", "not used: A5",
                     "todo el flujo usa el nombre del API"):
            self.assertEqual(self.check("differences", head + f"| X1 | a | b | {cell} |"), [], cell)

    def test_a_heading_with_a_note_behind_it_is_the_same_heading(self):
        body = "## Decided by the developer (this week)\n\n## Taken automatically (…)\n\n| Id | D | C | R |\n" \
               "| --- | --- | --- | --- |\n| A1 | x | take | |\n"
        self.assertEqual(self.check("decisions", body), ["A1 has no reason"])

    def test_a_byte_order_mark_and_quotes_do_not_hide_a_document(self):
        f = self.dir / "d.md"
        f.write_text("\ufeff---\nkind: \"differences\"\n---\n| Id | W | D | Settled by |\n| --- | --- | --- | --- |\n"
                     "| X1 | a | b | open |\n")
        self.assertEqual(flowdocs.check(f), ["X1 is open: a"])

    def test_a_translated_heading_is_named_instead_of_skipped(self):
        body = "## Decidido por el cliente\n\n| Id | D | W |\n| --- | --- | --- |\n| U1 | x | |\n"
        self.assertIn("“Decided by the developer” is missing", " ".join(self.check("decisions", body)))
        self.assertIn("“What the code cannot say” is missing", " ".join(self.check("map", "## Lo que no dice\n")))

    def test_a_document_of_another_kind_is_left_alone(self):
        self.assertEqual(self.check("spec", "| Q2 | x | open |"), [])


if __name__ == "__main__":
    unittest.main()
