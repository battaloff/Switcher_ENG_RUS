"""Lists on Windows: does one have the keyboard, and the name typed into it (switcher/listsearch.py)."""

from __future__ import annotations

import ctypes
import logging
import os
import stat
import threading
from collections.abc import Callable
from ctypes import wintypes

from .. import listsearch, rustyfiles
from . import win_explorer, win_rustyfiles
from .win_explorer import class_name
from .windows import GUITHREADINFO

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
imm32 = ctypes.WinDLL("imm32", use_last_error=True)
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
user32.GetParent.argtypes = (wintypes.HWND,)
user32.GetParent.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.c_void_p)
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetGUIThreadInfo.argtypes = (wintypes.DWORD, ctypes.POINTER(GUITHREADINFO))
user32.SendMessageTimeoutW.argtypes = (wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t, wintypes.UINT,
                                       wintypes.UINT, ctypes.POINTER(ctypes.c_size_t))
imm32.ImmGetDefaultIMEWnd.argtypes = (wintypes.HWND,)
imm32.ImmGetDefaultIMEWnd.restype = wintypes.HWND

# the usual lists and trees of programs, the desktop, Explorer's folder tree (a name edited in one has an Edit of its own)
LISTS = {"SysListView32", "SysTreeView32"}
RENAMED_IN = LISTS | {"CtrlNotifySink", "DirectUIHWND"}      # what the rename box of a list is in; Explorer's: the first
WM_IME_CONTROL, IMC_GETCONVERSIONMODE, IMC_GETSENTENCEMODE = 0x0283, 0x0001, 0x0003
SMTO_ABORTIFHUNG = 0x0002
MENU_MODES = 0x04 | 0x08 | 0x10          # GUI_INMENUMODE, GUI_SYSTEMMENUMODE, GUI_POPUPMENUMODE
GWL_STYLE, ES_MULTILINE = -16, 0x0004

_texts_answer: bool | None = None        # does a text say so in ``_takes_text`` on this computer?  None: not seen yet


def _focus(hwnd: int) -> tuple[int, int]:
    """The control with the keyboard in the window ``hwnd`` (0: not told), and what its thread is at (GUI_…)."""
    info = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
    if not hwnd or not user32.GetGUIThreadInfo(user32.GetWindowThreadProcessId(hwnd, None), ctypes.byref(info)):
        return 0, 0
    return int(info.hwndFocus or 0), info.flags


def _keyboard_in(hwnd: int) -> str:
    """Where typed letters go in the window ``hwnd``: "files" (of Explorer, of a file dialog), "rustyfiles" (its list),
    "list" (any other, a tree), "nothing" (a menu, a toolbar, a pane without a text) or "text"."""
    focused, at = _focus(hwnd)
    if at & MENU_MODES:
        return "nothing"
    name = class_name(focused) if focused else ""
    if name in LISTS:
        return "list"
    if name == "ToolbarWindow32":
        return "nothing"
    if name == "DirectUIHWND":            # (Explorer's search box is one too, inside a SearchEditBoxWrapperClass)
        return {"SHELLDLL_DefView": "files", "DUIViewWndClassName": "nothing"}.get(
            class_name(int(user32.GetParent(focused) or 0)), "text")
    if _texts_answer is None and (name == "Edit" or name.startswith("RichEdit")):
        threading.Thread(target=_ask_a_text, args=(focused,), daemon=True).start()     # the word there does not wait
    if win_rustyfiles.is_rustyfiles(hwnd) and not _takes_text(hwnd) and _texts_answer is not False:
        return "rustyfiles"
    return "text"


def _takes_text(hwnd: int) -> bool | None:
    """A text box of a RustyFiles window has the keyboard; None: the program is too busy to say.

    The window is drawn whole, there are no controls to ask.  But its library (GPUI) gives the window an input context
    only while something takes text, and the thread's input method window answers zeros when there is none.
    """
    window = imm32.ImmGetDefaultIMEWnd(hwnd)
    for question in (IMC_GETSENTENCEMODE, IMC_GETCONVERSIONMODE) if window else ():
        answer = ctypes.c_size_t()
        if not user32.SendMessageTimeoutW(window, WM_IME_CONTROL, question, 0, SMTO_ABORTIFHUNG, 100, ctypes.byref(answer)):
            return None
        if answer.value:
            return True
    return False


def _ask_a_text(hwnd: int) -> None:
    global _texts_answer
    answer = _takes_text(hwnd)
    if answer or answer is False and _focus(hwnd)[0] == hwnd:       # (it may have lost the keyboard meanwhile)
        _texts_answer = answer


def has_keyboard() -> bool:
    """A list has the keyboard, not a text: letters look for a name there, and Backspace goes back a folder."""
    hwnd = int(user32.GetForegroundWindow() or 0)
    return bool(hwnd) and _keyboard_in(hwnd) != "text"


def one_line() -> bool:
    """A text of one line has the keyboard (a field of a dialog, a name being changed): Tab and Enter leave it.

    In Explorer, in RustyFiles and in any list Tab goes on to the name of the next file.
    """
    hwnd = int(user32.GetForegroundWindow() or 0)
    focused, _ = _focus(hwnd)
    name = class_name(focused).casefold() if focused else ""
    if "edit" in name and "rich" not in name:       # (a program's own class may be made of it: WindowsForms10.EDIT.…)
        return (not user32.GetWindowLongW(focused, GWL_STYLE) & ES_MULTILINE      # a long name wraps under an icon
                or class_name(int(user32.GetParent(focused) or 0)) in RENAMED_IN)
    return win_rustyfiles.is_rustyfiles(hwnd)


def find(typed: str, other: str, may_move: Callable[[], bool]) -> str:
    """The name typed into the list that has the keyboard (``other``: by the same keys in the second layout).

    "selected" — it was meant in the other layout, and the list is on it now; "retype" — so it was, but the list can't
    be put on it from outside, or ``may_move()`` forbids it; "unread" — its names can't be read; "" — nothing to do.
    A thread of its own calls it.
    """
    hwnd = int(user32.GetForegroundWindow() or 0)
    where = _keyboard_in(hwnd) if hwnd else "text"
    if where in ("text", "nothing"):
        return ""
    if where == "files" and win_explorer.is_explorer(hwnd):
        done = win_explorer.put_on(hwnd, typed, other, lambda: may_move() and _keyboard_in(hwnd) == "files")
        return "unread" if done is None else str(done)
    names = _names(hwnd, where)
    if names is None:
        return "unread"
    return "" if listsearch.meant(names, typed, other) is None else "retype"


def _names(hwnd: int, where: str) -> list[str] | None:
    """What the folder open in a RustyFiles window or a file dialog has in it; None if it does not tell which that is."""
    from ..ctp import long_path

    try:
        folder = None
        if where == "rustyfiles":
            folder = rustyfiles.folder(win_rustyfiles.ask() or "{}", hwnd)
        elif where == "files" and class_name(hwnd) == "#32770":
            from .win_savebar import WindowsSaveDialogs

            folder = (WindowsSaveDialogs().folder(hwnd) or (None,))[0]
        if folder is None:
            return None
        with os.scandir(long_path(folder)) as entries:
            hidden = stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM
            return [entry.name for entry in entries if not entry.stat(follow_symlinks=False).st_file_attributes & hidden]
    except (OSError, ValueError, rustyfiles.SwitchedOff) as exc:
        log.info("the names in a list (%s): %s", where, exc)
        return None
