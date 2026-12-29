# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The developer's language: what the agents reply in, and how devkit tells.

The rule (the developer, 2026-11-12): reply in the developer's language, by default American English. With devkit's
`language` setting at `auto` (the default), that is the language of the developer's latest message when it is a
sentence or a question of their own ("¿cómo vamos?"), or of most of the recent ones when the latest is a short answer
("ok", "continua", a command, "The open window!"), only the name of an option the agent offered, or reads as two
languages alike; a set locale (es-ES, en-US) fixes it whatever the developer writes. Only what the developer reads
follows it: code, comments, commits, PRs, docs, devkit's records and the crew's briefs and reports stay in American
English.

`detect` reads the prose of a text only: code blocks and spans, links, paths, commands, log lines, quoted text and the
status block's marker and labels are dropped first. It scores the function words and word endings of English,
Spanish, Portuguese, French, Italian, German, Catalan and Dutch, written with their accents or without them, each
word shared by several languages counting for each a share, and answers None when it is unsure (few words, a close call), so the Stop hook's check
(canary.language_gate) never fires on a guess. Standard library only and no model: a call takes about a millisecond.
"""
from __future__ import annotations

import itertools
import os
import re
import unicodedata

from . import core

AUTO = "auto"

# Names for the reply line; a locale with no name here is written as the developer set it.
NAMES = {"en": "English", "es": "Spanish", "pt": "Portuguese", "fr": "French", "it": "Italian", "de": "German",
         "ca": "Catalan", "nl": "Dutch", "gl": "Galician", "eu": "Basque", "ro": "Romanian", "pl": "Polish",
         "cs": "Czech", "sv": "Swedish", "da": "Danish", "nb": "Norwegian", "no": "Norwegian", "fi": "Finnish",
         "el": "Greek", "tr": "Turkish", "ru": "Russian", "uk": "Ukrainian", "ja": "Japanese", "zh": "Chinese",
         "ko": "Korean", "ar": "Arabic", "he": "Hebrew", "hi": "Hindi"}
LOCALE_NAMES = {"en-us": "American English", "en-gb": "British English", "pt-br": "Brazilian Portuguese",
                "pt-pt": "European Portuguese"}
STAYS = "records, commits and docs stay in American English"

# ------------------------------------------------------------------------------------------------------- the words
# Frequent function words and short everyday words per language. A word listed under several languages counts
# 1/n for each, so "de" (six languages) says little and "the", "não" or "és" say a lot. List a word under every
# language that uses it, or it counts a whole word for the one it is listed under: Spanish "dos" (two) listed as
# Portuguese "dos" (of the) alone made Spanish sentences rich in the words the two share read as Portuguese, and
# "desde", "porque" or "todos" listed as Spanish alone made Portuguese ones read as Spanish. The words only one
# language has are what decide.
_WORDS = {
    "en": """the and is are was were be been being this that these those with for from by of to it its it's you your
        we our they their them have has had do does did done not but or if then than so as at on in an all which what
        when where who why how will would should could can may there here now only also just after before into about
        over because more no yes please thanks i me my still each every any some both let's don't doesn't didn't
        isn't aren't wasn't can't won't that's there's here's what's i'm i've i'll you're we're they're""",
    "es": """el los las del al y es está están son para por con una uno lo se no pero como más ya esta este esto estos
        estas hay todo todos también porque cuando donde dónde sobre entre muy sin hasta desde puedes puede tengo tiene
        hacer hecho ahora así qué cómo sí he ha han fue ser estoy mi tu su sus nos le les la de en un que si o otra
        otro vez gracias vale favor dime quiero necesito deberías debería hablar sale sigue siguen hemos aquí ahí
        allí dos cualquier cualquiera ningún ninguno ninguna eso ese esa esos esas ellos ellas nuestro nuestra
        nuestros nuestras usted ustedes aunque pues entonces mucho mucha muchos muchas quien mismo misma sea yo hoy
        luego otros otras tenemos quiere decir ayer mañana""",
    "pt": """não é são está os as do da dos das no na nos nas um uma para com por que se mais mas como também isso
        isto este esta ele ela eles você vocês foi ser tem têm ao aos à pelo pela já ainda quando onde muito sem
        agora então aqui seu sua meu minha fazer pode posso o e de em a gente faz favor dá depois novo porque
        desde sobre entre todo todos vez tu estas vale hoje ontem amanhã tudo quem mesmo mesma outro outra outros
        outras tenho temos estão esse essa esses essas nosso nossa nenhum nenhuma qualquer assim ali pois porquê
        seja quer dizer falha falham falhou""",
    "fr": """le les des du et est sont une un pour pas ne je vous nous il elle ils ce cette ces qui que dans sur avec
        au aux mais ou où plus tout tous été être avoir fait peut peux comme aussi très sans déjà maintenant voici
        de la en on si quand pourquoi encore toujours depuis merci tu entre""",
    "it": """il lo gli la le i di del della delle dei degli che è sono non per con una un uno nel nella sul sulla al
        alla alle ai ma anche come più questo questa questi quello ci si ha hanno ho essere stato fatto può già ancora
        ora adesso dove quando perché tutto tutti molto senza se o ed cosa qui puoi di nuovo dopo tu""",
    "de": """der die das den dem des und ist sind nicht ein eine einen einem einer mit für auf ich du sie wir es zu
        von im auch aber oder wie wenn dass noch nur schon jetzt hier kann kannst wird werden wurde hat haben bei
        nach aus so als um über alle diese dieser dieses sich mehr bitte danke ja nein habe beim seit wieder warum""",
    "ca": """el els les la del dels i és són amb per que no un una uns unes al als de a en es ho hi ha han molt també
        però perquè això aquest aquesta aquests aquestes què com quan on més tot tots fer ara ja encara sense puc pots
        pot vull cal seu seva meu meva nostre sí li aquí doncs gràcies si torna anar fins des pel pels està estan
        estic sóc som sou hem heu fet fes feu mateix altre altra res gens molts moltes totes abans després avui
        ahir demà sempre mai bé tu entre sobre""",
    "nl": """de het een en van is zijn niet dat die dit met voor op ik je jij u we wij ze hij zij er te naar om maar
        ook nog wel al als bij aan uit door wordt worden werd heeft hebben kan kun kunt moet moeten wat hoe waar
        wanneer omdat geen meer nu hier alle deze zo dan toch even weer sinds doet staat klaar graag zou zal gewoon
        eigenlijk ben heb mijn jouw onze hun welke alleen altijd nooit misschien want dus nee bedankt alsjeblieft""",
}
# Elisions written with an apostrophe: the part before it, with the apostrophe (c'est -> "c'" and "est").
_ELISIONS = {"c'": ("fr", "it"), "j'": ("fr",), "qu'": ("fr",), "n'": ("fr", "ca"), "s'": ("fr", "it", "ca"),
             "m'": ("fr", "ca"), "t'": ("fr", "ca"), "l'": ("fr", "it", "ca"), "d'": ("fr", "it", "ca"),
             "dell'": ("it",), "all'": ("it",), "nell'": ("it",), "sull'": ("it",), "dall'": ("it",),
             "un'": ("it",), "quest'": ("it",)}
