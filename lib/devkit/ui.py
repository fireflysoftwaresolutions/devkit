# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Terminal output: colours, the banner, tables. Plain text when not a TTY or NO_COLOR is set."""
from __future__ import annotations

import os
import re
import shutil
import sys

_TTY = sys.stdout.isatty()
COLOR = _TTY and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"
TRUECOLOR = COLOR and os.environ.get("COLORTERM", "") in ("truecolor", "24bit")
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _c(code):
    # COLOR is read on each call, so a test that turns it on sees the codes the terminal would get
    return lambda s: f"\x1b[{code}m{s}\x1b[0m" if COLOR else str(s)


bold, dim, italic = _c("1"), _c("2"), _c("3")
red, green, yellow, blue, magenta, cyan = _c("31"), _c("32"), _c("33"), _c("34"), _c("35"), _c("36")
gray = _c("90")

OK, FAIL, WARN, INFO, ARROW = green("✓"), red("✗"), yellow("!"), cyan("•"), cyan("→")
ACTIVE, IDLE = green("●"), gray("○")

TAGLINE = "Every repo in its place. Every agent on the same page."
TIPS = [
    "`dcd <query>` jumps into any project; `dwt <branch>` creates a worktree and jumps into it.",
    "`dev claude -w feat/x` starts Claude Code in its own worktree: parallel work without sibling copies.",
    "`dev ci` shows exactly what CI runs. Run it locally, then push once: one push, one CI run.",
    "`dev du` says what fills your disk and why; `dev free <n>` frees a plan item after asking, never unpushed work.",
    "Say “handoff” to Claude or Codex before you stop: the note is waiting for the next session.",
    "`dev doctor` checks git, gh, Claude, Codex, skills, Docker and the background sync in one go.",
    "Worktrees reuse node_modules copy-on-write when the lockfile matches: no reinstall, ~0 bytes.",
    "Personal agent rules go in ~/.config/devkit/AGENTS.personal.md; `dev install` merges them.",
    "`dev docker up` starts Colima with Rosetta, so amd64 images run on Apple silicon.",
    "`dev canary` shows whether every Claude/Codex reply started with “[Firefly> DevKit]”, proof they followed the rules.",
    "Branches are `<type>/<ticket>-<topic>`: feat/PROJ-142-invoice-export, fix/login-timeout, release/26.11.4.",
]


def width() -> int:
    return shutil.get_terminal_size((100, 24)).columns


def logo_inline() -> str:
    """The one-line mark, `✦ devkit`: the spark in its role, bold, and devkit in bold in the terminal's text color.
    It starts every screen header (header()) and the compact banner."""
    return spark(glyph("devkit")) + " " + bold("devkit")


# The colors of devkit's roles per (depth, theme), from the Firefly brand: a theme the terminal does not tell
# ("unknown") takes values that read on white and on black alike, also in truecolor; "" is the terminal's own text
# color. `spark` (the focus, the i's dot, the needs-you mark; always bold): amber #FFB34A on dark, amber deep #A35F00
# on light (5.0:1 on white), 130 with 256 colors on light or unknown (4.71:1 on white, 4.46:1 on black). `quiet` (help
# and meta text): stone #BFB8AB on dark, stone deep #62645B on light (6.0:1 on white), never faint where the theme is
# unknown (faint is 3.95:1 on Terminal.app's white). `letters` (the wordmark only): paper #F3F1EB, charcoal #10110F.
_ROLES = {
    "spark": {("truecolor", "dark"): "38;2;255;179;74", ("truecolor", "light"): "38;2;163;95;0",
              ("256", "dark"): "38;5;215", ("256", "light"): "38;5;130", ("256", "unknown"): "38;5;130",
              ("16", "dark"): "33"},
    "quiet": {("truecolor", "dark"): "38;2;191;184;171", ("truecolor", "light"): "38;2;98;100;91",
              ("256", "dark"): "38;5;250", ("256", "light"): "38;5;241", ("16", "dark"): "2"},
    "letters": {("truecolor", "dark"): "38;2;243;241;235", ("truecolor", "light"): "38;2;16;17;15"},
}


def _role(name: str) -> str:
    """The SGR parameters of a role on this terminal, "" for its own text color."""
    theme = known_theme() or "unknown"
    depth = "truecolor" if TRUECOLOR and theme != "unknown" else \
        "256" if TRUECOLOR or "256color" in os.environ.get("TERM", "") else "16"
    return _ROLES[name].get((depth, theme), "")


