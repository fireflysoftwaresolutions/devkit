# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# The banner (lib/devkit/ui.py) on a terminal whose theme devkit cannot tell: macOS Terminal sets no COLORFGBG, so
# the banner must read on a light and on a dark background alike. The tests force colors (24-bit, or 256 as in macOS
# Terminal) and clear the theme variables; they never read or write the terminal. Run: python3 -m unittest tests.test_ui
import io
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import ui  # noqa: E402

WHITE, BLACK = (255, 255, 255), (0, 0, 0)
CUBE = (0, 95, 135, 175, 215, 255)  # the xterm 256-color cube's levels


def contrast(a, b) -> float:
    # WCAG 2 contrast ratio of two sRGB colors
    def lum(rgb):
        lin = [c / 255 / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def xterm(n: int):
    # The RGB of a 256-color index (the cube and the gray ramp); "palette" for 0-15, which the terminal's theme decides
    if n < 16:
        return "palette"
    if n >= 232:
        return (8 + 10 * (n - 232),) * 3
    n -= 16
    return CUBE[n // 36], CUBE[n // 6 % 6], CUBE[n % 6]


def inks(text: str) -> list:
    # (ink, run) for each visible run of text, with the foreground in force: an (r, g, b) for a 24-bit or 256-color one,
    # "palette" for one of the 16 colors the terminal's theme decides (30-37, 90-97), None for its own text color
    parts = re.split(r"\x1b\[([0-9;]*)m", text)
    ink, runs = None, [(None, parts[0])]
    for params, run in zip(parts[1::2], parts[2::2]):
        codes = [int(c or 0) for c in params.split(";")]
        while codes:
            code = codes.pop(0)
            if code in (38, 48):  # 5;n or 2;r;g;b, for the foreground (38) or the background (48)
                color = xterm(codes.pop(0)) if codes.pop(0) == 5 else tuple(codes.pop(0) for _ in range(3))
                ink = color if code == 38 else ink
            elif code in (0, 39):
                ink = None
            elif 30 <= code <= 37 or 90 <= code <= 97:
                ink = "palette"
        runs.append((ink, run))
    return [(ink, run) for ink, run in runs if run.strip()]


class _Tty(io.StringIO):
    def isatty(self):
        return True


class BannerThemeTests(unittest.TestCase):
    def banner(self, cols=100, truecolor=True, **env):
        # The banner in color (24-bit, or 256 colors) on a terminal, `cols` wide, with only these theme variables set.
        # Below 64 columns it is the one-line mark, which also starts every setup wizard screen.
        base = {k: v for k, v in os.environ.items() if k not in ("DEVKIT_THEME", "COLORFGBG", "DEVKIT_PLAIN")}
        with mock.patch.dict(os.environ, {**base, "TERM": "xterm-256color", **env}, clear=True), \
                mock.patch.object(ui, "TRUECOLOR", truecolor), mock.patch.object(ui, "COLOR", True), \
                mock.patch.object(ui, "UTF8", True), mock.patch.object(ui, "width", return_value=cols), \
                mock.patch("sys.stdout", _Tty()):
            return ui.banner("setup")

    def test_an_unknown_theme_keeps_every_banner_color_readable_on_white_and_black(self):
        self.assertIn(ui.WORDMARK[2], ui.ANSI_RE.sub("", self.banner()))
        for truecolor in (True, False):
            for cols in (100, 40):
                with self.subTest(truecolor=truecolor, cols=cols):
                    runs = inks(self.banner(cols, truecolor))
                    self.assertTrue([ink for ink, run in runs if ink], "the spark keeps its amber")
                    for ink, run in runs:
                        self.assertNotEqual(ink, "palette", f"{run.strip()!r} takes a color of the terminal's palette")
                        for bg in (WHITE, BLACK) if ink else ():
                            floor = 4.5 if re.search(r"\w", run) else 3
                            self.assertGreaterEqual(round(contrast(ink, bg), 2), floor, f"{run.strip()!r} {ink} on {bg}")

    def test_a_light_theme_keeps_the_spark_the_letters_and_the_meta_readable_on_white(self):
        # COLORFGBG 0;15: black on white. Text needs 4.5:1, a mark (the dot, the ✦) 3:1.
        for truecolor in (True, False):
            for cols in (100, 40):
                with self.subTest(truecolor=truecolor, cols=cols):
                    runs = inks(self.banner(cols, truecolor, COLORFGBG="0;15"))
                    self.assertTrue([ink for ink, run in runs if ink and run.strip() in ("▀▀", "✦")],
                                    "the spark keeps a color")
                    for ink, run in runs:
                        self.assertNotEqual(ink, "palette", f"{run.strip()!r} takes a color of the terminal's palette")
                        if ink:
                            floor = 4.5 if re.search(r"\w", run) else 3
                            self.assertGreaterEqual(round(contrast(ink, WHITE), 2), floor, f"{run.strip()!r} on white")

    def test_a_dark_theme_keeps_the_amber_spark_in_both_forms(self):
        # The spark is the brand's amber on a dark terminal: #FFB34A in truecolor, 215 with 256 colors.
        for truecolor, code in ((True, "1;38;2;255;179;74"), (False, "1;38;5;215")):
            with self.subTest(truecolor=truecolor):
                self.assertIn(f"\x1b[{code}m✦\x1b[0m", self.banner(40, truecolor, COLORFGBG="15;0"))
                self.assertIn(f"\x1b[{code}m▀▀\x1b[0m", self.banner(100, truecolor, COLORFGBG="15;0"))


if __name__ == "__main__":
    unittest.main()
