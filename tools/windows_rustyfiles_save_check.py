"""Switcher's panel «Сохранить как» while RustyFiles draws the save windows of other programs (Windows).

    python tools/windows_rustyfiles_save_check.py PROGRAM [PICTURES]
    python tools/windows_rustyfiles_save_check.py --picture NAME PICTURES        what was seen, in annotations

PROGRAM is ``current\\rustyfiles.exe`` of an unpacked portable build.  Its switch «rustyfiles в окнах «Открыть» и
«Сохранить»» is turned on the way it does it itself: two classes of Windows point at ``rustyfiles_dialog.dll`` beside it.
The whole Switcher runs, and another program asks for a file's name again and again.  A user with a mouse and a keyboard
presses the panel's buttons and its hotkeys (in the Russian layout too, after a click in the list, in "PDF" already, while
RustyFiles hangs now and then), pastes what was copied and presses «Сохранить», or does not wait for the button: Ctrl+V and
Enter at once.  The program must get the file it asked for, by that name, in "PDF", and never a file nobody saved.  Windows
that open a file or choose a folder, and RustyFiles' ordinary ones, have no panel.

Then what README tells of: a program whose window has controls of its own (Notepad's «Кодировка», as CorelDRAW has) keeps
Windows' window, and RustyFiles' button «Впредь открывать в окне самой Windows» gives it to any other; the panel is there.

Programs that run as administrator, as everything on CI does, get Windows' window whatever that switch says (COM leaves
the user's own classes out for them): the other programs are started with a user's rights.
"""

from __future__ import annotations

import contextlib
import ctypes
import logging
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
import winreg
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["SWITCHER_HOME"] = tempfile.mkdtemp(prefix="switcher-rustyfiles-")
os.environ["SWITCHER_ACCEPT_INJECTED"] = "1"                     # the keys of this check are injected
CLASSES = ("{DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7}", "{C0B4E2F3-BA21-4773-8DBA-335EC946EB8B}")
SETTINGS = 'language = "ru-RU"\nauto_update = false\nshow_whats_new = false\nquick_setup_closed = true\nbackground_offered = true\n'
SHIFT, CONTROL, ALT, ENTER, ESCAPE, UP_ARROW = 0x10, 0x11, 0x12, 0x0D, 0x1B, 0x26
EN_LAYOUT, RU_LAYOUT = "00000409", "00000419"
ORDER, OTHER, SHARED, NAME = "AKVAREL тест     4 pl", "ZEBRA     2 pl", "GEPARD     3 pl", "макет.pdf"
FIRST = "1.pdf"                                                  # … of the list
log = logging.getLogger("check")
lines: list[str] = []
failed: list[str] = []
went_well: list[str] = []                     # parts of the check nobody has been told of yet

