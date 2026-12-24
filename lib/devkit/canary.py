# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Instruction canary ("Simon says").

The global instructions (agents/AGENTS.md, section 0) tell every agent to start
the final message of each turn with `[Firefly> DevKit]`. That rule exists ONLY in the
global instructions — it is deliberately not repeated by the session-start
hook — so a reply without the marker means the global instructions were not
loaded or not followed.

The Stop hook calls `check()` after every turn of sessions working under the
dev root, records the result in ~/.local/state/devkit/canary.jsonl, and (Claude)
shows the user a warning when the marker is missing. `dev canary`, the dashboard,
`dev doctor` and PROJECTS.md report the compliance rate.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from . import core, state
from .core import DEV, STATE

MARKER = "[Firefly> DevKit]"
# The marker, optionally wrapped in ** or backticks. The legacy `DevKit ·` (before 26.11.0) is still accepted, so
# sessions that loaded the older instructions are not reported as misses.
_MARK = r"(?:\[\s*firefly\s*>\s*devkit(?:\s*·\s*[^\]\n]{1,80})?\s*\]|devkit\b)"  # crew: [Firefly> DevKit · Neo]
CREW_RE = re.compile(r"^[*`_\s]*\[\s*firefly\s*>\s*devkit\s*·\s*([^\]\n]{1,80}?)\s*\]", re.I)
MARKER_RE = re.compile(r"^[*`_\s]*" + _MARK, re.I)
LOG = STATE / "canary.jsonl"
# The event a Codex rollout opens each turn with: task_started (0.166 and later; a spawned agent's turn has no user
# message), user_message (earlier versions)
CODEX_TURN_START = ("task_started", "user_message")


def last_assistant_text(transcript_path: str):
    """Last assistant text of the current turn of a Claude Code transcript or a Codex rollout (JSONL), reading from
    the end; None when the turn has none yet."""
    try:
        p = Path(transcript_path)
        size = p.stat().st_size
        with p.open("rb") as f:
            f.seek(max(0, size - 400_000))
            lines = f.read().decode("utf-8", "ignore").splitlines()
    except (OSError, TypeError):
        return None
    for ln in reversed(lines):
        try:
            e = core.load_json(ln)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        if e.get("type") == "user" and not e.get("isMeta") and _is_human_turn(e):
            return None  # reached the user's prompt without finding assistant text
        p = e.get("payload") if isinstance(e.get("payload"), dict) else {}
        if e.get("type") == "event_msg" and p.get("type") in CODEX_TURN_START:
            return None  # Codex: reached the turn's start without finding assistant text
        if e.get("type") == "response_item" and p.get("type") == "message" and p.get("role") == "assistant":
            parts = p.get("content") if isinstance(p.get("content"), list) else []
            text = "".join(str(c.get("text") or "") for c in parts
                           if isinstance(c, dict) and c.get("type") == "output_text")
            if text.strip():
                return text
            continue
        if e.get("type") != "assistant":
            continue
        content = (e.get("message") or {}).get("content")
        if isinstance(content, str) and content.strip():
            return content
        if isinstance(content, list):
            texts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
            texts = [t for t in texts if t.strip()]
            if texts:
                return texts[-1]
    return None


NO_TEXT = "(the turn ended with no text)"  # a miss's excerpt when the final message was empty


def final_message(data: dict, transcript_key: str = "transcript_path") -> str:
    """The final message of a Stop or SubagentStop input. A field that is present is the answer even when it is empty
    or null: since Claude Code 2.1.339 an empty `last_assistant_message` means the turn ended with no text, and Codex
    declares the field required and nullable. Reading the transcript then would score text the turn said before a
    tool call as its reply. Only a host that leaves the field out (an older Claude Code) falls back to the transcript
    at `data[transcript_key]`."""
    if "last_assistant_message" in data:
        text = data.get("last_assistant_message")
        return text if isinstance(text, str) else ""
    return last_assistant_text(data.get(transcript_key)) or ""


def _is_human_turn(e) -> bool:
    content = (e.get("message") or {}).get("content")
    if isinstance(content, str):
        return True
    if isinstance(content, list):
        return any(isinstance(c, dict) and c.get("type") == "text" for c in content)
    return False


def miss_reason(text: str) -> str:
    """Why a final message failed the canary, in words the agent can act on at once."""
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return ("Your turn ended with no text, so it had no status block. Every development turn ends with a final "
                "message that starts with it, including short answers and updates while background work runs.")
    first = re.sub(r"\s+", " ", lines[0].strip())[:90]
    at = next((i for i, ln in enumerate(lines) if MARKER_RE.match(ln.strip())), None)
    if at:
        return (f"Your final message has the status block, but {at} line(s) come before it, starting with \"{first}\". "
                "Nothing goes above the block, not a verdict, a correction or a comment on the last command.")
    return (f"Your final message has no status block; it starts with \"{first}\". Every final message starts with it, "
            "including short answers and updates while background work runs.")


def status_reason(text: str) -> str:
    """miss_reason with the form the block takes, for the reminder of a final message without it."""
    return (miss_reason(text) + " Open every final message with `**[Firefly> DevKit]** <project> · `<branch>` · "
            "<task>`, then the bullets **Done:**, **Check:** (✓/⚠/✗ + evidence) and **Next:** (global instructions §0).")


