# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev test mutants <file>`: plant one small fault at a time in a file and see whether a test catches it. For the code
where a mistake costs most: money, permissions, votes, dates, another tenant's data. Tests that pass `dev test prove`
and `dev test audit` can still miss a boundary; a fault that survives names it.

There is no percentage. Each survivor is killed with a case, or accepted with a reason that is kept; any other one
fails the command. The faults are planted in a copy of the working tree, never in the checkout. In Python they follow
the syntax tree; in other languages they change the operators and numbers of code lines, and one that does not
compile is not counted."""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import tempfile
from collections import Counter
from pathlib import Path

from . import core, ui

LIMIT = 80  # faults planted in one run by default; the rest are named as left out, never as caught
TIMEOUT = 120  # seconds one fault may run: a fault that loops for ever is a fault its tests catch
_COMPARE = {ast.Lt: "<=", ast.LtE: "<", ast.Gt: ">=", ast.GtE: ">", ast.Eq: "!=", ast.NotEq: "==", ast.In: "not in",
            ast.NotIn: "in", ast.Is: "is not", ast.IsNot: "is"}
_SHOWN = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!=", ast.In: "in",
          ast.NotIn: "not in", ast.Is: "is", ast.IsNot: "is not"}
_BINARY = {ast.Add: ("+", "-"), ast.Sub: ("-", "+"), ast.Mult: ("*", "/"), ast.Div: ("/", "*"),
           ast.FloorDiv: ("//", "/"), ast.Mod: ("%", "*")}
_OTHER = (("===", "!=="), ("!==", "==="), ("<=", "<"), (">=", ">"), ("==", "!="), ("!=", "=="), ("&&", "||"),
          ("||", "&&"), (" < ", " <= "), (" > ", " >= "), (" + ", " - "), (" - ", " + "), (" * ", " / "))
_COMMENT = re.compile(r"^\s*(?://|\*|/\*|#|import\b|package\b|using\b|from\b)")


def _offsets(text: str) -> list:
    out, at = [0], 0
    for ln in text.split("\n"):  # the lines the syntax tree counts: a form feed ends none
        at += len(ln.encode()) + 1
        out.append(at)
    return out


def python_faults(text: str) -> list:
    """[(line, "< to <=", the text with that fault)] for a Python module, in the order of the code."""
    tree, raw = ast.parse(text), text.encode()
    starts = _offsets(text)

    def at(line, col):
        return starts[line - 1] + col
    out = []

    def put(node_line, a, b, new, said):
        out.append((node_line, said, (raw[:a] + new.encode() + raw[b:]).decode()))

    def between(left, right, old, new, said):
        a, b = at(left.end_lineno, left.end_col_offset), at(right.lineno, right.col_offset)
        gap = raw[a:b].decode()
        i = gap.find(old)
        if i >= 0:
            j = a + len(gap[:i].encode())
            put(right.lineno, j, j + len(old.encode()), new, said)
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            left = node.left
            for op, right in zip(node.ops, node.comparators):
                old, new = _SHOWN[type(op)], _COMPARE[type(op)]
                between(left, right, old, new, f"{old} to {new}")
                left = right
        elif isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
            old, new = _BINARY[type(node.op)]
            between(node.left, node.right, old, new, f"{old} to {new}")
        elif isinstance(node, ast.BoolOp):
            old, new = ("and", "or") if isinstance(node.op, ast.And) else ("or", "and")
            for left, right in zip(node.values, node.values[1:]):
                between(left, right, old, new, f"{old} to {new}")
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            a = at(node.lineno, node.col_offset)
            put(node.lineno, a, a + len("not"), "", "not removed")  # its operand may stand in parentheses
        elif isinstance(node, ast.Constant) and type(node.value) in (int, bool):
            a, b = at(node.lineno, node.col_offset), at(node.end_lineno, node.end_col_offset)
            new = str(not node.value) if isinstance(node.value, bool) else str(node.value + 1)
            put(node.lineno, a, b, new, f"{node.value} to {new}")
        elif isinstance(node, ast.Return) and node.value is not None and not (
                isinstance(node.value, ast.Constant) and node.value.value is None):
            a, b = at(node.value.lineno, node.value.col_offset), at(node.value.end_lineno, node.value.end_col_offset)
            put(node.lineno, a, b, "None", "returns None")
    return sorted(out, key=lambda x: (x[0], x[1]))


def text_faults(text: str) -> list:
    """The same for another language: one operator or whole number changed per fault, outside comments and strings."""
    out, lines = [], [ln + "\n" for ln in text.split("\n")]
    lines[-1] = lines[-1][:-1]
    for i, ln in enumerate(lines):
        if _COMMENT.match(ln):
            continue
        masked = re.sub(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`[^`]*`", lambda m: "\0" * len(m.group(0)), ln)
        masked = masked.split("//")[0]
        taken = set()
        for old, new in _OTHER:
            for m in re.finditer(re.escape(old), masked):
                if taken & set(range(*m.span())) or "=>" in masked[max(0, m.start() - 1):m.end() + 1]:
                    continue
                taken |= set(range(*m.span()))
                out.append((i + 1, f"{old.strip()} to {new.strip()}",
                            "".join(lines[:i]) + ln[:m.start()] + new + ln[m.end():] + "".join(lines[i + 1:])))
        for m in re.finditer(r"(?<![\w.])\d+(?![\w.])", masked):
            new = str(int(m.group(0)) + 1)
            out.append((i + 1, f"{m.group(0)} to {new}",
                        "".join(lines[:i]) + ln[:m.start()] + new + ln[m.end():] + "".join(lines[i + 1:])))
    return out


def _accepted_file(top) -> Path:
    return core.STATE / "mutants" / (hashlib.sha256(core.real(str(top)).encode()).hexdigest()[:16] + ".json")


def key(rel: str, line_text: str, said: str, where: str = "", nth: int = 0) -> str:
    """A fault's name that survives edits elsewhere in the file: the file, the function it is in (`where`: in Python its
    name, in another language the nearest line above that opens one), the line as written, the change, and which of the same faults there it is (`nth`), so accepting one accepts no
    twin of it."""
    return hashlib.sha256(f"{rel}\0{where}\0{line_text.strip()}\0{said}\0{nth}".encode()).hexdigest()[:8]


def _functions(text: str) -> list:
    """[(first line, last line, "Class.method")] of a Python module, the inner ones last."""
    out = []

    def walk(node, above):
        for x in ast.iter_child_nodes(node):
            name = above
            if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{above}.{x.name}".strip(".")
                out.append((x.lineno, x.end_lineno, name))
            walk(x, name)
    walk(ast.parse(text), "")
    return out


# a line of another language that opens a function or a method: its keyword (JavaScript, Go, Kotlin, PHP, Rust), an arrow
# function given a name, or a name, its parameters and an open brace (Java, C#, a class's method in JavaScript). A long
# parameter list may go on below, after a modifier or a type
_OPENS = re.compile(r"\s*(?:[\w@]+\s+)*(?:function|func|fun|fn)\b\s*[*\w$<(]|"
                    r"\s*(?:(?:export|default|const|let|var|public|private|protected|static|readonly)\s+)*[\w$#]+\s*"
                    r"(?::[^=]+)?=\s*(?:async\s*)?(?:\([^)]*\)|[\w$]+)\s*(?::[^=]+)?=>|"
                    r"\s*(?:[\w$<>\[\],.?@]+\s+)*[\w$#]+\s*(?:<[^>]*>)?\([^;]*\)[^;=()]*\{\s*(?:\}\s*)?$|"
                    r"\s*(?:(?:public|private|protected|internal|static|final|async|override|abstract)\s+)+[^;=(]*\([^;)]*$")
_NO_NAME = re.compile(r"\s*(?:\}\s*)?(?:if|else|for|foreach|while|switch|catch|with|do|try|synchronized|using|lock|match|"
                      r"return|new|throw|await|yield|case|when|unless|elseif)\b")


def _opened(lines: list) -> list:
    """For each source line of another language than Python, the nearest line at or above it that opens a function."""
    out, at = [], ""
    for ln in lines:
        if _OPENS.match(ln) and not _NO_NAME.match(ln) and not _COMMENT.match(ln):
            at = " ".join(ln.split())
        out.append(at)
    return out


def faults_of(rel: str, text: str) -> list:
    """[(key, function, line, what changes, the source line, the text with that fault)] of a file."""
    python = rel.endswith(".py")
    spans, seen, out = _functions(text) if python else [], Counter(), []
    lines = text.split("\n")
    opened = [] if python else _opened(lines)
    for line, said, new in python_faults(text) if python else text_faults(text):
        where = next((n for a, b, n in reversed(spans) if a <= line <= b), "") if python else opened[line - 1]
        src = lines[line - 1]
        same = (where, src.strip(), said)
        out.append((key(rel, src, said, where, seen[same]), where, line, said, src, new))
        seen[same] += 1
    return out


def named(rel: str, text: str) -> list:
    """[(key, function, what changes)] of a file's faults."""
    return [(k, where, said) for k, where, _, said, _, _ in faults_of(rel, text)]