# Word endings that mark a language, with their weight (one per word): the marked ones count as a function word.
_ENDINGS = (("ciones", ("es",), 1.0), ("ción", ("es",), 1.0), ("ções", ("pt",), 1.0), ("ção", ("pt",), 1.0),
            ("zione", ("it",), 1.0), ("zioni", ("it",), 1.0), ("cions", ("ca",), 1.0), ("ció", ("ca",), 1.0),
            ("siones", ("es",), 1.0), ("sión", ("es",), 1.0), ("sions", ("ca",), 1.0), ("sió", ("ca",), 1.0),
            ("sões", ("pt",), 1.0), ("são", ("pt",), 1.0), ("sione", ("it",), 1.0), ("sioni", ("it",), 1.0),
            ("ungen", ("de",), 0.5), ("ung", ("de",), 0.5), ("keit", ("de",), 0.5), ("heit", ("de",), 0.5),
            ("heid", ("nl",), 0.5), ("lijk", ("nl",), 0.5), ("lijke", ("nl",), 0.5), ("tion", ("en", "fr"), 0.5),
            ("tions", ("en", "fr"), 0.5), ("ing", ("en",), 0.5), ("ment", ("en", "fr"), 0.5),
            ("ían", ("es",), 1.0), ("ian", ("es",), 0.5), ("iam", ("pt",), 0.5))
# Letters that mark a language (per word that holds one).
_LETTERS = (("ñ", ("es",)), ("ã", ("pt",)), ("õ", ("pt",)), ("ß", ("de",)), ("ä", ("de",)), ("ö", ("de",)),
            ("ü", ("de",)), ("ê", ("pt", "fr")), ("à", ("fr", "it", "ca", "pt")), ("è", ("fr", "it", "ca")),
            ("ò", ("it", "ca")), ("ì", ("it",)), ("ù", ("it", "fr")))


