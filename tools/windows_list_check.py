"""A folder's name typed in the wrong layout into a list of files (Windows): the list finds it, and never goes back.
And a correction never goes where the word was not typed: into the next file's name or the next field of a form.
And F8 («Подсчёт пластин») and Ctrl+Shift+F9 («Внести в CRM», the list of folders) in Explorer.

    python tools/windows_list_check.py [RUSTYFILES.EXE]

The whole Switcher runs, and names are typed as keys: into Explorer's list, its rename box, the list of an Open dialog
and a form in Edge; with the ``current\\rustyfiles.exe`` of an unpacked portable RustyFiles into its list and its rename
box.  Up to 0.9.11 Switcher erased the letters with Backspace, which is «Назад» there; and after Tab in a rename box the
next folder was renamed to the last word of the name before.  Every list is opened from its parent folder, so there is
somewhere to go back to.  F8 signs an order folder (made-up names) on this disk, on a network share and on a mapped
drive, and F9 pressed right after it must get the folder under its new name.  Ctrl+Shift+F9 on several folders opens
their list in front of Explorer, with the keyboard on it: Enter enters them into the tests' made-up CRM, and they are in
«ГОТОВ» then.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest.mock
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["SWITCHER_HOME"] = tempfile.mkdtemp(prefix="switcher-lists-")
os.environ["SWITCHER_ACCEPT_INJECTED"] = "1"                     # the keys of this check are injected
RETURN, TAB, SHIFT, CONTROL, ESCAPE, F2, F8, F9 = 0x0D, 0x09, 0x10, 0x11, 0x1B, 0x71, 0x77, 0x78
EN_LAYOUT, RU_LAYOUT = "00000409", "00000419"
RUSTYFILES_SETTINGS = """language = "ru-RU"
auto_update = false
show_whats_new = false
quick_setup_closed = true
background_offered = true
state_api = true
"""
FORM = """<!doctype html><meta charset="utf-8"><title>…</title><input id="a" autofocus><input id="b"><textarea id="c"></textarea>
<script>setInterval(() => { document.title = ["a", "b", "c"].map(name => document.getElementById(name).value).join("|")
  + "#" + document.activeElement.id + "#"; }, 100);</script>"""
lines: list[str] = []
failed: list[str] = []


def say(text: str) -> None:
    print(text, flush=True)
    lines.append(text)


def check(right: bool, what: str) -> None:
    say(f"{'ok  ' if right else 'FAIL'} {what}")
    if not right:
        failed.append(what)


def report(part: str) -> None:
    """What was said since the last one, where it can be read without the job's log (an annotation holds 4 KB)."""
    if lines and os.environ.get("GITHUB_ACTIONS") == "true":
        text = "\n".join(lines).replace("%", "%25").replace("\n", "%0A")
        level = "error" if any(line.startswith("FAIL") for line in lines) else "notice"
        print(f"::{level} title=Lists, {part}::{text}", flush=True)
    lines.clear()


def until(true, seconds: float, step: float = 0.1):
    deadline = time.monotonic() + seconds
    while not (found := true()) and time.monotonic() < deadline:
        time.sleep(step)
    return found


