"""RustyFiles' own save window on Windows (switcher/rustyfiles_save.py tells what is done in it and why so), and
``SaveDialogs``: what the panel «Сохранить как» needs of any save window, whoever draws it."""

from __future__ import annotations

import contextlib
import ctypes
import functools
import os
import threading
from collections.abc import Callable
from ctypes import wintypes

from .. import rustyfiles
from ..rustyfiles_save import NAME_BOX, SAVE, SaveWindow, Seen
from ..savebar import Geometry, Rect
from . import win_lists
from .win_clipboard import Selection, System
from .win_rustyfiles import is_rustyfiles, program_of
from .win_savebar import (
    KEYUP,
    MK_LBUTTON,
    VK_CONTROL,
    VK_LBUTTON,
    VK_RETURN,
    WM_LBUTTONDOWN,
    WM_LBUTTONUP,
    WM_MOUSEMOVE,
    WindowsSaveDialogs,
    _long,
    _rect,
    dialog_scale,
)
from .win_uia import Asker, Automation

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetWindow.restype = wintypes.HWND
user32.GetPropW.argtypes = (wintypes.HWND, wintypes.LPCWSTR)
user32.GetPropW.restype = wintypes.HANDLE
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.IsWindowEnabled.argtypes = (wintypes.HWND,)
user32.ScreenToClient.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

GW_OWNER, VK_RBUTTON = 4, 0x02
KEYS = {"ctrl": VK_CONTROL, "shift": 0x10, "tab": 0x09, "enter": VK_RETURN, "home": 0x24}     # (a letter is its own code)


def _process(hwnd: int) -> int:
    process = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process))
    return process.value


def is_for_a_program(hwnd: int) -> bool:
    """A window of RustyFiles another program has asked for (to save, to open, to choose a folder): it belongs to a window of
    that program, or, when the program has named none, carries the mark of a window whose messages somebody else hears too
    (the part of RustyFiles that tells of the window: ``Seen``).  Its ordinary windows have neither, its menus belong to one of
    its own; those are never asked about their parts, for from then on they would tell other programs of all they draw."""
    if not is_rustyfiles(hwnd):
        return False
    owner = int(user32.GetWindow(hwnd, GW_OWNER) or 0)
    return _process(owner) != _process(hwnd) if owner else bool(user32.GetPropW(hwnd, "UxSubclassInfo"))


@functools.lru_cache(maxsize=20)
def _counts_files(hwnd: int) -> bool:
    file = rustyfiles.settings_file(program_of(hwnd), os.environ.get("APPDATA", ""), os.path.isfile)
    try:
        with open(file, encoding="utf-8", errors="replace") as settings:
            return rustyfiles.counts_files(settings.read())
    except OSError:
        return True


def _seen(automation: Automation, hwnd: int) -> Seen | None:
    window, told = _rect(hwnd), automation.parts(hwnd)
    if told is None or not {NAME_BOX, SAVE} <= told[1].keys():
        return None
    title, parts = told
    box, save = parts[NAME_BOX], parts[SAVE]
    if box.place[3] > save.place[1]:               # beside one another: before it is drawn it only guesses where they are
        return None
    return Seen(title, box.name, save.name, box.value, window, box.place, save.place, _counts_files(hwnd))


_asker: Asker[Seen] = Asker(_seen)


def saves(hwnd: int) -> bool:
    """A save window RustyFiles draws for another program (as far as it has told by now: it is asked meanwhile)."""
    if not is_for_a_program(hwnd):
        return False
    seen = _asker.last(hwnd, older_than=60)
    return bool(seen and seen.saves)