def _plain(word: str) -> str:
    """The word without its accents, as a developer types it on a keyboard without them ("más" -> "mas"); letters
    of their own (ñ, ß, ç) lose only their marks."""
    return unicodedata.normalize("NFC", "".join(c for c in unicodedata.normalize("NFD", word)
                                                if unicodedata.category(c) != "Mn"))


def _index(lexicon: dict = _WORDS) -> dict:
    """Each word with the languages that use it, written with its accents and without them: Spanish "más" typed as
    "mas" is Portuguese "mas" too, so that word counts for both and never for Portuguese alone."""
    owners = {}
    for lang, words in lexicon.items():
        for w in words.split():
            for form in {w, _plain(w)}:
                owners.setdefault(form, set()).add(lang)
    return {w: tuple(sorted(langs)) for w, langs in owners.items()}


_INDEX = _index()

# --------------------------------------------------------------------------------------------------------- prose
MAX_TEXT = 64 << 10  # characters read from a message: far more than a language needs, and a bound on the time
_FENCE = re.compile(r"[ \t]*(`{3,}|~{3,})")
_SPAN = re.compile(r"(`{1,3})[^`\n]{1,400}\1")  # bounded: a run of backticks never costs more than one pass
_TAGGED = ("system-reminder", "command-name", "command-message", "local-command-stdout", "task-notification",
           "environment_context")
_TAG = re.compile(r"</?[A-Za-z][\w:-]*(?:\s[^<>\n]*)?/?>")
_URL = re.compile(r"(?i)(?<![\w+.-])(?:[a-z][a-z0-9+.-]*://|www\.)\S+|(?<![\w.+-])[\w.+-]+@[\w-]+\.[\w.-]+")
_PATH = re.compile(r"(?:~|\.{1,2})?/[^\s,;:()\"']+|(?<![\w.-])[\w.-]+(?:/[\w.-]+)+/?|"
                   r"(?<![\w-])[\w-]+\.[a-z][a-z0-9]{0,5}\b")
_QUOTED = re.compile(r"\"[^\"\n]{0,400}\"|“[^”\n]{0,400}”|«[^»\n]{0,400}»|„[^“”\n]{0,400}[“”]")
_BLOCKQUOTE = re.compile(r"(?m)^[ \t]*>.*$")
_COMMAND = re.compile(r"(?m)^[ \t]*[$%][ \t].*$")
# lines of tool output: tracebacks, stack frames, test results, log records. Within one line only ([ \t], never \s),
# so a run of blank lines costs one pass
_LOGLINE = re.compile(r"(?m)^.*(?:Traceback \(most recent call last\)|^[ \t]+at [\w$.<>]+\(|"
                      r"The above exception was the direct cause of the following exception|"
                      r"During handling of the above exception, another exception occurred|"
                      r"File \"[^\"\n]+\", line \d+|^[ \t]*(?:ERROR|WARN(?:ING)?|INFO|DEBUG|FATAL|FAILED|PASSED|E  )\b|"
                      r"^[ \t]*\d{4}-\d\d-\d\d[T ]\d\d:\d\d|^[ \t]*\w+(?:\.\w+)*(?:Error|Exception|Warning):[ \t]).*$")
_MARKER = re.compile(r"(?i)\[\s*firefly\s*>\s*devkit(?:\s*·[^\]\n]*)?\]")
# one character class per gap: two runs side by side ([ \t]* \** [ \t]*) trade characters when no star is there
_LABEL = re.compile(r"(?im)^([ \t]*[-*•][ \t]+)(?:\*+[ \t]*)?(?:done|check|progress|crew|you|next)[ \t*]*:[ \t*]*|"
                    r"needs from the tech lead[ \t]*:")
_WORD = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)*")
# a token with a digit or an underscore is an identifier (call_29e1bebf…, a hash, snake_case), never prose: its letter
# runs ("e", "a") would read as function words. Linear: the lookahead runs once per token, from its first character
_IDENT = re.compile(r"(?<!\w)(?=\w*[\d_])\w+")
# Codex's message for the developer's answers to an agent's questions: JSON with each question, its answer and a call id
_REPLY = ("<send_user_message_question_reply>", "</send_user_message_question_reply>")


