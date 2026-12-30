"""The save windows of other programs while RustyFiles draws them, and Switcher's panel «Сохранить как» (Windows).

    python tools/windows_rustyfiles_save_check.py PROGRAM

PROGRAM is ``current\\rustyfiles.exe`` of an unpacked portable build.  Its switch «rustyfiles в окнах «Открыть» и
«Сохранить»» is turned on the way it does it itself: two classes of Windows point at ``rustyfiles_dialog.dll`` beside it.
Then two programs save a file: Notepad, whose window has a list of its own («Кодировка»), as CorelDRAW's has, and one
that adds nothing.  The first must stay Windows' own window, with what Switcher's panel needs; the second is
RustyFiles' own, and what can be learnt of it from outside is written down.  Then the button README tells of is pressed
there («Впредь открывать в окне самой Windows»): the program must get Windows' window, with the panel, then and later.

Programs that run as administrator, as everything on CI does, get Windows' window whatever that switch says (COM leaves
the user's own classes out for them): both are started with a user's rights.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import tempfile
import time
import winreg
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("SWITCHER_HOME", tempfile.mkdtemp(prefix="switcher-rustyfiles-"))
CLASSES = ("{DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7}", "{C0B4E2F3-BA21-4773-8DBA-335EC946EB8B}")
SETTINGS = 'language = "ru-RU"\nauto_update = false\nshow_whats_new = false\nquick_setup_closed = true\nbackground_offered = true\n'
CONTROL, ESCAPE, ENTER, UP = 0x11, 0x1B, 0x0D, 0x0002
lines: list[str] = []
failed: list[str] = []

SAVES = """
whoami /groups | findstr /C:"Mandatory Label" | Out-File -Encoding utf8 '{rights}'
Add-Type -AssemblyName System.Windows.Forms
foreach ($time in 1..3) {{
    $dialog = New-Object System.Windows.Forms.SaveFileDialog
    $dialog.InitialDirectory = '{folder}'
    $dialog.FileName = 'макет.pdf'
    $dialog.Filter = 'PDF|*.pdf'
    "$($dialog.ShowDialog()) $($dialog.FileName)" | Out-File -Append -Encoding utf8 '{answer}'
}}
"""

#: what another program is told of a window: the parts, with their numbers and texts
PARTS = """
param([long]$window, [string]$button)
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$element = [System.Windows.Automation.AutomationElement]
$root = $element::FromHandle([IntPtr]$window)
function Part($id) {
    $root.FindFirst('Descendants', (New-Object System.Windows.Automation.PropertyCondition($element::AutomationIdProperty, $id)))
}
if ($button) { (Part $button).GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() }
Start-Sleep -Milliseconds 500
foreach ($part in $root.FindAll('Descendants', [System.Windows.Automation.Condition]::TrueCondition)) {
    $value = $null
    if ($part.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$value)) { $value = $value.Current.Value }
    "$($part.Current.ControlType.ProgrammaticName -replace 'ControlType.', '') $($part.Current.AutomationId) '$($part.Current.Name)' '$value' at $($part.Current.BoundingRectangle)"
}
"""


def say(text: str) -> None:
    print(text, flush=True)
    lines.append(text)


def check(right: bool, what: str) -> None:
    say(f"{'ok  ' if right else 'FAIL'} {what}")
    if not right:
        failed.append(what)


def until(true, seconds: float, step: float = 0.2):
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


def main(program: Path) -> None:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    import pyperclip

    from switcher.platform import win_events, win_explorer, win_rustyfiles, win_savebar

    if not (program.parent.parent / ".portable").is_file():
        sys.exit(f"{program} is not in an unpacked portable build: its settings are the user's own")
    library = program.with_name("rustyfiles_dialog.dll")
    settings = program.parent.parent / "data" / "settings.toml"
    settings.parent.mkdir(exist_ok=True)
    if not settings.exists():
        settings.write_text(SETTINGS, encoding="utf-8")
    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = user32.GetWindow.restype = wintypes.HWND
    user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
    user32.keybd_event.argtypes = (ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t)
    user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    home = Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()).resolve() / f"orders-{os.getpid()}"
    order = home / "AKVAREL тест     4 pl"
    (order / "PDF").mkdir(parents=True)
    for folder in (home, program.parent.parent):                 # (Python's own temporary folders are its user's alone)
        subprocess.run(["icacls", str(folder), "/grant", "*S-1-1-0:(OI)(CI)F", "/T", "/Q"], capture_output=True, check=True)
    log = Path(os.environ["LOCALAPPDATA"], "rustyfiles", "dialog.log")
    log.parent.mkdir(exist_ok=True)                              # it writes one only if its folder is there
    os.environ["RF_DIALOG_TRACE"] = "1"

    def windows(wanted) -> list[int]:
        found: list[int] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            if user32.IsWindowVisible(hwnd) and wanted(int(hwnd)):
                found.append(int(hwnd))
            return True

        user32.EnumWindows(visit, 0)
        return sorted(found, key=lambda hwnd: -size_of(hwnd))    # the window itself, not a tip of it

    def size_of(hwnd: int) -> int:
        place = win_savebar._rect(hwnd)
        return (place[2] - place[0]) * (place[3] - place[1])

    def is_dialog(hwnd: int) -> bool:
        return win_explorer.class_name(hwnd) == "#32770" and win_events.has_file_browser(hwnd)

    def key(code: int, held: int = 0) -> None:
        for press in ([held] if held else []) + [code]:
            user32.keybd_event(press, 0, 0, 0)
        for press in [code] + ([held] if held else []):
            user32.keybd_event(press, 0, UP, 0)
        time.sleep(0.4)

    def click(x: int, y: int) -> None:
        user32.SetCursorPos(x, y)
        time.sleep(0.5)
        for what in (0x0002, 0x0004):                            # MOUSEEVENTF_LEFTDOWN, …UP
            user32.mouse_event(what, 0, 0, 0, 0)
            time.sleep(0.1)

    def close(hwnd: int) -> None:
        user32.PostMessageW(hwnd, 0x0010, 0, 0)
        until(lambda: not user32.IsWindow(hwnd), 10)

    def in_front(hwnd: int) -> bool:
        for _ in range(5):
            if int(user32.GetForegroundWindow() or 0) == hwnd:
                return True
            user32.keybd_event(0x12, 0, 0, 0)                    # with Alt down Windows lets a program bring a window up
            user32.SetForegroundWindow(hwnd)
            user32.keybd_event(0x12, 0, UP, 0)
            time.sleep(0.4)
        return False

    def describe(hwnd: int) -> str:
        owner = int(user32.GetWindow(hwnd, 4) or 0)
        return (f"«{win_events._title(hwnd)}», class {win_explorer.class_name(hwnd)}, of "
                f"{Path(win_rustyfiles.program_of(hwnd)).name}, its owner {win_explorer.class_name(owner) if owner else None}")

    def parts(hwnd: int, button: str = "") -> list[str]:
        script = home / "parts.ps1"
        script.write_text(PARTS, encoding="utf-8-sig")
        done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), str(hwnd), button],
                              capture_output=True, encoding="utf-8", errors="replace", check=False, timeout=60)
        if done.stderr.strip():
            say(f"     parts: {done.stderr.strip()[:600]}")
        return [line.strip() for line in done.stdout.splitlines() if line.strip()]

    dialogs = win_savebar.WindowsSaveDialogs()
    its_save_windows(True, library)
    try:
        # a window with controls of its own
        as_a_user("notepad.exe")
        notepad = until(lambda: windows(lambda hwnd: win_explorer.class_name(hwnd) == "Notepad"), 20)
        check(bool(notepad) and in_front(notepad[0]), "Notepad is there")
        key(ord("S"), CONTROL)
        found = until(lambda: windows(lambda hwnd: is_dialog(hwnd) or win_rustyfiles.is_rustyfiles(hwnd)), 25)
        if found:
            dialog = found[0]
            time.sleep(1.5)
            say(f"     Notepad's save window: {describe(dialog)}")
            check(is_dialog(dialog) and win_events.looks_like_save(dialog) and dialogs.is_save_dialog(dialog),
                  "a save window with controls of the program's own stays Windows', and the panel is there")
            say(f"     its folder: {dialogs.folder(dialog)}")
            close(dialog)
        else:
            check(False, "Notepad's save window came up")
        time.sleep(1)

        # … and one without
        answer, rights, script = home / "answer.txt", home / "rights.txt", home / "saves.ps1"
        script.write_text(SAVES.format(folder=order, answer=answer, rights=rights), encoding="utf-8-sig")
        as_a_user(f'powershell -NoProfile -STA -ExecutionPolicy Bypass -File "{script}"')
        found = until(lambda: windows(lambda hwnd: is_dialog(hwnd) or win_rustyfiles.is_rustyfiles(hwnd)), 40)
        say(f"     its rights: {rights.read_text(encoding='utf-8-sig').strip() if rights.exists() else 'the script did not start'}")
        check(bool(found), "the other program's save window came up")
        if found:
            dialog = found[0]
            time.sleep(3)
            say(f"     the save window of a program that adds nothing: {describe(dialog)}, at {win_savebar._rect(dialog)}")
            check(win_rustyfiles.is_rustyfiles(dialog), "it is RustyFiles' own window")
            say(f"     for Switcher it is a save window: {bool(dialogs.is_save_dialog(dialog))}; "
                f"looks like one: {win_events.looks_like_save(dialog)}; in front: {in_front(dialog)}")
            say(f"     its parts: {parts(dialog)}")

            def address(goes_to: str = "") -> str:
                """The folder it shows, by its address bar: Ctrl+L, Ctrl+C."""
                if not in_front(dialog):
                    return "it is not in front"
                key(ord("L"), CONTROL)
                if goes_to:
                    pyperclip.copy(goes_to)
                    key(ord("V"), CONTROL)
                    key(ENTER)
                    time.sleep(1)
                    key(ord("L"), CONTROL)
                pyperclip.copy("")
                key(ord("C"), CONTROL)
                there = pyperclip.paste()
                key(ESCAPE)
                return f"{there!r}; still open: {bool(user32.IsWindow(dialog))}"

            say(f"     its address bar: {address()}")
            say(f"     … after a way into «PDF» was typed there: {address(str(order / 'PDF'))}")
            say(f"     … its parts: {parts(dialog)}")
            say(f"     … its button «Сохранить»: {parts(dialog, button='1')}")
            until(answer.exists, 10)
            say(f"     the program got: {answer.read_text(encoding='utf-8-sig').strip() if answer.exists() else None!r}")

            # its button for Windows' window is the second of the lowest row (crates/rf-app/src/picker.rs)
            until(lambda: not user32.IsWindow(dialog), 10)
            found = until(lambda: windows(win_rustyfiles.is_rustyfiles), 30)
            time.sleep(3)
            at = {line.split()[1]: [int(number) for number in line.rsplit(" at ", 1)[1].split(",")]
                  for line in (parts(found[0]) if found else [])}
            check({"1", "1001"} <= set(at) and in_front(found[0]), "the program asks again, and it is RustyFiles' window again")
            if {"1", "1001"} <= set(at):
                (left, _, _, height), (_, top, _, high) = at["1001"], at["1"]
                click(left + round((36 + 12 + 18) * height / 34), top + high // 2)     # each is 36 wide, with 12 between them
                found = until(lambda: windows(is_dialog), 20)
                time.sleep(1.5)
                check(bool(found) and bool(dialogs.is_save_dialog(found[0])),
                      "its second button gives Windows' window, and the panel is there")
                say(f"     {describe(found[0]) if found else 'no window came'}")
                for hwnd in found:
                    close(hwnd)
                found = until(lambda: windows(lambda hwnd: is_dialog(hwnd) or win_rustyfiles.is_rustyfiles(hwnd)), 20)
                time.sleep(1.5)
                check(bool(found) and bool(dialogs.is_save_dialog(found[0])), "… and from then on at once")
                say(f"     {describe(found[0]) if found else 'no window came'}")
                for hwnd in found:
                    close(hwnd)
    finally:
        its_save_windows(False, library)
        for image in ("rustyfiles.exe", "notepad.exe"):
            subprocess.run(["taskkill", "/F", "/IM", image], capture_output=True, check=False)
        if sys.exc_info()[0]:
            check(False, f"the check itself: {sys.exc_info()[0].__name__}: {sys.exc_info()[1]}")
        said = log.read_text(encoding="utf-8", errors="replace").splitlines() if log.exists() else []
        say("     its log:")
        for line in said[:12] + ["…"] * (len(said) > 24) + said[12:][-12:]:
            say(f"       {line[:200]}")
        say(f"{'FAIL' if failed else 'ok  '} failed: {failed or 'nothing'}")
        if os.environ.get("GITHUB_ACTIONS") == "true":           # (10 annotations of a kind, 4 KB each, are kept)
            text = "\n".join(lines).replace("%", "%25").replace("\r", "").replace("\n", "%0A")
            print(f"::{'error' if failed else 'notice'} title=RustyFiles' save window::{text}", flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
    sys.exit(1 if failed else 0)
