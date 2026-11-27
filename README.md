<img src=".github/banner.png" alt="Svara: song translation, by Summer Rise Studios" width="100%">

<p>
  <a href="LICENSE"><img alt="License: AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-ff7445?style=flat-square"></a>
  <img alt="Status: v1 prototype" src="https://img.shields.io/badge/status-v1%20prototype-5e5a53?style=flat-square">
  <a href="https://github.com/summerrise-studios/svara/actions/workflows/tests.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/summerrise-studios/svara/tests.yml?branch=main&label=tests&style=flat-square"></a>
  <a href="https://www.summerrise.studio"><img alt="Website: summerrise.studio" src="https://img.shields.io/badge/web-summerrise.studio-11100f?style=flat-square"></a>
</p>

# Svara

**Translate the feeling, not just the words.**

Svara is researching how a song can keep its rhythm, rhyme, and emotion as it crosses languages, starting with Telugu to English.

## What we're working on

A translated song has to get three things right at once:

- **Rhythm:** the new line has to fit the melody it's sung to.
- **Rhyme:** the rhyme scheme should survive the change of language.
- **Emotion:** the feeling of the original has to carry over, not just its dictionary meaning.

## The prototype

Svara translates a Telugu song into English you can sing to the same tune. It
splits the work in two:

- **A language model writes the lines.** For every Telugu line it drafts a
  literal meaning and a singable English line.
- **Svara measures them.** It counts Telugu aksharas (syllables), marks
  laghu/guru weights, prāsa and end rhyme, then counts English syllables and
  flags every line that is too long or short, breaks a refrain, loses a rhyme,
  only sounds the Telugu out instead of translating it, or ends on a word like
  "the" or "and" that can't take the held last note.
- **The loop revises.** Flagged lines go back to the model with the count of
  every word, and Svara keeps the best version of each line from any round, so
  a revision never makes the song worse. Refrains are copied by code.

The result is a table a lyricist can review: original, meaning, singable line,
syllables against target, rhyme, and notes on what was traded away. See the
worked example, Annamacharya's *Brahmam Okkate*:
[song](examples/brahmam-okkate/song.te.txt) ·
[translation](examples/brahmam-okkate/translation.json) ·
[report](examples/brahmam-okkate/report.md).

### Try it

Needs Python 3.10 or newer. The core has no other dependencies.

```bash
git clone https://github.com/summerrise-studios/svara.git
cd svara
pip install -e ".[claude]"
svara serve                                   # the workbench, in your browser
svara translate songs/my-song.te.txt          # writes translation.json and report.md
```

`svara serve` opens a local workbench: paste a song, press *Translate with
AI*, then edit any singable line and watch its syllable count, rhyme and fit
update as you type. Download the result as `translation.json` or `report.md`.

The tools that need no model at all:

```bash
svara analyse examples/brahmam-okkate/song.te.txt
svara check examples/brahmam-okkate/song.te.txt examples/brahmam-okkate/translation.json
svara report examples/brahmam-okkate/song.te.txt examples/brahmam-okkate/translation.json
```

### Which model writes the lines

| Backend | How to use it | Notes |
|---|---|---|
| Claude (default when configured) | set `ANTHROPIC_API_KEY`, `--llm claude` | Claude Opus 5.5 with adaptive thinking and structured outputs. The quality path. |
| Gemini (free tier) | set `GEMINI_API_KEY` from [Google AI Studio](https://aistudio.google.com/api-keys), `--llm gemini` | gemini-3.5-flash by default. On the example song every line was faithful and fit the tune on the first draft, in about 20 seconds. |
| Ollama (local, free) | install [Ollama](https://ollama.com), `ollama pull qwen3:8b`, `--llm ollama` | Runs offline on a laptop GPU. Small models translate Telugu poorly; see Limits. |
| Claude Code | open the repo in Claude Code: *"Use the svara skill to translate songs/my-song.te.txt"* | The [`svara` skill](.claude/skills/svara/SKILL.md) runs the same draft, check and revise loop. |

`--llm auto` (the default) uses Claude when credentials are set, then Gemini when
`GEMINI_API_KEY` is set, then Ollama. `--model` picks a different model, `--rounds` sets how many revise
passes to run (default 3).

For more accurate English syllables and rhymes, install the CMU Pronouncing
Dictionary extra: `pip install -e ".[cmu]"`.

### Limits

- The checker measures form, not meaning. A line can fit perfectly and still
  say the wrong thing, so a person who knows Telugu has to read the meaning
  column. Sing every line before it is final.
- Small local models (7 to 8 billion parameters) know little Telugu. We tried
  qwen3:8b, qwen2.5:7b and llama3.1:8b on the example song: all three sounded
  the Telugu out in Latin letters instead of translating it, and the checker
  rejects those lines. Ollama keeps the whole loop offline, but use Claude or
  Gemini for drafts you mean to keep.
- English syllables are counted by a spelling heuristic unless the CMU extra is
  installed, so a count can be off by one. Hyphenate a word to force its split.
- Telugu weights follow classical rules, simplified: conjuncts only count
  inside a word, and the రేఫ exceptions aren't modelled.
- It matches syllable counts, not the melody. We tested whether English
  stresses should land on the Telugu long (guru) syllables, and they don't
  need to: a careful hand translation of the example put its stresses on short
  syllables about as often as chance would. In a song the tune decides which
  notes are long, so stress has to be checked against the melody itself, read
  from a recording or a score. That is the next research step.
- Only use lyrics you own, have permission for, or that are in the public domain.

## Status

**v1 prototype.** Analysis, checking, the translate loop and the workbench
work end to end and are tested. Watch this repository, or
[join the list](https://www.summerrise.studio/#contact) to hear about demos,
releases and research notes.

## Contributing

Ideas, feedback, and research pointers are welcome: [open an issue](https://github.com/summerrise-studios/svara/issues/new/choose). Please read the [contributing guide](https://github.com/summerrise-studios/.github/blob/main/CONTRIBUTING.md) and [code of conduct](https://github.com/summerrise-studios/.github/blob/main/CODE_OF_CONDUCT.md) first. To report a security problem, follow the [security policy](https://github.com/summerrise-studios/.github/blob/main/SECURITY.md).

## License

Svara is open source under the [GNU Affero General Public License v3.0](LICENSE).
You can use, study, change, and share it. If you run a modified version as a
network service, you must offer its users the source code of your changes.

For hosted plans, support, or commercial licensing, contact
[jampanikomal@summerrise.studio](mailto:jampanikomal@summerrise.studio).

---

Built by [Summer Rise Studios](https://www.summerrise.studio) · [LinkedIn](https://www.linkedin.com/company/summerrise-studios) · [X](https://x.com/SummerRiseStudi) · [Instagram](https://www.instagram.com/summerrisestudios/)