def _verdict(res) -> str:
    from . import testx
    if res.get("timed_out") or any(c.get("status") == "failed" and not testx._stopped_at_import(c.get("message"))
                                   and not c.get("load_failed") for c in res["cases"]):
        return "caught"
    if res["cases"] and all(c.get("status") != "failed" for c in res["cases"]) and not res["rc"]:
        return "survived"
    return "caught" if res["rc"] is not None and not res["cases"] and res.get("crash") is False else "broken"


def command(a, top, runners) -> int:
    from . import testx
    kept = core.read_json(_accepted_file(top), {}) or {}
    for one in a.accept or []:
        k, _, why = one.partition(":")
        if not why.strip():
            return testx._refuse(f"say why {k.strip()} is no gap", "--accept \"<id>: <why no test can tell it apart>\"")
        kept[k.strip()] = why.strip()[:300]
    if a.accept:
        core.write_if_changed(_accepted_file(top), json.dumps(kept, indent=1))
    repo = testx._Repo(top)
    files = [os.path.relpath(os.path.abspath(f), top) for f in a.files]
    bad = [f for f in files if repo.is_test(f) or not (Path(top) / f).is_file()]
    if bad or not files:
        return testx._refuse(f"{bad[0]} is no source file here" if bad else "name the file to plant faults in",
                             "dev test mutants <source file> [--tests <test file>]")
    m = re.fullmatch(r"(\d+)(?:-(\d+))?", a.lines or "1-999999999")
    if not m:
        return testx._refuse(f"--lines {a.lines} is no range of lines", "--lines 40-75")
    lines = (int(m.group(1)), int(m.group(2) or m.group(1)))
    for f in files:
        try:
            text = (Path(top) / f).read_text("utf-8")
            if f.endswith(".py"):
                ast.parse(text)
        except (UnicodeDecodeError, SyntaxError, ValueError) as e:
            return testx._refuse(f"{f} cannot be read: {type(e).__name__}", "fix the file first, or name another one")
    tests = [os.path.relpath(os.path.abspath(t), top) for t in a.tests or []] or \
        sorted(t for t in testx._dependents(repo, files) if repo.runnable(t))
    if not tests:
        return testx._refuse("no test reaches " + ", ".join(files), "name them: --tests <test file>")
    by = {}
    for t in tests:
        r = testx.owner(runners, t)
        if r is not None:
            by.setdefault(id(r), (r, []))[1].append(t)
    dest = tempfile.mkdtemp(prefix=f"{testx.PROVE_COPY}{os.getpid()}-", dir=str(_parent()))
    env, survivors, broken, caught, accepted, left = {"PYTHONDONTWRITEBYTECODE": "1"}, [], 0, 0, 0, 0
    try:
        # with an environment of its own, whose Python runs the tests: an editable install then runs the copy
        venvs = [x for x in testx._copy_worktree(top, dest) if not os.path.islink(x)]
        env.update(testx._venv_settings(top, dest, venvs))
        by = {k: (testx._in_copy(top, dest, venvs, r), fs) for k, (r, fs) in by.items()}
        testx._carry_git(top, dest)

        def run_all():
            seen = [testx.run_tests(dest, r, files=fs, env=env, timeout=TIMEOUT, own_temp=True) for r, fs in by.values()]
            told = [_verdict(x) for x in seen]
            return "caught" if "caught" in told else "broken" if "broken" in told else "survived"
        if run_all() != "survived":
            return testx._refuse("the tests do not pass before any fault is planted", "dev test run " + " ".join(tests))
        for f in files:
            whole = (Path(dest) / f).read_text()
            faults = [x for x in faults_of(f, whole) if lines[0] <= x[2] <= lines[1]]
            left += max(0, len(faults) - a.max)
            for k, _, line, said, src, text in faults[:a.max]:
                (Path(dest) / f).write_text(text)
                told = run_all()
                if told == "caught":
                    caught += 1
                elif told == "broken":
                    broken += 1
                elif k in kept:
                    accepted += 1
                else:
                    survivors.append((k, f, line, said, src.strip()))
            (Path(dest) / f).write_text(whole)
    finally:
        shutil.rmtree(dest, ignore_errors=True)
    for k, f, line, said, src in survivors:
        print(f"  {ui.FAIL} {k} · {f}:{line} · {said} · {src[:90]}")
    print(f"{caught} caught · {len(survivors)} survived · {accepted} accepted with a reason"
          + (f" · {broken} did not compile" if broken else "") + (f" · {left} not planted (--max, --lines)" if left else ""))
    if survivors:
        print("nothing proven yet: add the case that catches each one, or accept it: --accept \"<id>: <why no test can "
              "tell it apart>\"")
        return 1
    if not caught and not accepted:
        return testx._refuse("no fault could be planted there", "name a file with calculations or conditions")
    return 1 if left else 0


def _parent():
    from . import testx
    parent = testx._tmp_parent()
    parent.mkdir(parents=True, exist_ok=True)
    return parent