# The presentation rules: how a final message looks (the status block first, roles with names, the Progress line, the
# reply language). The developer has already read a reply that breaks one, so the Stop hook never sends the turn back
# for it (the developer, 2026-11-16: the same reply twice, over the language, in more than one session): the miss is
# recorded and the next prompt's context reminds it (reminder). Gates that need more work still send the turn back, and
# their reason ends with NO_REPEAT.
NO_REPEAT = ("The developer has already read your last reply: once this is done, your final message opens with the "
             "status block and says only what is new since that reply; never repeat what it said.")


def reminder(notes: list, agent: str, sid: str, lang_line: str = "") -> str:
    """The next prompt's reminder of the presentation rules the last development turn's final message missed -> ''
    when none is left. `notes` are the Stop hook's [{"rule", "text"}]. The Progress line is the run's as it is now
    (none when the run is no longer active), and when this prompt's context names the reply language (`lang_line`),
    that line decides. devkit classes a turn only at its Stop, so the reminder asks for the rules only when this turn
    is development work: the presentation rules apply to nothing else."""
    items = []
    for n in notes or []:
        if not isinstance(n, dict) or not n.get("text"):
            continue
        rule, text = n.get("rule"), str(n["text"])
        if rule == "progress":
            line = progress_line(agent, sid)
            if not line:
                continue
            text = ("while the `dev progress` run is active, the status block carries its Progress bullet after "
                    f"Check, with the run's step counts as they are now: `- **Progress:** {line}`.")
        elif rule == "language" and lang_line:
            text = ("your last reply was not in the developer's language: write this one in the language the "
                    "reply-language line of this prompt names; the status block's marker and labels stay as they are.")
        items.append(text.replace("devkit: ", "", 1))
    if not items:
        return ""
    what, rule = ("a presentation rule", "it") if len(items) == 1 else (f"{len(items)} presentation rules", "them")
    return (f"devkit · your last development reply missed {what}. devkit recorded it and did not send the turn back, "
            f"because the developer had already read that reply: do not rewrite or repeat it. When this turn is "
            f"development work, follow {rule} in its final message; any other turn needs none of this. "
            + " ".join(f"({i}) {t}" for i, t in enumerate(items, 1)))


def has_marker(text: str) -> bool:
    first = next((ln for ln in (text or "").splitlines() if ln.strip()), "")
    return bool(MARKER_RE.match(first.strip()))


# The role check (lesson L-fy2lfvacp64): a final message names a crew member as
# `<role> (<Name>)`, the role in any language, so the Matrix names never stand alone. It reads the structure only: the
# roster's name inside parentheses right after other words. Code blocks, code spans and links are not prose. It runs
# at every Stop, so each pattern costs one pass whatever the message holds (lesson L-g8lywzsgclv): a fence always ends
# (at its closing line or the text's end), a code span is at most three backticks around 400 characters without one,
# and a link starts only where a run of its characters starts.
_NOT_PROSE = (re.compile(r"(?ms)^[ \t]*(`{3,}|~{3,}).*?(?:^[ \t]*\1[ \t]*$|\Z)"),  # fenced code blocks
              re.compile(r"(`{1,3})[^`\n]{1,400}\1"),  # code spans, commands among them
              re.compile(r"(?<![a-z0-9+.-])[a-z][a-z0-9+.-]*://\S+"))  # links
_ROLE_AFTER = re.compile(r"[)）]")


def _role_before(prose: str, at: int) -> bool:
    """Does a role end right before `at`: a word character, `)`, `]` or `*`, optional spaces, then `(` or `（`
    ("Backend engineer (", "バックエンドエンジニア（")? Read backward from `at`, never the whole text before it."""
    j = at - 1
    if j < 0 or prose[j] not in "(（":
        return False
    j -= 1
    while j >= 0 and prose[j].isspace():
        j -= 1
    return j >= 0 and (prose[j].isalnum() or prose[j] in "_)]*")


# The crew's names are English words. One that opens a sentence and is followed by an article, a pronoun or a
# preposition is an order ("Link the docs", "Switch to main"), never the member; as the subject ("Link released it")
# or anywhere else in a sentence it is still the member's name.
_ORDER_OBJECT = re.compile(r"[ \t]{1,3}(?:the|a|an|to|it|its|this|that|these|those|them|all|each|every|both|your|my|"
                           r"our|their|up|out|off|over|on|onto|in|into|with|from|back|through)\b")
_SENTENCE_START = "\n.!?:;-•>"


def _opens_order(prose: str, start: int, end: int) -> bool:
    """Is the name at prose[start:end] a verb opening a sentence: at the text's start or after a sentence's end, a
    list marker or a label's colon (markdown emphasis between them), and followed by its object?"""
    if not _ORDER_OBJECT.match(prose, end):
        return False
    j = start - 1
    while j >= 0 and prose[j] in " \t*_":
        j -= 1
    return j < 0 or prose[j] in _SENTENCE_START


def _prose(text: str) -> str:
    for pat in _NOT_PROSE:
        text = pat.sub(" ", text)
    return text


