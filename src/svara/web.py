"""A local web workbench for Svara: paste a song, translate it, edit and re-check live.

Standard library only. Run ``svara serve`` and open http://127.0.0.1:8765.
The server binds to localhost by default; it is a single-user tool, not a
public service.
"""

from __future__ import annotations

import json
import threading
import uuid
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path

from . import song as song_mod
from .check import check
from .llm import LLMError, pick
from .report import markdown
from .translate import counted, translate

MAX_BODY = 1_000_000
JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()


def _example() -> dict:
    """The worked example and its reviewed translation (present in a source checkout)."""
    root = Path(__file__).resolve().parents[2] / "examples" / "brahmam-okkate"
    if (root / "song.te.txt").exists():
        out = {"text": (root / "song.te.txt").read_text(encoding="utf-8"), "translation": None}
        if (root / "translation.json").exists():
            out["translation"] = json.loads((root / "translation.json").read_text(encoding="utf-8"))
        return out
    return {"text": "# title: My song\n[pallavi]\n", "translation": None}


def _analysis(text: str) -> dict:
    s = song_mod.parse(text)
    b = song_mod.brief(s)
    return b


def _check(text: str, translation: dict) -> dict:
    s = song_mod.parse(text)
    r = check(s, translation)
    return {
        "summary": r.summary(),
        "tolerance": r.tolerance,
        "lines": [
            {
                "n": x.n, "status": x.status, "actual": x.actual, "target": x.target,
                "problems": x.problems, "warnings": x.warnings,
                "counted": counted(x.singable) if x.singable else "",
            }
            for x in r.lines
        ],
    }


def _run_job(job_id: str, text: str, rounds: int, backend: str, model: str | None) -> None:
    job = JOBS[job_id]

    def log(msg: str) -> None:
        with _LOCK:
            job["log"].append(msg)

    try:
        s = song_mod.parse(text)
        if not s.lines:
            raise LLMError("the song has no lines")
        llm = pick(backend, model)
        outcome = translate(s, llm, rounds=rounds, log=log)
        with _LOCK:
            job["translation"] = outcome.translation
            job["state"] = "done"
    except (LLMError, ValueError) as e:
        with _LOCK:
            job["state"] = "error"
            job["error"] = str(e)


class Handler(BaseHTTPRequestHandler):
    server_version = "svara"
    backend = "auto"
    model: str | None = None

    def log_message(self, fmt, *args):  # quieter console
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, code: int = 200) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}")

    def do_GET(self):  # noqa: N802
        if self.path in ("/", "/index.html"):
            html = resources.files("svara").joinpath("web.html").read_text(encoding="utf-8")
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if self.path == "/api/example":
            return self._json(_example())
        if self.path.startswith("/api/job/"):
            job = JOBS.get(self.path.rsplit("/", 1)[-1])
            if not job:
                return self._json({"error": "no such job"}, 404)
            with _LOCK:
                return self._json(dict(job))
        return self._json({"error": "not found"}, 404)

    def do_POST(self):  # noqa: N802
        # Same-origin only: the page and the API are served from this one host.
        origin = self.headers.get("Origin")
        if origin and origin.split("//", 1)[-1] != self.headers.get("Host"):
            return self._json({"error": "cross-origin request refused"}, HTTPStatus.FORBIDDEN)
        try:
            data = self._body()
            if self.path == "/api/analyse":
                return self._json(_analysis(data.get("text", "")))
            if self.path == "/api/check":
                return self._json(_check(data.get("text", ""), data.get("translation", {})))
            if self.path == "/api/report":
                s = song_mod.parse(data.get("text", ""))
                md = markdown(check(s, data.get("translation", {})))
                return self._json({"markdown": md})
            if self.path == "/api/translate":
                job_id = uuid.uuid4().hex[:12]
                JOBS[job_id] = {"state": "running", "log": [], "translation": None, "error": None}
                rounds = max(0, min(int(data.get("rounds", 3)), 6))
                threading.Thread(
                    target=_run_job,
                    args=(job_id, data.get("text", ""), rounds, data.get("backend") or self.backend, self.model),
                    daemon=True,
                ).start()
                return self._json({"job": job_id})
        except (ValueError, KeyError, TypeError) as e:
            return self._json({"error": str(e)}, 400)
        return self._json({"error": "not found"}, 404)


def serve(host: str = "127.0.0.1", port: int = 8765, backend: str = "auto",
          model: str | None = None, open_browser: bool = True) -> int:
    Handler.backend, Handler.model = backend, model
    httpd = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{port}/"
    print(f"Svara workbench on {url}  (Ctrl+C to stop)")
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0
