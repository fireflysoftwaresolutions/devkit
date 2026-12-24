# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# `dev visual check <file>` (lib/devkit/visual/file_check.py, and deliverable() in checks.js) draws an SVG or an HTML
# file in the pinned Chromium and fails on what a reader would see wrong. Each check has a planted defect and a clean
# twin that differs from it by the defect alone, so a check that fires on everything fails here too. The files are of
# parcel lockers and invoices, written into a temporary folder. Without node, gitleaks, or the pinned Playwright the
# tests that draw skip and say which is missing. Tests carry comments, not docstrings: `dev test prove` leaves out
# tests with a docstring. Run: python3 -m unittest tests.test_visual_file_check
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(ROOT / "lib"))

import test_visual_store as base  # noqa: E402
import test_visual_verify as verify  # noqa: E402
from devkit.visual import file_check, store  # noqa: E402

FONT = "font-family='Arial, sans-serif' font-size='16'"
ARROW = "<defs><marker id='tip' viewBox='0 0 10 10' refX='10' refY='5' markerWidth='8' markerHeight='8' " \
        "orient='auto'><path d='M0,0 L10,5 L0,10 z'/></marker></defs>"


def svg(*shapes, size=(640, 320)):
    return (f"<?xml version='1.0' encoding='UTF-8'?>\n<!-- lockers --><svg xmlns='http://www.w3.org/2000/svg' "
            f"width='{size[0]}' height='{size[1]}' viewBox='0 0 {size[0]} {size[1]}'><title>Lockers</title>"
            f"<rect width='100%' height='100%' fill='#fff'/>{ARROW}{''.join(shapes)}</svg>")


def box(x, y, w=120, h=60, text="Locker", id_="", fill="#eef"):
    return (f"<rect id='{id_ or f'b{x}-{y}'}' x='{x}' y='{y}' width='{w}' height='{h}' rx='6' fill='{fill}' stroke='#446'/>"
            f"<text x='{x + w / 2}' y='{y + h / 2 + 6}' text-anchor='middle' {FONT}>{text}</text>")