def _answers(block: str) -> list:
    """The answers in one reply block's JSON ([{"question": …, "answer": …}]); [] when it is no such JSON."""
    try:
        items = core.load_json(block)
    except ValueError:
        return []
    found = []
    for item in items if isinstance(items, list) else [items]:
        answer = item.get("answer") if isinstance(item, dict) else None
        found += [a for a in (answer if isinstance(answer, list) else [answer]) if isinstance(a, str)]
    return found


def _with_answers(text: str) -> str:
    """The text with each Codex reply block (_REPLY) replaced by the developer's answers in it, one per line: the
    question is the agent's words and the ids are no prose. An unclosed block runs to the end."""
    start, end = _REPLY
    out, at = [], 0
    while True:
        i = text.find(start, at)
        if i < 0:
            out.append(text[at:])
            return "".join(out)
        j = text.find(end, i)
        out += [text[at:i], "\n" + "\n".join(_answers(text[i + len(start):j if j >= 0 else len(text)])) + "\n"]
        if j < 0:
            return "".join(out)
        at = j + len(end)


def _without_fences(text: str) -> str:
    """The text without its fenced code blocks (an unclosed one runs to the end), in one pass over the lines."""
    out, fence = [], None
    for ln in text.split("\n"):
        m = _FENCE.match(ln)
        if fence is None:
            if m:
                fence = m.group(1)
            else:
                out.append(ln)
        elif m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not ln[m.end():].strip():
            fence = None
    return "\n".join(out)


def _without_tagged(text: str) -> str:
    """The text without hook and harness blocks (<system-reminder>…</system-reminder>), found with str.find so an
    unclosed one costs one pass: it and what follows are dropped."""
    for tag in _TAGGED:
        start, end, parts, at = f"<{tag}>", f"</{tag}>", [], 0
        while True:
            i = text.find(start, at)
            if i < 0:
                parts.append(text[at:])
                break
            parts.append(text[at:i])
            j = text.find(end, i)
            if j < 0:
                break
            at = j + len(end)
        text = " ".join(parts)
    return text


def prose(text: str) -> str:
    """The text without what is not the writer's own prose."""
    text = _without_tagged(_without_fences(_with_answers((text or "")[:MAX_TEXT].replace("’", "'"))))
    for pat in (_LOGLINE, _SPAN, _URL, _PATH, _QUOTED, _BLOCKQUOTE, _COMMAND, _MARKER, _TAG,  # whole log lines first
                _IDENT):
        text = pat.sub(" ", text)
    return _LABEL.sub(lambda m: m.group(1) or " ", text)


def _scores(text: str) -> tuple:
    """(scores by language, words read) over the prose of `text`."""
    return _count(prose(text))


def _count(body: str, pair: tuple = ()) -> tuple:
    """(scores by language, words read) over prose. With `pair`, two languages: only what tells them apart counts,
    the words one of them has and the other has not, each for that one (_decide)."""
    scores = {}

    def add(langs, weight):
        if pair and (pair[0] in langs) == (pair[1] in langs):
            return  # both leaders have it, or neither: it tells them nothing apart
        for lang in langs:
            if not pair or lang in pair:
                scores[lang] = scores.get(lang, 0.0) + weight / len(langs)

    words = _WORD.findall(body.lower())
    for w in words:
        langs = _INDEX.get(w)
        if langs:
            add(langs, 1.0)
        elif "'" in w:
            head, _, tail = w.partition("'")
            if head + "'" in _ELISIONS:
                add(_ELISIONS[head + "'"], 1.0)
            if tail in _INDEX:
                add(_INDEX[tail], 1.0)
        for end, langs_, weight in _ENDINGS:
            if len(w) > len(end) + 2 and w.endswith(end):
                add(langs_, weight)
                break
        for ch, langs_ in _LETTERS:
            if ch in w:
                add(langs_, 0.5)
                break
    if "l·l" in body.lower():
        add(("ca",), 1.0)
    return scores, len(words)


def _ranked(scores: dict) -> list:
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))


MIN_WORDS, MIN_SCORE, MARGIN = 3, 2.0, 1.8
# "Translate this: Hola equipo, …": two or more words without a colon, then ": " and the text they introduce (one
# pass per line). One word before the colon is a label ("Problema:", "Note:"): the sentence after it is the writer's.
_INTRO = re.compile(r"([^\s:]+(?:[ \t]+[^\s:]+)+):[ \t]+(\S.*)")
_PARAGRAPHS = re.compile(r"\n[ \t]*\n\s*")
_SENTENCE_END = (".", ",", ";", "!", "¡", "…")


