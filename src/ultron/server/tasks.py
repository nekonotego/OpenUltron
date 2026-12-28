"""The job Ultron's hands are on, so you can talk to it meanwhile.

While a job runs, something you say goes to ultron_brain._aside instead of ending the
job: a question is answered, an addition goes into the job, and only "stop" or another
job ends it. The hands wait at their next step until it is clear which it was."""

from __future__ import annotations

import contextvars
import threading
import time
from typing import Any

import anyio.to_thread

HANDS = ("desktop_", "browser_", "open_app", "open_website", "close_app")
HOLD_S = 10  # the longest the hands wait while Ultron works out what you meant


class Task:
    def __init__(self, turn: int, said: str):
        self.turn, self.said = turn, said
        self.busy = False  # used the hands, or a second tool: worth keeping
        self.done = False
        self.found: list[str] = []  # what each step gave, for "how far are you?"
        self.notes: list[str] = []  # what you added meanwhile
        self.hold = 0.0  # the hands wait until then
        self.title, self.parts, self.part = "", [], 0  # its plan, for longer jobs
        self.spent = 0  # steps taken
        self.lock = threading.Lock()

    def step(self, name: str, args: dict[str, Any], result: str) -> None:
        self.busy = self.busy or name.startswith(HANDS) or bool(self.found)
        room = 1500 if name in ("read_pages", "web_search") else 400
        self.found.append(f"{name} {str(args)[:100]} -> {result[:room]}")

    def plan(self, args: dict[str, Any]) -> str:
        """job_plan: the parts of a longer job, and the one it is at."""
        parts = [" ".join(str(p).split())[:40] for p in args.get("parts") or []][:8]
        if len(parts) > 1:
            self.parts, self.part = [p for p in parts if p], 1
            self.title = " ".join(str(args.get("title") or "").split())[:30]
        now = args.get("now")
        if isinstance(now, int) and 1 <= now <= len(self.parts):
            self.part = now
        if not self.parts:
            return "Give title and at least two parts first."
        return (
            f"Now at part {self.part} of {len(self.parts)}: {self.parts[self.part - 1]}"
        )

    @property
    def rounds(self) -> int:
        """Steps it may take: 12, or up to 60 with a plan you can follow."""
        return min(60, 12 * len(self.parts)) if self.parts else 12

    def progress(self) -> str:
        """For the info bar: "2/3 查价格"."""
        if not self.parts or self.done:
            return ""
        return f"{self.part}/{len(self.parts)} {self.parts[self.part - 1]}"

    def add(self, note: str) -> bool:
        """Put something into the job. False: it just ended."""
        with self.lock:
            if not self.done:
                self.notes.append(note)
            return not self.done

    def news(self, ending: bool = False) -> str:
        """What you added since the last step, as a line for the model. *ending*: with
        nothing new the job is over, and nothing can be added any more."""
        with self.lock:
            notes, self.notes = self.notes, []
            if ending and not notes:
                self.done = True
        if not notes:
            return ""
        self.said += " | " + " | ".join(notes)
        return (
            "While you work on this, the user added: "
            + " / ".join(f"“{n}”" for n in notes)
            + ". Take it into the same job; what is already done stays done."
        )

    def wait(self, current) -> None:  # noqa: ANN001
        """Before a step of the hands: let Ultron work out what you just said."""
        while time.time() < self.hold and current():
            time.sleep(0.05)


NOW: Task | None = None


def begin(turn: int, said: str) -> Task:
    global NOW
    NOW = Task(turn, said)
    return NOW


def running(turn: int) -> Task | None:
    """The job that is going on, if it is one to keep."""
    t = NOW
    return t if t and t.busy and not t.done and t.turn == turn else None


class Answer:
    """One answer, made on its own thread: a job goes on when whoever asked stops
    listening (you talked over it, or typed something else in the window)."""

    def __init__(self, items, keep, late):  # noqa: ANN001
        """*items*: what to send. *keep*(): still wanted without a listener.
        *late*(rest): what was not heard, once a kept job is over."""
        self.items, self.keep, self.late = items, keep, late
        self.out: list[str] = []
        self.sent, self.left, self.over = 0, False, False
        self.news = threading.Condition()
        # the request's own context: who may change Ultron itself is kept there
        run = contextvars.copy_context().run
        threading.Thread(target=run, args=(self._make,), daemon=True).start()

    def _make(self) -> None:
        try:
            for item in self.items:
                with self.news:
                    self.out.append(item)
                    self.news.notify_all()
                if self.left and not self.keep():
                    self.items.close()
                    return
        finally:
            with self.news:
                self.over = True
                self.news.notify_all()
                rest = self.out[self.sent :] if self.left and self.keep() else []
            if rest:
                self.late(rest)

    def _next(self) -> str | None:
        """The next piece, or None after half a second without one."""
        with self.news:
            if len(self.out) <= self.sent and not self.over:
                self.news.wait(0.5)
            return self.out[self.sent] if len(self.out) > self.sent else None

    async def stream(self):  # -> AsyncIterator[str]
        try:
            while True:
                item = await anyio.to_thread.run_sync(self._next)
                if item is not None:
                    yield item
                    self.sent += 1  # only once it has really gone out
                elif self.over:
                    return
        finally:
            with self.news:
                self.left = self.sent < len(self.out) or not self.over
                rest = self.out[self.sent :] if self.over and self.left else []
            if rest and self.keep():  # it ended just as you left
                self.late(rest)