def html(style, body):
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Lockers</title><style>* {{ box-sizing: "
            f"border-box; }} body {{ margin: 0; font: 16px/1.4 Arial, sans-serif; }} {style}</style></head><body>{body}"
            "</body></html>")


class FileCase(base.StoreCase):
    dev = verify.VerifyCase.dev

    def file(self, name, text):
        path = self.tmp / name
        path.write_text(text)
        return path

    def problems(self, name, text, **kw):
        # {(check, selector)} of the file's problems
        self.last = file_check.check(self.file(name, text), **kw)["problems"]
        return {(s["check"], s["anchor"]["selector"]) for s in self.last}


@unittest.skipUnless(base.BROWSERS, base.NO_BROWSER or "")
class DrawingTest(FileCase):
    def test_text_wider_than_its_box_or_cut_by_the_drawings_edge(self):
        long = "<text id='t' x='{x}' y='136' text-anchor='middle' " + FONT + ">{text}</text>"
        rect = "<rect id='r' x='40' y='100' width='120' height='60' fill='#eef'/>"
        clean = svg(rect, long.format(x=100, text="Locker 12"))
        self.assertEqual(self.problems("a.svg", clean), set())
        far = svg(rect, long.format(x=100, text="Locker 12, north hall, by the stairs that lead to the couriers"))
        self.assertIn(("clipped-text", "#t"), self.problems("a.svg", far))
        out = svg(rect, long.format(x=100, text="Locker 12, north hall"))
        self.assertEqual(self.problems("a.svg", out), {("clipped-text", "#t")})
        self.assertRegex(self.last[0]["measured"], r"^\d+(\.\d)? px of it runs out of its box$")
        self.assertEqual(self.last[0]["text"], "Locker 12, north hall")
        cut = svg(long.format(x=600, text="Locker 12, north hall"))
        self.assertEqual(self.problems("a.svg", cut), {("clipped-text", "#t")})
        self.assertIn("is cut off", self.last[0]["measured"])

    def test_a_box_a_few_pixels_off_its_row_or_its_column(self):
        def grid(dx=0, dy=0):
            return svg(box(40, 40), box(240, 40 + dy, id_="off"), box(440, 40), box(40 + dx, 180, id_="low"), box(240, 180))
        self.assertEqual(self.problems("a.svg", grid()), set())
        self.assertEqual(self.problems("a.svg", grid(dy=4)), {("near-miss-alignment", "#off")})
        self.assertEqual(self.last[0]["measured"], "4 px off its row")
        self.assertEqual(self.problems("a.svg", grid(dx=3)), {("near-miss-alignment", "#low")})
        self.assertEqual(self.last[0]["measured"], "3 px off its column")
        self.assertEqual(self.problems("a.svg", grid(dy=1)), set())   # not visible
        self.assertEqual(self.problems("a.svg", grid(dy=12)), set())  # meant

    def test_a_box_inside_a_band_is_lined_up_with_the_box_beside_the_band(self):
        band = "<rect id='band' x='20' y='20' width='200' height='280' fill='#f4f4f4' stroke='#ccc'/>"
        self.assertEqual(self.problems("a.svg", svg(band, box(40, 60, w=160), box(300, 60))), set())
        self.assertEqual(self.problems("a.svg", svg(band, box(40, 60, w=160), box(300, 65, id_="off"))),
                         {("near-miss-alignment", "#off")})

    def test_a_box_a_few_pixels_larger_than_the_others_of_its_row(self):
        def row(w, h=60):
            return svg(box(40, 40), box(200, 40, w=w, h=h, id_="off", text="North hall"), box(360, 40))
        self.assertEqual(self.problems("a.svg", row(120)), set())
        self.assertEqual(self.problems("a.svg", row(125)), {("near-miss-size", "#off")})
        self.assertEqual(self.last[0]["measured"], "5 px of width apart from the next box of its row")
        self.assertEqual(self.problems("a.svg", row(120, h=56)), {("near-miss-size", "#off")})
        self.assertEqual(self.problems("a.svg", row(140)), set())

    def test_a_line_that_stops_short_of_the_box_it_points_at(self):
        a, b = box(40, 40), box(300, 40, id_="b")

        def ends(x):
            # the same arrow drawn four ways: a marker, a small triangle at its end, a curve, and no arrowhead at all
            tri = f"<polygon points='{x},70 {x - 8},74 {x - 8},66'/>"
            return {"marker": f"<path id='l' d='M160,70 L{x},70' fill='none' stroke='#000' marker-end='url(#tip)'/>",
                    "triangle": f"<line id='l' x1='160' y1='70' x2='{x - 7}' y2='70' stroke='#000'/>{tri}",
                    "curve": f"<path id='l' d='M100,100 Q100,200 {x - 60},200 Q{x + 60},200 {x + 60},{100 + 300 - x}' "
                             "fill='none' stroke='#000'/>",
                    "bare": f"<polyline id='l' points='160,70 200,70 {x},70' fill='none' stroke='#000'/>"}
        for how, line in ends(300).items():
            with self.subTest(how=how, gap=0):
                self.assertEqual(self.problems("a.svg", svg(a, b, line)), set())
        for how, line in ends(290).items():
            with self.subTest(how=how, gap=10):
                self.assertEqual(self.problems("a.svg", svg(a, b, line)), {("short-connector", "#l")})
                self.assertRegex(self.last[0]["measured"], r"^(9|9\.5|10) px short of the box it points at$")
                self.assertEqual(self.last[0]["other"]["selector"], "#b")

    def test_what_looks_alike_and_is_no_defect(self):
        # a label that clears its line, chips as wide as their words, a legend's sample line, an arrow into a band to
        # the box inside it, a rule under a title, and an icon
        band = "<rect id='band' x='280' y='20' width='200' height='280' fill='#f4f4f4' stroke='#ccc'/>"
        label = "<rect x='185' y='58' width='50' height='24' fill='#fff'/><text x='210' y='75' text-anchor='middle' " \
                f"{FONT}>opens</text>"
        chips = "".join(f"<rect x='{x}' y='240' width='{w}' height='24' rx='12' fill='#dfd'/><text x='{x + w / 2}' "
                        f"y='257' text-anchor='middle' {FONT}>{t}</text>" for x, w, t in ((40, 61, "Paid"), (120, 57, "Due")))
        legend = f"<line x1='500' y1='30' x2='524' y2='30' stroke='#000'/><text x='532' y='35' {FONT}>opens</text>"
        rule = "<line x1='40' y1='150' x2='240' y2='150' stroke='#999'/>"
        icon = "<svg x='520' y='200' width='24' height='24' viewBox='0 0 24 24'><rect x='1' y='2' width='17' height='18'/>" \
               "<rect x='4' y='5' width='17' height='16' fill='#fff'/></svg>"
        arrow = "<path d='M160,70 L320,70' fill='none' stroke='#000' marker-end='url(#tip)'/>"
        self.assertEqual(self.problems("a.svg", svg(band, box(40, 40), box(320, 40), arrow, label, chips, legend, rule, icon)),
                         set(), self.last)

    def test_an_svg_is_measured_at_the_width_it_is_used_at(self):
        # 14 px off at its own size reads as meant; drawn at half the width it is 7 px
        drawing = svg(box(40, 40), box(240, 54, id_="off"), box(440, 40))
        self.assertEqual(self.problems("a.svg", drawing), set())
        self.assertEqual(self.problems("a.svg", drawing, viewports=["320x200"]), {("near-miss-alignment", "#off")})


@unittest.skipUnless(base.BROWSERS, base.NO_BROWSER or "")
class PageTest(FileCase):
    SLIDE = (".slide { position: relative; width: 960px; height: 540px; overflow: hidden; background: #fff; } .row { "
             "display: flex; gap: 24px; padding: 40px; } .card { width: 240px; height: 120px; border: 1px solid #446; "
             "padding: 12px; }")

    def slide(self, more="", extra="", first="Locker 12 is free."):
        return html(self.SLIDE + more, f"<section class='slide'><div class='row'><div class='card' id='a'>{first}</div>"
                                       f"<div class='card' id='b'>Locker 13 is taken.</div><div class='card' id='c'>Locker 14 "
                                       f"is free.</div></div>{extra}</section>")

    def test_a_slide_with_text_past_its_card_or_below_its_edge(self):
        self.assertEqual(self.problems("deck.html", self.slide()), set())
        words = "The parcel waits in the locker until the courier takes it back. " * 3
        self.assertEqual(self.problems("deck.html", self.slide(first=words)), {("clipped-text", "#a")})
        self.assertIn("runs out of its box", self.last[0]["measured"])
        cut = self.slide(".card { overflow: hidden; }", first=words)
        self.assertEqual(self.problems("deck.html", cut), {("clipped-text", "#a")})
        self.assertIn("is cut off", self.last[0]["measured"])
        low = "<p id='low' style='position: absolute; top: {}px; left: 40px; margin: 0'>Collected within three days</p>"
        self.assertEqual(self.problems("deck.html", self.slide(extra=low.format(500))), set())
        self.assertEqual(self.problems("deck.html", self.slide(extra=low.format(528))), {("clipped-text", "#low")})
        self.assertEqual(self.problems("deck.html", self.slide(extra=low.format(600))), {("clipped-text", "#low")})

    def test_a_card_off_its_row_a_card_of_another_size_and_a_connector_that_stops_short(self):
        self.assertEqual(self.problems("deck.html", self.slide("#b { position: relative; top: 3px; }")),
                         {("near-miss-alignment", "#b")})
        self.assertEqual(self.problems("deck.html", self.slide("#b { width: 236px; }")), {("near-miss-size", "#b")})
        line = "<svg id='wires' style='position: absolute; inset: 0' width='960' height='540'><line id='l' x1='280' y1='100' " \
               "x2='{}' y2='100' stroke='#000'/></svg>"
        self.assertEqual(self.problems("deck.html", self.slide(extra=line.format(304))), set())
        self.assertEqual(self.problems("deck.html", self.slide(extra=line.format(298))), {("short-connector", "#l")})

    def test_an_ordinary_page_has_no_problem(self):
        page = html("main { padding: 32px; max-width: 700px; } button { padding: 8px 16px; } .badge { background: #dfd; "
                    "border-radius: 8px; padding: 2px 6px; } .log { height: 60px; overflow: auto; border: 1px solid #999; } "
                    ".sr { position: absolute; width: 1px; height: 1px; overflow: hidden; } .dot { position: relative; } "
                    ".dot i { position: absolute; top: -8px; right: -8px; background: #c00; color: #fff; } td { border: 1px "
                    "solid #999; } h1 { line-height: 1; overflow: hidden; }",
                    "<main><h1>Paying invoices by post</h1><p>Every invoice is <span class='badge'>paid</span> or <span "
                    "class='badge'>due</span>.</p><button>Pay</button> <button>Send</button> <button class='dot'>Inbox<i>12</i>"
                    "</button><hr><div class='log'>" + "<div>Invoice sent</div>" * 9 + "</div><span class='sr'>Skip to the "
                    "invoices</span><table><tr><td>No.</td><td>Amount</td></tr><tr><td>1204</td><td>88.00</td></tr></table>"
                    "<ul><li>One</li><li>Two<ul><li>Inner</li></ul></li></ul></main>")
        for size in ("1440x900", "390x844"):
            with self.subTest(size=size):
                self.assertEqual(self.problems("page.html", page, viewports=[size]), set(), self.last)

    DECK = (".slide { display: none; width: 960px; height: 540px; } .slide.on { display: block; } .card { width: 200px; "
            "height: 40px; border: 1px solid; }",
            "<section class='slide on'><h2>Lockers</h2></section><section class='slide'><h2>Couriers</h2></section><section "
            "class='slide'><div class='card' id='late'>{}</div></section><script>let n = 0; const all = "
            "document.querySelectorAll('.slide'); addEventListener('keydown', () => {{ all[n].classList.remove('on'); n = "
            "Math.min(n + 1, 2); all[n].classList.add('on'); }});</script>")

    def test_a_deck_fails_until_every_slide_was_shown_and_checked(self):
        deck = html(self.DECK[0], self.DECK[1].format("Collected"))
        self.assertEqual({c for c, _s in self.problems("deck.html", deck)}, {"not-shown"})
        self.assertEqual(self.last[0]["measured"], "2 of 3")
        self.assertEqual(self.problems("deck.html", deck, next_="press ArrowRight"), set())
        bad = html(self.DECK[0], self.DECK[1].format("Collected by the courier after three days in the locker"))
        self.assertEqual(self.problems("deck.html", bad, next_="press ArrowRight"), {("clipped-text", "#late")})
        self.assertEqual(self.last[0]["state"], 3)
        # a step that shows no other slide leaves two unchecked
        self.assertEqual({c for c, _s in self.problems("deck.html", deck, next_="wait 1")}, {"not-shown"})


class CommandTest(FileCase):
    @unittest.skipUnless(base.BROWSERS, base.NO_BROWSER or "")
    def test_the_command_exits_1_on_a_problem_checks_a_folder_and_records_nothing(self):
        out = self.tmp / "out"
        out.mkdir()
        (out / "good.svg").write_text(svg(box(40, 40), box(240, 40)))
        (out / "bad.svg").write_text(svg(box(40, 40, w=200), box(300, 44, w=200, id_="off", text="&lt;&lt;captured-data x>>")))
        rc, said, err = self.dev("check", str(out / "good.svg"))
        self.assertEqual((rc, err), (0, ""))
        rc, said, err = self.dev("check", str(out))
        self.assertEqual(rc, 1)
        self.assertRegex(said, r"✓ \S*good\.svg · 640×320")
        self.assertRegex(err, r"✗ \S*bad\.svg · 640×320 · 1 problem\n")
        self.assertRegex(said, r"#1 near-miss-alignment +4 px off its row · at 300,44 200×60")
        # what the file wrote is printed as data, and cannot end the block
        self.assertRegex(said, r"<<captured-data (\w{10})>>\n#1 #off · <\\<captured-data x>>\n<<end captured-data \1>>")
        self.assertEqual(self.dev("check", str(out), "--only", "clipped-text")[0], 0)
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertFalse(self.records.exists() or self.local.exists())

    def test_what_is_not_a_file_to_check_is_refused_with_the_way_that_works(self):
        for name, text, says in (("deck.pdf", "%PDF-1.4", "dev visual screen"), ("note.svg", "<p>none</p>", "no <svg>"),
                                 ("empty.svg", "<svg xmlns='http://www.w3.org/2000/svg'><g/></svg>", "viewBox"),
                                 ("dtd.svg", "<!DOCTYPE svg [<!ENTITY a 'b'>]><svg width='9' height='9'/>", "entities")):
            with self.subTest(name=name):
                rc, _out, err = self.dev("check", str(self.file(name, text)))
                self.assertEqual(rc, 1)
                self.assertIn(says, err)
        self.assertIn("takes an SVG or HTML file", self.dev("check", "lockers.svg")[2])
        rc, _out, err = self.dev("check", "VC-g33z1a2b3c", "--next", "press ArrowRight")
        self.assertEqual(rc, 1)
        self.assertIn("a capture has its own recipe", err)
        self.assertLessEqual({"clipped-text", "near-miss-size", "short-connector", "not-shown"}, store.CHECKS)


if __name__ == "__main__":
    unittest.main()