class Keys:
    """A save window of RustyFiles, for ``SaveWindow``."""

    def __init__(self, hwnd: int):
        self.hwnd = hwnd
        self._windows = WindowsSaveDialogs()
        self.type, self.let_go = self._windows._type, self._windows._keys_released
        self._selection = Selection(lambda _: self.press("ctrl", "c"), self.type, System(str))
        self.copy, self.put_back = self._selection.copy, self._selection.put_back

    def in_front(self) -> bool:
        return self._windows.foreground() == self.hwnd

    @staticmethod
    def press(*combo: str) -> None:
        from .windows import WindowsBackend

        codes = [KEYS.get(key) or ord(key.upper()) for key in combo]
        WindowsBackend._send([(code, 0, 0) for code in codes] + [(code, 0, KEYUP) for code in reversed(codes)])

    def title(self) -> str:
        text = ctypes.create_unicode_buffer(1024)
        user32.GetWindowTextW(self.hwnd, text, len(text))
        return text.value

    def file_name(self) -> str | None:
        seen = _asker.now(self.hwnd)
        return seen.name if seen else None

    def set_file_name(self, text: str) -> None:
        _asker.do(lambda automation: automation.set_value(self.hwnd, NAME_BOX, text))

    def in_a_text(self) -> bool | None:
        """None: it is busy."""
        return win_lists._takes_text(self.hwnd)

    @staticmethod
    def clicked() -> bool:
        """… with either button: a left-hander's first one is the right one here."""
        buttons = [user32.GetAsyncKeyState(button) & 0x8001 for button in (VK_LBUTTON, VK_RBUTTON)]     # (a look forgets it)
        return any(buttons)

    @staticmethod
    def is_folder(path: str) -> bool:
        return os.path.isdir(_long(path))

    def click_name_box(self) -> None:
        """On its picture before the text: the caret goes to the nearest letter, the first."""
        self._click(lambda name_box, _: (name_box[1] + name_box[3]) // 2)

    def click_beside(self) -> None:
        """Between its two lowest rows, where nothing is."""
        self._click(lambda name_box, save: (name_box[3] + save[1]) // 2)

    def _click(self, height: Callable[[Rect, Rect], int]) -> None:
        """As a person would with the mouse, which does not move."""
        seen = _asker.now(self.hwnd) or _asker.last(self.hwnd)
        if seen is None:
            return
        window = _rect(self.hwnd)
        name_box, save = seen.moved(seen.name_box, window), seen.moved(seen.save, window, right=True)
        point = wintypes.POINT(name_box[0] + (name_box[3] - name_box[1]) // 2, height(name_box, save))
        user32.ScreenToClient(self.hwnd, ctypes.byref(point))
        where = (point.y & 0xFFFF) << 16 | (point.x & 0xFFFF)
        for message, flags in ((WM_MOUSEMOVE, 0), (WM_LBUTTONDOWN, MK_LBUTTON), (WM_LBUTTONUP, 0)):
            user32.PostMessageW(self.hwnd, message, flags, where)


class SaveDialogs(WindowsSaveDialogs):
    """What ``SaveBarPanel`` needs of a save window: Windows' own, or the one RustyFiles draws instead."""

    def __init__(self):
        super().__init__()
        self._drawn: dict[int, SaveWindow] = {}
        self._turn = threading.Lock()

    def _its(self, hwnd: int) -> SaveWindow | None:
        """``hwnd`` as a window of RustyFiles; None: it is one of Windows' own."""
        if hwnd not in self._drawn and is_for_a_program(hwnd):
            self._drawn = {hwnd: SaveWindow(Keys(hwnd))}       # (one at a time is enough: they are modal)
        return self._drawn.get(hwnd)

    def is_save_dialog(self, hwnd: int) -> bool:
        return saves(hwnd) or super().is_save_dialog(hwnd)

    def geometry(self, hwnd: int, measure: bool = True) -> Geometry | None:
        if self._its(hwnd) is None:
            return super().geometry(hwnd, measure)
        seen = _asker.last(hwnd)
        if seen is None or not user32.IsWindowVisible(hwnd) or not user32.IsWindowEnabled(hwnd):
            return None
        return seen.geometry(_rect(hwnd), dialog_scale(hwnd))

    def turn(self, hwnd: int) -> contextlib.AbstractContextManager:
        """One button after the other where they press keys."""
        return self._turn if self._its(hwnd) else super().turn(hwnd)

    def tells_its_folder(self, hwnd: int) -> bool:
        return self._its(hwnd) is None

    def name_there(self, hwnd: int) -> str | None:
        its = self._its(hwnd)
        return its.name_there() if its else super().name_there(hwnd)

    def folder(self, hwnd: int) -> tuple[str, str] | None:
        its = self._its(hwnd)
        return its.folder() if its else super().folder(hwnd)

    def go_into(self, hwnd: int, folder: str, timeout: float = 4.0) -> bool:
        its = self._its(hwnd)
        return its.go_into(folder, timeout) if its else super().go_into(hwnd, folder, timeout)

    def caret_to_start(self, hwnd: int) -> bool:
        its = self._its(hwnd)
        return its.caret_to_start() if its else super().caret_to_start(hwnd)

    def in_name_box(self, hwnd: int) -> bool | None:
        its = self._its(hwnd)
        return its.in_name_box() if its else super().in_name_box(hwnd)

    def file_name(self, hwnd: int) -> str | None:
        its = self._its(hwnd)
        return its.keys.file_name() if its else super().file_name(hwnd)

    def new_folder(self, hwnd: int) -> bool:
        its = self._its(hwnd)
        return its.new_folder() if its else super().new_folder(hwnd)
