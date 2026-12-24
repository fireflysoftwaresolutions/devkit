# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The topics the developer closed in a project, so nobody asks about them again, in any session. One file per project
in the handoff repository, `plans/<project>/closed-topics.md`, one line per topic:

    - C1 · 2026-12-24 · a pilot · words: pilot, piloto · said: “no pilot, we launch to everyone”

A question is about a topic when it holds one of its words, whole and without case. The words are given when the topic
is closed, in every language the crew may ask in: devkit compares words, it does not guess meanings. The file only
grows: a topic opened again keeps its line, and gets one more, `- C1 · opened again 2026-12-28 · <why>`."""
from __future__ import annotations

import re
import time
import unicodedata
from pathlib import Path

HEAD = """# Closed topics

The developer closed these. Nobody asks about them again. `dev flow topic reopen <id> --why "…"` opens one, only when
the developer brings it up.
"""
_LINE = re.compile(r"- (?P<id>C\d+) · (?P<date>\S+) · (?P<topic>.+?) · words: (?P<words>.+?) · said: “(?P<said>.*?)”")
_AGAIN = re.compile(r"- (?P<id>C\d+) · opened again \S+ · .+")


def path(project: str) -> Path:
    from . import work
    return work.PLANS / project / "closed-topics.md"


def load(project: str) -> list:
    """Every topic of the project, the ones opened again included (`open`). [] without a file."""
    try:
        lines = [x.strip() for x in path(project).read_text().splitlines()] if project else []
    except (OSError, UnicodeDecodeError):
        return []
    again = {m["id"] for m in map(_AGAIN.fullmatch, lines) if m}
    return [{"id": m["id"], "date": m["date"], "topic": m["topic"], "said": m["said"], "open": m["id"] in again,
             "words": [w.strip() for w in m["words"].split(",") if w.strip()]}
            for m in map(_LINE.fullmatch, lines) if m]


def _one_line(text, what: str) -> str:
    text = " ".join(str(text or "").replace("·", "-").replace("“", "\"").replace("”", "\"").split())
    if not text:
        raise ValueError(f"give {what}")
    return text


def _add(project: str, line: str, message: str):
    from . import work
    f = path(project)
    f.parent.mkdir(parents=True, exist_ok=True)
    old = f.read_text() if f.exists() else HEAD + "\n"
    work.write_record(f, old.rstrip("\n") + ("\n" if "\n- C" in old else "\n\n") + line + "\n")
    work._commit([f], message)


def close(project: str, topic: str, words, said: str, day: str = "") -> dict:
    """Close a topic with the words that name it and what the developer said. -> the topic."""
    if not project:
        raise ValueError("a topic is closed in a project: run this in its checkout")
    words = words if isinstance(words, (list, tuple)) else str(words or "").split(",")
    words = [_one_line(w, "a word") for w in words if str(w).strip()]
    if not words:
        raise ValueError("give the words that name the topic, in each language it may be asked in: --words "
                         "\"pilot, piloto\"")
    if any(not _plain(w).strip() for w in words):
        raise ValueError("a word of signs alone finds no question: give one with letters")
    topic, said = _one_line(topic, "the topic"), _one_line(said, "what the developer said: --said \"…\"")
    n = max([int(t["id"][1:]) for t in load(project)] or [0]) + 1
    line = (f"- C{n} · {day or time.strftime('%Y-%m-%d')} · {topic} · words: {', '.join(words)} · said: “{said}”")
    _add(project, line, f"C{n}: topic closed: {topic[:60]}")
    return next(t for t in load(project) if t["id"] == f"C{n}")


def reopen(project: str, topic_id: str, why: str) -> dict:
    """Open a closed topic again, for a reason: the developer brought it up."""
    if not str(why or "").strip():
        raise ValueError("say what the developer said that opens it: --why \"…\"")
    want = str(topic_id or "").strip().upper()
    found = next((t for t in load(project) if t["id"] == want and not t["open"]), None)
    if not found:
        raise ValueError(f"no closed topic {want} in {project or 'this folder'} (dev flow topic)")
    _add(project, f"- {want} · opened again {time.strftime('%Y-%m-%d')} · {_one_line(why, 'the reason')}",
         f"{want}: topic opened again")
    return found


def _plain(text) -> str:
    """Words as they sound the same however they are typed: no case, no accents, one space for any other sign."""
    bare = "".join(c for c in unicodedata.normalize("NFKD", str(text or "")) if not unicodedata.combining(c))
    bare = unicodedata.normalize("NFC", bare).casefold().replace("_", " ")
    return " " + " ".join(re.findall(r"(?<!\w)[.#]?\w+[+#]*|\w+", bare)) + " "  # .net, c++ and c# keep their signs


# scripts written without spaces between words: there, the topic's word is looked for inside the text
_NO_SPACES = re.compile("[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def _names(asked: str, word: str) -> bool:
    w = _plain(word)
    if not w.strip():
        return False
    return w.strip() in asked if _NO_SPACES.search(w) else w in asked or w in re.sub(r" [.#](?=\w)", " ", asked) \
        and w[1] not in ".#"


def match(project: str, text: str):
    """The closed topic `text` asks about, or None."""
    asked = _plain(text)
    for t in load(project):
        if not t["open"] and any(_names(asked, w) for w in t["words"]):
            return t
    return None


def refusal(t: dict) -> str:
    return (f"the developer closed this topic ({t['id']}, {t['date']}: {t['topic']}). They said: “{t['said']}”. Go on "
            f"with that and do not ask again. Only if they brought it up themselves: dev flow topic reopen {t['id']} "
            f"--why \"<their words>\"")


def context_line(project: str) -> str:
    """The session context's line: the topics nobody asks about, '' without any."""
    shut = [t for t in load(project) if not t["open"]]
    if not shut:
        return ""
    said = "; ".join(f"{t['id']} {t['topic'][:80]} (“{t['said'][:80]}”)" for t in shut[-8:])
    return f"Closed by the developer, never ask again: {said}" + (f"; +{len(shut) - 8} (dev flow topic)"
                                                                  if len(shut) > 8 else "")