class User:
    """Somebody at the keyboard: keys by their places, whatever the layout."""

    def __init__(self):
        self.user32 = ctypes.WinDLL("user32")
        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.user32.GetKeyboardLayout.restype = ctypes.c_void_p
        self.user32.LoadKeyboardLayoutW.restype = ctypes.c_void_p
        self.user32.LoadKeyboardLayoutW.argtypes = (wintypes.LPCWSTR, wintypes.UINT)
        self.user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.c_void_p)
        self.user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        self.user32.keybd_event.argtypes = (ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t)
        self.user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)

    def key(self, code: int, *held: int) -> None:
        for modifier in held:
            self.user32.keybd_event(modifier, 0, 0, 0)
        self.user32.keybd_event(code, 0, 0, 0)
        time.sleep(0.03)
        self.user32.keybd_event(code, 0, 2, 0)
        for modifier in reversed(held):
            self.user32.keybd_event(modifier, 0, 2, 0)
        time.sleep(0.07)

    def types(self, keys: str) -> None:
        for ch in keys:
            self.key(ord(ch.upper()))

    def front(self) -> int:
        return int(self.user32.GetForegroundWindow() or 0)

    def title(self) -> str:
        text = ctypes.create_unicode_buffer(300)
        self.user32.GetWindowTextW(self.front(), text, 300)
        return text.value

    def layout(self) -> str:
        thread = self.user32.GetWindowThreadProcessId(self.front(), None)
        return {0x409: "EN", 0x419: "RU"}.get((self.user32.GetKeyboardLayout(thread) or 0) & 0xFFFF, "?")

    def set_layout(self, which: str) -> None:
        from switcher.platform.windows import GUITHREADINFO

        info = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
        self.user32.GetGUIThreadInfo(self.user32.GetWindowThreadProcessId(self.front(), None), ctypes.byref(info))
        # (a file dialog passes the request on only from the control that has the keyboard)
        self.user32.PostMessageW(info.hwndFocus or self.front(), 0x50, 0, self.user32.LoadKeyboardLayoutW(which, 0) or 0)
        until(lambda: self.layout() == {EN_LAYOUT: "EN", RU_LAYOUT: "RU"}[which], 3)
        time.sleep(1.2)                                          # and the letters typed before are forgotten


def start_switcher() -> tuple[object, list[str]]:
    """The whole program, without its windows, and a list that gets every Backspace and text it sends."""
    from switcher.app import App
    from switcher.config import Config

    config = Config()
    config.ai.enabled = False
    app, sent = App(config), []
    backspace, type_text = app.backend.backspace, app.backend.type_text
    app.backend.backspace = lambda count: (sent.append(f"Backspace x{count}"), backspace(count))[1]
    app.backend.type_text = lambda text: (sent.append(repr(text)), type_text(text))[1]
    press_keys, find = app.backend.press_keys, app.backend.find_in_list
    app.backend.press_keys = lambda codes: (sent.append(f"keys {''.join(codes)}"), press_keys(codes))[1]

    def look(typed, meant, may_move):
        began = time.monotonic()
        sent.append(f"{typed}|{meant}?")
        found = find(typed, meant, may_move)
        sent.append(f"{typed}: {found or 'nothing to do'}, {(time.monotonic() - began) * 1000:.0f} ms")
        return found

    app.backend.find_in_list = look

    class Told(logging.Handler):
        def emit(self, record):
            if record.name in ("switcher.controller", "switcher.platform.win_lists"):
                sent.append(f"[{record.getMessage()}]")

    logging.getLogger().addHandler(Told())
    logging.getLogger("switcher").setLevel(logging.INFO)
    threading.Thread(target=app.run, kwargs={"tray": False}, daemon=True).start()
    time.sleep(3)
    say(f"     layouts: {sorted(app.backend._hkls)}")
    return app, sent


def folders() -> Path:
    home = Path(tempfile.mkdtemp(prefix="orders-")).resolve()
    for name in ("AKVAREL     4 pl", "Zebra", "Абрикос", "Привет мир     2 pl"):
        (home / "inside" / name).mkdir(parents=True)
    for name in ("Zebra.txt", "Привет файл.txt", "Другой.txt", "AKVAREL.txt"):
        (home / "files").mkdir(exist_ok=True)
        (home / "files" / name).write_text("x", encoding="utf-8")
    return home


def in_a_list(user: User, sent: list[str], where: str, folder: str, selected) -> None:
    """A name typed in the wrong layout, both ways round; ``selected()`` — what the list is on."""
    for layout, keys, name, then in ((EN_LAYOUT, "ghbdtn", "Привет мир     2 pl", "RU"),
                                     (RU_LAYOUT, "akv", "AKVAREL     4 pl", "EN")):
        user.set_layout(layout)
        sent.clear()
        user.types(keys)
        until(lambda name=name: selected() == [name], 10)        # (on a busy machine RustyFiles took 2 s for an answer)
        time.sleep(0.5)
        check(selected() == [name] and folder in user.title() and not any("Backspace" in what for what in sent),
              f"{where}: {keys!r} finds {name!r}: on {selected()} in {user.title()!r}; sent {sent}")
        check(user.layout() == then, f"{where}: the layout is {user.layout()} now")


