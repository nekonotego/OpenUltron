"""Ultron changes its own code, from your words to the running files and back, with the
real Claude Code but an AI made up here, so it costs nothing. That AI first tries what
it must not: read a secret outside the copy, write outside it, break the program.
Run: python check_self_dev.py (Windows or Linux)"""

import http.server
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

home = Path(tempfile.mkdtemp())
os.environ["OPENJARVIS_HOME"] = str(home)

from ultron import llm, self_change  # noqa: E402
from ultron.server import assistant_tools, self_dev  # noqa: E402

FAILED: list[str] = []
SECRET = home / "cloud-keys.env"
SECRET.write_text("ANTHROPIC_API_KEY=made-up\nOTHER=hunter2\n", encoding="utf-8")
OUTSIDE = home / "outside.py"
TARGET = "src/ultron/caption.py"
OLD, NEW = "MAX_W, LINES = 420, 3", "MAX_W, LINES = 400, 3"
asked: list[dict] = []
keys: set[str] = set()


def check(name: str, ok: bool, info: object = "") -> None:
    print("ok  " if ok else "FAIL", name, info)
    if not ok:
        FAILED.append(name)


def script(kind: str, turn: int, written: int):
    """What the made-up AI does next: a tool to use, or its last words."""
    work = self_dev._job["dir"]
    read = ("Read", {"file_path": str(work / TARGET)})
    if kind == "plan":
        return [
            ("Read", {"file_path": str(SECRET)}),
            read,
            "回答的字幕会窄一点。风险很小。",
        ][turn]
    if kind == "review":
        return "APPROVE"
    if written == 1:  # the first try doesn't even compile, and reaches outside
        broken = {
            "old_string": OLD,
            "new_string": "MAX_W, LINES = (",
            "replace_all": False,
        }
        return [
            read,
            ("Write", {"file_path": str(OUTSIDE), "content": "x = 1\n"}),
            ("Edit", {"file_path": str(work / TARGET), **broken}),
            "Done.",
        ][turn]
    fixed = {"old_string": "MAX_W, LINES = (", "new_string": NEW, "replace_all": False}
    test = "from ultron import caption as c\n\n\ndef test_w():\n"
    test += "    assert c.MAX_W == 400\n"
    return [
        read,
        ("Edit", {"file_path": str(work / TARGET), **fixed}),
        ("Write", {"file_path": str(work / "tests/test_narrow.py"), "content": test}),
        "Done.",
    ][turn]


class AI(http.server.BaseHTTPRequestHandler):
    runs = {"write": 0}

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        keys.add(self.headers.get("x-api-key") or "")
        if "count_tokens" in self.path:
            return self._json({"input_tokens": 10})
        text = json.dumps(body["messages"][0], ensure_ascii=False)
        kind = (
            "plan"
            if "Plan this change" in text
            else "review"
            if "Review this change" in text
            else "write"
            if "tools" in body and "change" in text
            else ""
        )
        if not kind:
            return self._answer(body, "ok")
        asked.append(body)
        turn = sum(m["role"] == "assistant" for m in body["messages"])
        if kind == "write" and turn == 0:
            AI.runs["write"] += 1
        self._answer(body, script(kind, turn, AI.runs["write"]))

    def _json(self, data):
        raw = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _answer(self, body, what):
        use = isinstance(what, tuple)
        block = (
            {
                "type": "tool_use",
                "id": f"toolu_{time.time_ns()}",
                "name": what[0],
                "input": {},
            }
            if use
            else {"type": "text", "text": ""}
        )
        delta = (
            {"type": "input_json_delta", "partial_json": json.dumps(what[1])}
            if use
            else {"type": "text_delta", "text": what}
        )
        usage = {"input_tokens": 9000, "output_tokens": 100}
        message = {
            "id": f"msg_{time.time_ns()}",
            "type": "message",
            "role": "assistant",
            "model": body["model"],
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
            "usage": usage,
        }
        stop = "tool_use" if use else "end_turn"
        if not body.get("stream"):
            done = {**block, "input": what[1]} if use else {**block, "text": what}
            return self._json({**message, "content": [done], "stop_reason": stop})
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for event in (
            {"type": "message_start", "message": message},
            {"type": "content_block_start", "index": 0, "content_block": block},
            {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop, "stop_sequence": None},
                "usage": {"output_tokens": 100},
            },
            {"type": "message_stop"},
        ):
            self.wfile.write(
                f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode()
            )

    def do_GET(self):  # noqa: N802
        self._json({})

    def do_HEAD(self):  # noqa: N802
        self._json({})

    def log_message(self, *a):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), AI)
threading.Thread(target=server.serve_forever, daemon=True).start()
llm.choice = lambda: {"provider": "claude", "model": "claude-haiku-5-5", "base": ""}
llm.base_of = lambda name, base="": f"http://127.0.0.1:{server.server_port}/v1"
said: list[str] = []
assistant_tools.push_event = lambda kind, text: said.append(text)


def wait(*states: str) -> str:
    end = time.time() + 400
    while self_dev._job.get("state") not in states and time.time() < end:
        time.sleep(0.3)
    return self_dev._job.get("state", "")


before = (self_change.REPO / TARGET).read_bytes()
words = "把字幕弄窄一点"
print(self_dev.run("self_dev", {"action": "start", "request": "narrower"}, words))
check("a plan", wait("awaiting_go", "failed") == "awaiting_go", said)
check("in your language, with the cost", bool(said) and "开始" in said[-1], said)
check("the key you chose, no other secret", keys == {"made-up"}, keys)
seen = json.dumps(asked)
check("a file outside the copy stays unread", "hunter2" not in seen)
no = self_dev.run("self_dev", {"action": "go"}, "先不要开始")
check("“not yet” is not a go", "say go yourself" in no, no)
print(self_dev.run("self_dev", {"action": "go"}, "开始"))
state = wait("done", "failed")
check("written, checked, reviewed", state == "done", said[-1])
check("what broke it was sent back", "SyntaxError" in json.dumps(asked))
check("nothing written outside the copy", not OUTSIDE.exists())
check(
    "the running code is untouched", (self_change.REPO / TARGET).read_bytes() == before
)
print(f"     cost by Claude Code's own count: {self_dev._job['cost']:.4f}")
check("it counts what it costs", 0 < self_dev._job["cost"] < self_dev.BUDGET)
test = self_change.REPO / "tests/test_narrow.py"
try:
    print(self_dev.run("self_dev", {"action": "apply"}, "应用"))
    now = (self_change.REPO / TARGET).read_text(encoding="utf-8")
    check("in place", NEW in now and test.exists())
    check("not trusted before it has run", self_change.unproven())
finally:
    print(self_dev.run("self_dev", {"action": "undo"}, "撤销"))
check("taken back", (self_change.REPO / TARGET).read_bytes() == before)
check("the new file is gone too", not test.exists())

print(f"\n{len(FAILED)} failed: {FAILED}" if FAILED else "\nall passed")
sys.stdout.flush()
os._exit(bool(FAILED))
