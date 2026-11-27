"""svara command line: analyse a Telugu song, check a draft, write a report."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import song as song_mod
from .check import Result, check, load_translation
from .report import markdown


def _print_analysis(song: song_mod.Song) -> None:
    print(f"{song.title}\n")
    section = None
    for line in song.lines:
        if line.section != section:
            section = line.section
            print(f"[{section}]" if section else "")
        a = line.analysis
        extra = f"  (repeats line {line.repeat_of})" if line.repeat_of else ""
        print(f"{line.n:>3}. {line.text}{extra}")
        print(f"     {a.split}")
        print(
            f"     {a.count} aksharas · {a.matras} mātras · {a.pattern} · "
            f"prāsa {a.prasa or '-'} · end rhyme {line.rhyme}"
        )


def _print_check(result: Result) -> None:
    for r in result.lines:
        mark = {"ok": "ok  ", "warn": "warn", "fix": "FIX "}[r.status]
        print(f"{mark} {r.n:>3}. [{r.actual}/{r.target}] {r.singable}")
        for p in r.problems:
            print(f"           - {p}")
        for w in r.warnings:
            print(f"           ~ {w}")
    s = result.summary()
    print(f"\n{s['ok']} ok, {s['warn']} to check, {s['fix']} to fix (tolerance ±{result.tolerance})")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="svara", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("analyse", aliases=["analyze"], help="syllables, weights and rhyme of each Telugu line")
    a.add_argument("song", type=Path)
    a.add_argument("--json", action="store_true", help="print the translation brief as JSON")

    c = sub.add_parser("check", help="check a draft translation against the song")
    c.add_argument("song", type=Path)
    c.add_argument("translation", type=Path)
    c.add_argument("--tolerance", type=int, help="allowed syllable difference per line (default 1)")
    c.add_argument("--json", action="store_true")

    r = sub.add_parser("report", help="write a Markdown report for a lyricist")
    r.add_argument("song", type=Path)
    r.add_argument("translation", type=Path)
    r.add_argument("--tolerance", type=int)
    r.add_argument("-o", "--output", type=Path, help="write here instead of printing")

    t = sub.add_parser("translate", help="draft, check and revise a singable translation with a language model")
    t.add_argument("song", type=Path)
    t.add_argument("-o", "--output", type=Path, help="default: translation.json next to the song")
    t.add_argument("--llm", default="auto", help="claude, gemini, ollama or auto (default)")
    t.add_argument("--model", help="model name for the chosen backend")
    t.add_argument("--rounds", type=int, default=3, help="check-and-revise rounds after the draft (default 3)")
    t.add_argument("--tolerance", type=int, default=1)
    t.add_argument("--think", action="store_true", help="let a local Ollama model think first (slower)")

    s = sub.add_parser("serve", help="open the lyricist's workbench in your browser")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--llm", default="auto")
    s.add_argument("--model")
    s.add_argument("--no-browser", action="store_true")

    args = p.parse_args(argv)
    if args.cmd == "serve":
        from . import web
        return web.serve(args.host, args.port, args.llm, args.model, open_browser=not args.no_browser)

    song = song_mod.load(args.song)

    if args.cmd == "translate":
        from .llm import LLMError, pick
        from .translate import translate

        try:
            llm = pick(args.llm, args.model, think=args.think)
            outcome = translate(song, llm, rounds=args.rounds, tolerance=args.tolerance,
                                log=lambda m: print(m, file=sys.stderr))
        except LLMError as e:
            print(f"svara: {e}", file=sys.stderr)
            return 2
        out = args.output or args.song.with_name("translation.json")
        out.write_text(json.dumps(outcome.translation, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report = out.with_name("report.md")
        report.write_text(markdown(outcome.result), encoding="utf-8")
        print()
        _print_check(outcome.result)
        print(f"\nwrote {out} and {report}")
        return 0 if outcome.result.ok else 1

    if args.cmd in ("analyse", "analyze"):
        if args.json:
            print(json.dumps(song_mod.brief(song), ensure_ascii=False, indent=2))
        else:
            _print_analysis(song)
        return 0

    result = check(song, load_translation(args.translation), args.tolerance)
    if args.cmd == "check":
        if args.json:
            print(json.dumps(
                {
                    "summary": result.summary(),
                    "lines": [
                        {"n": l.n, "status": l.status, "syllables": l.actual, "target": l.target,
                         "problems": l.problems, "warnings": l.warnings}
                        for l in result.lines
                    ],
                },
                ensure_ascii=False,
                indent=2,
            ))
        else:
            _print_check(result)
        return 0 if result.ok else 1

    text = markdown(result)
    if args.output:
        args.output.write_text(text, encoding="utf-8")
        print(f"wrote {args.output}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