def _name_patterns(roster=None) -> list:
    """[(compiled pattern, member name)] for every crew member, the main one too (the developer's decision: the
    tech lead is "Tech lead (Morpheus)" or the role alone, and reports end with "Needs from the tech lead:"): the
    name and each alias as written, a leading "The " optional or lowercase. A name inside a path, a file name or a
    longer word is not one."""
    from . import crew
    out = []
    for m in crew.members(roster):
        for n in [m.get("name")] + list(crew.aliases(m)):
            if not isinstance(n, str) or not n.strip():
                continue
            n = n.strip()
            core_ = n[4:] if n.startswith("The ") else n
            pat = r"\s+".join(re.escape(w) for w in core_.split())
            if core_ != n:
                pat = r"(?:[Tt]he\s+)?" + pat
            out.append((re.compile(r"(?<![\w/\\.@-])" + pat + r"(?![\w/\\@-]|\.\w)"), m["name"]))
    return out


def bare_names(text: str, roster=None) -> list:
    """The crew members the prose of a final message names outside `<role> (<Name>)` -> their roster names, in the
    order they first appear. The status block's header and Crew line are prose too. [] when the roster is
    unreadable (fails open)."""
    try:
        from . import crew
        pats = _name_patterns(roster)
        forms = [crew.who(m) for m in crew.members(roster) if m.get("title")]
    except Exception:
        return []
    prose = _prose(text or "")
    for form in forms:  # a title may hold a name the member answers to: "Lookup scout (Sparks)", alias scout
        prose = prose.replace(form, " " * len(form))
    found = []
    for pat, name in pats:
        for hit in pat.finditer(prose):
            if _role_before(prose, hit.start()) and _ROLE_AFTER.match(prose, hit.end()):
                continue
            if _opens_order(prose, hit.start(), hit.end()):
                continue
            found.append((hit.start(), name))
    return list(dict.fromkeys(name for _, name in sorted(found)))


def roles_reason(names: list, roster=None) -> str:
    """What to fix, with each name's role form from the roster ("Backend engineer (Tank)")."""
    from . import crew
    forms = []
    for n in names:
        m = crew.member(n, roster)
        forms.append(crew.who(m) if m else f"<role> ({n})")
    return (f"names crew members without their role: {', '.join(names)}. Write each one as <role> (<Name>), the role "
            f"in the message's language, for example {', '.join(forms)}, or the role alone; the status block's "
            f"header and Crew line too. Names in code spans and commands are fine.")


# The Progress rule (the developer, 2026-11-08: "the canary message must always print the progress step number of
# total steps"): while the session's `dev progress` run is running or blocked, the status block carries the Progress
# bullet, and its step counts are the run's (progress.step_counts: skipped steps count in neither number).
ACTIVE_RUN = ("running", "blocked")
# "14 of 21", "14/21", "14 de 21": the first step count of a Progress bullet, in any language. "1h05m" and "~40m"
# are times, never a count.
STEP_COUNT_RE = re.compile(r"(?<![\w.:~])(\d+)\s*(?:/|\s[^\W\d_]{1,6}\s)\s*(\d+)(?![\w:])")