def _paint(params: str, s) -> str:
    return f"\x1b[{params}m{s}\x1b[0m" if COLOR and params else str(s)


def spark(s) -> str:
    """The brand's spark: the focus, the i's dot, ✦ and the needs-you `!`; bold, amber where the terminal shows it."""
    return _paint(";".join(x for x in ("1", _role("spark")) if x), s)


def quiet(s) -> str:
    """Help, hints, meta lines: a quieter color where the theme is known, the terminal's text color where it is not."""
    return _paint(_role("quiet"), s)


def plain_form(tty: bool = None) -> bool:
    """Whether a screen prints words only, no block art: DEVKIT_PLAIN set (a screen reader reads ▀▄█ as "upper half
    block"), TERM=dumb, an output that is not UTF-8, or no terminal (`tty`: whether the screen is one; default
    stdout). NO_COLOR alone keeps the art: it is about color."""
    if os.environ.get("DEVKIT_PLAIN", "") not in ("", "0") or os.environ.get("TERM") == "dumb" or not UTF8:
        return True
    if tty is None:
        try:
            tty = sys.stdout.isatty()
        except (AttributeError, ValueError):
            tty = False
    return not tty


def known_theme() -> str:
    """dark | light when the terminal says so, "" when it does not: DEVKIT_THEME wins; else COLORFGBG ("fg;bg", a
    color number; bg 7/15 = light). macOS Terminal, Ghostty and others set neither."""
    t = os.environ.get("DEVKIT_THEME", "").lower()
    if t in ("dark", "light"):
        return t
    bg = os.environ.get("COLORFGBG", "").split(";")[-1]
    return ("light" if bg in ("7", "15") else "dark") if bg.isdigit() else ""


# The devkit wordmark in half blocks on an 8-pixel grid, two pixel rows per terminal row: ascenders in the first row,
# an x-height of three, 2-column strokes, 2 columns between letters. The i's dot (SPARK_AT: row, first and last
# column + 1) is the spark, exactly on the stem.
WORDMARK = [
    "    ██                  ██      ▀▀   ▄▄",
    "▄█▀▀██  ▄█▀▀█▄  ██  ██  ██ ▄█▀  ██  ▀██▀▀",
    "██  ██  ██▀▀▀▀  ▀█  █▀  ██▀█▄   ██   ██",
    "▀█▄▄██  ▀█▄▄▄▄   ▀██▀   ██  ██  ██   ▀█▄▄",
]
SPARK_AT = (0, 32, 34)
FULL_MIN = 64  # the narrowest window that shows the wordmark; below it, the one-line mark


def wordmark() -> list:
    """The wordmark rows: the i's dot in the spark, the letters in paper on a dark theme and charcoal on a light one in
    truecolor, the terminal's own text color otherwise (it reads on its background, whatever that is)."""
    row, a, b = SPARK_AT
    letters = _role("letters")
    out = []
    for i, r in enumerate(WORDMARK):
        parts = [(r[:a], letters), (r[a:b], None), (r[b:], letters)] if i == row else [(r, letters)]
        out.append("".join(spark(t) if code is None else _paint(code, t) for t, code in parts if t))
    return out


def compact(context: str = "") -> str:
    """The one-line form: `✦ devkit  26.12.2 · setup`, the version and context quiet."""
    from .core import VERSION
    return f"{logo_inline()}  " + quiet(f"{VERSION}" + (f" · {context}" if context else ""))


def banner(context: str = "", form: str = None, tty: bool = None, cols: int = None) -> str:
    """The welcome banner, ending in a newline: the wordmark, the tagline, then `devkit <version> · <context>`.

    `form`: "full" (8 lines, a blank line first), "compact" (the one-line mark and the tagline), or "mark" (the
    one-line mark alone); by default full at FULL_MIN columns (`cols`, default the terminal's) and wider, compact
    below. Without a terminal (`tty`, default stdout), with TERM=dumb, without UTF-8 or with DEVKIT_PLAIN, always the
    plain words. No copyright: it is in `dev version` and the foot of `dev help`."""
    from .core import VERSION
    sep = " · " if UTF8 else " - "
    meta = f"devkit {VERSION}" + (f"{sep}{context}" if context else "")
    if plain_form(tty):
        return f"  {meta}\n  {TAGLINE}\n"
    form = form or ("full" if (cols or width()) >= FULL_MIN else "compact")
    if form == "mark":
        return f"  {compact(context)}\n"
    if form == "compact":
        return f"  {compact(context)}\n  {TAGLINE}\n"
    return "\n".join(["", *("  " + r for r in wordmark()), "", "  " + TAGLINE, "  " + quiet(meta)]) + "\n"


