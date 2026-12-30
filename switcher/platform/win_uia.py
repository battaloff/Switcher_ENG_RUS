"""UI Automation: what a window drawn whole tells other programs of its parts (RustyFiles' save window).

Its objects are called through their vtables with ctypes, as Explorer's are (win_explorer.py).  A busy program answers late,
so ``Asker`` asks on a thread of its own, and neither the panel nor the keyboard waits for it.
"""

from __future__ import annotations

import ctypes
import logging
import queue
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from typing import Generic, NamedTuple, TypeVar

from .win_explorer import _call, _guid, _release, ole32

log = logging.getLogger(__name__)

oleaut32 = ctypes.WinDLL("oleaut32")
oleaut32.SysAllocString.argtypes = (wintypes.LPCWSTR,)
oleaut32.SysAllocString.restype = ctypes.c_void_p
oleaut32.SysFreeString.argtypes = (ctypes.c_void_p,)
user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.IsWindow.argtypes = (wintypes.HWND,)

CLSID_CUIAutomation = _guid("FF48DBA4-60EF-4201-AA87-54103EEF594E")
IID_IUIAutomation = _guid("30CBE57D-D9D0-452A-AB13-7AC5AC4825EE")
IID_IUIAutomationValuePattern = _guid("A94CD8B1-0844-4CD6-9D2D-640537AB39E9")
COINIT_MULTITHREADED, CLSCTX_INPROC_SERVER = 0x0, 0x1
UIA_ValuePatternId = 10002
# the methods' places in the vtables
ELEMENT_FROM_HANDLE, RAW_VIEW_WALKER = 6, 16                           # IUIAutomation
PATTERN_AS, CURRENT_NAME, CURRENT_ID, CURRENT_PLACE = 14, 23, 29, 43   # IUIAutomationElement
FIRST_CHILD, NEXT_ONE = 4, 6                                           # IUIAutomationTreeWalker
SET_VALUE, CURRENT_VALUE = 3, 4                                        # IUIAutomationValuePattern

T = TypeVar("T")
_Out = ctypes.POINTER(ctypes.c_void_p)


class Part(NamedTuple):
    name: str
    place: tuple[int, int, int, int]       # left, top, right, bottom on the screen
    value: str                             # of a text box ("" — it has none)


def _get(ptr: int, index: int, *args, argtypes=()) -> int | None:
    """What method ``index`` of a COM object gives: an object, a string; None: nothing."""
    out = ctypes.c_void_p()
    return out.value if _call(ptr, index, *args, ctypes.byref(out), argtypes=(*argtypes, _Out)) >= 0 else None


def _text(ptr: int, index: int) -> str:
    text = _get(ptr, index)
    try:
        return ctypes.wstring_at(text) if text else ""
    finally:
        oleaut32.SysFreeString(text)