def names(folder: Path) -> list[str]:
    return sorted(entry.name for entry in folder.iterdir())


def restore(folder: Path, before: list[str]) -> None:
    for name in set(names(folder)) - set(before):
        (folder / name).rmdir()
    for name in before:
        (folder / name).mkdir(exist_ok=True)
    time.sleep(1.5)


def text_box() -> str:
    from switcher.platform import win_lists

    hwnd = int(win_lists.user32.GetForegroundWindow() or 0)
    info = win_lists.GUITHREADINFO(cbSize=ctypes.sizeof(win_lists.GUITHREADINFO))
    win_lists.user32.GetGUIThreadInfo(win_lists.user32.GetWindowThreadProcessId(hwnd, None), ctypes.byref(info))
    focused = int(info.hwndFocus or 0)
    return (f"{win_lists.class_name(focused)} in {win_lists.class_name(int(win_lists.user32.GetParent(focused) or 0))}, "
            f"style {win_lists.user32.GetWindowLongW(focused, win_lists.GWL_STYLE) & 0xFFFFFFFF:08x}, "
            f"one line: {win_lists.one_line()}")


def typed_name() -> str:
    from switcher.platform import win_lists
    from switcher.platform.win_savebar import get_text

    hwnd = int(win_lists.user32.GetForegroundWindow() or 0)
    info = win_lists.GUITHREADINFO(cbSize=ctypes.sizeof(win_lists.GUITHREADINFO))
    win_lists.user32.GetGUIThreadInfo(win_lists.user32.GetWindowThreadProcessId(hwnd, None), ctypes.byref(info))
    return get_text(int(info.hwndFocus or 0))


def box_for_the_name(user: User, sent: list[str], where: str, letters: str) -> str:
    """The letters find the folder, F2 opens the box.  Once there was a window of Explorer's own with a button instead (CI,
    30.12.2026): it is told of and closed, and the same is done again."""
    for _ in range(3):
        sent.clear()
        user.types(letters)
        time.sleep(0.5)
        user.key(F2)
        time.sleep(1)
        box = text_box()
        if box.endswith("one line: True"):                       # (RustyFiles draws its own: no Edit there)
            break
        say(f"     {where}: F2 after {letters!r} opened no box: {box}, in front {user.title()!r}; sent {sent}")
        user.key(ESCAPE)
        time.sleep(1)
    sent.clear()
    return box


def rename(user: User, sent: list[str], where: str, inside: Path) -> None:
    """The rename box of the same window is a text: the word is typed again in the other layout there."""
    before = names(inside)
    user.set_layout(EN_LAYOUT)
    box = box_for_the_name(user, sent, where, "zebra")
    user.types("yjdsq")                                          # «новый»
    time.sleep(0.7)
    typed, now = typed_name(), text_box()
    user.key(RETURN)
    until(lambda: "новый" in names(inside), 4)
    check("новый" in names(inside) and "Zebra" not in names(inside),
          f"{where}: 'Zebra' is renamed to «новый», typed in the wrong layout: {names(inside)}; sent {sent}; {box}; "
          f"typed {typed!r} in {now}, {user.title()!r}")
    restore(inside, before)


def next_name(user: User, sent: list[str], where: str, inside: Path) -> None:
    """Tab in a rename box goes on to the name of the next file: the correction of the last word must not go there."""
    before = names(inside)
    user.set_layout(EN_LAYOUT)
    box = box_for_the_name(user, sent, where, "akvarel")
    user.types("yt")                                             # «не»: too short to be known before it is over
    user.key(TAB)
    time.sleep(1.5)
    then = text_box()
    user.key(ESCAPE)
    time.sleep(0.5)
    wanted = sorted({"yt", *before} - {"AKVAREL     4 pl"})
    check(names(inside) == wanted, f"{where}: a name and Tab: {names(inside)}; sent {sent}; {box}; then {then}")
    restore(inside, before)


