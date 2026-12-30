"""RustyFiles (github.com/gelenmedya/rustyfiles), a file manager used beside Explorer: what is selected in it.

It tells the user's other programs itself, once its switch «Разрешить скриптам получать список открытых папок» is on
(it is off by default): a named pipe answers every connection with a JSON of its windows, their tabs and what is
selected in each, and takes nothing in return.  platform/win_rustyfiles.py reads the pipe; here is what it answered.
"""

from __future__ import annotations

import json
import ntpath
import re
from collections.abc import Callable

from .ctp import Refusal

NAME = "rustyfiles"                                # its process, without «.exe»
WINDOW_CLASSES = ("GPUI::Window", "Zed::Window")   # (the second in its first versions); other programs have them too
SHOW_THE_SWITCH = "--settings=system/tools#state_api"      # its own link to that row («Copy link» in its settings)

TURN_ON = ("RustyFiles пока не показывает другим программам, что в ней выделено, поэтому Switcher не видит папку.\n\n"
           "Включите это в самой RustyFiles, один раз на каждом компьютере:\n"
           "Настройки → Система → Инструменты → «Разрешить скриптам получать список открытых папок».\n"
           "Кнопка «Показать переключатель» откроет эту страницу. Если такого там нет, обновите RustyFiles.\n\n"
           "Потом выделите папку и нажмите клавишу ещё раз.")


class SwitchedOff(Refusal):
    """RustyFiles keeps what is selected to itself: its switch is off.  ``program``: its .exe."""

    def __init__(self, program: str = ""):
        super().__init__(TURN_ON)
        self.program = program


def _open_tab(answer: str, hwnd: int) -> dict | None:
    """The open tab of the window ``hwnd`` (of the pane in use, if there are two); None if the answer does not tell."""
    state = json.loads(answer)
    if state.get("enabled") is False:
        raise SwitchedOff
    for window in state.get("windows") or ():
        if str(window.get("hwnd")) == str(hwnd):
            tabs, number = window.get("tabs") or [], window.get("active_tab")
            return tabs[number] if isinstance(number, int) and 0 <= number < len(tabs) else None
    return None


def selected(answer: str, hwnd: int) -> list[str] | None:
    """Paths selected in the window ``hwnd``; None if the answer does not tell."""
    tab = _open_tab(answer, hwnd)
    if tab is None or tab.get("selection_unavailable"):
        return None
    return [plain(path) for path in tab.get("selection") or ()]


def cursor(answer: str, hwnd: int) -> str | None:
    """The row the keyboard's cursor is on in the window ``hwnd``.  Never taken for what is selected (F9)."""
    tab = _open_tab(answer, hwnd)
    return plain(tab["cursor"]) if tab and tab.get("cursor") else None


def folder(answer: str, hwnd: int) -> str | None:
    """The folder shown in the window ``hwnd``; None if it shows something else or the answer does not tell."""
    tab = _open_tab(answer, hwnd)
    return plain(tab["path"]) if tab and tab.get("kind") == "folder" and tab.get("path") else None


def shown(title: str) -> str:
    """The folder open in a window by its title, «AKVAREL     4 pl - rustyfiles» (its settings can leave its name out)."""
    return title.removesuffix(f" - {NAME}")


def settings_file(program: str, roaming: str, is_file: Callable[[str], bool]) -> str:
    """Where the copy ``program`` keeps its settings: beside it when it was unpacked, not installed (``roaming``: %APPDATA%)."""
    folder, current = ntpath.split(ntpath.dirname(program))
    if current.lower() == "current" and is_file(ntpath.join(folder, ".portable")):
        return ntpath.join(folder, "data", "settings.toml")
    return ntpath.join(roaming, NAME, "settings.toml")


def counts_files(settings: str) -> bool:
    """Whether its windows have the lowest row, «12 элементов» (it is there unless switched off)."""
    return not re.search(r"^show_statusbar\s*=\s*false", settings, re.MULTILINE)


def plain(path: str) -> str:
    """A path without the prefix of long ones: ``\\\\?\\UNC\\server\\…`` → ``\\\\server\\…``."""
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    return path.removeprefix("\\\\?\\")
