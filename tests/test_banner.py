# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The banner and the wordmark (lib/devkit/ui.py) in each of their forms: the 4-row wordmark at 64 columns and wider,
the one-line mark below, the plain text without a terminal, with TERM=dumb, without UTF-8 or with DEVKIT_PLAIN=1. Each
form is checked as text (golden) and by the color each run of text gets, per terminal depth and theme. The tests force
the terminal's facts (ui.COLOR, ui.TRUECOLOR, ui.UTF8, the width, TERM and the theme variables); they never read or
write the real terminal. Run: python3 -m unittest tests.test_banner"""
import contextlib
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

from devkit import core, ui  # noqa: E402

V = core.VERSION
ROWS = ["    ██                  ██      ▀▀   ▄▄",
        "▄█▀▀██  ▄█▀▀█▄  ██  ██  ██ ▄█▀  ██  ▀██▀▀",
        "██  ██  ██▀▀▀▀  ▀█  █▀  ██▀█▄   ██   ██",
        "▀█▄▄██  ▀█▄▄▄▄   ▀██▀   ██  ██  ██   ▀█▄▄"]
FULL = ["", *("  " + r for r in ROWS), "", "  Every repo in its place. Every agent on the same page.",
        f"  devkit {V} · setup"]
COMPACT = [f"  ✦ devkit  {V} · setup", "  Every repo in its place. Every agent on the same page."]
PLAIN = [f"  devkit {V} · setup", "  Every repo in its place. Every agent on the same page."]

AMBER, AMBER_DEEP = "38;2;255;179;74", "38;2;163;95;0"
PAPER, CHARCOAL = "38;2;243;241;235", "38;2;16;17;15"
STONE, STONE_DEEP = "38;2;191;184;171", "38;2;98;100;91"


class _Out(io.StringIO):
    """A stdout that is a terminal or not."""

    def __init__(self, tty):
        super().__init__()
        self.tty = tty

    def isatty(self):
        return self.tty


@contextlib.contextmanager
def terminal(cols=80, color=True, truecolor=True, tty=True, utf8=True, term="xterm-256color", **env):
    """The terminal's facts as ui reads them: colors, depth, UTF-8, width, a TTY on stdout, TERM and the theme."""
    base = {k: v for k, v in os.environ.items() if k not in ("DEVKIT_THEME", "COLORFGBG", "DEVKIT_PLAIN", "TERM")}
    with mock.patch.dict(os.environ, dict(base, TERM=term, **env), clear=True), \
            mock.patch.object(ui, "COLOR", color), mock.patch.object(ui, "TRUECOLOR", truecolor and color), \
            mock.patch.object(ui, "UTF8", utf8), mock.patch.object(ui, "width", return_value=cols), \
            mock.patch("sys.stdout", _Out(tty)):
        yield


def render(cols=80, **facts):
    """ui.banner("setup") as the terminal would get it -> its lines, escapes kept."""
    with terminal(cols, **facts):
        return ui.banner("setup").rstrip("\n").split("\n")


def text(lines) -> list:
    return [ui.ANSI_RE.sub("", ln) for ln in lines]


def runs(lines) -> dict:
    """{visible text of a run: its SGR parameters} for every colored run ("" for the terminal's own text color)."""
    out = {}
    for ln in lines:
        for params, run in re.findall(r"\x1b\[([0-9;]*)m([^\x1b]*)", ln):
            if run.strip() and params != "0":
                out[run.strip()] = params
    return out


class BannerTextTests(unittest.TestCase):
    """The words and the art, whatever the colors."""

    def test_at_80_columns_the_full_form_is_8_lines_with_no_copyright_and_nothing_past_column_79(self):
        lines = render(80)
        self.assertEqual(text(lines), FULL)
        self.assertLessEqual(max(ui.visible_len(ln) for ln in lines), 79)
        self.assertNotIn("©", "\n".join(lines))
        self.assertNotIn("License", "\n".join(lines))

    def test_below_64_columns_it_is_the_one_line_mark_and_the_tagline(self):
        for cols in (63, 40):
            with self.subTest(cols=cols):
                self.assertEqual(text(render(cols)), COMPACT)
        self.assertEqual(text(render(64)), FULL)

    def test_without_a_terminal_with_term_dumb_or_devkit_plain_no_block_art_prints(self):
        for case, kw in (("no terminal", {"tty": False}), ("TERM=dumb", {"term": "dumb"}),
                         ("DEVKIT_PLAIN=1", {"DEVKIT_PLAIN": "1"})):
            with self.subTest(case=case):
                lines = render(100, **kw)
                self.assertEqual(text(lines), PLAIN)
                self.assertFalse(re.search("[▀▄█✦]", "\n".join(lines)))

    def test_without_utf8_the_plain_form_uses_ascii_only(self):
        lines = render(100, utf8=False)
        self.assertEqual(text(lines), [f"  devkit {V} - setup", PLAIN[1]])
        self.assertTrue(all(ord(c) < 128 for c in "".join(lines)))

    def test_devkit_plain_set_to_0_keeps_the_art(self):
        self.assertEqual(text(render(80, DEVKIT_PLAIN="0")), FULL)

    def test_no_color_keeps_the_art_without_a_single_escape(self):
        lines = render(80, color=False)
        self.assertEqual(lines, FULL)