def _own_and_introduced(body: str) -> tuple:
    """(the developer's own words, the text they bring to work on): a pasted email, log or strings is what the
    message is about, not what it is written in. Introduced text is the rest of a line after two or more words and
    ": ", every line after a line that ends with ":", and every paragraph after a first one that ends with ":" or "?"
    or is a bare instruction of one to three words ("translate")."""
    paragraphs = [x for x in _PARAGRAPHS.split(body.strip()) if x.strip()]
    if len(paragraphs) > 1:
        first = paragraphs[0].strip()
        bare = len(_WORD.findall(first)) <= MIN_WORDS and not first.endswith(_SENTENCE_END)
        if first.endswith((":", "?")) or bare:
            own, _ = _own_and_introduced(first)
            return own, "\n\n".join(paragraphs[1:])
    own, introduced, after = [], [], False
    for ln in body.split("\n"):
        if after:
            introduced.append(ln)
            continue
        m = _INTRO.match(ln.strip())
        if m:
            own.append(m.group(1))
            introduced.append(m.group(2))
        else:
            own.append(ln)
        after = ln.rstrip().endswith(":")
    return "\n".join(own), "\n".join(introduced)


SHORT, CLOSE, BROUGHT = "short", "close", "brought"  # why a message gives no language
LEANS = "leans"  # a close call that the words telling the two leaders apart give to the first: wanted lets the
#                  conversation's language win it


APART = 0.5  # what the leader of a close call needs of its own, with nothing of the second's, to win it


def _decide(scores: dict, n: int, body: str = "") -> tuple:
    """(the leading language, "") when it leads clearly, else (None, SHORT) for too little prose to tell or (None,
    CLOSE) for a close call. A close call between two languages that share many words (Spanish typed without accents
    and Portuguese) goes to the leader, as (leader, LEANS), when, of the words that tell the two apart, the leader has
    some (APART) and the second has none: "la" and "deberian" are Spanish, and nothing in the text is Portuguese
    alone."""
    ranked = _ranked(scores)
    if n < MIN_WORDS or not ranked or ranked[0][1] < MIN_SCORE:
        return None, SHORT
    best, top = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    if top >= MARGIN * second:
        return best, ""
    apart = _count(body, (best, ranked[1][0]))[0] if body else {}
    return (best, LEANS) if apart.get(best, 0.0) >= APART and not apart.get(ranked[1][0]) else (None, CLOSE)


def _reading(text: str) -> tuple:
    """(language, "") when the message names it clearly, (language, LEANS) when it only leans to it in a close call,
    or (None, why): SHORT ("ok", "continúa", a command), CLOSE, or BROUGHT (the message brings text to work on, and
    the developer's own words around it cannot tell)."""
    body = prose(text)
    own, introduced = _own_and_introduced(body)
    if not introduced.strip():
        return _decide(*_count(body), body)
    lang, why = _decide(*_count(own), own)
    return (lang, why) if lang else (None, BROUGHT)


def _close_pair(text: str) -> frozenset:
    """The two languages that lead the words _reading decides on (the developer's own when the message brings text
    to work on): those a close call is between."""
    own, introduced = _own_and_introduced(prose(text))
    return frozenset(x for x, _ in _ranked(_count(own if introduced.strip() else prose(text))[0])[:2])


# A message too short for prose to decide ("¿cómo vamos?", "ok") is read again with these: everyday words of a short
# turn that are no function words, and the accented letters several languages share. They count only there.
_SHORT_WORDS = {
    "es": "vamos seguimos falta faltan queda quedan perfecto adelante listo hola bueno has",
    "pt": "vamos seguimos falta obrigado obrigada beleza ótimo",
    "fr": "oui alors ça voilà allez",
    "it": "grazie allora avanti andiamo bene",
    "de": "weiter gut genau fertig dank",
    "ca": "endavant anem",
    "nl": "verder goed dank",
}
_SHORT_INDEX = _index(_SHORT_WORDS)
_SHORT_LETTERS = (("á", ("es", "pt")), ("í", ("ca", "es", "pt")), ("ó", ("ca", "es", "pt")), ("ú", ("ca", "es", "pt")),
                  ("ç", ("ca", "fr", "pt")))
_SPANISH_MARKS = ("¿", "¡")