def header(screen: str, right: str = "", cols: int = None) -> str:
    """A screen's header, ending in a blank line: `  ✦ devkit  <screen>`, then `right` (a hint, a version) ending at
    the text width, quiet."""
    left = f"  {logo_inline()}  {screen}"
    gap = text_width(cols) - 1 - visible_len(left) - len(right)
    return left + (" " * gap + quiet(right) if right and gap >= 2 else "") + "\n"


def greeting(name: str = "") -> str:
    import datetime as _dt
    h = _dt.datetime.now().hour
    part = "Good morning" if 5 <= h < 12 else "Good afternoon" if h < 19 else "Good evening"
    first = (name or "").split()[0] if name else ""
    return f"{part}{', ' + first if first else ''}."


def tip() -> str:
    import random
    return random.choice(TIPS)


def visible_len(s: str) -> int:
    return len(ANSI_RE.sub("", str(s)))


def trunc(s: str, n: int) -> str:
    s = str(s)
    if visible_len(s) <= n:
        return s
    plain = ANSI_RE.sub("", s)
    return plain[: max(1, n - 1)] + "…"


def table(rows, headers, max_widths=None, indent=2) -> str:
    """Aligned columns; ANSI-aware. max_widths: {col_index: n} truncates long cells."""
    max_widths = max_widths or {}
    rows = [[str(c) if c is not None else "" for c in r] for r in rows]
    rows = [[trunc(c, max_widths[i]) if i in max_widths else c for i, c in enumerate(r)] for r in rows]
    widths = [visible_len(h) for h in headers]
    for r in rows:
        for i, c in enumerate(r):
            widths[i] = max(widths[i], visible_len(c))
    pad = " " * indent

    def fmt(cells, style=None):
        parts = []
        for i, c in enumerate(cells):
            c = str(c)
            parts.append(c + " " * (widths[i] - visible_len(c)))
        line = pad + "  ".join(parts).rstrip()
        return style(line) if style else line

    out = [fmt(headers, lambda s: bold(s)), pad + dim("  ".join("─" * w for w in widths))]
    out += [fmt(r) for r in rows]
    return "\n".join(out)


def section(title: str) -> str:
    """A heading: the title in bold and a quiet rule to the right (no marker, so it never reads as a selection)."""
    total = min(width() - 4, 78)  # every heading's rule ends in the same column
    rule = "─" * max(3, total - visible_len(title) - 1)
    return "\n  " + bold(title) + " " + dim(rule)


def kv(key: str, value, key_width=14) -> str:
    return f"  {dim(key.ljust(key_width))} {value}"


# --------------------------------------------------------------------------- the readable terminal (Sati's rules)
# Every screen: text wraps at the terminal width, or at 100 columns when it is wider; no line runs past the edge;
# wrapped text continues under its value column; glyphs carry the meaning and color repeats it, so a screen reads the
# same with NO_COLOR=1; commands sit on their own line, in cyan, so they can be copied whole.

UTF8 = "utf" in (getattr(sys.stdout, "encoding", "") or "utf-8").lower()
_GLYPHS = {"needs": ("!", "!"), "ok": ("✓", "ok"), "fail": ("✗", "x"), "working": ("▸", ">"), "running": ("…", "..."),
           "session": ("●", "*"), "none": ("–", "-"), "devkit": ("✦", "*"), "new": ("+", "+"), "changed": ("~", "~"),
           "removed": ("−", "-"), "leftover": ("×", "x"), "ellipsis": ("…", "...")}
LABEL_W = 10  # the label column of a screen's rows: "Worktrees" and one space


def amber(s) -> str:
    """Needs you: amber #FFB34A, bold (256 colors: 215)."""
    if not COLOR:
        return str(s)
    return f"\x1b[1;38;2;255;179;74m{s}\x1b[0m" if TRUECOLOR else f"\x1b[1;38;5;215m{s}\x1b[0m"