def explorer(user: User, sent: list[str], home: Path) -> None:
    from switcher.platform import win_explorer

    for _ in range(4):
        subprocess.Popen(f'explorer.exe /select,"{home / "inside"}"')
        time.sleep(5)
        user.key(RETURN)
        if until(lambda: "inside" in user.title(), 4):
            break
    time.sleep(1)
    check(win_explorer.is_explorer(user.front()) and "inside" in user.title(), f"Explorer is open: {user.title()!r}")

    def selected():
        return [Path(path).name for path in win_explorer.selected(user.front()) or []]

    in_a_list(user, sent, "Explorer", "inside", selected)
    report("Explorer")
    for view, digit in (("details", "6"), ("large icons", "2")):
        user.key(ord(digit), CONTROL, SHIFT)
        time.sleep(1)
        rename(user, sent, f"Explorer, {view}", home / "inside")
        next_name(user, sent, f"Explorer, {view}", home / "inside")
    report("names in Explorer")
    user.set_layout(EN_LAYOUT)
    user.types("ghb")
    until(lambda: selected() == ["Привет мир     2 pl"], 4)
    user.key(RETURN)
    check(bool(until(lambda: "Привет мир" in user.title(), 4)), f"Explorer: Enter opens it: {user.title()!r}")


def plates(user: User, app, home: Path) -> None:
    """F8 counts the plates of the selected order folder and signs it; F9 right after it gets the new name."""
    from switcher.ctp_ui import CrmKeys
    from switcher.platform import win_explorer

    share, drive = f"orders{os.getpid()}", "Y:"
    for command in (["net", "share", f"{share}={home}", f"/grant:{os.environ['USERNAME']},full"],
                    ["net", "use", drive, rf"\\localhost\{share}"]):
        done = subprocess.run(command, capture_output=True, text=True, check=False)
        say(f"     {' '.join(command[:2])}: {(done.stdout or done.stderr).strip()}")
    day, one = Path("CtP", "2026", "ДЕКАБРЬ", "30.12.26"), "AKVAREL   (id_00042)"
    for name in (one, "BETA print"):
        (home / day / name / "PDF").mkdir(parents=True)
        (home / day / name / "PDF" / "745-605_4_acme_box.pdf").write_bytes(b"%PDF-1.4\n")
    app.config.ctp_crm.enabled = True
    app.config.ctp_crm.roots = [str(home / "CtP"), rf"\\localhost\{share}\CtP"]
    keys, said, f9 = CrmKeys(app, types.SimpleNamespace(call=lambda fn: None)), [], []
    keys.show_tip, keys.show_window = said.append, lambda text, **_: said.append(text)
    keys._enter = lambda turn, p, answer, spent: f9.append(turn.folder)
    keys.start()
    order = home / day / one
    for where, root in (("on this disk", str(home)), ("on a network share", rf"\\localhost\{share}"),
                        ("on a mapped drive", f"{drive}\\")):
        order = Path(root, day, order.name)
        for _ in range(4):
            subprocess.Popen(f'explorer.exe /select,"{order}"')
            if until(lambda order=order: win_explorer.is_explorer(user.front())
                     and win_explorer.selected(user.front()) == [str(order)], 10):
                break
        right, times = 0, []
        for press in range(10):                                  # a PDF more or less, so there is a new number every time
            more = order / "PDF" / "745-605_4+k_acme_lid.pdf"
            more.unlink() if more.exists() else more.write_bytes(b"%PDF-1.4\n")
            wanted = order.with_name(f"{one}     {9 if more.exists() else 4} pl")
            f9.clear()
            began = time.monotonic()
            user.key(F8)
            user.key(F9)
            until(lambda: f9, 8, 0.02)
            times.append(time.monotonic() - began)
            if wanted.is_dir() and f9 == [win_explorer.network_path(str(wanted))]:
                right += 1
            else:
                say(f"     press {press + 1}: {sorted(names(wanted.parent))}; F8 says {said[-1:]}, F9 gets {f9}")
            order = wanted if wanted.is_dir() else order
        check(right == 10, f"F8 in Explorer signs the folder, F9 right after it gets the new name, {where}: {right} of 10, "
                           f"the longest {max(times):.2f} s; {said[-1:]}")
    before = names(home / day)
    user.key(ord("A"), CONTROL)
    user.key(F8, SHIFT)
    until(lambda: said and "Итого" in said[-1], 5)
    check(names(home / day) == before and said[-1].count("Итого") == 2, f"Shift+F8 only tells: {said[-1]!r}")
    user.key(F8)
    wanted = [f"{one}     4 pl", "BETA print     4 pl"]
    until(lambda: names(home / day) == wanted, 5)
    check(names(home / day) == wanted, f"F8 signs all the selected folders: {names(home / day)}; {said[-1:]}")
    subprocess.run(["net", "use", drive, "/delete", "/y"], capture_output=True, check=False)
    subprocess.run(["net", "share", share, "/delete", "/y"], capture_output=True, check=False)


