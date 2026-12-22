"""One piece of work on one board: its steps, how far it is, and how it ended."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import deque
from contextlib import contextmanager

from .programs import Failed, Stopped

log = logging.getLogger("programmer")


class Job:
    def __init__(self, kind: str, title: str, board: dict, plan: list[tuple[str, str]], **about) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.kind, self.title, self.board = kind, title, board
        self.steps = [{"id": i, "label": label, "state": "wait", "pct": None, "says": "", "seconds": 0} for i, label in plan]
        self.about = about
        self.state, self.says, self.fixes, self.slower = "running", "", [], False
        self.started, self.ended = time.time(), 0.0
        self.result: dict = {}
        self.said: deque = deque(maxlen=1500)
        self.cancel = threading.Event()
        self.firm = False          # true while stopping would leave the board without working firmware
        self.done = threading.Event()
        self.since = time.monotonic()   # when the step that is under way began

    # For the flow that does the work ---------------------------------------------------

    @contextmanager
    def step(self, ident: str):
        s = next(x for x in self.steps if x["id"] == ident)
        if self.cancel.is_set():
            raise Stopped
        s["state"], t = "now", time.monotonic()
        self.since = t
        try:
            yield s
        except Failed:
            s["state"] = "bad"
            raise
        except Stopped:
            s["state"] = "stopped"
            raise
        except Exception:
            s["state"] = "bad"
            raise
        else:
            if s["state"] == "now":
                s["state"], s["pct"] = "done", None
        finally:
            s["seconds"] = round(time.monotonic() - t, 1)

    def note(self, text: str) -> None:
        self.said.append(text)

    # Running it ----------------------------------------------------------------------------

    def run(self, work, after) -> None:
        """Do the work on a thread of its own, then after(job)."""
        def body() -> None:
            try:
                work(self)
                self.state = "passed"
            except Failed as err:
                self.state, self.says, self.fixes, self.slower = "failed", err.says, err.fixes, err.slower
            except Stopped:
                self.state = "stopped"
                self.says = "Stopped while it was writing, so the board has no working firmware. Install again to bring it back." if self.firm else "Stopped. The board was not changed."
            except Exception as err:  # noqa: BLE001  the page gets a sentence, the log the reason
                log.exception("job %s", self.kind)
                self.note(f"{type(err).__name__}: {err}")
                self.state, self.says = "failed", str(err) if isinstance(err, ValueError) and str(err)[:1].isupper() else "Something in this tool went wrong. Its log says what."
                self.fixes = ["Try again."]
            self.ended = time.time()
            for s in self.steps:
                if s["state"] == "wait":
                    s["state"] = "skipped"
            try:
                after(self)
            finally:
                self.done.set()
        threading.Thread(target=body, name=f"job-{self.kind}", daemon=True).start()

    def view(self, full: bool = False) -> dict:
        now = next((s for s in self.steps if s["state"] == "now"), None)
        ended = [s for s in self.steps if s["state"] in ("done", "skipped", "warn")]
        out = {"id": self.id, "kind": self.kind, "title": self.title, "board": self.board["id"], "board_name": self.board.get("title") or self.board["name"],
               "path": self.board["path"], "state": self.state, "says": self.says, "fixes": self.fixes, "slower": self.slower,
               "started": self.started, "ended": self.ended, "seconds": round((self.ended or time.time()) - self.started, 1),
               "step": now["label"] if now else "", "pct": now["pct"] if now else None, "detail": now["says"] if now else "",
               "step_seconds": round(time.monotonic() - self.since) if now else 0,
               "steps": self.steps, "at": len(ended), "firm": self.firm, "about": {k: v for k, v in self.about.items() if k in ("firmware", "backup", "again")},
               "result": self.result}
        if full:
            out["said"] = list(self.said)
        return out
