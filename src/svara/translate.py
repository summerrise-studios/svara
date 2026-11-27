"""Draft a singable translation with a language model, then check and revise it.

The model writes; the checker measures. Each round the model sees exactly
which lines miss their syllable target, break a refrain or lose a rhyme, with
the syllable count of every word as Svara counts it, and rewrites only those
lines. For every line we keep the best version seen in any round, so a
revision can never make the song worse.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable

from . import english
from .check import Result, check
from .llm import LLM
from .song import Song, brief

SYSTEM = """You are a lyricist who translates Telugu songs into English that can be \
sung to the same tune. You care about three things at once: rhythm (each English \
line must have about as many syllables as the Telugu line has aksharas), rhyme \
(lines that end alike in Telugu should end on the same English sound) and emotion \
(the feeling of the original, not only its dictionary meaning).

Rules:
- "meaning" is a faithful, literal English translation of the Telugu line, for a \
reviewer. Do not pretty it up.
- "singable" is natural English to sing: real English words that carry the \
meaning, never the Telugu sounded out in Latin letters. Hit the line's \
target_syllables. End every line on a word that carries meaning, never on \
"the", "and", "of" or "my": the last syllable is the held note. Write \
ordinary English words whole, without hyphens.
- If a line has repeat_of set, its singable text must be exactly the same as that \
earlier line's.
- Lines with the same end_rhyme letter should end on the same English sound. \
Keeping one repeated end word is often the strongest choice.
- Vocables (tandanana, ahaa, la la) stay as sung. Hyphenate them (tan-da-na-na) \
so each part counts as one syllable, and set sung_as_is to true for those lines \
only. Every other line has sung_as_is false.
- "notes" says briefly what you traded away when meaning, syllables and rhyme \
pulled in different directions. Leave it empty when nothing was traded.
- Use plain English words. No stage directions, no quotation marks around lines."""

LINE_SCHEMA = {
    "type": "object",
    "properties": {
        "n": {"type": "integer"},
        "meaning": {"type": "string"},
        "singable": {"type": "string"},
        "notes": {"type": "string"},
        "sung_as_is": {"type": "boolean"},
    },
    "required": ["n", "meaning", "singable", "notes", "sung_as_is"],
    "additionalProperties": False,
}

DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {"type": "array", "items": LINE_SCHEMA},
        "notes": {"type": "string"},
    },
    "required": ["lines", "notes"],
    "additionalProperties": False,
}

REVISE_SCHEMA = {
    "type": "object",
    "properties": {"lines": {"type": "array", "items": LINE_SCHEMA}},
    "required": ["lines"],
    "additionalProperties": False,
}


@dataclass
class Round:
    n: int
    summary: dict
    flagged: list[int]


@dataclass
class Outcome:
    translation: dict
    result: Result
    rounds: list[Round] = field(default_factory=list)


def counted(line: str) -> str:
    """'the Highest Truth' -> 'the(1) Highest(2) Truth(1) = 4'."""
    ws = english.words(line)
    parts = [f"{w}({english.word_syllables(w)})" for w in ws]
    return f"{' '.join(parts)} = {english.syllables(line)}"


def _brief_text(song: Song) -> str:
    b = brief(song)
    rows = []
    for ln in b["lines"]:
        rows.append({
            "n": ln["n"],
            "section": ln["section"],
            "telugu": ln["telugu"],
            "aksharas": ln["aksharas"],
            "target_syllables": ln["target_syllables"],
            "weights": ln["weights"],
            "end_rhyme": ln["end_rhyme"],
            "repeat_of": ln["repeat_of"],
        })
    head = {"title": b["title"], "credit": b["meta"].get("credit", "")}
    return json.dumps(head, ensure_ascii=False) + "\n" + "\n".join(
        json.dumps(r, ensure_ascii=False) for r in rows
    )


def draft_prompt(song: Song, tolerance: int) -> str:
    return (
        "Translate this Telugu song. Each JSON line below is one sung line with its "
        f"target syllable count (stay within ±{tolerance}), its laghu/guru weights "
        "(I = light, U = heavy), its end-rhyme letter (- means no partner) and "
        "repeat_of for refrains.\n\n"
        f"{_brief_text(song)}\n\n"
        "Return every line, in order, with n, meaning, singable, notes and "
        "sung_as_is, plus "
        "overall notes on the song."
    )


def revise_prompt(song: Song, result: Result, flagged: list[int]) -> str:
    by_n = {r.n: r for r in result.lines}
    lines_by_n = {ln.n: ln for ln in song.lines}
    out = [
        "Some lines of your singable translation miss their targets. Rewrite only "
        "the lines listed below. Keep the meaning and feeling; change words, not "
        "ideas. Syllables are counted per word as shown, so you can see exactly "
        "where the count comes from.",
        "",
    ]
    for n in flagged:
        r, ln = by_n[n], lines_by_n[n]
        # No romanization here: small models copy it into the "translation".
        out.append(f"Line {n}: {ln.text}")
        out.append(f"  meaning: {r.meaning}")
        out.append(f"  current: {r.singable}")
        if r.singable:
            out.append(f"  counted: {counted(r.singable)}  (target {r.target})")
        for p in r.problems:
            out.append(f"  must fix: {p}")
        for w in r.warnings:
            out.append(f"  should fix: {w}")
        if ln.rhyme != "-":
            partners = [
                by_n[o.n].singable for o in song.lines
                if o.rhyme == ln.rhyme and o.n != n and by_n[o.n].singable
            ]
            if partners:
                out.append(f"  should rhyme with: {' / '.join(partners[:3])}")
        out.append("")
    out.append("Return only these lines, with n, meaning, singable, notes and sung_as_is.")
    return "\n".join(out)


def _score(r) -> tuple:
    # Lower is better: unfixed problems, then syllable distance, then warnings.
    return (len(r.problems), abs(r.actual - r.target) if r.singable else 99, len(r.warnings))


def _apply_refrains(song: Song, lines: dict[int, dict]) -> None:
    for ln in song.lines:
        if ln.repeat_of is not None and ln.repeat_of in lines:
            src = lines[ln.repeat_of]
            d = lines.setdefault(ln.n, {"n": ln.n})
            d["singable"] = src.get("singable", "")
            d.setdefault("meaning", src.get("meaning", ""))
            if not d.get("meaning"):
                d["meaning"] = src.get("meaning", "")


def _clean(entry: dict) -> dict:
    return {
        "n": int(entry["n"]),
        "meaning": str(entry.get("meaning", "")).strip(),
        "singable": str(entry.get("singable", "")).strip().strip('"'),
        "notes": str(entry.get("notes", "")).strip(),
        "sung_as_is": bool(entry.get("sung_as_is", False)),
    }


def _translation(song: Song, lines: dict[int, dict], llm: LLM, tolerance: int, notes: str) -> dict:
    return {
        "title": song.title,
        "translator": f"{llm.describe()} via svara translate. Draft for a human lyricist to review.",
        "tolerance": tolerance,
        "lines": [lines.get(ln.n, {"n": ln.n, "meaning": "", "singable": "", "notes": "", "sung_as_is": False}) for ln in song.lines],
        "notes": notes,
    }


def translate(
    song: Song,
    llm: LLM,
    rounds: int = 3,
    tolerance: int = 1,
    log: Callable[[str], None] = lambda s: None,
) -> Outcome:
    """Draft, then up to ``rounds`` check-and-revise passes."""
    valid = {ln.n for ln in song.lines}
    log(f"drafting {len(song.lines)} lines with {llm.describe()}")
    draft = llm.json(SYSTEM, draft_prompt(song, tolerance), DRAFT_SCHEMA)
    lines = {}
    for e in draft.get("lines", []):
        try:
            c = _clean(e)
        except (KeyError, TypeError, ValueError):
            continue
        if c["n"] in valid:
            lines[c["n"]] = c
    _apply_refrains(song, lines)
    notes = str(draft.get("notes", "")).strip()

    translation = _translation(song, lines, llm, tolerance, notes)
    result = check(song, translation, tolerance)
    best = {r.n: (r, dict(lines.get(r.n, {}))) for r in result.lines}
    history = [Round(0, result.summary(), [r.n for r in result.lines if r.status != "ok"])]
    log(f"draft: {_fmt(result.summary())}")

    for i in range(1, rounds + 1):
        # Refrain copies are fixed by code, so only ask about lines that own their words.
        flagged = [
            r.n for r in result.lines
            if r.status != "ok" and song.lines[r.n - 1].repeat_of is None
        ]
        if not flagged:
            break
        log(f"round {i}: revising lines {', '.join(map(str, flagged))}")
        reply = llm.json(SYSTEM, revise_prompt(song, result, flagged), REVISE_SCHEMA)
        for e in reply.get("lines", []):
            try:
                c = _clean(e)
            except (KeyError, TypeError, ValueError):
                continue
            if c["n"] in flagged:
                if not c["meaning"]:
                    c["meaning"] = lines.get(c["n"], {}).get("meaning", "")
                lines[c["n"]] = c
        _apply_refrains(song, lines)
        result = check(song, _translation(song, lines, llm, tolerance, notes), tolerance)
        # Keep the best version of every line seen so far.
        for r in result.lines:
            if _score(r) < _score(best[r.n][0]):
                best[r.n] = (r, dict(lines[r.n]))
        lines = {n: dict(v[1]) for n, v in best.items() if v[1]}
        _apply_refrains(song, lines)
        result = check(song, _translation(song, lines, llm, tolerance, notes), tolerance)
        history.append(Round(i, result.summary(), flagged))
        log(f"round {i}: {_fmt(result.summary())}")

    translation = _translation(song, lines, llm, tolerance, notes)
    return Outcome(translation=translation, result=check(song, translation, tolerance), rounds=history)


def _fmt(s: dict) -> str:
    return f"{s['ok']} ok, {s['warn']} to check, {s['fix']} to fix"
