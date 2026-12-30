"""RustyFiles (github.com/gelenmedya/rustyfiles), a file manager used beside Explorer: what is selected in it.

It tells the user's other programs itself, once its switch «Разрешить скриптам получать список открытых папок» is on
(it is off by default): a named pipe answers every connection with a JSON of its windows, their tabs and what is
selected in each, and takes nothing in return.  platform/win_rustyfiles.py reads the pipe; here is what it answered.
"""

from __future__ import annotations

import json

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


def selected(answer: str, hwnd: int) -> list[str] | None:
    """Paths selected on the open tab of the window ``hwnd`` (of the pane in use, if there are two); None if the
    answer does not tell."""
    state = json.loads(answer)
    if state.get("enabled") is False:
        raise SwitchedOff
    for window in state.get("windows") or ():
        if str(window.get("hwnd")) != str(hwnd):
            continue
        tabs, number = window.get("tabs") or [], window.get("active_tab")
        if not isinstance(number, int) or not 0 <= number < len(tabs) or tabs[number].get("selection_unavailable"):
            return None
        return [plain(path) for path in tabs[number].get("selection") or ()]
    return None


def plain(path: str) -> str:
    """A path without the prefix of long ones: ``\\\\?\\UNC\\server\\…`` → ``\\\\server\\…``."""
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    return path.removeprefix("\\\\?\\")