def many(user: User, app, home: Path) -> None:
    """Ctrl+Shift+F9: the list comes up in front of Explorer; Enter — the folders are entered and moved, Enter — it goes."""
    sys.path.insert(0, str(ROOT / "tests"))
    sys.modules.setdefault("pytest", unittest.mock.MagicMock())  # (where the tests are not run there is none)
    from test_ctp_enter import FakeForm
    from test_ctp_reader import FakeCrm

    from switcher import ctp_batch, gui
    from switcher.ctp_reader import Reader
    from switcher.ctp_ui import CrmKeys
    from switcher.platform import win_explorer

    settings, day, root, calls = app.config.ctp_crm, home / "CtP" / "2026" / "ДЕКАБРЬ" / "29.12.26", gui.make_root(), queue.Queue()
    root.withdraw()
    orders = ["ACME one     4 pl", "ACME two     4 pl", "ACME without plates"]
    for name in orders:
        (day / name / "PDF").mkdir(parents=True)
        (day / name / "PDF" / f"745-605_4_acme_{name.split()[1]}.pdf").write_bytes(b"%PDF-1.4\n")
    (home / "counter.txt").write_text("43", encoding="utf-8")
    settings.enabled = settings.past_days = settings.move_to_done = True
    settings.counter, settings.roots, settings.reader_host = str(home / "counter.txt"), [str(home / "CtP")], "made up"
    db = FakeCrm()
    db.db.execute("INSERT INTO product (id, product_name) VALUES (3, '745 x 605 - 0.30')")
    db.add("ACME LLC", "745-605_4_acme_old (id_00007_01).pdf", date=time.strftime("%Y.%m.%d"))
    keys, said = CrmKeys(app, types.SimpleNamespace(root=root, call=calls.put)), []
    keys.show_tip, keys.show_window = said.append, lambda text, **_: said.append(text)
    keys.start()
    keys.reader, keys.crm = Reader(settings, connect=db.connect), FakeForm(db)
    keys.crm.check = lambda reader: None

    def soon(true, seconds: float = 8):
        """``true()`` before long; the window lives meanwhile."""
        def look():
            while not calls.empty():
                calls.get()()
            root.update()
            return true()

        return until(look, seconds, 0.02)

    for _ in range(4):
        subprocess.Popen(f'explorer.exe /select,"{day / orders[0]}"')
        if until(lambda: win_explorer.is_explorer(user.front())
                 and win_explorer.selected(user.front()) == [str(day / orders[0])], 10):
            break
    user.key(ord("A"), CONTROL)
    explorer, layout, began = user.front(), user.layout(), time.monotonic()
    user.key(F9, CONTROL, SHIFT)
    soon(lambda: keys._list and keys._list.batch.stage == ctp_batch.LIST and not keys._list.batch.unread)
    batch = keys._list.batch
    say(f"     the list after {time.monotonic() - began:.2f} s; layout {layout}, now {user.layout()}")
    check([(item.name, item.state) for item in batch.items] == [
        ("ACME one 4 pl", ctp_batch.READY), ("ACME two 4 pl", ctp_batch.READY), ("ACME without plates", ctp_batch.REFUSED)],
        f"Ctrl+Shift+F9 opens the list of the selected folders, as Explorer has them: {batch.as_text()!r}; {batch.hint!r}")
    window = int(keys._list.win.wm_frame(), 16)
    came = soon(lambda: user.front() == window, 3)
    soon(lambda: False, 1)                                       # it is not covered again
    check(came and user.front() == window, f"the list is in front, with the keyboard: {user.title()!r}")
    check(keys.crm.posts == [] and names(day) == sorted(orders), "nothing is entered yet")
    began = time.monotonic()
    user.key(RETURN)
    soon(lambda: batch.stage == ctp_batch.LIST and batch.asked_for, 20)
    done = ["ACME one   (id_00043)     4 pl", "ACME two   (id_00044)     4 pl"]
    check(names(day) == ["ACME without plates", "ГОТОВ"] and names(day / "ГОТОВ") == done
          and [post[:3] for post in keys.crm.posts] == [("ACME LLC", "3", 4)] * 2
          and (home / "counter.txt").read_text(encoding="utf-8") == "45",
          f"Enter enters them, {time.monotonic() - began:.2f} s: {batch.as_text()!r}; {batch.hint!r}; {names(day)}; the "
          f"CRM got {keys.crm.posts}; {said[-1:]}")
    say("     " + " | ".join(entry.spent for entry in keys.journal().recent()))
    user.key(RETURN)
    soon(lambda: keys._list is None, 3)
    soon(lambda: user.front() == explorer, 3)
    check(keys._list is None and user.front() == explorer, f"Enter closes it, and Explorer is in front again: {user.title()!r}")
    root.destroy()


