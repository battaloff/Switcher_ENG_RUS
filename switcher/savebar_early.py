"""Ctrl+V and Enter pressed before a button of the panel «Сохранить как» has done its work.

A button copies the folder's name, opens "PDF" and puts the caret before the file name: a third to half a second, more on a
slow share.  Hands that know the way do not wait: Ctrl+Shift+2, Ctrl+V, Enter.  Up to 0.9.19 such a Ctrl+V came where the
keyboard was at that moment.  Tried on the real windows: for 0.35 s the one RustyFiles draws put the copied name in the place
of the file's, or took it for a folder and "PDF" was not opened; Windows' own lost one of the two names for 0.17 s, or as long
as Ctrl was kept down after the panel's own key.

Now both wait for the button, and so do the keys of the text that are pressed after them: the keyboard hook keeps them
(``keeps``), and the window gets them in their order once the caret is there (``give``).

- If the button could not do its work, which it says, they are forgotten: Enter would save the file somewhere else.
- Enter comes only when Ctrl+V has changed the file name, and nothing comes after it.
- Pressed again and again, both are once: the first one seemed to have done nothing.  Also right after the window has got them,
  until there is a second without them, or a key of another kind: a second Enter would be a yes to RustyFiles' «… уже есть.
  Заменить?», a question nobody has seen yet.
- Everything else goes its way at once, as before.  So does Esc, and what waited is forgotten then.

Pure: the hook is in platform/windows.py, the windows are in platform/win_savebar.py and win_rustyfiles_save.py.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TypeVar

log = logging.getLogger(__name__)
T = TypeVar("T")

VK_BACK, VK_TAB, VK_RETURN, VK_ESCAPE, VK_INSERT, VK_DELETE, VK_V = 0x08, 0x09, 0x0D, 0x1B, 0x2D, 0x2E, 0x56
LETTERS = frozenset({*range(0x30, 0x3A), *range(0x41, 0x5B), *range(0x60, 0x70), *range(0xBA, 0xC1), *range(0xDB, 0xE0), 0xE2})
OF_A_TEXT = LETTERS | {VK_BACK, VK_TAB, VK_RETURN, *range(0x20, 0x29), VK_INSERT, VK_DELETE}    # (0x20…: space, End, arrows)
AT_MOST = 10.0      # seconds: whatever a button hangs in, the keyboard is the user's again then
LATE = 1.0          # … after Ctrl+V or Enter has been given, forgotten or pressed: one more is the same one, pressed again
REPEATS = 1.2       # … a key held down comes again at the latest (later: Windows has not told that it was let go)
LET_GO = 4.0        # … Ctrl may be held so long
SOON = 0.5          # … the window has to come to a key


@dataclass(frozen=True)
class Key:
    mods: frozenset[str]
    vk: int
    scan: int = 0
    extended: bool = False

    @property
    def pastes(self) -> bool:
        """Ctrl+V (also with Shift still held from the panel's own key), Shift+Insert."""
        return self.vk == VK_V and "ctrl" in self.mods or self.vk == VK_INSERT and self.mods == {"shift"}

    @property
    def writes(self) -> bool:
        return self.vk in LETTERS and "ctrl" not in self.mods

    @property
    def kind(self) -> str:
        return "paste" if self.pastes else "enter" if self.vk == VK_RETURN else ""


PASTE = Key(frozenset({"ctrl"}), VK_V)


class EarlyKeys:
    def __init__(self, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic):
        self._sleep, self._clock = sleep, clock
        self._lock = threading.Lock()                  # the hook, the panel and its buttons are threads of their own
        self._works: set[object] = set()               # the buttons at work …
        self._dialog, self._until = 0, 0.0             # … in this window, and how long that is believed
        self._keys: list[Key] = []
        self._down: dict[int, float] = {}              # kept and still held (since when): their release is kept too
        self._spent: dict[str, float] = {}             # Ctrl+V, Enter: till then one more is the same one

    @property
    def busy(self) -> bool:
        """``keeps`` is to be asked."""
        return bool(self._works or self._down or self._spent)

    def begin(self, dialog: int) -> object:
        """A button has been pressed.  Said before anything else: Ctrl+V may be the very next key."""
        work = object()
        with self._lock:
            if dialog != self._dialog or self._clock() > self._until:
                self._works.clear()
                self._keys.clear()
            self._works.add(work)
            self._spent.clear()
            self._dialog, self._until = dialog, self._clock() + AT_MOST
        return work

    def keeps(self, down: bool, key: Key, front: int) -> bool:
        """Asked by the hook for every key; True: not for the window now."""
        with self._lock:
            now, since = self._clock(), self._down.pop(key.vk, None)
            if not down:
                return since is not None
            if since is not None and now - since < REPEATS:
                self._down[key.vk] = now
                return True
            self._spent = {kind: end for kind, end in self._spent.items() if now <= end}
            at_work = bool(self._works) and now <= self._until
            if front != self._dialog or not (at_work or self._spent) or key.mods & {"alt", "cmd"}:
                return False
            if key.vk == VK_ESCAPE:
                self._keys.clear()
                self._spent.clear()
            if key.vk not in OF_A_TEXT:
                return False
            if at_work:
                last = self._keys[-1] if self._keys else None
                if last is None and not key.kind:
                    return False
                if last is None or last.kind != "enter" and not last.kind == key.kind == "paste":
                    self._keys.append(replace(PASTE) if key.pastes else key)   # (one of its own: ``_next`` tells them apart)
            elif not key.kind:                         # the user goes on to something else
                self._spent.clear()
                return False
            elif key.kind not in self._spent:
                return False
            elif now <= self._until:
                self._spent[key.kind] = now + LATE
            self._down[key.vk] = now
            return True

    def end(self, work: object) -> None:
        """The button has done its work, or has not: what still waits is forgotten."""
        with self._lock:
            self._works.discard(work)
            forgotten = 0 if self._works else len(self._keys)
            if forgotten:
                self._keys.clear()
                self._spent["enter"] = self._clock() + LATE
        if forgotten:
            log.info("save bar: %d keys pressed too early are forgotten", forgotten)

    def give(self, work: object, system, dialog: int) -> None:
        """The caret is before the file name: what waited comes.  ``system`` tells None while the window is busy, with the
        files of the folder the button has opened: it is waited for."""
        system.clipboard_rests()
        key = before = None                            # (the name, until Ctrl+V has changed it)
        while (key := self._next(work, key)) is not None:
            if before is not None and not self._changed(system, dialog, before):
                log.info("save bar: the early Ctrl+V has not changed the name")
                return
            before = self._told(lambda: system.file_name(dialog)) if key.pastes else None
            if key.pastes and before is None or not system.let_go(LET_GO):
                return
            if not self._soon(lambda: system.in_name_box(dialog)):     # (the last look: the user may be clicking elsewhere)
                return
            if self._waits(key):
                system.press_key(key)
                log.info("save bar: the early %s is given to the window", "Ctrl+V" if key.pastes else f"key {key.vk:#04x}")

    def _next(self, work: object, given: Key | None) -> Key | None:
        """The key after ``given``, which has waited until the window had it: what is pressed meanwhile must not overtake it.
        None: no more, and from this moment on the window gets its keys itself (unless another button is at work: that one
        gives them)."""
        with self._lock:
            if given is not None:
                self._spent[given.kind] = self._clock() + LATE
                if self._keys and self._keys[0] is given:
                    del self._keys[0]
            if self._keys and self._works == {work} and self._clock() <= self._until:
                return self._keys[0]
            self._works.discard(work)
            return None

    def _waits(self, key: Key) -> bool:
        """Still; not after Esc."""
        with self._lock:
            return bool(self._keys) and self._keys[0] is key

    def _changed(self, system, dialog: int, before: str) -> bool:
        def changed() -> bool | None:
            name = system.file_name(dialog)
            return None if name is None else name != before

        return self._soon(changed)

    def _told(self, ask: Callable[[], T | None]) -> T | None:
        """Its answer, or None: it is busy until the end."""
        while (answer := ask()) is None and self._clock() <= self._until:
            self._sleep(0.03)
        return answer

    def _soon(self, true: Callable[[], bool | None]) -> bool:
        """It is so, or is in a moment: a window answers before it comes to the last key."""
        end = None
        while True:
            asked, answer = self._clock(), self._told(true)
            now = self._clock()
            if answer is not False:
                return bool(answer)
            if end is None or now - asked > 0.1:       # (it was busy, and comes to the keys now)
                end = now + SOON
            if now > end:
                return False
            self._sleep(0.03)
