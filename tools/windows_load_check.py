"""Temporary: does Switcher hear every key on a busy computer, and does a higher priority help?

F24 (no program does anything on it) is pressed a hundred times while other programs take all the processors.  A press
takes as long as Windows waits for the keyboard hook; after 0.3 s the key goes on without it, and Switcher never hears it.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["SWITCHER_HOME"] = tempfile.mkdtemp(prefix="switcher-load-")
os.environ["SWITCHER_ACCEPT_INJECTED"] = "1"
PRESSES = 60
SENDER = """
import ctypes, json, time
u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
k.GetCurrentProcess.restype = ctypes.c_void_p
k.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_uint)
k.SetPriorityClass(k.GetCurrentProcess(), 0x80)
u.keybd_event.argtypes = (ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_uint, ctypes.c_size_t)
took = []
for _ in range(PRESSES):
    began = time.perf_counter()
    u.keybd_event(0x87, 0, 0, 0)
    took.append((time.perf_counter() - began) * 1000)
    time.sleep(0.02)
    u.keybd_event(0x87, 0, 2, 0)
    time.sleep(0.03)
print(json.dumps(took))
""".replace("PRESSES", str(PRESSES))
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetCurrentProcess.restype = ctypes.c_void_p
kernel32.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_uint)
kernel32.OpenThread.argtypes = (ctypes.c_uint, ctypes.c_int, ctypes.c_uint)
kernel32.OpenThread.restype = ctypes.c_void_p
kernel32.SetThreadPriority.argtypes = (ctypes.c_void_p, ctypes.c_int)
kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
NORMAL, ABOVE, HIGH, TIME_CRITICAL = 0x20, 0x8000, 0x80, 15


def main() -> None:
    from switcher.app import App
    from switcher.config import Config

    lines = []

    def say(text: str) -> None:
        print(text, flush=True)
        lines.append(text)

    config = Config()
    config.ai.enabled = False
    app = App(config)
    logging.basicConfig(level=logging.WARNING)
    threading.Thread(target=app.run, kwargs={"tray": False}, daemon=True).start()
    time.sleep(3)

    def panel():                                                 # what the window and the panel of the real program do
        while True:
            time.sleep(0.05)
            sum(i * i for i in range(20000))                     # a millisecond or two of Python

    threading.Thread(target=panel, daemon=True).start()
    cores = os.cpu_count() or 4
    say(f"{cores} processors")

    def set_priority(process: int, hook: int) -> None:
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), process)
        thread = kernel32.OpenThread(0x0020, 0, app.backend._listeners[0].native_id)
        done = kernel32.SetThreadPriority(thread, hook)
        kernel32.CloseHandle(thread)
        if not done:
            say(f"SetThreadPriority failed: {ctypes.get_last_error()}")

    def measure(what: str) -> None:
        before = app.backend.keys_seen
        took = json.loads(subprocess.run([sys.executable, "-c", SENDER], capture_output=True, text=True, check=True).stdout)
        time.sleep(0.7)
        took.sort()
        say(f"  {what}: heard {app.backend.keys_seen - before} of {PRESSES}; a press took {took[len(took) // 2]:.0f} ms, "
            f"the slowest {', '.join(f'{ms:.0f}' for ms in took[-3:])} ms")

    for busy in (0, 2, 5):
        burners = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(busy * cores)]
        time.sleep(1.5)
        say(f"{busy} busy programs for each processor:")
        for what, process, hook in (("as it is", NORMAL, 0), ("the hook first", NORMAL, TIME_CRITICAL), ("Switcher above normal", ABOVE, 0),
                                    ("Switcher high, the hook first", HIGH, TIME_CRITICAL), ("as it is, again", NORMAL, 0)):
            set_priority(process, hook)
            measure(what)
        for burner in burners:
            burner.kill()
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print("::notice title=RustyFiles load::" + "%0A".join(lines), flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