def open_dialog(user: User, sent: list[str], home: Path) -> None:
    for _ in range(3):
        if _open_dialog(user, sent, home):
            break
        say("     the whole machine stood still while the name was typed: once more")


def _open_dialog(user: User, sent: list[str], home: Path) -> bool:
    """False: the names were looked up for seconds, and Enter came before the name (a look-up asks the dialog for half a
    second at most: the rest is the disk and Windows)."""
    from switcher.platform.win_lists import _keyboard_in
    from switcher.platform.win_savebar import Parts, get_text

    answer = home / "chosen.txt"
    answer.unlink(missing_ok=True)
    script = ("Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms.OpenFileDialog; "
              f"$d.InitialDirectory = '{home / 'files'}'; $null = $d.ShowDialog(); "
              f"[IO.File]::WriteAllText('{answer}', $d.FileName)")
    process = subprocess.Popen(["powershell", "-NoProfile", "-STA", "-Command", script])
    if not until(lambda: user.user32.GetForegroundWindow() and user.title() in ("Open", "Открытие"), 30):
        check(False, f"an Open dialog is there: {user.title()!r}")
        process.kill()
        return True
    time.sleep(2)
    for _ in range(8):
        if _keyboard_in(user.front()) == "files":
            break
        user.key(TAB, SHIFT)
        time.sleep(0.3)
    user.set_layout(EN_LAYOUT)
    sent.clear()
    before = _keyboard_in(user.front()), user.layout()
    user.types("ghbdtn")
    time.sleep(2.5)
    box = Parts(user.front()).file_edit
    say(f"     the dialog {user.title()!r}: the keyboard is in {before}, then in {_keyboard_in(user.front()), user.layout()}; "
        f"the file name is {get_text(box) if box else None!r}")
    for _ in range(3):                                           # opens the file the list is on; the first Enter after
        user.key(RETURN)                                         # letters does nothing there, without Switcher too
        if until(answer.exists, 3):
            break
    chosen = Path(answer.read_text(encoding="utf-8")).name if answer.exists() else "nothing was opened"
    process.kill()
    took = [int(what.split()[-2]) for what in sent if what.endswith(" ms")]
    if chosen != "Привет файл.txt" and max(took, default=0) > 2000:
        return False
    check(chosen == "Привет файл.txt" and not any("Backspace" in what for what in sent),
          f"an Open dialog: 'ghbdtn' and Enter open {chosen!r}; sent {sent}")
    return True