def step_count(progress: str):
    """(done, total) the Progress bullet states, or None when it gives no step count."""
    m = STEP_COUNT_RE.search(progress or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def progress_reason(text: str, run, now=None) -> str:
    """What the final message's status block must fix while `run` is running or blocked, with the exact Progress
    line to use; '' when it carries the run's step counts, or when no run is active."""
    if not isinstance(run, dict) or run.get("state") not in ACTIVE_RUN:
        return ""
    from . import progress
    done, total, _ = progress.step_counts(run)
    want = "`- **Progress:** " + progress.headline(run, now).replace("`", "") + "`"
    goal = (run.get("goal") or "").strip()[:80]
    p = parse_status(text)
    if not p or p.get("legacy"):
        return (f"devkit: the `dev progress` run “{goal}” is active, so the status block your final message opens "
                f"with carries its Progress bullet after Check: {want}.")
    if not p.get("progress"):
        return (f"devkit: your status block has no Progress bullet while the `dev progress` run “{goal}” is active. "
                f"Add it after Check, as it is: {want}.")
    said = step_count(p["progress"])
    if said is None:
        return (f"devkit: your status block's Progress bullet has no step count (“{p['progress'][:60]}”); while a "
                f"run is active it starts with the steps done of the total. Use the run's line: {want}.")
    if said != (done, total):
        return (f"devkit: your status block's Progress says {said[0]} of {said[1]} steps, but the run has {done} of "
                f"{total} (skipped steps count in neither number). Use the run's line: {want}.")
    return ""


def progress_line(agent: str, sid: str, now=None) -> str:
    """The Progress line of the session's run while it is running or blocked (progress.headline), for the reminders
    that show the status block before the turn ends; '' without an active run or on any error."""
    try:
        from . import progress
        run = progress.load_run(agent, sid or "")
        if isinstance(run, dict) and run.get("state") in ACTIVE_RUN:
            return progress.headline(run, now)
    except Exception:
        pass
    return ""


_UNTOLD = object()


def progress_gate(agent: str, data: dict, sess: dict, now=None) -> str:
    """Stop, main session: progress_reason on the session's own run, once per turn (`sess["progress_told"]` keeps
    the turn it was told in) and never on the reply to a send-back (`stop_hook_active`). A presentation rule: the Stop
    hook records it and reminds it at the next prompt, or adds it to a send-back for more work. '' when nothing is
    wrong, with canary.enforce off, or on any error (fails open)."""
    if data.get("stop_hook_active") or sess.get("progress_told", _UNTOLD) == sess.get("turn_started"):
        return ""
    if not (core.CFG.get("canary") or {}).get("enforce", True):
        return ""
    try:
        from . import progress
        run = progress.load_run(agent, data.get("session_id") or "")
        why = progress_reason(final_message(data), run, now)
    except Exception:
        return ""
    if why:
        sess["progress_told"] = sess.get("turn_started")
    return why


# The reply-language rule (the developer, 2026-11-12: "if the user speaks English you should speak English, Spanish
# Spanish, etc. By default American English"): the final message's prose is in the developer's language, or in the
# locale devkit's `language` is set to. Only the main session's final message is checked: a crew member reports to
# the tech lead in American English (SubagentStop has no such check, and a Codex member's rollout is skipped).
def language_reason(want: str, got: str, how: str) -> str:
    """What to fix when the final message is in `got` but the developer's language is `want` (language.wanted)."""
    from . import language
    w, g = language.name(want), language.name(got)
    cause = (f"devkit's language is set to {w}" if how == "set" else
             f"the developer {'wrote' if how == 'latest' else 'has been writing'} in {w}")
    return (f"devkit: {cause}, but your final message is in {g}: reply in {w}. Keep the status block's marker and "
            f"labels as they are (**[Firefly> DevKit]**, Done, Check, Progress, Crew, You, Next); code, commands, "
            f"commits, PRs, docs and devkit's records stay in American English.")


def language_gate(agent: str, data: dict, sess: dict) -> str:
    """Stop, main session: language_reason when the developer's language is known (their latest message, an
    earlier one when it is unclear, or a set locale) and the final message's prose is surely in another one; once per
    turn (`sess["language_told"]`) and never on the reply to a send-back. A presentation rule: recorded and reminded at
    the next prompt, never a send-back of its own. '' when nothing is wrong, with canary.enforce or canary.language
    off, or on any error (fails open)."""
    if data.get("stop_hook_active") or sess.get("language_told", _UNTOLD) == sess.get("turn_started"):
        return ""
    cfg = core.CFG.get("canary") or {}
    if not (cfg.get("enforce", True) and cfg.get("language", True)):
        return ""
    try:
        from . import language
        transcript = data.get("transcript_path")
        want, how = language.wanted(None, transcript)
        if not want:
            return ""
        text = final_message(data)
        got = language.other_language(text, want)
        if not got or (agent == "codex" and language.member_rollout(transcript)):
            return ""
        why = language_reason(want, got, how)
    except Exception:
        return ""
    sess["language_told"] = sess.get("turn_started")
    return why


# The auto-mode You rule (a tech lead asked for a spec approval in five replies running in auto mode until the
# developer objected): in auto, the crew takes the recommended option of each decision and records it, so the You
# bullet holds only what the developer alone does on their machine or account, and a decision that approves a step,
# which waits for the developer in either mode. The words of asking for a decision, in English and Spanish; a miss is
# only reminded, so a bullet that uses one for an account action costs one line of the next prompt. A bullet that
# names a decision (D2) or offers options ("A or B", "A o B") always asks for one. Approving is a decision unless what
# the developer approves is a thing on their account or machine ("approve the OAuth app", "aprueba el acceso"), which
# only they can do: one to three such words right after the verb or its article, after at most one capitalized name
# ("the GitHub OAuth app"), ending the phrase. An account word that only describes the thing ("the login page
# layout", "the token migration plan") leaves it a decision. The Spanish
# "elegir" is spelled out by its forms, so "eligible" is not one.
_ACCOUNT_WORD = (r"(?:oauth|apps?|application|aplicaci[oó]n|device|dispositivo|login|sign-?in|inicio de sesi[oó]n|"
                 r"access|acceso|permissions?|permisos?|prompt|dialog|keychain|tokens?|scopes?|authori[sz]ation|"
                 r"autorizaci[oó]n)\b")
_PHRASE_END = (r"(?=\s*(?:$|[.,;:!?()\[\]\"'`—–]|(?:that|which|in|on|at|for|from|with|to|so|and|when|once|then|"
               r"before|after|que|en|a|para|con|desde|y|cuando|antes|después)\b))")
_ACCOUNT_THING = (r"\s+(?:(?:the|this|that|an?|your|its|la|el|esta|este|tu|su)\s+)?(?:(?-i:[A-Z][\w.-]*)\s+)?"
                  + _ACCOUNT_WORD + r"(?:\s+" + _ACCOUNT_WORD + r"){0,2}" + _PHRASE_END)
_ASKS_DECISION = re.compile(r"\b(?:(?:approv|aprob|aprueb)\w*\b(?!" + _ACCOUNT_THING + r")|"
                            r"(?:sign[ -]?off|decid\w*|decisions?|choos\w*|choice|pick (?:one|an?|between)|"
                            r"which option|go-?ahead|green light|your call|decisi[oó]n\w*|elecci[oó]n\w*|elij\w*|"
                            r"elig(?:e|es|en|ió|iendo|ieron)|eleg(?:ir|id|ido|ida|idos|idas|imos)|escog\w*)\b)", re.I)
# a decision's id or an offer of options, in capitals as devkit prints them, so "a or b" in a sentence is not one
_NAMES_DECISION = re.compile(r"\bD\d+\b|\b[A-F]\s+(?:or|o)\s+[A-F]\b")


def you_reason(you: str) -> str:
    """What to do instead of a You bullet that asks the developer to approve or decide while the run follows auto."""
    shown = you if len(you) <= 90 else you[:89].rstrip() + "…"
    return (f"devkit: your status block's You bullet asks the developer to approve or decide (\"{shown}\") while the "
            "work is in auto mode and no decision waits for them. Record it with `dev crew ask --decision \"…\" --options "
            "\"A: … | B: …\" --recommend A --class take|tell|show|mine`: take and tell are taken at once, and the final "
            "report lists them so they can change one (`dev crew decide`); show and mine wait, and belong in You. "
            "Otherwise keep there only an action on their machine or account, and a decision that approves a step.")


def you_gate(agent: str, data: dict, sess: dict) -> str:
    """Stop, main session: you_reason when the final message's You bullet asks for an approval or a decision, the
    work follows auto mode (progress.mode_of: the run's explicit mode, else the configuration's), and no decision of
    the run waits for the developer (progress.pending_decisions: one that approves a step waits in either mode). Once
    per turn (`sess["you_told"]`), never on the reply to a send-back. A presentation rule: recorded and reminded at the
    next prompt, never a send-back of its own. '' when nothing is wrong, with canary.enforce off, or on any error
    (fails open)."""
    if data.get("stop_hook_active") or sess.get("you_told", _UNTOLD) == sess.get("turn_started"):
        return ""
    if not (core.CFG.get("canary") or {}).get("enforce", True):
        return ""
    try:
        text = final_message(data)
        you = (parse_status(text) or {}).get("you") or ""
        if not (_NAMES_DECISION.search(you) or _ASKS_DECISION.search(you)):
            return ""
        from . import progress
        run = progress.load_run(agent, data.get("session_id") or "")
        if progress.mode_of(run) != "auto" or progress.pending_decisions(run):
            return ""
        why = you_reason(you)
    except Exception:
        return ""
    sess["you_told"] = sess.get("turn_started")
    return why


STATUS_RE = re.compile(r"^[*`_\s]*" + _MARK + r"[*`\s]*[·:—-]?\s*(.*)$", re.I)


SEP = " ❯ "
GLYPHS = "✓⚠✗–"
# one character class per gap: \s* \** \s* side by side trade characters when no star or colon is there
BULLET_RE = re.compile(r"^\s*[-*•][ \t]+(?:\*+[ \t]*)?(done|check|progress|crew|you|next)[ \t*]*:[ \t*]*(.*)$", re.I)


def _clean(s: str) -> str:
    return re.sub(r"\*\*|`", "", s or "").strip(" ·*").strip()


def parse_status(text: str):
    """The status block -> {project, branch, task, done, check, progress, crew, you, next}, or None without the
    marker. Crew and You are optional; Progress is too, except while the session's run is active (progress_reason).

    **[Firefly> DevKit]** api · `main` · Invoice export
    - **Done:** …   - **Check:** ✓ …   - **Progress:** …   - **Crew:** …   - **You:** …   - **Next:** …"""
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return None
    m = STATUS_RE.match(lines[0].strip())
    if not m:
        return None
    head = m.group(1).strip()
    out = {"project": "", "branch": "", "task": "", "done": "", "check": "", "progress": "", "crew": "", "you": "",
           "next": "", "legacy": False}
    for ln in lines[1:9]:
        b = BULLET_RE.match(ln)
        if not b:
            break
        out[b.group(1).lower()] = _clean(b.group(2))
    if "❯" in head or not any(out[k] for k in ("done", "check", "next")):
        out["legacy"] = True  # one-line forms used before the status block
        out["done"] = _clean(re.sub(r"`\s+`", SEP, head))
        return out
    parts = [p.strip() for p in _clean(head).split(" · ")]
    out["project"], out["branch"] = (parts + ["", ""])[:2]
    out["task"] = " · ".join(parts[2:])
    return out


def status_text(text: str) -> str:
    """One line for logs and views: `api · main ❯ Invoice export ❯ <done> ❯ ✓ <check> [❯ <progress>] ❯ next → <next>`.
    Older one-line forms are returned as written."""
    p = parse_status(text)
    if not p:
        return ""
    if p["legacy"]:
        line = re.sub(r"\s*❯\s*", SEP, p["done"])
        return line.strip(" ·*❯").strip()
    parts = [f"{p['project'] or '-'} · {p['branch'] or '-'}", p["task"] or "-", p["done"], p["check"]]
    if p["progress"]:
        parts.append("▸ " + p["progress"])
    if p.get("crew"):
        parts.append("crew: " + p["crew"])
    if p.get("you"):
        parts.append("you → " + p["you"])
    if p["next"]:
        parts.append("next → " + p["next"])
    return SEP.join(x for x in parts if x)


def segments(line: str) -> list:
    """A saved status line as segments (current and segmented forms split on ❯, the oldest on ·)."""
    sep = "❯" if "❯" in line else "·"
    return [x.strip() for x in (line or "").split(sep) if x.strip()]


def format_issues(text: str) -> list:
    """What the status block misses against the format in the global instructions (empty = well formed)."""
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    first = lines[0].strip() if lines else ""
    issues = []
    if not re.match(r"^\*\*\[Firefly> DevKit\]\*\*", first):
        issues.append("marker not written exactly as **[Firefly> DevKit]**")
    p = parse_status(text) or {}
    if p.get("legacy") or not p:
        issues.append("one line instead of the header and Done / Check / Next bullets")
        return issues
    if not (p.get("project") and p.get("branch")):
        issues.append("header lacks `<project> · <branch>`")
    for k in ("done", "check", "next"):
        if not p.get(k):
            issues.append(f"no **{k.capitalize()}:** bullet")
    if p.get("check") and p["check"][:1] not in GLYPHS:
        issues.append("Check does not start with ✓, ⚠, ✗ or –")
    if any(len(p.get(k) or "") > 160 for k in ("done", "check", "crew", "you", "next")):
        issues.append("a bullet is longer than one plain sentence")
    if re.search(r"\bT-[0-9a-z]{8,}\b", " ".join(p.get(k) or "" for k in ("task", "done", "next"))):
        issues.append("internal task IDs in the block (use the task's title)")
    return issues


SURFACES = {"cli": "terminal", "claude-desktop": "Claude Desktop", "claude-vscode": "VS Code", "sdk-ts": "SDK",
            "sdk-py": "SDK", "sdk-cli": "claude -p", "codex_cli_rs": "terminal", "codex_exec": "codex exec", "codex_vscode": "VS Code"}


def surface(agent: str, data: dict = None) -> str:
    """Where the session runs: the terminal, Claude Desktop's Code tab, the ChatGPT/Codex app, an IDE.
    Claude Code says it in CLAUDE_CODE_ENTRYPOINT; Codex in the transcript's session_meta originator."""
    if agent == "claude":
        ep = os.environ.get("CLAUDE_CODE_ENTRYPOINT", "")
        return SURFACES.get(ep, ep or "unknown")
    tp = (data or {}).get("transcript_path")
    try:
        with open(tp) as fh:
            meta = (core.load_json(fh.readline()).get("payload") or {})
        orig = meta.get("originator") or ""
    except (OSError, TypeError, ValueError, AttributeError):
        return "unknown"
    if orig in SURFACES:
        return SURFACES[orig]
    return "ChatGPT app" if "desktop" in orig.lower() or "chatgpt" in orig.lower() else (orig or "unknown")


def by_surface(days: int = 7) -> dict:
    """{(agent, surface): (ok, total)} over the window, first replies only."""
    out = {}
    for r in records(days):
        if r.get("corrected") or r.get("kind") == "crew":
            continue
        k = (r.get("agent"), r.get("surface") or "unknown")
        ok, n = out.get(k, (0, 0))
        out[k] = (ok + bool(r.get("ok")), n + 1)
    return out


def check(agent: str, data: dict):
    """-> None when not applicable, else (ok, project_id, status_line). Records the result."""
    if data.get("stop_hook_active"):
        return None
    cwd = data.get("cwd") or os.getcwd()
    if not core.is_under(cwd, DEV):
        if agent != "codex":
            return None
        # A projectless app chat keeps its host cwd after its own repository work binds its session.
        # Only that session's registered checkout extends scoring; another session or a non-development turn
        # must not make an unrelated chat subject to the canary.
        from . import progress, scope
        sid = data.get("session_id") or ""
        sess = core.read_json(progress.session_path(agent, sid), {}) if sid else {}
        top = sess.get("top") if isinstance(sess, dict) else None
        if not isinstance(top, str) or not top or not core.is_under(top, DEV) or not scope.decide(data, dict(sess)):
            return None
        cwd = top
    text = final_message(data)
    if not text and "last_assistant_message" not in data:  # an older host whose transcript gave no text
        return None
    ok = has_marker(text)
    top = core.gitout(cwd, "rev-parse", "--show-toplevel")
    pid = None
    if top and not core.is_temp(top):
        from .registry import main_of
        main = main_of(Path(top)) or Path(top)
        pid = core.project_identity(main, core.gitout(main, "config", "--get", "remote.origin.url"))[0]
    line = status_text(text) if ok else ""
    rec = {"ts": round(time.time()), "agent": agent, "session": (data.get("session_id") or "")[:12],
           "project": pid, "ok": ok, "surface": surface(agent, data)}
    if ok:
        rec["status"] = line[:500]
        issues = format_issues(text)
        rec["format_ok"] = not issues
        if issues:
            rec["format"] = issues[:3]
    else:  # a turn that ended with no text is a miss of its own, recorded and reminded, never sent back
        rec["excerpt"] = re.sub(r"\s+", " ", text.strip())[:120] or NO_TEXT
        rec["instructions_loaded"] = instructions_loaded(agent, data.get("session_id") or "")
    _append(rec)
    return ok, pid, line


def instructions_loaded(agent: str, sid: str):
    """True/False when the InstructionsLoaded hook recorded (or not) the global file; None when unknown (Codex)."""
    f = STATE / "instructions" / f"{agent}-{sid}.jsonl"
    if agent != "claude" or not f.exists():
        return None
    want = str(core.CLAUDE_HOME / "CLAUDE.md")
    return any(want in ln for ln in f.read_text().splitlines())


STATUS_MAX = 8000  # characters of a saved status block: a real block is far shorter; this only bounds a runaway one


def bounded(line: str, limit: int = STATUS_MAX) -> str:
    """The whole line when it fits; else cut at the last word that fits, with "…" (never inside a word)."""
    line = line or ""
    if len(line) <= limit:
        return line
    cut = line[:limit - 2]
    cut = cut[:cut.rfind(" ")] if " " in cut else cut
    return cut.rstrip() + " …"


STATUS_SESSIONS = 8  # the sessions of a project whose own latest status block is kept


def save_status(pid, agent: str, line: str, branch=None, path=None, session=None):
    """The latest status block of a project, whole (dev status shows every bullet), at the top level of
    status/<project>.json as before; `session` (the session id) names who wrote it, and `sessions` keeps each of the
    STATUS_SESSIONS most recent sessions' own latest, by "<agent>:<session id>", so a second session of the project
    never reads the first one's as its own. `path` is the checkout the session worked in, so dev status can say
    when an update came from a worktree or a copy. Written under the record's lock, replaced whole."""
    if not pid or not line:
        return
    d = STATE / "status"
    d.mkdir(parents=True, exist_ok=True)
    rec = {"ts": round(time.time()), "agent": agent, "line": bounded(line), "branch": branch}
    if path:
        rec["path"] = str(path)
    if session:
        rec["session"] = str(session)

    def fn(doc):
        mine = {k: v for k, v in (doc.get("sessions") or {}).items() if isinstance(v, dict)}
        if session:  # the writer moves to the end: the map's order is the order of the sessions' latest writes
            mine.pop(f"{agent}:{session}", None)
            mine[f"{agent}:{session}"] = dict(rec)
        new = dict(rec)
        if mine:
            new["sessions"] = dict(list(mine.items())[-STATUS_SESSIONS:])
        return new
    try:
        state.update(d / (pid.replace("/", "__") + ".json"), fn)
    except state.StateBusy:
        pass  # audited by state; the next Stop saves it again


def parse_line(line: str) -> dict:
    """A saved status line -> {project, branch, task, done, check, progress, crew, you, next}; {} when it is not in
    the status-block form (the older one-line forms)."""
    segs = segments(line or "")
    if not (segs and " · " in segs[0] and len(segs) >= 3):
        return {}
    where, task, rest = segs[0], segs[1], segs[2:]
    project, _, branch = where.partition(" · ")
    out = {"project": project.strip(), "branch": branch.strip(), "task": "" if task == "-" else task, "done": "",
           "check": "", "progress": "", "crew": "", "you": "", "next": ""}
    done = []
    for x in rest:
        low = x.lower()
        if low.startswith("next →"):
            out["next"] = x[len("next →"):].strip()
        elif low.startswith("you →"):
            out["you"] = x.split("→", 1)[1].strip()
        elif low.startswith("crew:"):
            out["crew"] = x[len("crew:"):].strip()
        elif x.startswith("▸") and not out["progress"]:
            out["progress"] = x[1:].strip()
        elif x[:1] in GLYPHS and not out["check"]:
            out["check"] = x
        else:
            done.append(x)
    out["done"] = " ".join(done)
    return out


def miss_message(agent: str, sid: str) -> str:
    loaded = instructions_loaded(agent, sid)
    why = (" ~/.claude/CLAUDE.md was loaded, so the reply ignored the global instructions." if loaded else
           " ~/.claude/CLAUDE.md was NOT loaded in this session — run `dev doctor`." if loaded is False else "")
    return (f"⚠ {MARKER} canary: this reply did not start with “{MARKER}”.{why} `dev canary` shows the history.")


def records(days: int = 7) -> list:
    if not LOG.exists():
        return []
    cutoff = time.time() - days * 86400
    out = []
    for ln in LOG.read_text().splitlines():
        try:
            r = core.load_json(ln)
        except ValueError:
            continue
        if isinstance(r, dict) and r.get("ts", 0) >= cutoff:
            out.append(r)
    return out


def record_corrected(agent: str, sid: str, pid, line: str = ""):
    """A missed reply that the agent corrected after the Stop hook's reminder (kept apart from first-time results)."""
    _append({"ts": round(time.time()), "agent": agent, "session": (sid or "")[:12], "project": pid, "ok": True,
             "corrected": True, "status": (line or "")[:200]})


def corrected(days: int = 7) -> int:
    return sum(1 for r in records(days) if r.get("corrected"))


def check_subagent(agent: str, data: dict, sess: dict, pid=None, member: str = "") -> bool:
    """SubagentStop: does the crew member's report start with its own status block (**[Firefly> DevKit · Neo]**)?
    Records the result next to the main sessions' results (kind "crew"). -> ok"""
    text = final_message(data, "agent_transcript_path")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    ok = bool(lines) and bool(MARKER_RE.match(lines[0].strip()))
    rec = {"ts": round(time.time()), "agent": agent, "kind": "crew", "session": (data.get("session_id") or "")[:12],
           "project": pid, "ok": ok, "surface": sess.get("surface") or surface(agent, data),
           "member": member or (data.get("agent_type") or "subagent"), "subagent": (data.get("agent_id") or "")[:16]}
    if ok:
        rec["status"] = status_text(text)[:300]
    else:
        rec["excerpt"] = re.sub(r"\s+", " ", text.strip())[:120]
    _append(rec)
    return ok


def by_member(days: int = 7) -> dict:
    """{crew member: (ok, total)}: the reports subagents ended with."""
    out = {}
    for r in records(days):
        if r.get("kind") == "crew" and not r.get("corrected") and not r.get("internal"):
            ok, n = out.get(r.get("member") or "subagent", (0, 0))
            out[r.get("member") or "subagent"] = (ok + bool(r.get("ok")), n + 1)
    return out


def stop_blocks(days: int = 7) -> dict:
    """The Stop hook's blocks, the reminders that made one unnecessary (threaded turn endings), the presentation
    misses it recorded and reminded at the next prompt instead of sending the turn back, and those it added to a
    send-back for other work (a `canary.remind` with the `blocked` outcome) -> {"blocked": {(day, rule): n},
    "prevented": {…}, "reminded": {…}, "joined": {…}}, from the audit trail. The day is the developer's local one, as
    in the deviations list (the record's `time` is UTC)."""
    from . import audit
    out = {"blocked": {}, "prevented": {}, "reminded": {}, "joined": {}}
    for action, key in (("stop.block", "blocked"), ("stop.prevented", "prevented"), ("canary.remind", "reminded")):
        for r in audit.records(days, action):
            into = "joined" if key == "reminded" and r.get("outcome") == "blocked" else key
            rule = (r.get("evidence") or {}).get("rule") or str(r.get("detail") or "?").split(" · ")[0]
            k = (time.strftime("%Y-%m-%d", time.localtime(r.get("ts") or 0)), rule)
            out[into][k] = out[into].get(k, 0) + 1
    return out


def stop_block_lines(days: int = 7) -> list:
    """`dev canary`'s Stop hook section: the turns sent back per day and rule, the reminders that prevented one, the
    presentation misses reminded instead of sent back, and those added to a send-back for other work."""
    st = stop_blocks(days)
    out = []
    for key, head in (("blocked", "sent back"), ("prevented", "prevented by a reminder"),
                      ("reminded", "reminded, not sent back"), ("joined", "added to a send-back")):
        by_day = {}
        for (day, rule), n in sorted(st[key].items()):
            by_day.setdefault(day, []).append(f"{rule} {n}")
        out += [f"  {head:<24} {day}  " + " · ".join(parts) for day, parts in sorted(by_day.items())]
    return out or ["  none: no turn was sent back by the Stop hook"]


def summary(days: int = 7) -> dict:
    """{agent: (ok, total)} over the window: main sessions' first replies (corrections and crew reports apart)."""
    out = {}
    for r in [r for r in records(days) if not r.get("corrected") and r.get("kind") != "crew"]:
        ok, tot = out.get(r["agent"], (0, 0))
        out[r["agent"]] = (ok + (1 if r["ok"] else 0), tot + 1)
    return out


def format_rate(days: int = 7):
    """(well formed, scored) over replies that carried the marker."""
    rs = [r for r in records(days) if r.get("ok") and "format_ok" in r]
    return sum(1 for r in rs if r["format_ok"]), len(rs)


def summary_line(days: int = 7) -> str:
    s = summary(days)
    if not s and not by_member(days):
        return "no tracked replies yet"
    surf = by_surface(days)

    def where(a):
        parts = [(sf, ok, n) for (ag, sf), (ok, n) in sorted(surf.items()) if ag == a and sf != "unknown"]
        return f" [{', '.join(f'{sf} {ok}/{n}' for sf, ok, n in parts)}]" if len(parts) > 1 or (
            parts and parts[0][0] != "terminal") else ""
    out = " · ".join(f"{a.capitalize()} {ok}/{tot} ({100 * ok // tot}%){where(a)}" for a, (ok, tot) in sorted(s.items()))
    good, scored = format_rate(days)
    fixed = corrected(days)
    crew = by_member(days)
    if crew:
        cok, cn = sum(v[0] for v in crew.values()), sum(v[1] for v in crew.values())
        out += f" · crew {cok}/{cn}"
    return out + (f" · format {100 * good // scored}%" if scored else "") + (f" · {fixed} corrected after a reminder"
                                                                            if fixed else "")


def _append(rec: dict):
    """One result at the end of the log, under the log's lock: prune rewrites the log under the same lock, so an
    append never lands between its read and its write. A lock that stays busy (a hook waits 2 s) drops the result,
    as a write error does: the hooks never fail for the canary."""
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with state.hold(LOG), LOG.open("a") as f:
            f.write(json.dumps(rec) + "\n")
    except (OSError, state.StateBusy):
        pass


def prune(max_days: int = 90):
    """The log without results older than `max_days`, rewritten under its lock (see _append) and replaced whole,
    so a reader sees the old log or the new one, never a part."""
    if not LOG.exists():
        return
    with state.hold(LOG):
        keep = records(max_days)
        tmp = LOG.with_name(f".{LOG.name}.{os.getpid()}.tmp")
        tmp.write_text("".join(json.dumps(r) + "\n" for r in keep))
        os.replace(tmp, LOG)
