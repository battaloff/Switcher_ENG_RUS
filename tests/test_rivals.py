"""Another keyboard-layout switcher beside Switcher (Punto Switcher): found, said, closed on a yes.

The user's video: «Пантон в сьнл» and Pause gave «Пантонссьнmyk», with Punto's «Отмена невозможна.» on
every press — two switchers answered the same key («Бля опять переключение через pause break плохо
работает»)."""

import sys
from types import SimpleNamespace

import pytest

from switcher.app import App
from switcher.platform import win_rivals

PUNTO_RUN = r'"C:\Program Files (x86)\Yandex\Punto Switcher\punto.exe" -run'
STARTUP = r"C:\Users\user\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup"


def test_punto_switcher_is_told_from_the_processes():
    processes = [("System", 4), ("PUNTO.EXE", 1234), ("explorer.exe", 99), ("Switcher.exe", 77), ("punto.exe", 1300)]
    assert win_rivals.rivals_in(processes) == {"Punto Switcher": [1234, 1300]}
    assert win_rivals.rivals_in([("explorer.exe", 99)]) == {}
    assert win_rivals.exe_of("Punto Switcher") == "punto.exe"


def test_its_startup_entries_are_found_and_only_them():
    run = {"Punto Switcher": PUNTO_RUN, "Switcher": r"C:\Users\user\AppData\Local\Programs\Switcher\Switcher.exe"}
    files = [STARTUP + r"\Punto Switcher.lnk", STARTUP + r"\desktop.ini", STARTUP + r"\AutoHotkey.lnk"]
    assert win_rivals.startup_hits(run, files, "punto.exe") == (["Punto Switcher"], [STARTUP + r"\Punto Switcher.lnk"])
    assert win_rivals.startup_hits({"Switcher": run["Switcher"]}, [], "punto.exe") == ([], [])


class FakeRivals:
    QUESTION = win_rivals.QUESTION
    exe_of = staticmethod(win_rivals.exe_of)

    def __init__(self, answer: bool, ended: int = 1, removed=("«Punto Switcher» из автозапуска",),
                 for_everyone=False):
        self.answer, self.ended, self.removed, self.for_everyone = answer, ended, list(removed), for_everyone
        self.asked, self.closed, self.unstarted = [], [], []
        self.processes = {"Punto Switcher": [1234]}

    def running(self):
        return self.processes

    def ask(self, text):
        self.asked.append(text)
        return self.answer

    def close(self, pids):
        self.closed.append(pids)
        return self.ended

    def remove_autostart(self, exe):
        self.unstarted.append(exe)
        return self.removed, self.for_everyone


def bare_app():
    app = App.__new__(App)
    app._rivals_asked = set()
    app.backend = SimpleNamespace(notes=[])
    app.backend.notify = app.backend.notes.append
    return app


def test_on_a_yes_punto_is_closed_and_taken_out_of_startup():
    app, rivals = bare_app(), FakeRivals(answer=True)
    app.check_rivals(rivals)
    assert len(rivals.asked) == 1 and "Punto Switcher" in rivals.asked[0] and "Pause" in rivals.asked[0]
    assert rivals.closed == [[1234]] and rivals.unstarted == ["punto.exe"]
    assert app.backend.notes == ["Punto Switcher закрыт и убран из автозапуска."]
    app.check_rivals(rivals)  # asked once a session
    assert len(rivals.asked) == 1


def test_on_a_no_it_is_left_running_and_not_asked_again():
    app, rivals = bare_app(), FakeRivals(answer=False)
    assert app.check_rivals(rivals) == ["Punto Switcher: left running"]
    assert rivals.closed == [] and rivals.unstarted == [] and app.backend.notes == []
    app.check_rivals(rivals)
    assert len(rivals.asked) == 1


def test_what_could_not_be_done_is_said():
    app, rivals = bare_app(), FakeRivals(answer=True, ended=0, removed=(), for_everyone=True)
    app.check_rivals(rivals)
    assert app.backend.notes == ["Не удалось закрыть Punto Switcher: закройте его сами — его значок в трее → «Выход»."]
    app, rivals = bare_app(), FakeRivals(answer=True, removed=(), for_everyone=True)
    app.check_rivals(rivals)
    assert app.backend.notes == [("Punto Switcher закрыт. Но он запускается вместе с Windows для всех пользователей — "
                                  "это убирает администратор.")]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows processes")
def test_the_processes_are_listed_on_windows():
    names = [name.lower() for name, _pid in win_rivals._processes()]
    assert "python.exe" in names or any(name.startswith("python") for name in names)
    assert win_rivals.running() == {}  # no Punto Switcher on the build machine


@pytest.mark.skipif(sys.platform != "win32", reason="Windows keyboard")
def test_ctrl_c_goes_by_key_codes_whatever_the_layout(monkeypatch):
    """pynput found the key for «c» through the layout of Switcher's own thread: in Russian there is no Latin
    «c», and it sent the character instead of the key, so no program took it for Ctrl+C."""
    from switcher.platform.windows import WindowsBackend

    sent = []
    backend = WindowsBackend.__new__(WindowsBackend)
    backend._busy = backend._settle = lambda: None
    monkeypatch.setattr(WindowsBackend, "_send", staticmethod(sent.append))
    backend._shortcut(("ctrl", "c"))
    backend._shortcut(("ctrl", "v"))
    assert [[(vk, flags & 0x2) for vk, _scan, flags in batch] for batch in sent] == [
        [(0x11, 0), (0x43, 0), (0x43, 0x2), (0x11, 0x2)], [(0x11, 0), (0x56, 0), (0x56, 0x2), (0x11, 0x2)]]