#: the other program: does what ``asks.txt`` says ("save|folder|name"), tells in ``answer.txt`` what it got
PROGRAM = r"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
[ComImport, Guid("42f85136-db7e-439c-85f1-e4075d135fc8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IFileDialog {{
    [PreserveSig] int Show(IntPtr owner);
    void SetFileTypes(uint count, IntPtr types); void SetFileTypeIndex(uint index); void GetFileTypeIndex(out uint index);
    void Advise(IntPtr events, out uint cookie); void Unadvise(uint cookie);
    void SetOptions(uint options); void GetOptions(out uint options);
    void SetDefaultFolder(IntPtr item); void SetFolder(IntPtr item); void GetFolder(out IntPtr item);
    void GetCurrentSelection(out IntPtr item); void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string name);
}}
public static class Bare {{
    public static int Ask(string kind, uint options, string name) {{
        var it = (IFileDialog)Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid(kind)));
        uint now; it.GetOptions(out now); it.SetOptions(now | options);
        if (name != "") it.SetFileName(name);
        return it.Show(IntPtr.Zero);
    }}
}}
'@
while ($true) {{
    Start-Sleep -Milliseconds 100
    if (-not (Test-Path -LiteralPath '{asks}')) {{ continue }}
    $kind, $folder, $name = (Get-Content -LiteralPath '{asks}' -Encoding utf8 -TotalCount 1) -split '\|'
    Remove-Item -LiteralPath '{asks}'
    $answer = switch ($kind) {{
        'bare' {{ [Bare]::Ask('C0B4E2F3-BA21-4773-8DBA-335EC946EB8B', 0, $name) }}
        'folder' {{ [Bare]::Ask('DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7', 0x20, '') }}
        default {{
            $dialog = New-Object "System.Windows.Forms.$(if ($kind -eq 'open') {{ 'Open' }} else {{ 'Save' }})FileDialog"
            $dialog.InitialDirectory = $folder
            $dialog.FileName = $name
            $dialog.Filter = 'PDF|*.pdf'
            "$($dialog.ShowDialog()) $($dialog.FileName)"
        }}
    }}
    [IO.File]::WriteAllText('{answer}', "$answer", (New-Object Text.UTF8Encoding $false))
}}
"""


class Told(logging.Handler):
    """What Switcher writes of its panel, and all its complaints, among what the check says."""

    def emit(self, record: logging.LogRecord) -> None:
        text = record.getMessage()
        if record.levelno >= logging.WARNING or text.startswith("save bar"):
            error = record.exc_info and record.exc_info[1]
            where = error and error.__traceback__
            while where and where.tb_next:
                where = where.tb_next
            say(f"       {time.strftime('%M:%S')} {text[:300]}"
                + (f" {type(error).__name__}: {error} ({Path(where.tb_frame.f_code.co_filename).name}:{where.tb_lineno})" if where else ""))


def say(text: str) -> None:
    print(text, flush=True)
    lines.append(text)


def check(right: bool, what: str) -> bool:
    say(f"{'ok  ' if right else 'FAIL'} {what}")
    if not right:
        failed.append(what)
    return right


def report(part: str, last: bool = False) -> None:
    """What was said since the last one, where it can be read without the job's log.  An annotation holds 4 KB, and only ten
    notices of a step are kept: parts that went well share one."""
    said, wrong = "\n".join([f"[{part}]", *lines]), any(line.startswith("FAIL") for line in lines)
    lines.clear()
    if went_well and (wrong or last or len("\n".join([*went_well, said]).encode()) > 4000):
        annotate("notice", "\n".join(went_well))
        went_well.clear()
    if wrong or last:
        annotate("error" if wrong else "notice", said)
    else:
        went_well.append(said)


def annotate(level: str, text: str) -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        text = text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
        print(f"::{level} title=RustyFiles' save window::{text}", flush=True)


def until(true, seconds: float, step: float = 0.1):
    deadline = time.monotonic() + seconds
    while not (found := true()) and time.monotonic() < deadline:
        time.sleep(step)
    return found


class STARTUPINFO(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("reserved", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR), ("title", wintypes.LPWSTR),
                ("numbers", wintypes.DWORD * 8), ("show", wintypes.WORD), ("more", wintypes.WORD), ("bytes", ctypes.c_void_p),
                ("handles", wintypes.HANDLE * 3)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("process", wintypes.HANDLE), ("thread", wintypes.HANDLE), ("pid", wintypes.DWORD), ("tid", wintypes.DWORD)]


class LABEL(ctypes.Structure):
    _fields_ = [("sid", ctypes.c_void_p), ("attributes", wintypes.DWORD)]


def as_a_user(command: str) -> None:
    """Starts it with a token of ours without the administrator in it, of the medium integrity level."""
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    level, token, sid = wintypes.HANDLE(), wintypes.HANDLE(), ctypes.c_void_p()
    descriptor, acl = ctypes.c_void_p(), ctypes.c_void_p()
    there, usual = wintypes.BOOL(), wintypes.BOOL()
    by = ctypes.byref
    advapi.SaferCreateLevel.argtypes = (wintypes.DWORD,) * 3 + (ctypes.c_void_p,) * 2
    advapi.SaferComputeTokenFromLevel.argtypes = (wintypes.HANDLE, wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p)
    advapi.ConvertStringSidToSidW.argtypes = (wintypes.LPCWSTR, ctypes.c_void_p)
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p,
                                                                            ctypes.c_void_p)
    advapi.GetSecurityDescriptorDacl.argtypes = (ctypes.c_void_p,) * 4
    advapi.GetLengthSid.argtypes = (ctypes.c_void_p,)
    advapi.SetTokenInformation.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    advapi.CreateProcessAsUserW.argtypes = (wintypes.HANDLE, wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
                                            wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p,
                                            ctypes.c_void_p)

    def done(right) -> None:
        if not right:
            raise ctypes.WinError(ctypes.get_last_error())

    done(advapi.SaferCreateLevel(2, 0x20000, 1, by(level), None))                # SAFER_SCOPEID_USER, SAFER_LEVELID_NORMALUSER
    done(advapi.SaferComputeTokenFromLevel(level, None, by(token), 0, None))
    done(advapi.ConvertStringSidToSidW("S-1-16-8192", by(sid)))
    label = LABEL(sid, 0x20)                                                     # SE_GROUP_INTEGRITY
    done(advapi.SetTokenInformation(token, 25, by(label), ctypes.sizeof(label) + advapi.GetLengthSid(sid)))
    # what it creates (the pipe to the save window) is its own to open
    done(advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW("D:(A;;GA;;;WD)(A;;GA;;;SY)", 1, by(descriptor), None))
    done(advapi.GetSecurityDescriptorDacl(descriptor, by(there), by(acl), by(usual)))
    done(advapi.SetTokenInformation(token, 6, by(acl), ctypes.sizeof(acl)))
    startup, process = STARTUPINFO(cb=ctypes.sizeof(STARTUPINFO)), PROCESS_INFORMATION()
    done(advapi.CreateProcessAsUserW(token, None, ctypes.create_unicode_buffer(command), None, None, False, 0x10, None, None,
                                     by(startup), by(process)))                  # CREATE_NEW_CONSOLE


def its_save_windows(on: bool, library: Path) -> None:
    """What the switch in its settings writes (crates/rf-win/src/dialog_reg.rs)."""
    for name in CLASSES:
        key = rf"Software\Classes\CLSID\{name}"
        if on:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + r"\InprocServer32") as server:
                winreg.SetValueEx(server, "", 0, winreg.REG_SZ, str(library))
                winreg.SetValueEx(server, "ThreadingModel", 0, winreg.REG_SZ, "Apartment")
        else:
            for path in (key + r"\InprocServer32", key):
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)


class User:
    """Somebody with a mouse and a keyboard."""

    def __init__(self):
        self.user32 = user32 = ctypes.WinDLL("user32")
        user32.GetForegroundWindow.restype = user32.GetWindow.restype = user32.GetPropW.restype = wintypes.HWND
        user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
        user32.GetPropW.argtypes = (wintypes.HWND, wintypes.LPCWSTR)
        user32.GetKeyboardLayout.restype = user32.LoadKeyboardLayoutW.restype = ctypes.c_void_p
        user32.LoadKeyboardLayoutW.argtypes = (wintypes.LPCWSTR, wintypes.UINT)
        user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.c_void_p)
        user32.keybd_event.argtypes = (ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t)
        user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
        user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, *(ctypes.c_int,) * 4, wintypes.UINT)

    def key(self, code: int | str, *held: int) -> None:
        code = ord(code) if isinstance(code, str) else code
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
            self.key(ch.upper())

    def click(self, x: int, y: int, times: int = 1) -> None:
        self.user32.SetCursorPos(x, y)
        time.sleep(0.4)
        for _ in range(times):
            for what in (0x0002, 0x0004):                        # MOUSEEVENTF_LEFTDOWN, …UP
                self.user32.mouse_event(what, 0, 0, 0, 0)
                time.sleep(0.06)

    def front(self) -> int:
        return int(self.user32.GetForegroundWindow() or 0)

    def bring(self, hwnd: int) -> bool:
        for _ in range(5):
            if self.front() == hwnd:
                return True
            self.user32.keybd_event(ALT, 0, 0, 0)                # with Alt down Windows lets a program bring a window up
            self.user32.SetForegroundWindow(hwnd)
            self.user32.keybd_event(ALT, 0, 2, 0)
            time.sleep(0.4)
        return False

    def layout(self, hwnd: int) -> str:
        thread = self.user32.GetWindowThreadProcessId(hwnd, None)
        return {0x409: "EN", 0x419: "RU"}.get((self.user32.GetKeyboardLayout(thread) or 0) & 0xFFFF, "?")

    def set_layout(self, hwnd: int, which: str) -> None:
        self.user32.PostMessageW(hwnd, 0x50, 0, self.user32.LoadKeyboardLayoutW(which, 0) or 0)
        until(lambda: self.layout(hwnd) == {EN_LAYOUT: "EN", RU_LAYOUT: "RU"}[which], 3)

    def windows(self, wanted) -> list[int]:
        """The visible ones, the largest first: the window itself, not a tip of it."""
        found: list[int] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            if self.user32.IsWindowVisible(hwnd) and wanted(int(hwnd)):
                found.append(int(hwnd))
            return True

        self.user32.EnumWindows(visit, 0)

        def size(hwnd: int) -> int:
            place = wintypes.RECT()
            self.user32.GetWindowRect(hwnd, ctypes.byref(place))
            return (place.right - place.left) * (place.bottom - place.top)

        return sorted(found, key=size, reverse=True)

    def close(self, hwnd: int) -> None:
        self.user32.PostMessageW(hwnd, 0x0010, 0, 0)
        until(lambda: not self.user32.IsWindow(hwnd), 10)


def a_larger_screen() -> str:
    """The runner's is 1024×768: the save window has no room in it for much."""
    class DEVMODE(ctypes.Structure):
        _fields_ = [("name", wintypes.WCHAR * 32), ("version", wintypes.WORD * 2), ("size", wintypes.WORD), ("extra", wintypes.WORD),
                    ("fields", wintypes.DWORD), ("position", ctypes.c_long * 2), ("orientation", wintypes.DWORD * 2),
                    ("printer", ctypes.c_short * 5), ("form", wintypes.WCHAR * 32), ("pixels", wintypes.WORD), ("bits", wintypes.DWORD),
                    ("width", wintypes.DWORD), ("height", wintypes.DWORD), ("rest", wintypes.DWORD * 10)]

    user32 = ctypes.WinDLL("user32")
    mode = DEVMODE(size=ctypes.sizeof(DEVMODE), fields=0x80000 | 0x100000, width=1920, height=1080)
    result = user32.ChangeDisplaySettingsW(ctypes.byref(mode), 0)
    time.sleep(2)
    return f"{user32.GetSystemMetrics(0)}×{user32.GetSystemMetrics(1)} ({result})"


