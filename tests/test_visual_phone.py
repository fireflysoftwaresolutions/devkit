# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# What a capture shows as a person has it in hand (lib/devkit/visual/capture.cjs and checks.js): a phone's width is a
# touch screen, a control's size is the area that takes the tap, and a bar that sticks to the window covers nothing in
# a full-page picture. Each test captures a page of its own through the store in the pinned Chromium
# (test_visual_store's StoreCase); without node, gitleaks, or the pinned Playwright the tests skip and say which is
# missing. Tests carry comments, not docstrings: `dev test prove` leaves out tests with a docstring.
# Run: python3 -m unittest tests.test_visual_phone
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(ROOT / "lib"))

from devkit.visual import store  # noqa: E402
import test_visual_store as base  # noqa: E402

P = base.P


def page(style, body):
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Lockers</title><style>body {{ margin: 0; '
            f"font: 16px Arial, sans-serif; }} {style}</style></head><body>{body}</body></html>")


@unittest.skipUnless(base.BROWSERS, base.NO_BROWSER or "")
class PhoneCase(base.StoreCase):
    def take(self, style, body, viewport="390x844", steps=()):
        self.page.write_text(page(style, body))
        store.start(P, "screen", "Is the locker list usable?", viewports=[viewport])
        return store.capture(P, self.url, steps=steps)[0]

    def fired(self, capture, check):
        return {s["anchor"]["selector"]: s for s in capture["checks"]["signals"] if s["check"] == check}

    def box(self, capture, selector):
        return next(e["box"] for e in self.description(capture)["elements"] if e["selector"] == selector)


class TouchScreenTest(PhoneCase):
    STYLE = ("button { width: 60px; height: 30px; } #revoke { display: none; }"
             "@media (hover: none) and (pointer: coarse) { button { height: 48px; } #revoke { display: block; } }")
    BODY = '<h1>Keys</h1><button id="open">Open</button><button id="revoke">Revoke</button>'

    def test_a_phones_width_applies_the_rules_for_touch_and_a_desktops_does_not(self):
        phone = self.take(self.STYLE, self.BODY)
        self.assertEqual((self.box(phone, "#open")[3], self.box(phone, "#revoke")[3]), (48, 48))
        self.assertIs(phone["env"]["touch"], True)
        desktop = store.capture(P, self.url, viewports=["1440x900"], check=False)[0]
        self.assertEqual(self.box(desktop, "#open")[3], 30)
        self.assertNotIn("#revoke", [e["selector"] for e in self.description(desktop)["elements"]])
        self.assertIs(desktop["env"]["touch"], False)

    def test_a_page_wider_than_the_phone_is_still_captured_at_the_phones_width(self):
        c = self.take("#wide { width: 700px; height: 20px; background: #ddd; }", "<h1>Keys</h1><div id='wide'>Row</div>")
        self.assertEqual([s["measured"] for s in self.fired(c, "page-overflow").values()], ["700 px"])


class HitAreaTest(PhoneCase):
    # three cards down a page longer than the window, each with a 20 px high link
    STYLE = (".card { position: relative; margin: 16px; height: 300px; background: #eee; } .card a { display: "
             "inline-block; height: 20px; margin: 100px 0 0 40px; } #stretched::after, #blocked::after { content: ''; "
             "position: absolute; inset: 0; } #padded::after { content: ''; position: absolute; left: 40px; top: 95px; "
             "width: 60px; height: 30px; } .cover { position: absolute; left: 0; right: 0; top: 122px; height: 178px; "
             "z-index: 1; background: #ccc; }")
    BODY = "<h1>Lockers</h1>" + "".join(f'<div class="card"><a id="{i}" href="#{i}">Locker</a>{more}</div>' for i, more in (
        ("plain", ""), ("stretched", ""), ("padded", "")))

    def test_a_link_stretched_over_its_card_is_as_large_as_what_takes_the_tap(self):
        small = self.fired(self.take(self.STYLE, self.BODY, steps=["scroll 40"]), "tap-target")
        self.assertEqual(set(small), {"#plain", "#padded"})
        self.assertRegex(small["#plain"]["measured"], r"^\d+×20 px$")
        self.assertRegex(small["#padded"]["measured"], r"^\d+×20 px, \d+×3[01] px takes the tap$")

    def test_a_stretched_link_under_another_layer_is_measured_by_what_is_left_of_it(self):
        style = self.STYLE + ".top { top: 0; height: 98px; }"
        body = '<h1>Lockers</h1><div class="card"><a id="blocked" href="#b">Locker</a><div class="cover">Map</div>' \
               '<div class="cover top">Photo</div></div>'
        small = self.fired(self.take(style, body), "tap-target")
        self.assertRegex(small["#blocked"]["measured"], r"^\d+×20 px, \d+×2\d px takes the tap$")


class StickyBarTest(PhoneCase):
    # a 60 px bar over a long list whose rows have 30 px buttons 6 px apart; the steps scroll the page to 1,020 px,
    # where the bar covers some of them
    ROWS = "".join(f'<div class="row"><button id="b{i}">Open {i}</button></div>' for i in range(90))
    STYLE = (".bar { height: 60px; background: #234; color: #fff; z-index: 5; } .row { height: 36px; } "
             "button { width: 200px; height: 30px; } #menu { height: 60px; }")

    def blamed(self, capture):
        return [(s["check"], s.get("axe_rule"), s["anchor"]["selector"]) for s in capture["checks"]["signals"]
                if s.get("axe_rule") == "target-size" or s["check"] in ("overlap", "offscreen")]

    def test_a_sticky_bar_goes_back_to_its_place_in_a_picture_taken_after_a_scroll(self):
        body = f'<header id="bar" class="bar"><button id="menu">Menu</button></header><main>{self.ROWS}</main>'
        c = self.take(self.STYLE + "#bar { position: sticky; top: 0; }", body, steps=["scroll 1020"])
        # where the bar stood, its button covered the rows' buttons
        self.assertEqual(self.blamed(c), [])
        self.assertEqual(self.box(c, "#bar"), [0, 0, 390, 60])
        self.assertEqual(self.box(c, "#b28")[1], 1068)  # nothing else on the page moved

    def test_a_fixed_bar_goes_to_the_top_of_the_page_and_an_open_dialog_stays_where_it_opened(self):
        body = f'<header id="bar" class="bar"><button id="menu">Menu</button></header><main>{self.ROWS}</main>'
        fixed = "#bar { position: fixed; top: 0; left: 0; right: 0; } main { padding-top: 60px; }"
        c = self.take(self.STYLE + fixed, body, steps=["scroll 1020"])
        self.assertEqual((self.blamed(c), self.box(c, "#bar")), ([], [0, 0, 390, 60]))
        ask = '<div id="veil"></div><div id="ask" role="dialog" aria-label="Open the locker"><p>Open it?</p></div>'
        over = "#veil { position: fixed; inset: 0; background: rgb(0 0 0 / 40%); } #ask { position: fixed; top: 200px; " \
               "left: 45px; width: 300px; height: 200px; background: #fff; }"
        c = self.take(self.STYLE + over, body + ask, steps=["scroll 1020"])
        self.assertEqual(self.box(c, "#ask"), [45, 1220, 300, 200])

    def test_a_table_header_stuck_in_its_own_scroll_box_stays(self):
        body = f'<h1>Lockers</h1><div id="box"><div id="head">Locker</div>{self.ROWS}</div>'
        style = self.STYLE + "#box { height: 300px; overflow: auto; } #head { position: sticky; top: 0; height: 30px; }"
        c = self.take(style, body, steps=["scroll #b20"])
        self.assertGreaterEqual(self.box(c, "#head")[1], self.box(c, "#box")[1])


if __name__ == "__main__":
    unittest.main()