class Automation:
    """Made, asked and used on one thread."""

    def __init__(self):
        ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
        out = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(CLSID_CUIAutomation, None, CLSCTX_INPROC_SERVER, IID_IUIAutomation, ctypes.byref(out))
        if hr < 0 or not out.value:
            raise OSError(f"UI Automation is not there ({hr & 0xFFFFFFFF:#x})")
        self._it = out.value
        self._walker = _get(self._it, RAW_VIEW_WALKER)
        if not self._walker:
            raise OSError("UI Automation gives no walker")

    def _each(self, hwnd: int, visit: Callable[[int], object]) -> str | None:
        """``visit`` gets every part of the window (its children); the window's own name.  None: it does not answer."""
        window = _get(self._it, ELEMENT_FROM_HANDLE, hwnd, argtypes=(wintypes.HWND,))
        if not window:
            return None
        try:
            part = _get(self._walker, FIRST_CHILD, window, argtypes=(ctypes.c_void_p,))
            for _ in range(100):
                if not part:
                    break
                try:
                    visit(part)
                    after = _get(self._walker, NEXT_ONE, part, argtypes=(ctypes.c_void_p,))
                finally:
                    _release(part)
                part = after
            return _text(window, CURRENT_NAME)
        finally:
            _release(window)

    def parts(self, hwnd: int) -> tuple[str, dict[str, Part]] | None:
        """The window's own name, and its parts by their numbers; None: it does not answer."""
        found: dict[str, Part] = {}

        def visit(part: int) -> None:
            number, place = _text(part, CURRENT_ID), wintypes.RECT()
            if number and _call(part, CURRENT_PLACE, ctypes.byref(place), argtypes=(ctypes.POINTER(wintypes.RECT),)) >= 0:
                found[number] = Part(_text(part, CURRENT_NAME), (place.left, place.top, place.right, place.bottom),
                                     self._value(part, lambda box: _text(box, CURRENT_VALUE)) or "")

        name = self._each(hwnd, visit)
        return None if name is None else (name, found)

    def set_value(self, hwnd: int, number: str, text: str) -> bool:
        """Another text in the text box ``number``."""
        done: list[bool] = []

        def put(box: int) -> None:
            string = oleaut32.SysAllocString(text)
            try:
                done.append(_call(box, SET_VALUE, string, argtypes=(ctypes.c_void_p,)) >= 0)
            finally:
                oleaut32.SysFreeString(string)

        self._each(hwnd, lambda part: self._value(part, put) if _text(part, CURRENT_ID) == number else None)
        return any(done)

    @staticmethod
    def _value(part: int, work: Callable[[int], T]) -> T | None:
        """``work`` with the text of a part, if it has one."""
        box = _get(part, PATTERN_AS, UIA_ValuePatternId, IID_IUIAutomationValuePattern,
                   argtypes=(ctypes.c_int, ctypes.c_void_p))
        if not box:
            return None
        try:
            return work(box)
        finally:
            _release(box)


class _Job:
    def __init__(self, work: Callable[[Automation], object]):
        self.work, self.result, self.done = work, None, threading.Event()


class Asker(Generic[T]):
    """Asks windows with ``read(automation, hwnd)`` on a thread of its own and remembers what each has told: a busy program
    does not take it back by not answering."""

    def __init__(self, read: Callable[[Automation, int], T | None]):
        self._read = read
        self._jobs: queue.SimpleQueue[_Job] = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._told: dict[int, tuple[float, T | None]] = {}     # window → when, what
        self._waiting: set[int] = set()

    def last(self, hwnd: int, older_than: float = 0.4) -> T | None:
        """What it told last, at once.  It is asked again if that was more than ``older_than`` seconds ago, or nothing."""
        when, told = self._told.get(hwnd, (float("-inf"), None))
        if time.monotonic() - when > (0.2 if told is None else older_than):
            with self._lock:
                asked, _ = hwnd in self._waiting, self._waiting.add(hwnd)
            if not asked:
                self._ask(hwnd)
        return told

    def now(self, hwnd: int, seconds: float = 0.7) -> T | None:
        """What it tells at this moment; None: nothing in that time."""
        job = self._ask(hwnd)
        return job.result if job.done.wait(seconds) else None

    def do(self, work: Callable[[Automation], object], seconds: float = 1.0) -> object:
        job = self._put(work)
        return job.result if job.done.wait(seconds) else None

    def _ask(self, hwnd: int) -> _Job:
        def work(automation: Automation) -> T | None:
            told = None
            try:
                told = self._read(automation, hwnd)
            finally:
                with self._lock:
                    self._waiting.discard(hwnd)
                if len(self._told) > 40:
                    self._told = {window: answer for window, answer in self._told.items() if user32.IsWindow(window)}
                self._told[hwnd] = time.monotonic(), self._told.get(hwnd, (0, None))[1] if told is None else told
            return told

        return self._put(work)

    def _put(self, work: Callable[[Automation], object]) -> _Job:
        job = _Job(work)
        self._jobs.put(job)
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="switcher-uia", daemon=True)
                self._thread.start()
        return job

    def _run(self) -> None:
        automation = None
        while True:
            job = self._jobs.get()
            try:
                automation = automation or Automation()
                job.result = job.work(automation)
            except Exception:
                log.exception("a window could not be asked")
            job.done.set()