def _short_reading(text: str) -> tuple:
    """A message too short for its prose to decide: (the language its words or marks name, or None; the languages it
    has words or marks of, maybe none). One language names it when it has a whole word's weight and no other language
    has any ("sigue", "how's it going?"), or when Spanish leads a message with ¿ or ¡ ("¿cómo vamos?")."""
    body = prose(text)
    scores, _ = _count(body)

    def add(langs, weight):
        for lang in langs:
            scores[lang] = scores.get(lang, 0.0) + weight / len(langs)

    for w in _WORD.findall(body.lower()):
        if w in _SHORT_INDEX:
            add(_SHORT_INDEX[w], 1.0)
        for ch, langs in _SHORT_LETTERS:
            if ch in w:
                add(langs, 0.5)
                break
    marked = any(m in body for m in _SPANISH_MARKS)
    if marked:
        add(("es",), 1.0)
    ranked = _ranked(scores)
    heard = frozenset(lang for lang, score in ranked if score > 0)
    if ranked:
        best, top = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else 0.0
        if (top >= 1.0 and not second) or (marked and best == "es" and top >= MARGIN * second):
            return best, heard
    return None, heard


def detect(text: str):
    """The language a developer's message is written in ("es"), or None when unsure. When it brings text to work on
    (an email to translate, strings to check, output to read), only the developer's own words decide. The leading
    language is the answer or nothing: English leading never gives another language."""
    return _reading(text)[0]


SURE_WORDS, SURE_SCORE, SURE_SHARE = 12, 4.0, 0.2


def other_language(text: str, want: str):
    """The language a reply's prose is surely written in when it is not `want`, else None: never on a short reply,
    or when `want` is clearly present too (a Spanish reply that quotes English output, Catalan read close to
    Spanish). The name is the leading language; what is sure is that the reply is not in `want`."""
    scores, n = _scores(text)
    ranked = _ranked(scores)
    if n < SURE_WORDS or not ranked:
        return None
    best, top = ranked[0]
    if best == want or top < SURE_SCORE or scores.get(want, 0.0) >= max(1.5, SURE_SHARE * top):
        return None
    return best


# ---------------------------------------------------------------------------------- the developer's messages
_NOT_HUMAN = ("<task-notification", "[SYSTEM NOTIFICATION", "<system-reminder", "<agent-message", "Caveat:",
              "<local-command-stdout", "[Request interrupted")
CHUNK = 256 << 10
MAX_BYTES = 2 << 20  # how far back the developer's earlier messages are read


# What Codex puts in a user message besides the developer's words, one block per content part: the AGENTS.md rules,
# the environment, a Stop hook's prompt and the page an app shows (Codex 0.167).
_CODEX_BLOCKS = ("# AGENTS.md instructions", "<environment_context", "<hook_prompt", "<external_codex_apps_")


def _human(e: dict):
    """(where, the developer's own words) in one transcript line, or None (tool results, hook context, notifications).
    `where` is "item" for a Codex user response_item and "event" for a Codex user_message event: Codex before 0.167
    wrote each message as both, 0.167 only as the response_item."""
    p = e.get("payload") if isinstance(e.get("payload"), dict) else {}
    if e.get("type") == "user" and not (e.get("isMeta") or e.get("isCompactSummary") or e.get("isSidechain")):
        where, content = "claude", (e.get("message") or {}).get("content")
        if isinstance(content, list):
            content = "\n".join(str(c.get("text") or "") for c in content
                                if isinstance(c, dict) and c.get("type") == "text")
        text = content if isinstance(content, str) else ""
    elif e.get("type") == "event_msg" and p.get("type") == "user_message":
        where, text = "event", str(p.get("message") or "")
    elif e.get("type") == "response_item" and p.get("type") == "message" and p.get("role") == "user":
        parts = [str(c.get("text") or "") for c in p.get("content") or []
                 if isinstance(c, dict) and c.get("type") == "input_text"]
        where, text = "item", "\n".join(t for t in parts if not t.lstrip().startswith(_CODEX_BLOCKS))
    else:
        return None
    text = _without_tagged(text[:MAX_TEXT]).strip()
    if not text or text.startswith(_NOT_HUMAN):
        return None
    return where, text


def _lines_backward(path, max_bytes: int = MAX_BYTES):
    """The lines of a file from the last one up, reading at most `max_bytes` from its end."""
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        pos = fh.tell()
        floor = max(0, pos - max_bytes)
        rest = b""  # the start of the line the later chunk began inside
        while pos > floor:
            step = min(CHUNK, pos - floor)
            pos -= step
            fh.seek(pos)
            parts = (fh.read(step) + rest).split(b"\n")
            rest = parts[0]
            yield from reversed(parts[1:])
        if floor == 0 and rest:  # the file's first line; past the limit it is a cut one, never read
            yield rest