class Check:
    def __init__(self, program: Path, pictures: Path):
        from switcher import gui, savebar_ui
        from switcher.app import App
        from switcher.config import Config
        from switcher.savebar import new_folder_button

        self.program, self.pictures, self.user = program, pictures, User()
        home = self.home = Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()).resolve() / f"orders-{os.getpid()}"
        self.order, self.other = home / ORDER, home / OTHER
        for folder in (self.order, self.other, home / SHARED):
            folder.mkdir(parents=True)
            for name in ("a.pdf", "b.pdf"):
                (folder / name).write_text("x", encoding="utf-8")
        for folder in (home, program.parent.parent):             # (Python's own temporary folders are its user's alone)
            subprocess.run(["icacls", str(folder), "/grant", "*S-1-1-0:(OI)(CI)F", "/T", "/Q"], capture_output=True, check=True)
        self.asks, self.answer = home / "asks.txt", home / "answer.txt"
        self.share = f"orders{os.getpid()}"
        subprocess.run(["net", "share", f"{self.share}={home}", f"/grant:{os.environ['USERNAME']},full"], capture_output=True, check=True)
        config = Config()
        config.ai.enabled = config.updates.check_automatically = False
        config.snippets = {"015": "015-510-400_4_"}
        config.save_bar.buttons.append(new_folder_button().to_dict())
        self.root, self.app = gui.make_root(), App(config)
        self.said: list[str] = []
        self.app.backend.notify = lambda text, *_: self.said.append(text)
        self.panel = savebar_ui.start_save_bar(self.root, self.app)
        self.system, self.places, self.done = self.panel.system, [], threading.Event()
        logging.getLogger("switcher").setLevel(logging.INFO)
        logging.getLogger("switcher").addHandler(Told())

    # -- Tk's thread

    def run(self) -> None:
        threading.Thread(target=self.app.run, kwargs={"tray": False}, daemon=True).start()
        threading.Thread(target=self._user, daemon=True).start()
        self._look()
        self.root.mainloop()

    def _look(self) -> None:
        """Where the panel's buttons are."""
        from switcher.platform.win_savebar import _rect

        self.places = ([_rect(button.winfo_id()) for button in self.panel.window.winfo_children()]
                       if self.panel.position is not None else [])
        if self.done.is_set():
            self.root.quit()
        else:
            self.root.after(50, self._look)

    # -- the user

    def _user(self) -> None:
        try:
            self.everything()
        except Exception as exc:
            check(False, f"the check itself: {type(exc).__name__}: {exc}")
            log.exception("the check itself")
        finally:
            self.done.set()

    def title(self, dialog: int) -> str:
        from switcher import rustyfiles
        from switcher.platform.win_events import _title

        return rustyfiles.shown(_title(dialog))

    def seen(self, dialog: int):
        """What the window tells of itself (a new one tells nothing until it is drawn)."""
        from switcher.platform import win_rustyfiles_save

        return until(lambda: win_rustyfiles_save._asker.now(dialog, 3), 10)

    def ask(self, kind: str, folder: Path | str = "", name: str = NAME, is_there=None) -> int:
        """The other program asks for a file; the window it gets (0: none)."""
        from switcher.platform import win_rustyfiles

        self.answer.unlink(missing_ok=True)
        self.said.clear()
        before = set(self.user.windows(is_there or win_rustyfiles.is_rustyfiles))
        draft = self.asks.with_suffix(".new")
        draft.write_text(f"{kind}|{folder}|{name}", encoding="utf-8")
        draft.replace(self.asks)
        found = until(lambda: [w for w in self.user.windows(is_there or win_rustyfiles.is_rustyfiles) if w not in before], 40)
        if not check(bool(found), f"the window of «{kind}» is there"):
            return 0
        self.user.bring(found[0])
        return found[0]

    def panel_is_on(self, dialog: int, seconds: float = 10) -> bool:
        return bool(until(lambda: self.panel.dialog == dialog and self.places, seconds))

    def idle(self) -> bool:
        """The button has done its work."""
        time.sleep(0.1)
        return bool(until(lambda: not any(t.name == "switcher-save-bar" for t in threading.enumerate()), 20, 0.02))

    def press(self, index: int) -> float:
        """A click on a button of the panel; seconds its work took."""
        left, top, right, bottom = self.places[index]
        self.user.click((left + right) // 2, (top + bottom) // 2)
        began = time.monotonic()
        self.idle()
        return time.monotonic() - began

    def click_in_the_list(self, dialog: int) -> None:
        """On its empty part: from then on RustyFiles takes the name of a file selected there for the file's name."""
        seen = self.seen(dialog)
        self.user.click((seen.name_box[0] + seen.name_box[2]) // 2, seen.name_box[1] - 90)

    def name_in_the_box(self, dialog: int) -> str:
        """Copied from there: the window goes on telling the old name when a file selected in its list has taken its place."""
        left, top, right, bottom = self.seen(dialog).name_box
        self.user.click((left + right) // 2, (top + bottom) // 2)
        self.user.key("A", CONTROL)
        self.user.key("C", CONTROL)
        time.sleep(0.3)
        return self.clipboard()

    def save(self, dialog: int) -> str:
        """A click on «Сохранить»; what the program got."""
        left, top, right, bottom = self.seen(dialog).save
        self.user.click((left + right) // 2, (top + bottom) // 2)
        return self.answered()

    def picture(self, name: str, dialog: int) -> None:
        from PIL import ImageGrab

        from switcher.platform.win_savebar import _rect

        left, top, right, bottom = _rect(dialog)
        self.pictures.mkdir(parents=True, exist_ok=True)
        it = ImageGrab.grab((max(0, left - 10), max(0, top - 50), right + 10, bottom + 10), include_layered_windows=True)
        for quality in (45, 35, 25, 15, 5):
            it.convert("RGB").save(self.pictures / f"{name}.webp", quality=quality, method=6)
            if (self.pictures / f"{name}.webp").stat().st_size < 29_000:      # (what ``show`` can tell)
                break

    def unharmed(self, dialog: int, what: str) -> bool:
        return check(bool(self.user.user32.IsWindow(dialog)) and not self.answer.exists(), f"{what}: nothing is saved by itself")

    def everything(self) -> None:
        for _ in range(100):
            if self.app.backend._hkls:
                break
            time.sleep(0.1)
        say(f"     layouts: {sorted(self.app.backend._hkls)}")
        script = self.home / "program.ps1"
        script.write_text(PROGRAM.format(asks=self.asks, answer=self.answer), encoding="utf-8-sig")
        as_a_user(f'powershell -NoProfile -STA -ExecutionPolicy Bypass -File "{script}"')
        for part in (self.a_button, self.a_hotkey_after_a_click_in_the_list, self.already_in_pdf, self.a_template, self.on_a_share,
                     self.a_new_folder, self.a_folder_not_named_yet, self.a_file_picked_in_the_list, self.in_a_hurry,
                     self.enter_twice, self.another_size, self.a_question, self.a_browser, self.other_windows, self.hangs,
                     self.hangs_in_a_hurry, self.without_the_count, self.windows_own, self.in_a_hurry_in_windows_own):
            try:
                part()
            except Exception as exc:
                check(False, f"{part.__name__}: {type(exc).__name__}: {exc}")
                log.exception(part.__name__)
            for hwnd in self.user.windows(self.is_any_dialog):
                self.user.close(hwnd)
            report(part.__name__.replace("_", " "))

    def is_any_dialog(self, hwnd: int) -> bool:
        from switcher.platform import win_events, win_explorer, win_rustyfiles

        return win_rustyfiles.is_rustyfiles(hwnd) or win_explorer.class_name(hwnd) == "#32770" and win_events.has_file_browser(hwnd)

    def describe(self, dialog: int) -> str:
        from switcher.platform import win_events, win_explorer, win_rustyfiles
        from switcher.platform.win_savebar import _rect

        owner = int(self.user.user32.GetWindow(dialog, 4) or 0)
        marks = [name for name in ("UxSubclassInfo", "CC32SubclassInfo") if self.user.user32.GetPropW(dialog, name)]
        return (f"«{win_events._title(dialog)}» at {_rect(dialog)}, class {win_explorer.class_name(dialog)}, of "
                f"{Path(win_rustyfiles.program_of(dialog)).name}, its owner {win_explorer.class_name(owner) if owner else None}, "
                f"subclassed: {marks}, layout {self.user.layout(dialog)}")

    def a_button(self) -> None:
        dialog = self.ask("save", self.order)
        began = time.monotonic()
        there = self.panel_is_on(dialog)
        say(f"     {self.describe(dialog)}; the panel came in {time.monotonic() - began:.1f} s")
        say(f"     it tells: {self.seen(dialog)}")
        check(there, f"the panel is there, {self.panel.where}, at {self.panel.position}, {len(self.places)} buttons")
        time.sleep(1)
        self.picture("usual", dialog)
        took = self.press(1)
        there = self.clipboard()
        check(there == f"{ORDER} PANCH", f"«PANCH» copied {there!r} in {took:.2f} s")
        check((self.order / "PDF").is_dir() and self.title(dialog) == "PDF", f"… made «PDF», and it is open: {self.title(dialog)!r}")
        self.unharmed(dialog, "… and")
        self.picture("in PDF", dialog)
        self.user.key("V", CONTROL)
        got = self.save(dialog)
        check(got == rf"OK {self.order}\PDF\{ORDER} PANCH{NAME}", f"pasted before the name and saved: {got!r}")
        say(f"     said: {self.said}")

    def clipboard(self) -> str:
        import pyperclip

        return pyperclip.paste()

    def a_hotkey_after_a_click_in_the_list(self) -> None:
        for name in ("0 first.pdf", "a.pdf"):
            (self.order / "PDF" / name).write_text("x", encoding="utf-8")
        dialog = self.ask("save", self.home)
        self.panel_is_on(dialog)
        time.sleep(2.5)                                          # (Switcher turns a new save window to English)
        self.user.set_layout(dialog, RU_LAYOUT)
        self.click_in_the_list(dialog)
        self.user.key("L", CONTROL)                              # the user goes to the order themselves
        self.app.backend.type_text(ORDER + "\\")
        self.user.key(ENTER)
        check(until(lambda: self.title(dialog) == ORDER, 5), f"the order is open: {self.title(dialog)!r}")
        self.click_in_the_list(dialog)
        check(self.user.layout(dialog) == "RU", f"the user has the Russian layout: {self.user.layout(dialog)}")
        began = time.monotonic()
        self.user.key("3", CONTROL, SHIFT)
        self.idle()
        there = self.clipboard()
        check(there == f"{ORDER} PANCH + ЗАГИБ", f"Ctrl+Shift+3 copied {there!r} in {time.monotonic() - began:.2f} s")
        check(self.title(dialog) == "PDF", f"… and «PDF» is open: {self.title(dialog)!r}")
        self.unharmed(dialog, "… and")
        self.user.key("V", CONTROL)
        got = self.save(dialog)
        check(got == rf"OK {self.order}\PDF\{there}{NAME}", f"the name was left alone: {got!r}")
        say(f"     said: {self.said}")

    def already_in_pdf(self) -> None:
        dialog = self.ask("save", self.order / "PDF")            # (the last one was left in the Russian layout)
        self.panel_is_on(dialog)
        check(until(lambda: self.user.layout(dialog) == "EN", 3), f"a new save window is in the English layout: {self.user.layout(dialog)}")
        took = self.press(0)
        there = self.clipboard()
        check(there == ORDER, f"in «PDF» the name of the folder around it is copied: {there!r} in {took:.2f} s")
        check(self.title(dialog) == "PDF" and not (self.order / "PDF" / "PDF").exists(), f"… and it stays there: {self.title(dialog)!r}")
        self.unharmed(dialog, "… and")
        self.user.types("1")
        got = self.save(dialog)
        check(got == rf"OK {self.order}\PDF\1{NAME}", f"the caret is before the name: {got!r}")

    def a_template(self) -> None:
        """A file name completed as it is typed («Дописывание»)."""
        dialog = self.ask("save", self.order / "PDF", "x")
        self.panel_is_on(dialog)
        self.user.types("015")                                   # (the name offered is selected)
        until(lambda: self.seen(dialog).name == "015-510-400_4_", 3)
        there = self.seen(dialog).name
        self.user.types("a")
        got = self.save(dialog)
        check(got == rf"OK {self.order}\PDF\015-510-400_4_a.pdf", f"a name completed by a template: {there!r}, {got!r}")

    def on_a_share(self) -> None:
        order = rf"\\localhost\{self.share}\{SHARED}"
        dialog = self.ask("save", order)
        self.panel_is_on(dialog)
        took = self.press(2)
        there = self.clipboard()
        check(there == f"{SHARED} PANCH + ЗАГИБ" and self.title(dialog) == "PDF",
              f"on a network share: {there!r}, {self.title(dialog)!r} in {took:.2f} s")
        self.unharmed(dialog, "… and")
        self.user.key("V", CONTROL)
        got = self.save(dialog)
        check(got == rf"OK {order}\PDF\{there}{NAME}", f"… saved there: {got!r}")
        say(f"     said: {self.said}")

    def a_new_folder(self) -> None:
        from PIL import Image

        user32, number = self.user.user32, lambda: self.user.user32.GetClipboardSequenceNumber()
        dialog = self.ask("save", self.other)
        self.panel_is_on(dialog)
        self.click_in_the_list(dialog)
        picture = self.home / "picture.png"
        Image.new("RGB", (40, 30), "red").save(picture)
        copies = ("Add-Type -AssemblyName System.Windows.Forms, System.Drawing; "
                  f"[Windows.Forms.Clipboard]::SetImage([Drawing.Image]::FromFile('{picture}'))")
        subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", copies], check=False, timeout=60)
        self.user.bring(dialog)
        self.panel_is_on(dialog)
        before = number()
        self.press(len(self.places) - 1)
        made = until(lambda: [f.name for f in self.other.iterdir() if f.is_dir()], 5)
        check(bool(made) and number() == before and bool(user32.IsClipboardFormatAvailable(2)),
              f"«Новая папка» made {made}, and the picture in the clipboard is left alone")
        self.unharmed(dialog, "… and")
        time.sleep(0.7)
        self.picture("new folder", dialog)
        self.user.types("test")
        self.user.key(ENTER)
        until(lambda: (self.other / "test").is_dir(), 3)
        check((self.other / "test").is_dir(), f"… its name was typed: {[f.name for f in self.other.iterdir()]}")
        self.unharmed(dialog, "… and")
        got = self.save(dialog)
        check(got == rf"OK {self.other}\{NAME}", f"… and the file's own was left alone: {got!r}")
        say(f"     said: {self.said}")

    def a_folder_not_named_yet(self) -> None:
        """«Новая папка», and at once another button: the box for the new folder's name has the keyboard."""
        folder = self.home / "named" / OTHER
        folder.mkdir(parents=True)
        (folder / "ГОТОВ").mkdir()
        dialog = self.ask("save", folder)
        self.panel_is_on(dialog)
        self.press(len(self.places) - 1)
        until(lambda: len(list(folder.iterdir())) > 1, 5)
        time.sleep(0.7)
        before = {f.name for f in folder.iterdir()}
        self.press(1)
        there = {f.name for f in folder.iterdir()}
        check(self.clipboard() == f"{OTHER} PANCH" and self.title(dialog) == "PDF", f"a folder is being named, and «PANCH» works: {self.clipboard()!r}")
        check(len(before) == 2 and there == before | {"PDF"}, f"… no folder got another name: {sorted(there)}")
        self.unharmed(dialog, "… and")
        there = self.name_in_the_box(dialog)
        check(there == NAME, f"… the name stays: {there!r}")

    def a_file_picked_in_the_list(self) -> None:
        """Its name goes to the name box, and a button leaves it there."""
        folder = self.home / "picked" / OTHER
        folder.mkdir(parents=True)
        (folder / FIRST).write_text("the client's", encoding="utf-8")
        dialog = self.ask("save", folder)
        self.panel_is_on(dialog)
        left, top = self.seen(dialog).window[:2]
        self.user.click(left + 140, top + 183)                   # the first row
        time.sleep(0.5)
        told = self.seen(dialog).name
        self.press(1)
        self.user.key("V", CONTROL)
        got = self.save(dialog)
        check(got == rf"OK {folder}\PDF\{OTHER} PANCH{FIRST}", f"a file picked in the list (the window told {told!r}): {got!r}")

    def in_a_hurry(self, windows_own: bool = False) -> None:
        """Ctrl+V right after the hotkey, and Enter right after it: they wait until the button has done its work
        (savebar_early.py).  Up to 0.9.19 the name went into the place of the file's, into the address box, or nowhere."""
        import pyperclip

        window, where = ("Windows' window", {"is_there": self.is_any_dialog}) if windows_own else ("RustyFiles", {})
        right, wrong, told = f"{ORDER} PANCH{NAME}", [], []
        for wait in ("Ctrl held", 0.0, 0.05, 0.1, 0.2, 0.3, 0.5):
            for saves in (False, True):
                dialog = self.ask("save", self.order, **where)
                self.panel_is_on(dialog)
                if not windows_own:
                    self.click_in_the_list(dialog)
                time.sleep(0.3)
                pyperclip.copy("старое")
                self.hurries(wait, saves)
                if saves:
                    there, meant = self.answered(), rf"OK {self.order}\PDF\{right}"
                else:
                    time.sleep(0.5)
                    there = (self.windows_name(dialog), self.windows_folder(dialog)) if windows_own else (
                        self.name_in_the_box(dialog), self.title(dialog))
                    meant = (right.removesuffix(".pdf") if windows_own else right, "PDF")      # (Windows does not show the type)
                told.append(f"{wait}{' + Enter' if saves else ''}: {'right' if there == meant else there!r}")
                if there != meant:
                    wrong.append(told[-1])
                if self.user.user32.IsWindow(dialog):
                    self.user.close(dialog)
        lines[:] = [line for line in lines if line.startswith("FAIL")]           # (an annotation has room for the answer alone)
        check(not wrong, f"{window}: Ctrl+V after the hotkey: {'; '.join(told)}")

    def enter_twice(self) -> None:
        """The first one waits for the button and brings up «… уже есть. Заменить?»: a second one, pressed because nothing seemed
        to happen, must not be the yes to it.  One pressed a second later is."""
        there, told, wrong = self.order / "PDF" / f"{ORDER} PANCH{NAME}", [], []
        there.parent.mkdir(exist_ok=True)
        there.write_text("the client's", encoding="utf-8")
        for wait in (0.0, 0.3, 0.8):
            dialog = self.ask("save", self.order)
            self.panel_is_on(dialog)
            time.sleep(0.3)
            self.hurries(0.0, saves=True)
            time.sleep(wait)
            self.user.key(ENTER)
            time.sleep(0.8)
            early = self.answer.exists()
            time.sleep(0.5)
            self.user.key(ENTER)
            got = self.answered()
            told.append(f"{wait}: {'the program got it unasked' if early else 'the question is open'}, then {got!r}")
            if early or got != f"OK {there}":
                wrong.append(told[-1])
            if self.user.user32.IsWindow(dialog):
                self.user.close(dialog)
        lines[:] = [line for line in lines if line.startswith("FAIL")]
        check(not wrong, f"Enter twice after the hotkey, and once more: {'; '.join(told)}")
        there.unlink()

    def hurries(self, wait: float | str, saves: bool) -> None:
        """Ctrl+Shift+2, Ctrl+V so many seconds later (or with Ctrl kept down), and Enter."""
        keybd_event = self.user.user32.keybd_event
        if isinstance(wait, str):
            for code, up in ((CONTROL, 0), (SHIFT, 0), (0x32, 0), (0x32, 2), (SHIFT, 2), (0x56, 0), (0x56, 2), (CONTROL, 2)):
                keybd_event(code, 0, up, 0)
                time.sleep(0.03)
        else:
            self.user.key("2", CONTROL, SHIFT)                   # (it takes 0.07 s more after the keys are let go)
            time.sleep(wait)
            self.user.key("V", CONTROL)
        if saves:
            self.user.key(ENTER)
        self.idle()

    def answered(self) -> str:
        """What the program got."""
        until(self.answer.exists, 8)
        time.sleep(0.2)
        return self.answer.read_text(encoding="utf-8") if self.answer.exists() else "nothing"

    def in_a_hurry_in_windows_own(self) -> None:
        self.in_a_hurry(windows_own=True)

    def windows_folder(self, dialog: int) -> str:
        found = self.panel.system.folder(dialog)
        return Path(found[0]).name if found else ""

    def windows_name(self, dialog: int) -> str:
        from switcher.platform.win_savebar import Parts, get_text

        return get_text(Parts(dialog).file_edit)

    def resized(self, dialog: int, width: int) -> None:
        self.user.user32.SetWindowPos(dialog, None, 10, 60, width, 640, 0x0004)
        time.sleep(1.5)
        self.panel_is_on(dialog)
        time.sleep(1)
        say(f"     {width} wide: {self.panel.where}, the buttons at {self.places}; it tells {self.seen(dialog)}")

    def another_size(self) -> None:
        import shutil

        shutil.rmtree(self.order / "PDF", ignore_errors=True)
        dialog = self.ask("save", self.order)
        for width, where, index in ((740, "above", 3), (self.user.user32.GetSystemMetrics(0) - 40, "inside", 1)):
            self.resized(dialog, width)
            check(self.panel.where == where, f"the panel is {self.panel.where}")
            if where == "above":
                self.picture("small", dialog)
            took, label = self.press(index), ["", "PANCH", "", "ОБЖИГ"][index]
            check(self.clipboard() == f"{ORDER} {label}" and self.title(dialog) == "PDF",
                  f"«{label}» there: {self.clipboard()!r}, {self.title(dialog)!r} in {took:.2f} s")
            self.unharmed(dialog, "… and")
            self.user.key(UP_ARROW, ALT)
            until(lambda: self.title(dialog) == ORDER, 5)

    def without_the_count(self) -> None:
        """RustyFiles can leave out the row the panel stands in («Показывать строку состояния»)."""
        subprocess.run(["taskkill", "/F", "/IM", "rustyfiles.exe"], capture_output=True, check=False)
        settings = self.program.parent.parent / "data" / "settings.toml"
        kept = [line for line in settings.read_text(encoding="utf-8").splitlines() if not line.startswith("show_statusbar")]
        settings.write_text("\n".join(["show_statusbar = false", *kept]), encoding="utf-8")
        dialog = self.ask("save", self.order)
        self.resized(dialog, 1114)                               # (as it opens for the first time)
        check(self.panel.where == "above", f"without that row the panel is {self.panel.where}")
        self.resized(dialog, self.user.user32.GetSystemMetrics(0) - 40)
        check(self.panel.where == "inside", f"… and in a wide window {self.panel.where}")
        self.picture("wide", dialog)

    def a_question(self) -> None:
        """«… уже есть. Заменить?»: a button of the panel must not answer it."""
        (self.order / "PDF").mkdir(exist_ok=True)
        for name in (FIRST, NAME):
            (self.order / "PDF" / name).write_text("the client's", encoding="utf-8")
        dialog = self.ask("save", self.order / "PDF")
        self.panel_is_on(dialog)
        got = self.save(dialog)
        front = self.user.front()
        say(f"     the program got {got!r}; in front: {self.describe(front)}; the panel is on it: {self.panel.dialog == front}")
        self.picture("question", dialog)
        for index in "1235":
            self.user.key(index, CONTROL, SHIFT)
            self.idle()
        self.unharmed(dialog, "a question about a file that is there already")
        say(f"     said: {self.said}")
        self.user.key(ESCAPE)                                    # (of the question alone)
        time.sleep(0.5)
        self.unharmed(dialog, "… and answered with a no")
        self.press(0)
        check(self.clipboard() == ORDER, f"… then the buttons work again: {self.clipboard()!r}")
        self.click_in_the_list(dialog)                           # (names of files selected there go to the name box from then on)
        names = []
        for wait in (0.05, 0.1, 0.2, 0.3, 0.4):                  # Esc while a button is at work: the name box has the keyboard again
            seen = self.seen(dialog)
            for left, top, right, bottom in (seen.name_box, seen.save):
                self.user.click((left + right) // 2, (top + bottom) // 2)
            time.sleep(0.4)
            self.user.key("1", CONTROL, SHIFT)
            time.sleep(wait)
            self.user.key(ESCAPE)
            self.idle()
            names.append(self.name_in_the_box(dialog))
        check(set(names) == {NAME}, f"… answered with a no while a button is at work, the name stays: {names}")
        self.unharmed(dialog, "… and")
        there = {f.name: f.read_text(encoding="utf-8") for f in (self.order / "PDF").iterdir()}
        check(there == {FIRST: "the client's", NAME: "the client's"}, f"… nothing is changed: {there}")
        for name in (FIRST, NAME):
            (self.order / "PDF" / name).unlink()

    def a_browser(self) -> None:
        """A page saved from Edge: a program that knows nothing of this check, with a file type of its own."""
        import pyperclip

        from switcher.platform import win_events, win_explorer, win_rustyfiles

        page = self.home / "page.html"
        page.write_text("<title>page</title><p>text", encoding="utf-8")
        edge = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe"
        as_a_user(f'"{edge}" "--user-data-dir={self.home / "edge"}" --no-first-run --no-default-browser-check --no-sandbox "{page.as_uri()}"')
        browser = until(lambda: self.user.windows(lambda hwnd: win_explorer.class_name(hwnd) == "Chrome_WidgetWin_1"
                                                  and win_events._title(hwnd).startswith("page")), 40)
        if not browser:
            say(f"     Edge has not come up ({edge.exists()}): not tried")
            return
        self.user.bring(browser[0])
        time.sleep(3)
        self.user.key("S", CONTROL)
        found = until(lambda: self.user.windows(win_rustyfiles.is_rustyfiles), 20)
        if not check(bool(found), "Edge gets RustyFiles' save window"):
            return
        dialog = found[0]
        check(self.panel_is_on(dialog), "… with the panel")
        say(f"     {self.describe(dialog)}; it tells {self.seen(dialog)}")
        pyperclip.copy(str(self.other) + "\\")                  # (typed, every letter of it is looked up on the disk: once
        self.user.key("L", CONTROL)                             # RustyFiles went nowhere for ten seconds because of that)
        time.sleep(0.2)
        self.user.key("V", CONTROL)
        time.sleep(0.2)
        self.user.key(ENTER)
        check(until(lambda: self.title(dialog) == OTHER, 20), f"… it goes to the folder of the order: {self.title(dialog)!r}")
        took = self.press(1)
        there = self.clipboard()
        check(there == f"{OTHER} PANCH" and self.title(dialog) == "PDF", f"… «PANCH» there: {there!r}, {self.title(dialog)!r} in {took:.2f} s")
        self.user.key("V", CONTROL)
        self.save(dialog)
        saved = until(lambda: [f.name for f in (self.other / "PDF").iterdir() if f.suffix in (".htm", ".html")], 10)
        check(bool(saved) and saved[0].startswith(there + "page"), f"… and the page is saved there: {saved}")
        for hwnd in browser:
            self.user.close(hwnd)

    def other_windows(self) -> None:
        from switcher.platform import win_rustyfiles_save

        for kind in ("open", "folder", "bare"):                  # (bare: saving, by a program that names no window of its own)
            dialog = self.ask(kind, self.order, NAME if kind == "bare" else "")
            time.sleep(3)
            say(f"     {kind}: {self.describe(dialog)}")
            say(f"     … for a program: {win_rustyfiles_save.is_for_a_program(dialog)}; it tells {self.seen(dialog)}")
            check((self.panel.dialog == dialog) is (kind == "bare"), f"the panel is there: {bool(self.panel.dialog)}")
            self.user.close(dialog)
        from switcher.platform import win_rustyfiles

        before = set(self.user.windows(win_rustyfiles.is_rustyfiles))
        as_a_user(f'"{self.program}" "{self.order}"')
        own = until(lambda: [w for w in self.user.windows(win_rustyfiles.is_rustyfiles) if w not in before], 20)
        if check(bool(own), "a window of RustyFiles itself"):
            self.user.bring(own[0])
            time.sleep(3)
            say(f"     {self.describe(own[0])}")
            check(not self.panel.dialog and not win_rustyfiles_save.is_for_a_program(own[0]), "… has no panel")
            self.user.close(own[0])

    @contextlib.contextmanager
    def stopped_now_and_then(self, dialog: int, rnd: random.Random):
        """RustyFiles hangs, at any moment of a button's work: keys and questions wait then."""
        from switcher.platform import win_rustyfiles_save

        kernel32, ntdll = ctypes.WinDLL("kernel32"), ctypes.WinDLL("ntdll")
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = ntdll.NtSuspendProcess.argtypes = ntdll.NtResumeProcess.argtypes = (wintypes.HANDLE,)
        process, over, stops = kernel32.OpenProcess(0x0800, False, win_rustyfiles_save._process(dialog)), threading.Event(), []

        def stop_now_and_then() -> None:
            while not over.is_set():
                time.sleep(rnd.uniform(0.02, 0.5))
                ntdll.NtSuspendProcess(process)
                time.sleep(rnd.choice([0.05, 0.15, 0.3, 0.6]))
                ntdll.NtResumeProcess(process)
                stops.append(1)

        thread = threading.Thread(target=stop_now_and_then, daemon=True)
        thread.start()
        try:
            yield stops
        finally:
            over.set()
            thread.join(3)
            ntdll.NtResumeProcess(process)
            kernel32.CloseHandle(process)

    def hangs(self) -> None:
        from switcher.platform import win_rustyfiles

        dialog = self.ask("save", self.order)
        self.panel_is_on(dialog)
        seed = random.randrange(10**6)
        rnd = random.Random(seed)
        times, wrong, refused = [], [], 0
        with self.stopped_now_and_then(dialog, rnd) as stops:
            texts = [" PANCH", " PANCH + ЗАГИБ", " ОБЖИГ"]
            for turn in range(10):
                if self.title(dialog) == "PDF":
                    self.user.bring(dialog)
                    self.user.key(UP_ARROW, ALT)
                    until(lambda: self.title(dialog) == ORDER, 8)
                index, before = rnd.randrange(1, 4), len(self.said)
                began = time.monotonic()
                self.user.key(str(index + 1), CONTROL, SHIFT)
                self.idle()
                times.append(time.monotonic() - began)
                there, shown = self.clipboard(), until(lambda: self.title(dialog) == "PDF", 2) and "PDF"
                refused += len(self.said) - before
                if not self.user.user32.IsWindow(dialog) or self.answer.exists():
                    wrong.append(f"turn {turn}: the window is closed")
                    break
                if (there != ORDER + texts[index - 1] or shown != "PDF") and len(self.said) == before:
                    wrong.append(f"turn {turn}: {there!r}, {self.title(dialog)!r}, and nothing said")
        check(not wrong, f"RustyFiles stopped {len(stops)} times (seed {seed}), a button took "
                         f"{', '.join(f'{took:.1f}' for took in times)} s, {refused} said it did not work: {wrong or 'nothing wrong'}")
        say(f"     said: {self.said}")
        self.unharmed(dialog, "after all that")
        if win_rustyfiles.is_rustyfiles(dialog):
            got = self.save(dialog)
            check(got.startswith(f"OK {self.order}") and got.endswith(NAME), f"the name is still there: {got!r}")

    def hangs_in_a_hurry(self) -> None:
        """… and the user does not wait: the file is saved in "PDF" under both names, or not at all."""
        seed = random.randrange(10**6)
        rnd, told, wrong, right = random.Random(seed), [], [], rf"OK {self.order}\PDF\{ORDER} PANCH{NAME}"
        for _ in range(8):
            dialog = self.ask("save", self.order)
            self.panel_is_on(dialog)
            self.click_in_the_list(dialog)
            time.sleep(0.3)
            wait = round(rnd.uniform(0, 0.4), 2)
            with self.stopped_now_and_then(dialog, rnd):
                began = time.monotonic()
                self.hurries(wait, saves=True)
                took = time.monotonic() - began
            there = self.answered()
            told.append(f"{wait}: {'right' if there == right else repr(there)} in {took:.1f} s")
            if there != right and (there != "nothing" or self.name_in_the_box(dialog) not in (NAME, f"{ORDER} PANCH{NAME}")):
                wrong.append(told[-1])
            if self.user.user32.IsWindow(dialog):
                self.user.close(dialog)
        lines[:] = [line for line in lines if line.startswith("FAIL") or "early" in line or "WARN" in line]
        check(not wrong, f"RustyFiles stops now and then (seed {seed}), Ctrl+V and Enter at once: {'; '.join(told)}")

    def windows_own(self) -> None:
        """A program with controls of its own in that window, and a program the user has given Windows' window back."""
        from switcher.platform import win_events, win_explorer, win_rustyfiles

        def is_dialog(hwnd: int) -> bool:
            return win_explorer.class_name(hwnd) == "#32770" and win_events.has_file_browser(hwnd)

        dialog = self.ask("save", self.order)
        seen = self.seen(dialog)
        (left, _, _, _), (_, top, _, bottom) = seen.name_box, seen.save
        self.user.click(left + round((36 + 12 + 18) * (bottom - top) / 36), (top + bottom) // 2)    # the second of the lowest row
        found = until(lambda: self.user.windows(is_dialog), 20)
        check(bool(found) and self.panel_is_on(found[0]), "its second button gives Windows' window, and the panel is there")
        for hwnd in found or ():
            self.user.close(hwnd)
        found = self.ask("save", self.order, is_there=self.is_any_dialog)
        check(is_dialog(found) and self.panel_is_on(found), "… and from then on at once")
        self.user.close(found)
        as_a_user("notepad.exe")
        notepad = until(lambda: self.user.windows(lambda hwnd: win_explorer.class_name(hwnd) == "Notepad"), 20)
        check(bool(notepad) and self.user.bring(notepad[0]), "Notepad is there")
        self.user.key("S", CONTROL)
        found = until(lambda: self.user.windows(lambda hwnd: is_dialog(hwnd) or win_rustyfiles.is_rustyfiles(hwnd)), 25)
        check(bool(found) and is_dialog(found[0]) and self.panel_is_on(found[0]),
              "a save window with controls of the program's own stays Windows', and the panel is there")


def main(program: Path, pictures: Path) -> None:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    say(f"     the screen: {a_larger_screen()}")
    if not (program.parent.parent / ".portable").is_file():
        sys.exit(f"{program} is not in an unpacked portable build: its settings are the user's own")
    library = program.with_name("rustyfiles_dialog.dll")
    settings = program.parent.parent / "data" / "settings.toml"
    settings.parent.mkdir(exist_ok=True)
    if not settings.exists():
        settings.write_text(SETTINGS, encoding="utf-8")
    add_russian = ("$l = Get-WinUserLanguageList; if (@($l | Where-Object { $_.LanguageTag -like 'ru*' }).Count -eq 0) "
                   "{ $l.Add('ru-RU'); Set-WinUserLanguageList $l -Force }")
    subprocess.run(["powershell", "-NoProfile", "-Command", add_russian], check=False, timeout=90)
    for layout in (RU_LAYOUT, EN_LAYOUT):
        ctypes.WinDLL("user32").LoadKeyboardLayoutW(ctypes.c_wchar_p(layout), 0)
    its_log = Path(os.environ["LOCALAPPDATA"], "rustyfiles", "dialog.log")
    its_log.parent.mkdir(exist_ok=True)                          # it writes one only if its folder is there
    os.environ["RF_DIALOG_TRACE"] = "1"
    logging.basicConfig(level=logging.WARNING, stream=sys.stdout, format="       %(name)s: %(message)s")
    its_save_windows(True, library)
    try:
        Check(program, pictures).run()
    finally:
        its_save_windows(False, library)
        subprocess.run(["net", "share", f"orders{os.getpid()}", "/delete", "/y"], capture_output=True, check=False)
        for image in ("rustyfiles.exe", "notepad.exe"):
            subprocess.run(["taskkill", "/F", "/IM", image], capture_output=True, check=False)
        said = its_log.read_text(encoding="utf-8", errors="replace").splitlines() if its_log.exists() else []
        say("     its log:")
        for line in said[-14:]:
            say(f"       {line[:200]}")
        say(f"{'FAIL' if failed else 'ok  '} failed: {failed or 'nothing'}")
        report("the end", last=True)


def show(name: str, pictures: Path) -> None:
    """A picture in ten annotations of 4 KB: nothing else can be fetched from a job without its log."""
    import base64

    text = base64.b64encode((pictures / f"{name}.webp").read_bytes()).decode()
    parts = [text[at:at + 3900] for at in range(0, len(text), 3900)]
    print(f"{name}: {len(text)} characters")
    for number, part in enumerate(parts[:10]):
        print(f"::notice title=picture {name} {number + 1} of {len(parts)}::{part}", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "--picture":
        show(sys.argv[2], Path(sys.argv[3]))
        sys.exit()
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp(prefix="pictures-")))
    sys.stdout.flush()
    os._exit(1 if failed else 0)                                 # (the program's threads would keep this one alive)
