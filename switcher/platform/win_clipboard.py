"""What is selected in the program in front, taken with its own Ctrl+C, and what comes in its place (Windows).

Only one program at a time can have the clipboard open, and every change of it wakes the programs that follow it: Explorer,
the history of Windows itself, Office, CorelDRAW, clipboard managers.  Each opens it to look (on CI Explorer 74 ms after a
change, for 30 ms, the history after 211 ms), and a program told to copy or to paste just then does nothing and says
nothing: up to 0.9.15 Shift+Pause switched the layout and left the text as it was.  So

- a line is typed over what is selected: nobody can get in the way of keys;
- several lines and long texts are pasted, and Ctrl+V waits until nobody has had the clipboard open for a while; so is
  what was copied together with a picture of it: a text that is selected as an object of a drawing (CorelDRAW,
  Illustrator), where letters are commands;
- nothing is put there to find out whether anything is selected: the number Windows gives to every change tells it;
- Ctrl+C is sent again if somebody had the clipboard open and nothing came;
- what was there before comes back when a busy program has had its time to paste too, and never over anything newer.

``Selection`` is pure: ``System`` is the clipboard itself.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

log = logging.getLogger(__name__)

COPY_SECONDS = 0.6            # so long the program has for Ctrl+C
TYPED_AT_MOST = 200           # characters: half a second of typing
QUIET_SECONDS = 0.25          # before Ctrl+V: nobody has had the clipboard open for so long
AGAIN_SECONDS = 0.02          # … before a second Ctrl+C: some look at it all the time, always after the same while
BUSY_SECONDS = 1.5            # … and so long that is waited for
PASTE_SECONDS = 0.25          # what is sent after Ctrl+V waits so long
PUT_BACK_SECONDS = 0.8        # … and what was in the clipboard: a busy program gets to Ctrl+V only then
TYPED_BACK_SECONDS = 0.3      # … when nothing was pasted
FOLLOWED_SECONDS = 0.5        # the programs that follow the clipboard are still at the last change of it
LOOK_SECONDS = 0.004
PICTURES = (2, 3, 8, 14, 17)  # CF_BITMAP, CF_METAFILEPICT, CF_DIB, CF_ENHMETAFILE, CF_DIBV5


def can_be_typed(text: str) -> bool:
    """A line that begins with a letter.  Enter would send the message, Tab would go on to the next field; a quote or a
    bracket typed over a selection goes around it in some editors, and "1. " begins a list."""
    return len(text) <= TYPED_AT_MOST and text[:1].isalpha() and text.isprintable()


class System:
    """The clipboard of Windows; ``name_of``: the program by its process id."""

    def __init__(self, name_of: Callable[[int], str]):
        import ctypes
        from ctypes import wintypes

        self._name_of, self._pid = name_of, wintypes.DWORD
        self._byref = ctypes.byref
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
        self._user32.GetOpenClipboardWindow.restype = wintypes.HWND
        self._user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
        self._user32.OpenClipboard.argtypes = (wintypes.HWND,)

    def number(self) -> int:
        """Another one after every change."""
        return self._user32.GetClipboardSequenceNumber()

    def is_open(self) -> bool:
        """Some window has it open (a program may open it without one: then only ``free`` tells)."""
        return bool(self._user32.GetOpenClipboardWindow())

    def holder(self) -> str:
        """The program that has it open ("": nobody, or Windows does not tell)."""
        pid, hwnd = self._pid(), self._user32.GetOpenClipboardWindow()
        if not hwnd or not self._user32.GetWindowThreadProcessId(hwnd, self._byref(pid)):
            return ""
        return self._name_of(pid.value)

    def free(self) -> bool:
        if not self._user32.OpenClipboard(None):
            return False
        self._user32.CloseClipboard()
        return True

    def read(self) -> str | None:
        """The text there ("" — something else, or nothing); None: another program keeps it."""
        import pyperclip

        try:
            return pyperclip.paste()
        except pyperclip.PyperclipException:
            log.info("the clipboard could not be read", exc_info=True)
            return None

    def has_picture(self) -> bool:
        """There is one beside the text (of an object of a drawing, of cells; Office gives one of any text)."""
        return any(self._user32.IsClipboardFormatAvailable(kind) for kind in PICTURES)

    def write(self, text: str) -> bool:
        import pyperclip

        try:
            pyperclip.copy(text)
        except pyperclip.PyperclipException:
            log.info("the clipboard could not be written", exc_info=True)
            return False
        return True


def _later(seconds: float, work: Callable[[], None]) -> None:
    timer = threading.Timer(seconds, work)
    timer.daemon = True
    timer.start()


class Selection:
    """``press``: the program in front gets Ctrl and this key ("c", "v"); ``type_text``: … these characters."""

    def __init__(self, press: Callable[[str], None], type_text: Callable[[str], None], system,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 later: Callable[[float, Callable[[], None]], None] = _later):
        self._press, self._type, self._system = press, type_text, system
        self._clock, self._sleep, self._later = clock, sleep, later
        self._lock = threading.Lock()
        self.kept = False                                  # another program kept the clipboard: nothing was done
        self.keeper = ""                                   # … this one, if Windows told
        self._picture = False                              # what was copied came with one: not to be typed over
        self._before: str | None = None                    # what was in the clipboard before ``copy``
        self._ours: str | None = None                      # what is there since ``copy`` or ``replace`` (None: not known)
        self._pending: tuple[str, str | None] | None = None  # what comes back soon; what is there until then
        self._changed_at = float("-inf")                   # the last change by us, or by a Ctrl+C of ours

    def copy(self) -> str | None:
        """The selected text; None: nothing is selected (or ``kept``), and the clipboard is as it was."""
        self.kept = not self._wait_until_quiet(0)
        if self.kept:
            return None
        with self._lock:
            pending, self._pending = self._pending, None
        was = self._ours = self._system.read()
        early = pending is not None and was in (pending[1], None)  # pressed again before the clipboard was back
        self._before = pending[0] if early else was
        followed = self._clock() - self._changed_at < FOLLOWED_SECONDS
        came, in_use = self._comes()
        if (in_use or followed) and not came:              # (it may have been open for less than a look)
            log.info("the clipboard was in use, and Ctrl+C brought nothing: once more")
            self.kept = not self._wait_until_quiet(AGAIN_SECONDS)
            came = not self.kept and self._comes()[0]
        if came and self._ours:
            return self._ours
        if early or came and self._before:                 # files, a picture, or nobody could read it
            self.put_back()
        return None

    def replace(self, text: str) -> bool:
        """``text`` in the place of what is selected; False: nothing was done, another program keeps the clipboard."""
        if can_be_typed(text) and not self._picture:
            self._type(text)
            before, self._before = self._before, None
            if before is not None:
                self._put_back_soon(before, TYPED_BACK_SECONDS)
            return True
        return self._paste(text)

    def _paste(self, text: str) -> bool:
        self._something_newer()
        self.kept = not self._holds(text)
        if self.kept:
            self.put_back()
            return False
        self._press("v")
        self._sleep(PASTE_SECONDS)
        before, self._before = self._before, None
        if before is not None:
            self._put_back_soon(before, PUT_BACK_SECONDS)
        return True

    def put_back(self) -> None:
        """What the clipboard had before ``copy`` (nothing is to be pasted)."""
        self._something_newer()
        before, self._before = self._before, None
        if before is not None and not self._write(before):
            self._put_back_soon(before, PUT_BACK_SECONDS)

    def _write(self, text: str) -> bool:
        done = self._system.write(text)
        self._changed_at = self._clock()
        return done

    def _holds(self, text: str) -> bool:
        """The clipboard has ``text``, and nobody has it open."""
        for _ in range(3):
            if not self._write(text):
                self.keeper = self._system.holder()
                return False
            self._ours = text
            if not self._wait_until_quiet(QUIET_SECONDS):
                return False
            there = self._system.read()
            if there == text:
                return True
            self._ours = there                             # a late Ctrl+C, or a program that tidies up what is copied
        log.info("the clipboard has %d characters instead of the %d put there", len(there or ""), len(text))
        return True

    def _something_newer(self) -> None:
        """Claude thinks for seconds: what the user has copied meanwhile is what comes back."""
        if self._before is not None and self._ours is not None:
            now = self._system.read()
            if now not in (None, self._ours):
                self._before = now

    def _put_back_soon(self, before: str, seconds: float) -> None:
        with self._lock:
            pending = self._pending = before, self._ours
        self._later(seconds, lambda: self._put_back_late(pending, 5))

    def _put_back_late(self, pending: tuple[str, str | None], tries: int) -> None:
        with self._lock:
            if self._pending is not pending:               # the next press has taken it over
                return
            there = self._system.read()
            newer = there is not None and pending[1] not in (there, None)  # somebody has copied something since
            if newer or not tries or there is not None and self._write(pending[0]):
                self._pending = None
                return
        self._later(PUT_BACK_SECONDS, lambda: self._put_back_late(pending, tries - 1))

    def _comes(self) -> tuple[bool, bool]:
        """Whether Ctrl+C brings something in time (it is in ``_ours`` then: "" is no text, None could not be read), and
        whether some program had the clipboard open."""
        number, end, came, in_use = self._system.number(), self._clock() + COPY_SECONDS, False, False
        self._press("c")
        while self._clock() < end and not (came and self._ours):  # (some empty it first, and the text comes after that)
            self._sleep(LOOK_SECONDS)
            now = self._system.number()
            if now == number:
                in_use = in_use or self._system.is_open()
                continue
            number, came, self._changed_at = now, True, self._clock()
            self._ours = self._system.read() if self._wait_until_quiet(0) else None
            self._picture = self._system.has_picture()
            self.kept = self._ours is None
            if self.kept:
                break
        return came, in_use

    def _wait_until_quiet(self, seconds: float) -> bool:
        """Nobody has the clipboard open, nor has had it for ``seconds``.  A program that looks at it all the time never
        leaves it alone for so long: then it is right after a look."""
        self.keeper = ""
        began = now = quiet = opened = self._clock()
        while now - began < BUSY_SECONDS + seconds:
            looked = False
            if self._system.is_open():
                opened = opened if quiet is None else now
                quiet, self.keeper = None, self._system.holder() or self.keeper
            elif quiet is None:
                quiet, looked = now, now - began >= BUSY_SECONDS and now - opened < seconds
            if quiet is not None and (now - quiet >= seconds or looked):
                if self._system.free():
                    took = now - began - seconds
                    if self.keeper and took > 0.05:
                        log.info("%s had the clipboard open: %.0f ms until it was free", self.keeper, took * 1000)
                    return True
                quiet, opened = None, now                  # opened without a window: Windows does not tell by whom
            self._sleep(LOOK_SECONDS)
            now = self._clock()
        log.warning("the clipboard is kept open by %s", self.keeper or "some program")
        return False