def glyph(name: str) -> str:
    g = _GLYPHS[name]
    return g[0] if UTF8 else g[1]


def text_width(cols: int = None) -> int:
    return min(cols or width(), 100)


def wrap(text: str, room: int) -> list:
    """Lines of at most `room` characters, cut only between words."""
    import textwrap
    return textwrap.wrap(str(text or ""), max(20, room), break_long_words=False, break_on_hyphens=False) or [""]


def row(label: str, value: str, cols: int = None, lw: int = LABEL_W, indent: int = 2, style=None) -> list:
    """`  Label     value…` with the value wrapped under its own column."""
    lead = " " * (indent + lw)
    pieces = wrap(value, text_width(cols) - len(lead) - 1)
    style = style or (lambda s: s)
    out = [" " * indent + dim(label.ljust(lw)) + style(pieces[0])]
    return out + [lead + style(x) for x in pieces[1:]]


def para(text: str, cols: int = None, indent: int = 2, first: str = "") -> list:
    """A paragraph wrapped at the text width; `first` replaces the indent of the first line (a glyph)."""
    lead = " " * indent
    pieces = wrap(text, text_width(cols) - indent - 1)
    return [(first or lead) + pieces[0]] + [lead + x for x in pieces[1:]]


def command(cmd: str, indent: int = 5) -> str:
    return " " * indent + cyan(cmd)


def notice(mark: str, sentence: str, lines=(), command: str = None, cols: int = None) -> list:
    """Something devkit decided, stopped or needs: `  <mark> <sentence>` in bold, then each of `lines` indented under
    it, then `command` on a line of its own, two columns further in and never wrapped (it is copied whole). Lines wrap
    between words at the text width."""
    room = text_width(cols) - 1 - 4
    head = wrap(sentence, room)
    out = [f"  {mark} {bold(head[0])}"] + [f"    {bold(x)}" for x in head[1:]]
    for ln in lines:
        out += [f"    {x}" for x in wrap(ln, room)]
    if command:
        out.append(f"      {bold(command)}")
    return out


def rule_title(title: str, cols: int = None) -> str:
    """`  Title ──────` with the rule ending one column before the text width."""
    n = max(3, text_width(cols) - 4 - visible_len(title))
    return "  " + bold(title) + " " + dim("─" * n)


def title_line(name: str, sub: str, right: str, cols: int = None) -> list:
    """The screen's title: the name in bold, a dim subtitle, `right` aligned to the edge; then a dim rule."""
    w = text_width(cols) - 1
    left = 2 + len(name) + 2 + len(sub)
    gap = w - left - len(right)
    if gap < 2:  # too narrow for both: the subtitle goes
        sub, gap = "", max(2, w - 2 - len(name) - len(right))
    return ["", "  " + bold(name) + ("  " + dim(sub) if sub else "") + " " * gap + right, "  " + dim("─" * (w - 2))]


def short_path(path, n: int) -> str:
    """A path that fits in n characters, cut in the middle at a folder boundary: ~/Development/…/devkit.md."""
    s = tilde_path(path)
    if len(s) <= n:
        return s
    parts = s.split("/")
    for k in range(len(parts) - 2, 0, -1):
        cand = "/".join(parts[:k]) + "/" + glyph("ellipsis") + "/" + parts[-1]
        if len(cand) <= n:
            return cand
    return glyph("ellipsis") + "/" + parts[-1]


def tilde_path(p) -> str:
    s, h = str(p), os.path.expanduser("~")
    return "~" + s[len(h):] if s == h or s.startswith(h + "/") else s


def size_text(kb) -> str:
    """12.0 GB from 1 GB up, whole numbers below (915 MB)."""
    if kb is None:
        return glyph("none")
    mb = kb / 1024
    if mb >= 1024:
        return f"{mb / 1024:.1f} GB"
    if mb >= 1:
        return f"{int(round(mb))} MB"
    return f"{int(kb)} KB"


