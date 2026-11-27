import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from svara import check as check_mod, llm, song, telugu, web
from svara.translate import counted, translate

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "brahmam-okkate"


class FakeLLM(llm.LLM):
    """Replays scripted replies and records the prompts it was sent."""

    def __init__(self, replies):
        super().__init__(name="fake", model="scripted")
        self.replies = list(replies)
        self.prompts = []

    def json(self, system, prompt, schema):
        self.calls += 1
        self.prompts.append(prompt)
        return self.replies.pop(0)


SONG = """# title: Test
[pallavi]
నిండార రాజు
అండనే బంటు
నిండార రాజు
"""


def entry(n, singable, meaning="m", sung=False):
    return {"n": n, "meaning": meaning, "singable": singable, "notes": "", "sung_as_is": sung}


def test_romanize_reads_like_typed_telugu():
    assert telugu.romanize("అందరికి శ్రీహరే అంతరాత్మ") == "andariki shreehare antaraatma"
    assert telugu.romanize("బ్రహ్మమొక్కటే") == "brahmamokkate"
    assert telugu.romanize("సంపద") == "sampada"


def test_transliteration_is_flagged_but_translation_is_not():
    line = "అందరికి శ్రీహరే అంతరాత్మ"
    assert check_mod.sounds_out(line, "an-da-ri-ki shree ha-re an-ta-raat-ma") > 0.8
    assert check_mod.sounds_out(line, "In all who live, the Lord is the soul") < 0.4


def test_sung_as_is_lines_may_keep_their_sounds():
    s = song.parse("[p]\nతందనాన ఆహి తందనాన\n")
    t = {"lines": [entry(1, "tan-da-na-na a-hi tan-da-na-na")]}
    assert any("sounds the Telugu out" in p for p in check_mod.check(s, t).lines[0].problems)
    t["lines"][0]["sung_as_is"] = True
    assert not any("sounds the Telugu out" in p for p in check_mod.check(s, t).lines[0].problems)


def test_example_translation_still_passes():
    s = song.load(EXAMPLE / "song.te.txt")
    t = check_mod.load_translation(EXAMPLE / "translation.json")
    assert check_mod.check(s, t).ok


def test_counted_shows_each_word():
    assert counted("the Highest Truth") == "the(1) highest(2) truth(1) = 4"


def test_loop_revises_only_flagged_lines_and_copies_refrains():
    s = song.parse(SONG)
    # Line 1 has 5 aksharas, line 2 has 5. The draft gets line 1 wrong.
    fake = FakeLLM([
        {"lines": [entry(1, "The king"), entry(2, "the servant at his side"), entry(3, "ignored")], "notes": ""},
        {"lines": [entry(1, "The king who sleeps sound")]},
    ])
    out = translate(s, fake, rounds=3)
    lines = {d["n"]: d for d in out.translation["lines"]}
    assert lines[1]["singable"] == "The king who sleeps sound"
    assert lines[3]["singable"] == lines[1]["singable"]  # refrain copied by code, not the model
    assert fake.calls == 2  # draft + one revision, then everything fits
    assert "Line 1:" in fake.prompts[1] and "Line 2:" not in fake.prompts[1]
    assert "counted:" in fake.prompts[1]
    assert out.result.ok


def test_a_worse_revision_never_replaces_a_better_line():
    s = song.parse(SONG)
    fake = FakeLLM([
        {"lines": [entry(1, "The king who sleeps"), entry(2, "a servant sleeps too")], "notes": ""},
        {"lines": [entry(1, "a")]},
        {"lines": [entry(1, "b")]},
    ])
    out = translate(s, fake, rounds=2)
    first = next(d for d in out.translation["lines"] if d["n"] == 1)
    assert first["singable"] == "The king who sleeps"


def test_parse_accepts_fenced_or_wrapped_json():
    assert llm._parse('```json\n{"a": 1}\n```') == {"a": 1}
    assert llm._parse('Here you go: {"a": 2} done') == {"a": 2}
    with pytest.raises(llm.LLMError):
        llm._parse("no json here")


def test_ollama_host_from_bind_address():
    assert llm._ollama_url("0.0.0.0:11434") == "http://127.0.0.1:11434"
    assert llm._ollama_url("") == "http://127.0.0.1:11434"
    assert llm._ollama_url("http://gpu-box:11434/") == "http://gpu-box:11434"
    assert llm._ollama_url("gpu-box") == "http://gpu-box:11434"


def test_pick_rejects_unknown_backend():
    with pytest.raises(llm.LLMError):
        llm.pick("gpt")


@pytest.fixture
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def post(url, data, headers=None):
    req = urllib.request.Request(url, json.dumps(data).encode(), {"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def test_workbench_serves_page_and_checks_live(server):
    with urllib.request.urlopen(server + "/") as r:
        assert b"Svara workbench" in r.read()
    t = {"lines": [entry(1, "The king who sleeps sound"), entry(2, "x")]}
    res = post(server + "/api/check", {"text": SONG, "translation": t})
    assert res["lines"][0]["status"] == "ok"
    assert res["lines"][1]["status"] == "fix"
    assert res["lines"][0]["counted"].endswith("= 5")


def test_workbench_refuses_cross_origin_posts(server):
    with pytest.raises(urllib.error.HTTPError) as e:
        post(server + "/api/analyse", {"text": SONG}, {"Origin": "http://evil.example"})
    assert e.value.code == 403


def test_marking_most_lines_sung_as_is_does_not_dodge_the_check():
    s = song.load(EXAMPLE / "song.te.txt")
    lines = [entry(ln.n, telugu.romanize(ln.text), sung=True) for ln in s.lines]
    r = check_mod.check(s, {"lines": lines})
    flagged = [x for x in r.lines if any("kept in Telugu sounds" in p for p in x.problems)]
    assert len(flagged) >= 8 and not r.ok