def developer_messages(transcript, max_bytes: int = MAX_BYTES):
    """The developer's messages in a Claude Code transcript or a Codex rollout, newest first. Nothing on any error."""
    if not transcript:
        return
    last = None
    try:
        for raw in _lines_backward(transcript, max_bytes):
            if b'"user' not in raw:
                continue
            try:
                e = core.load_json(raw.decode("utf-8", "ignore"))
            except ValueError:
                continue
            got = _human(e) if isinstance(e, dict) else None
            if not got:
                continue
            if last and {got[0], last[0]} == {"event", "item"} and got[1] == last[1]:
                last = None  # one message an older Codex wrote twice
                continue
            last = got
            yield got[1]
    except (OSError, TypeError, ValueError):
        return


def member_rollout(transcript) -> bool:
    """A Codex member's rollout (its session_meta names a parent thread): it copies the parent's history, so the
    developer's messages in it are not addressed to this agent."""
    try:
        with open(transcript, "rb") as fh:
            first = core.load_json(fh.readline(8 << 20) or b"null")
    except (OSError, TypeError, ValueError):
        return False
    p = first.get("payload") if isinstance(first, dict) and first.get("type") == "session_meta" else None
    if not isinstance(p, dict):
        return False
    src = p.get("source")
    return bool((isinstance(src, dict) and "subagent" in src) or p.get("parent_thread_id")
                or p.get("subagent_history_start_ordinal") is not None)


# ------------------------------------------------------------------------------------------ what to reply in
def setting(cfg=None) -> str:
    """devkit's `language` setting: "auto" or the locale the developer set ("es-ES")."""
    cfg = core.CFG if cfg is None else cfg
    value = str(cfg.get("language") or "").strip()
    # `dev config set` checks the value; a hand-edited one that is no locale is never echoed into the context
    return AUTO if value.lower() == AUTO or not core.LOCALE_RE.fullmatch(value) else value


def _base(locale: str) -> str:
    return re.split(r"[-_]", locale.lower())[0]


def name(lang: str) -> str:
    """"es" -> Spanish, "en-US" -> American English; an unknown locale as written."""
    key = lang.lower().replace("_", "-")
    return LOCALE_NAMES.get(key) or NAMES.get(_base(lang)) or lang


RECENT = 3  # the developer's latest messages that tell a language, which decide for a short one that names none
SENTENCE_WORDS = 5  # a message of fewer words is an answer ("The second one, please"), unless it asks something


def _sentence(text: str) -> bool:
    """The message is a sentence of the developer's own, which may change the conversation's language: a question, or
    SENTENCE_WORDS words. A shorter one is an answer, often an option's name in the language it was offered in."""
    body = prose(text).rstrip()
    return body.endswith("?") or len(_WORD.findall(body)) >= SENTENCE_WORDS


def _agent_text(e: dict) -> str:
    """What the agent wrote in one line of a Claude Code transcript or a Codex rollout, else ''."""
    p = e.get("payload") if isinstance(e.get("payload"), dict) else {}
    if e.get("type") == "assistant":
        content = (e.get("message") or {}).get("content")
    elif e.get("type") == "response_item" and p.get("role") == "assistant":
        content = p.get("content")
    else:
        return ""
    return "\n".join(str(c.get("text") or "") for c in content if isinstance(c, dict)) \
        if isinstance(content, list) else ""


def _offered(answer: str, transcript) -> bool:
    """The developer's message `answer` is only words the agent had just written: the name of an option it offered.
    Read from the agent's messages between it and the developer's message before it."""
    said = " ".join(_WORD.findall(answer.lower()))
    if not (said and transcript):
        return False
    texts = []
    try:
        for raw in _lines_backward(transcript):
            if b'"user' not in raw and b'"assistant"' not in raw:
                continue
            try:
                e = core.load_json(raw.decode("utf-8", "ignore"))
            except ValueError:
                continue
            if not isinstance(e, dict):
                continue
            human = _human(e)
            if human and human[1] == answer.strip():
                texts = []  # the answer itself, at the end of its turn: what came after it is the reply to it
            elif human:
                break
            else:
                texts.append(_agent_text(e))
    except (OSError, TypeError, ValueError):
        return False
    return any(f" {said} " in f" {' '.join(_WORD.findall(t.lower()))} " for t in texts)