def rel_time(ts, now: float = None, short: bool = False) -> str:
    """now, 5 min ago, 2 h ago, yesterday, Nov 4 (short: without "ago")."""
    import datetime as _dt
    import time as _t
    if not ts:
        return glyph("none")
    now = now or _t.time()
    s = max(0, now - ts)
    tail = "" if short else " ago"
    if s < 60:
        return "now"
    if s < 3600:
        return f"{int(s // 60)} min{tail}"
    d, today = _dt.datetime.fromtimestamp(ts), _dt.datetime.fromtimestamp(now)
    if s < 86400 and d.date() == today.date():
        return f"{int(s // 3600)} h{tail}"
    if (today.date() - d.date()).days == 1:
        return "yesterday"
    if s < 86400:
        return f"{int(s // 3600)} h{tail}"
    return f"{d:%b} {d.day}" + (f", {d.year}" if d.year != today.year else "")


def clock_time(ts, now: float = None) -> str:
    """today 12:47, yesterday 18:03, Nov 4."""
    import datetime as _dt
    import time as _t
    if not ts:
        return glyph("none")
    d, today = _dt.datetime.fromtimestamp(ts), _dt.datetime.fromtimestamp(now or _t.time())
    days = (today.date() - d.date()).days
    if days == 0:
        return f"today {d:%H:%M}"
    if days == 1:
        return f"yesterday {d:%H:%M}"
    return f"{d:%b} {d.day}" + (f", {d.year}" if d.year != today.year else "")