class BannerColorTests(unittest.TestCase):
    """5.1's roles: the i's dot in the spark, the letters in paper or charcoal only in truecolor with a known theme,
    the tagline in the terminal's text color, the meta line quiet."""

    def test_truecolor_dark(self):
        got = runs(render(80, COLORFGBG="15;0"))
        self.assertEqual(got["▀▀"], "1;" + AMBER)
        self.assertEqual(got[ROWS[1]], PAPER)
        self.assertEqual(got[f"devkit {V} · setup"], STONE)
        self.assertNotIn(ui.TAGLINE, got)  # the product's promise, in the terminal's own text color

    def test_truecolor_light(self):
        got = runs(render(80, DEVKIT_THEME="light"))
        self.assertEqual((got["▀▀"], got[ROWS[2]], got[f"devkit {V} · setup"]),
                         ("1;" + AMBER_DEEP, CHARCOAL, STONE_DEEP))

    def test_truecolor_unknown_theme_takes_the_values_that_read_on_white_and_on_black(self):
        lines = render(80)
        got = runs(lines)
        self.assertEqual(got, {"▀▀": "1;38;5;130"})  # the dot is the only colored run: letters and meta in the text color
        self.assertNotIn("38;2;", "\n".join(lines))

    def test_256_colors_dark_light_and_unknown(self):
        for theme, env, dot, meta in (("dark", {"COLORFGBG": "15;0"}, "1;38;5;215", "38;5;250"),
                                      ("light", {"COLORFGBG": "0;15"}, "1;38;5;130", "38;5;241"),
                                      ("unknown", {}, "1;38;5;130", None)):
            with self.subTest(theme=theme):
                got = runs(render(80, truecolor=False, **env))
                self.assertEqual(got.get("▀▀"), dot)
                self.assertEqual(got.get(f"devkit {V} · setup"), meta)
                self.assertNotIn(ROWS[1], got)  # the letters keep the terminal's text color

    def test_16_colors_never_make_the_meta_faint_on_an_unknown_theme(self):
        for theme, env, dot, meta in (("dark", {"COLORFGBG": "15;0"}, "1;33", "2"), ("unknown", {}, "1", None)):
            with self.subTest(theme=theme):
                got = runs(render(80, truecolor=False, term="xterm", **env))
                self.assertEqual((got.get("▀▀"), got.get(f"devkit {V} · setup")), (dot, meta))

    def test_the_compact_mark_has_the_spark_and_devkit_in_bold(self):
        line = render(60, truecolor=False, COLORFGBG="15;0")[0]
        self.assertIn("\x1b[1;38;5;215m✦\x1b[0m", line)
        self.assertIn("\x1b[1mdevkit\x1b[0m", line)
        self.assertIn(f"\x1b[38;5;250m{V} · setup\x1b[0m", line)


class WordmarkTests(unittest.TestCase):
    def test_every_row_is_at_most_41_columns_and_the_dot_sits_on_the_i(self):
        self.assertEqual(ui.WORDMARK, ROWS)
        self.assertEqual([len(r) for r in ui.WORDMARK], [39, 41, 39, 41])
        row, start, end = ui.SPARK_AT
        self.assertEqual(ui.WORDMARK[row][start:end], "▀▀")
        self.assertEqual(ui.WORDMARK[row + 1][start:end], "██")  # the stem under the dot

    def test_with_color_on_an_unknown_theme_the_dot_is_the_only_colored_cell(self):
        with terminal(truecolor=False):
            rows = ui.wordmark()
        self.assertEqual(text(rows), ROWS)
        colored = [run for ln in rows for params, run in re.findall(r"\x1b\[([0-9;]*)m([^\x1b]*)", ln)
                   if params != "0" and run]
        self.assertEqual(colored, ["▀▀"])


class HeaderTests(unittest.TestCase):
    def test_the_screen_header_puts_its_hint_at_the_text_width(self):
        with mock.patch.object(ui, "COLOR", False):
            line = ui.header("install", right=V, cols=80).split("\n")[0]
        self.assertEqual(line, "  ✦ devkit  install" + " " * (79 - 19 - len(V)) + V)



class BannerIsNeverAReasonTests(unittest.TestCase):
    """A command's banner or header is never why it failed: the wizard skips every form of it for the reason line."""

    def test_the_plain_compact_and_header_forms_are_skipped(self):
        from devkit import wizard
        for form in (f"  devkit {V} · install", f"  devkit {V} - install", f"  ✦ devkit  {V} · install",
                     f"  ✦ devkit  install{' ' * 50}{V}"):
            with self.subTest(form=form):
                self.assertEqual(wizard._reason(1, [form, "  " + ui.TAGLINE]),
                                 "the command stopped with exit code 1 and gave no reason.")
        self.assertEqual(wizard._reason(1, [f"  devkit {V} · install", "KeyError: 'version'"]),
                         "KeyError: 'version'")



class HomeTests(unittest.TestCase):
    """`dev` with no arguments: the banner with the workspace as its context, then what to do next."""

    def home(self, projects=()) -> str:
        from devkit import cli, registry
        out = _Out(False)
        with mock.patch.object(cli, "_reg", lambda prs=False: {"projects": list(projects), "issues": []}), \
                mock.patch.object(registry, "project_for_cwd", lambda reg, cwd: (None, None)), \
                mock.patch.object(core, "gh_user", lambda: {"name": "Ana Dev"}), mock.patch("sys.stdout", out):
            cli.cmd_home(None)
        return ui.ANSI_RE.sub("", out.getvalue())

    def test_an_empty_workspace_says_there_are_no_projects_and_how_to_start_one(self):
        text = self.home()
        lines = [ln.rstrip() for ln in text.splitlines()]
        self.assertIn(f"  devkit {V} · {core.tilde(core.DEV)}", lines)
        self.assertIn("  No projects yet.", lines)
        self.assertIn("    dev new <name>              starts a project", lines)
        self.assertIn("    dev clone <owner/repo>      brings one in from GitHub", lines)
        self.assertNotIn("0 projects", text)
        self.assertNotIn("Not inside a project", text)
        self.assertNotIn("©", text)


if __name__ == "__main__":
    unittest.main()