def _recent(messages, heard=frozenset()) -> str:
    """The language most of the developer's RECENT latest messages that tell one are in (newest first; a tie goes to
    the newest), among `heard` when the short message they decide for has words of some languages: it never asks for
    a language it has no word of. None when none tells. A message with prose that cannot tell ends the look back: an
    older message never decides past it. A short answer (not a _sentence) tells one only when no sentence does."""
    told, answers = [], []
    for text in messages:
        lang, why = _reading(text)
        if not lang and why == SHORT:
            lang = _short_reading(text)[0]
            if not lang:
                continue
        if not lang:
            break
        (told if _sentence(text) else answers).append(lang)
        if len(told) == RECENT:
            break
    told = told or answers[:RECENT]
    votes = [lang for lang in told if not heard or lang in heard]
    return max(dict.fromkeys(votes), key=votes.count) if votes else None  # max keeps the newest of equal counts


def wanted(prompt=None, transcript=None, cfg=None) -> tuple:
    """(language, how) the reply must be in: ("fr", "set") for a set locale; ("es", "latest") from the developer's
    latest message, its prose or, when it is too short for that, its words and marks ("¿cómo vamos?");
    ("es", "earlier") when the latest names another language than the conversation's but is a short answer
    (_sentence) or only the name of an option the agent offered (_offered), when it is short and names no language
    ("ok", "go on", "como vamos?", which is Spanish and Portuguese alike), or when it is a close call between two
    languages: the language of most of the recent messages that tell one (_recent), among the two of the close call,
    or for a short question the languages it has words of, while a short answer or continuation follows them
    whatever its words; ("pt", "earlier") too when the latest only leans to the other of two close languages (LEANS)
    and the recent messages are in this one; (None, "") when nothing
    tells, and when the latest brings text to work on that the developer's own words cannot place: an older message
    never decides for that."""
    value = setting(cfg)
    if value != AUTO:
        return _base(value), "set"
    earlier = developer_messages(transcript)  # newest first
    latest = prompt if prompt and not prompt.lstrip().startswith(_NOT_HUMAN) else next(earlier, None)
    if latest is None:
        return None, ""
    lang, why = _reading(latest)
    if lang and why == LEANS:  # it only leans to `lang`: a conversation in the other of the two keeps its language
        earlier, again = itertools.tee(earlier)
        before = _recent(earlier, _close_pair(latest))
        if before and before != lang:
            return before, "earlier"
        earlier = again
    if lang:
        return _switch(lang, latest, earlier, transcript)
    if why == CLOSE:  # unclear between two languages: the earlier messages decide, between those two only
        lang = _recent(earlier, _close_pair(latest))
        return (lang, "earlier") if lang else (None, "")
    if why != SHORT:  # text to work on: only a message too short to tell leaves it to its words, then earlier ones
        return None, ""
    lang, heard = _short_reading(latest)
    if lang:
        return _switch(lang, latest, earlier, transcript)
    # a short question may change the language, so it asks only for one it has words of ("como vamos?"); a short
    # answer or continuation ("go on", "continúa") follows the earlier messages whatever its few words are, as
    # _switch does for one whose words name a language
    lang = _recent(earlier, heard if _sentence(latest) else frozenset())
    return (lang, "earlier") if lang else (None, "")


def _switch(lang: str, latest: str, earlier, transcript) -> tuple:
    """wanted's answer for a latest message that names `lang`: the conversation keeps its own language (_recent) when
    the message is a short answer or the name of an option the agent offered, else it is in `lang` from here."""
    if _sentence(latest) and not _offered(latest, transcript):
        return lang, "latest"
    before = _recent(earlier)
    return (before, "earlier") if before and before != lang else (lang, "latest")


def prompt_line(prompt: str, transcript=None, cfg=None) -> str:
    """The UserPromptSubmit line that says what to reply in; '' when it is English. It names a language only, never
    the developer's words."""
    value = setting(cfg)
    lang, how = wanted(prompt, transcript, cfg)
    if not lang or lang == "en":
        return ""
    who = name(lang)
    if how == "set":
        return (f"devkit · devkit's language is set to {value}: reply in {who} whatever language the developer "
                f"writes in ({STAYS})")
    said = "wrote" if how == "latest" else "has been writing"
    return f"devkit · the developer {said} in {who}: reply in {who} ({STAYS})"


def session_line(cfg=None) -> str:
    """The session-start line for a set locale; '' with auto (each prompt gets its own line)."""
    value = setting(cfg)
    if value == AUTO:
        return ""
    return (f"Language: this developer set devkit's language to {value}: reply in {name(value)} whatever language "
            f"they write in; code, comments, commits, PRs, docs and devkit's records stay in American English unless "
            f"they ask otherwise.")