def duration(secs) -> str:
    """45 s, 56 min, 2 h 5 min."""
    secs = int(max(0, secs or 0))
    if secs < 60:
        return f"{secs} s"
    if secs < 3600:
        return f"{secs // 60} min"
    h, m = divmod(secs // 60, 60)
    return f"{h} h" + (f" {m} min" if m else "")


_EIGHTHS = " ▏▎▍▌▋▊▉"


def bar(fraction: float, cells: int) -> str:
    """A bar at most `cells` wide in the default text color: full blocks, then an eighth block for the rest; `#`
    without UTF-8. A share above zero always shows at least the thinnest mark."""
    f = min(1.0, max(0.0, fraction or 0.0))
    if not UTF8:
        return "#" * max(int(round(f * cells)), 1 if f > 0 else 0)
    eighths = max(int(round(f * cells * 8)), 1 if f > 0 else 0)
    full, rest = divmod(eighths, 8)
    return "█" * full + (_EIGHTHS[rest] if rest else "")


def fit_cell(s: str, n: int) -> str:
    """A table cell of at most n characters, cut at the end with …"""
    s = str(s)
    if visible_len(s) <= n:
        return s
    e = glyph("ellipsis")
    return ANSI_RE.sub("", s)[: max(1, n - len(e))] + e


def err(msg: str):
    print(f"{FAIL} {msg}", file=sys.stderr)


def warn(msg: str):
    print(f"{WARN} {msg}", file=sys.stderr)


def core_cfg() -> dict:
    try:
        from . import core
        return core.CFG
    except Exception:
        return {}


def status_pills(line: str, color: bool = None) -> str:
    """A saved [Firefly> DevKit] status line drawn like a shell prompt: colored pills, then the segments."""
    from .canary import segments
    segs = segments(line or "")
    if not segs:
        return ""
    color = (sys.stdout.isatty() and not os.environ.get("NO_COLOR")) if color is None else color
    if not color:
        return "[Firefly> DevKit] " + " ❯ ".join(segs)

    def pill(text, bg, fg):
        return f"\033[48;2;{bg[0]};{bg[1]};{bg[2]}m\033[38;2;{fg[0]};{fg[1]};{fg[2]}m {text} \033[0m"

    amber, charcoal, ink, paper, graphite = (255, 179, 74), (16, 17, 15), (39, 40, 32), (243, 241, 235), (71, 74, 66)
    spec = [("Firefly❯ DevKit", amber, charcoal), (segs[0], ink, paper)]
    rest = segs[1:]
    current = " · " in segs[0] and rest and rest[-1].lower().startswith("next")  # status-block form
    if rest and (current or rest[0].startswith(("T-", "F-", "B-", "S-")) or rest[0] == "-"):
        if rest[0] != "-":
            spec.append((rest[0], graphite, paper))
        rest = rest[1:]
    if (core_cfg().get("ui") or {}).get("powerline"):  # Nerd Font arrows between pills, like powerlevel10k
        pills = []
        for i, (txt, bg, fg) in enumerate(spec):
            pills.append(pill(txt, bg, fg))
            nxt = spec[i + 1][1] if i + 1 < len(spec) else None
            arrow = f"\033[38;2;{bg[0]};{bg[1]};{bg[2]}m" + (f"\033[48;2;{nxt[0]};{nxt[1]};{nxt[2]}m" if nxt else "")
            pills.append(arrow + "\ue0b0\033[0m")
    else:
        pills = [pill(txt, bg, fg) for txt, bg, fg in spec]
    styled = []
    for s_ in rest:
        g = s_[:1]
        styled.append(green(s_) if g == "✓" else yellow(s_) if g == "⚠" else red(s_) if g == "✗" else
                      cyan(s_) if s_.lower().startswith("next") else dim(s_) if g in "▸–" else s_)
    return "".join(pills) + ("  " + dim(" ❯ ").join(styled) if styled else "")


def status_block(line: str, color: bool = None, indent: str = "  ", cols: int = None) -> str:
    """A saved status drawn as the block agents write: a header pill row, then Done / Check / Progress / Crew / You /
    Next, one row each. Crew lists one member per line; long values wrap under the value column."""
    import textwrap
    from .canary import segments
    segs = segments(line or "")
    if not segs:
        return ""
    current = " · " in segs[0] and len(segs) >= 3 and segs[-1].lower().startswith("next")
    if not current:
        return indent + status_pills(line, color)
    color = (sys.stdout.isatty() and not os.environ.get("NO_COLOR")) if color is None else color
    where, task, rest = segs[0], segs[1], segs[2:]
    nxt = rest.pop()[len("next →"):].strip() if rest and rest[-1].lower().startswith("next") else ""
    prog = next((x[1:].strip() for x in rest if x.startswith("▸")), "")
    crew = next((x[len("crew:"):].strip() for x in rest if x.lower().startswith("crew:")), "")
    you = next((x.split("→", 1)[1].strip() for x in rest if x.lower().startswith("you →")), "")
    rest = [x for x in rest if not (x.startswith("▸") or x.lower().startswith(("crew:", "you →")))]
    check = next((x for x in rest if x[:1] in "✓⚠✗–"), "")
    done = " ".join(x for x in rest if x != check)
    head = brand_pills([where] + ([task] if task != "-" else []), color)
    rows = [("Done", [done]), ("Check", [check]), ("Progress", [prog]),
            ("Crew", [m.strip() for m in crew.split(" · ") if m.strip()]), ("You", [you]), ("Next", [nxt])]
    lead = f"{indent}  " + " " * 10  # where every value starts
    room = max(30, (cols or width()) - len(lead))
    out = [indent + head]
    for k, vals in rows:
        vals = [v for v in vals if v]
        if not vals:
            continue
        label = f"{indent}  {dim(k.ljust(9)) if color else k.ljust(9)} "
        first = True
        for val in vals:
            for piece in textwrap.wrap(val, room, break_on_hyphens=False) or [val]:
                if color and k == "Check":
                    piece = green(piece) if check[:1] == "✓" else yellow(piece) if check[:1] == "⚠" \
                        else red(piece) if check[:1] == "✗" else piece
                out.append((label if first else lead) + piece)
                first = False
    return "\n".join(out)


def brand_pills(parts, color: bool = None) -> str:
    """`Firefly❯ DevKit` followed by one pill per part (project · branch, task), like a shell prompt."""
    color = (sys.stdout.isatty() and not os.environ.get("NO_COLOR")) if color is None else color
    if not color:
        return "[Firefly> DevKit] " + " · ".join(parts)
    amber, charcoal, ink, paper, graphite = (255, 179, 74), (16, 17, 15), (39, 40, 32), (243, 241, 235), (71, 74, 66)
    spec = [("Firefly❯ DevKit", amber, charcoal)] + [(p, ink if i == 0 else graphite, paper) for i, p in enumerate(parts)]
    arrows = (core_cfg().get("ui") or {}).get("powerline")
    out = []
    for i, (txt, bg, fg) in enumerate(spec):
        out.append(f"\033[48;2;{bg[0]};{bg[1]};{bg[2]}m\033[38;2;{fg[0]};{fg[1]};{fg[2]}m {txt} \033[0m")
        if arrows:
            nxt = spec[i + 1][1] if i + 1 < len(spec) else None
            out.append(f"\033[38;2;{bg[0]};{bg[1]};{bg[2]}m" + (f"\033[48;2;{nxt[0]};{nxt[1]};{nxt[2]}m" if nxt else "")
                       + "\ue0b0\033[0m")
    return "".join(out)