def form(user: User, app, sent: list[str], home: Path) -> None:
    """A form on a web page: Tab goes on to the next field."""
    edge = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe"
    page = home / "form.html"
    page.write_text(FORM, encoding="utf-8")
    process = subprocess.Popen([str(edge), f"--user-data-dir={home / 'edge'}", "--no-first-run",
                                "--no-default-browser-check", f"--app={page.as_uri()}"])
    until(lambda: "#a#" in user.title(), 30)
    user.set_layout(EN_LAYOUT)
    sent.clear()
    heard = app.backend.keys_seen
    user.types("yt")                                             # «не»: too short to be known before it is over
    user.key(TAB)
    user.types("ntrcn")                                          # «текст»
    until(lambda: "yt|текст|#b#" in user.title(), 8)             # (Edge starts for the first time: everything is slow)
    check("yt|текст|#b#" in user.title(), f"a form in Edge, 'yt', Tab, 'ntrcn': {user.title()!r}; sent {sent}; heard "
                                          f"{app.backend.keys_seen - heard} of 8 presses")
    process.kill()


def rustyfiles(user: User, sent: list[str], home: Path, program: Path) -> None:
    from switcher.platform import win_rustyfiles

    settings = program.parent.parent / "data" / "settings.toml"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(RUSTYFILES_SETTINGS, encoding="utf-8")
    subprocess.Popen([str(program), "--select", str(home / "inside")])
    until(lambda: win_rustyfiles.is_rustyfiles(user.front()), 40)
    time.sleep(5)
    user.key(RETURN)
    time.sleep(1.5)

    def selected():
        for window in json.loads(win_rustyfiles.ask() or "{}").get("windows", []):
            tab = window["tabs"][window["active_tab"]]
            return [Path(path).name for path in tab["selection"]]
        return None

    check(win_rustyfiles.is_rustyfiles(user.front()) and "inside" in user.title(), f"RustyFiles is open: {user.title()!r}")
    in_a_list(user, sent, "RustyFiles", "inside", selected)
    report("RustyFiles")
    rename(user, sent, "RustyFiles", home / "inside")
    next_name(user, sent, "RustyFiles", home / "inside")
    report("names in RustyFiles")


def main(program: str = "") -> None:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    user = User()
    add_russian = ("$l = Get-WinUserLanguageList; if (@($l | Where-Object { $_.LanguageTag -like 'ru*' }).Count -eq 0) "
                   "{ $l.Add('ru-RU'); Set-WinUserLanguageList $l -Force }")
    subprocess.run(["powershell", "-NoProfile", "-Command", add_russian], check=False, timeout=90)
    for layout in (RU_LAYOUT, EN_LAYOUT):
        user.user32.LoadKeyboardLayoutW(layout, 0)
    (app, sent), home = start_switcher(), folders()
    explorer(user, sent, home)
    report("Enter in Explorer")
    plates(user, app, home)
    report("plates in Explorer")
    many(user, app, home)
    report("a list for the CRM")
    open_dialog(user, sent, home)
    report("an Open dialog")
    form(user, app, sent, home)
    report("a form")
    if program:
        rustyfiles(user, sent, home, Path(program).resolve())


if __name__ == "__main__":
    try:
        main(*sys.argv[1:2])
    except Exception as exc:
        check(False, f"the check itself: {type(exc).__name__}: {exc}")
        raise
    finally:
        subprocess.run(["taskkill", "/F", "/IM", "rustyfiles.exe"], capture_output=True, check=False)
        report("the end")
        print(f"failed: {failed or 'nothing'}", flush=True)
        os._exit(1 if failed else 0)                             # (the program's threads would keep this one alive)
