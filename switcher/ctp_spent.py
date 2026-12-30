"""Where the time of a press went: folders on the share, the CRM's database, its pages, the operator's answer.

F9 is as slow as the slowest of them, and only the PC it is pressed on knows which that is: the log and «Подробнее»
of the «Внесено» page say it."""

from __future__ import annotations

import contextlib
import functools
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator

SHARE, DATABASE, PAGES, ANSWER = "папки на сервере", "база CRM", "страницы CRM", "ваш ответ"
PAUSE = "пауза предохранителя"                             # this minute has had its rows (ctp_enter._may_send)
WORTH_TELLING = 0.05         # seconds: less than that is left out


class Spent:
    def __init__(self, clock: Callable[[], float] = time.perf_counter):
        self._clock = clock
        self._lock = threading.Lock()
        self._start = clock()
        self._on: dict[str, tuple[int, float]] = {}              # what is being done: by how many threads, since when
        self.of: Counter[str] = Counter()                        # … and what was: the seconds

    @contextlib.contextmanager
    def on(self, what: str) -> Iterator[None]:
        """The time of the block goes to ``what``; done by several threads at a time, it counts once."""
        with self._lock:
            threads, since = self._on.get(what, (0, self._clock()))
            self._on[what] = threads + 1, since
        try:
            yield
        finally:
            with self._lock:
                threads, since = self._on[what]
                self._on[what] = threads - 1, since
                if threads == 1:
                    del self._on[what]
                    self.of[what] += self._clock() - since

    def watch(self, what: str, thing):
        """``thing`` as it is, with the time of its methods going to ``what``."""
        return _Watched(self, what, thing)

    def text(self) -> str:
        """«1,4 с (папки на сервере 0,3 · страницы CRM 0,9)»; the time the operator thought is not in the sum."""
        total = self._clock() - self._start - self.of[ANSWER]
        parts = [f"{what} {_seconds(self.of[what])}" for what in (SHARE, DATABASE, PAGES, PAUSE, ANSWER)
                 if self.of[what] >= WORTH_TELLING]
        return f"{_seconds(total)} с" + (f" ({' · '.join(parts)})" if parts else "")


def _seconds(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


class _Watched:
    def __init__(self, spent: Spent, what: str, thing):
        self._watched = spent, what, thing

    def __getattr__(self, name: str):
        spent, what, thing = self._watched
        value = getattr(thing, name)
        if not callable(value):
            return value

        @functools.wraps(value)
        def timed(*args, **kwargs):
            with spent.on(what):
                return value(*args, **kwargs)

        return timed
