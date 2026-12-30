"""The save window RustyFiles draws for other programs while its switch «rustyfiles в окнах «Открыть» и «Сохранить»» is
on, and what the panel «Сохранить как» does in it.

Windows' own window is made of controls that can be asked and told.  This one is drawn whole.  It tells other programs what
it was opened for, the file name (still the old one when a file selected in the list has taken its place), and where its name
box and its «Сохранить» are (``Seen``); its title is the open folder's name.  The rest goes by its own keys, as a person would
press them, and a wrong one is dear there:

- Enter saves the file, in the name box and in the list of files; Esc closes the window.  So Esc is never pressed, and Enter
  only with Ctrl: the same in the address box, nothing in the list.  Before it the name box is looked at: had it taken what
  was typed, the name goes back there and nothing is pressed;
- while the window asks «… уже есть. Заменить?», any Enter is a yes.  No text has the keyboard then, and without one nothing
  is pressed but Ctrl+L, which that question does not hear;
- Home, arrows and Ctrl+A in the list select files, and their names take the place of the typed one; so does Tab into the
  list (the first file).  Home is pressed only while a text has the keyboard, the others never.

Ctrl+L opens the address box from anywhere, with the whole path of the folder selected: Ctrl+C reads it, what is typed takes
its place.  Enter there begins a look at the disk, and one more Enter begins it anew.  Shift+Tab leaves that box for the name
box.  A click beside everything leaves it for the list, and does nothing when the box is not open.  Our clicks are posted, and
a busy window takes what is posted before the keys it has not read yet: a click on the name box would overtake Shift+Tab, which
would then go on into the list.  So no click follows that key.

Pure: ``keys`` is the window itself (platform/win_rustyfiles_save.py), a made-up one in the tests.
"""

from __future__ import annotations

import logging
import ntpath
import time
from collections.abc import Callable
from dataclasses import dataclass

from . import rustyfiles
from .platform.dialogs import is_save_dialog
from .savebar import PDF, Geometry, Rect, folder_from_address

log = logging.getLogger(__name__)

NAME_BOX, SAVE = "1001", "1"                       # its parts, numbered as in Windows' own window
FOR_FOLDERS = {"папка", "folder", "klasör"}        # what its name box asks for when a folder is chosen, not a file
LET_GO = 4.0                                       # seconds: Ctrl and Shift of the panel's own hotkey may be held so long
OPENS, TYPED = 0.08, 0.08                          # the address box is there; what was typed is in it
ANSWERS = 0.6                                      # … at most
BUSY = 2.5                                         # … and so much longer while it answers nothing: it reads a slow folder
ARRIVES = 2.0                                      # "PDF" is open; it looks at the disk itself for up to 1.5 s
LOOKS = 5.0                                        # … and longer while the files of a slow folder keep it busy


@dataclass(frozen=True)
class Seen:
    """What the window tells of itself."""
    title: str       # «Сохранить как — chrome»: what the program calls it, and the program
    asks: str        # «Имя файла:»; «Папка:» where a folder is chosen
    button: str      # «Сохранить», or the program's own word for it
    name: str        # what was typed in the name box (it does not tell a name taken from a file selected in the list)
    window: Rect     # where the window was then …
    name_box: Rect   # … its name box, over the whole width of its lower part …
    save: Rect       # … and «Сохранить», in the row below that
    counts: bool = True    # the row that counts the files, over the name box, is switched on

    @property
    def saves(self) -> bool:
        """A file is saved in it: not one opened, nor a folder chosen."""
        called = self.title.rsplit(" — ", 1)[0]    # (without the program: «Открыть — ExportTool»)
        return self.asks.rstrip(" :").casefold() not in FOR_FOLDERS and is_save_dialog(called, [self.button])

    def moved(self, part: Rect, window: Rect, right: bool = False) -> Rect:
        """Where ``part`` is now that the window is at ``window``: its lower part keeps to the bottom, «Сохранить» to the
        ``right``."""
        across = window[2] - self.window[2] if right else window[0] - self.window[0]
        down = window[3] - self.window[3]
        return part[0] + across, part[1] + down, part[2] + across, part[3] + down

    def geometry(self, window: Rect, scale: float) -> Geometry:
        """Where the panel stands: right over the name box, at the right end of the row that counts the files (32 high; the
        counts take up to 300 from the left).  That row can be switched off.  Then in the lowest one, after its three square
        buttons and the file type (each 36 high, the type 240 wide, 12 between them): there is room in a wide window."""
        left, name_top, _, _ = self.moved(self.name_box, window)
        right = self.moved(self.name_box, window, right=True)[2]
        save_left, save_top, _, save_bottom = self.moved(self.save, window, right=True)
        pixels = (save_bottom - save_top) / 36
        if self.counts:
            bottom = name_top - round(14 * pixels)
            return Geometry(window, (left, bottom - round(32 * pixels), right, bottom), left + round(300 * pixels), scale,
                            reserve=0, at_right=True)
        return Geometry(window, (left, save_top, save_left, save_bottom), left + round(384 * pixels), scale,
                        reserve=round(12 * pixels))


def _same(a: str, b: str) -> bool:
    return ntpath.normcase(ntpath.normpath(a)) == ntpath.normcase(ntpath.normpath(b))


class SaveWindow:
    def __init__(self, keys, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic):
        self.keys, self._sleep, self._clock = keys, sleep, clock
        self._read: tuple[str, str] | None = None  # the title when the folder was read last, and that folder
        self._clicked = False                      # the user has clicked somewhere since then
        self._in_name_box = False                  # Shift+Tab has put the keyboard there, and we have pressed nothing since

    def _press(self, *combo: str) -> bool:
        """Never a key into another window: the user may have gone to one."""
        if not self.keys.in_front():
            return False
        self.keys.press(*combo)
        return True

    def name_there(self) -> str | None:
        """The name the buttons will copy, for their tips: by the title alone, no key is pressed for that.  In "PDF" it is the
        name of the folder around it, which the title does not have: «папка», as the settings say it."""
        name = rustyfiles.shown(self.keys.title())
        return "«папка»" if name.lower() == PDF.lower() else name or None

    def folder(self) -> tuple[str, str] | None:
        """The open folder: (path, name); its path is in the clipboard then, for the name to take its place.  None: no folder
        of a disk or a share, or the window does not answer."""
        self._forget_clicks()                      # (the button itself; not the ones made while the keys are let go)
        if not self.keys.let_go(LET_GO):
            return None
        for _ in range(2):
            title, path = self.keys.title(), self._address()
            if path:
                self._read = title, path
                return path, ntpath.basename(path) or path
            self.keys.put_back()
            self._forget_clicks()                  # once more
        return None

    def _user_clicked(self) -> bool:
        """Asked right before a key that would do harm where the click may have put the keyboard."""
        self._clicked = self.keys.clicked() or self._clicked
        return self._clicked

    def _forget_clicks(self) -> None:
        self.keys.clicked()
        self._clicked = False

    def _open_address_box(self) -> bool:
        """Its text is selected then."""
        self._in_name_box = False
        if not self._press("ctrl", "l"):
            return False
        self._sleep(OPENS)
        return self._comes_into_a_text(ANSWERS - OPENS) and self.keys.in_front()

    def _comes_into_a_text(self, seconds: float) -> bool:
        end = self._clock() + seconds
        while not (there := self.keys.in_a_text()):
            if self._clock() > (end if there is False else end + BUSY):
                return False
            self._sleep(0.04)
        return True

    def _address(self) -> str | None:
        if not self._open_address_box():
            return None
        text = self.keys.copy() or ""
        found = folder_from_address(rustyfiles.plain(text), {})
        if self._user_clicked():                   # (that closes the box, and from the name box Shift+Tab would go into the list)
            pass
        elif found:
            self._in_name_box = self._press("shift", "tab")
        else:                                      # maybe not the address box: its question took Ctrl+L, and Esc has closed it
            self.keys.click_name_box()
        if found and self.keys.is_folder(found[0]):
            return found[0]
        log.info("save bar: RustyFiles: no folder in its address box: %.200r", text)
        return None

    def go_into(self, folder: str, seconds: float = 4.0) -> bool:
        """``folder`` is one in the open folder.  Its name alone is typed: the window looks for suggestions after every letter
        of a path, in every folder of it on the share."""
        around, name = ntpath.split(folder)
        end = self._clock() + seconds
        at = self._read[1] if self._read and self._read[0] == self.keys.title() else None
        for tries in range(1, 100):
            if not self.keys.let_go(max(0.0, end - self._clock())) or self._clock() > end:
                break
            if at is None:                         # not read yet, or the last try did not help: where is it?
                self._forget_clicks()
                at = self._address()
                self.keys.put_back()               # (the name for the user is there)
            if at and _same(at, folder):           # its tab has a name of its own, and the title is that
                return True
            if at and not _same(at, around):
                log.info("save bar: RustyFiles: another folder is open by now: %s", at)
                return False
            if at and self._type_into_the_address_box(name + "\\") and self._arrives(name):
                log.info("save bar: RustyFiles: %s is open (tries: %d)", folder, tries)
                return True
            at = None
            self._sleep(0.2)                       # the user is clicking there too: once more
        log.warning("save bar: RustyFiles did not open %s", folder)
        return False

    def _type_into_the_address_box(self, text: str) -> bool:
        before = self.keys.file_name()
        if before is None or not self._open_address_box() or self._user_clicked():
            return False
        self.keys.type(text)
        self._sleep(TYPED)
        now = self.keys.file_name()
        if now is None:                            # it does not say where the text went
            return False
        if text in now and text not in before:
            log.info("save bar: RustyFiles: the name box took what was typed: %r, was %r", now, before)
            self.keys.set_file_name(now.replace(text, "", 1) or before)      # (``before`` may be an old one)
            return False
        return self.keys.in_a_text() and not self._user_clicked() and self._press("ctrl", "enter")

    def _arrives(self, name: str) -> bool:
        """Its title says so.  Once Enter has closed the address box it looks for the folder on the disk: wait then, for one
        more Enter would only call that off and begin another look."""
        began, before = self._clock(), self.keys.title()
        while (waited := self._clock() - began) < LOOKS:
            self._sleep(0.04)
            title = self.keys.title()
            if rustyfiles.shown(title).lower() == name.lower():
                return True
            if title != before or waited > ARRIVES and (self.keys.in_a_text() or self._user_clicked()):
                break                              # (the user has gone elsewhere; or the box may not have got that Enter)
        return False

    def caret_to_start(self) -> bool:
        """The keyboard in the name box, the caret before the name (nothing selected).  False: the user has gone elsewhere."""
        if not self.keys.in_front():
            return False
        if not self._in_name_box:
            self._forget_clicks()
            self.keys.click_name_box()             # (on its picture before the text: the caret goes to the nearest letter)
            self._sleep(0.04)
        return self._comes_into_a_text(ANSWERS) and not self._user_clicked() and self._press("home")

    def in_name_box(self) -> bool | None:
        """The keyboard is there still, after ``caret_to_start`` (or in another text the user has clicked since); None: the
        window is busy, or may not have come to a click yet."""
        there = self.keys.in_a_text()
        if self.keys.clicked():
            there = None
        return there if self.keys.in_front() else False

    def new_folder(self) -> bool:
        """Its own «Новая папка», with a box for the name: Ctrl+Shift+N, heard by its list alone."""
        if not self.keys.let_go(LET_GO) or not self._open_address_box():
            return False
        for _ in range(10):
            self._sleep(OPENS)
            if not self.keys.in_front():
                break
            self.keys.click_beside()
            self._sleep(OPENS)
            if not self.keys.in_a_text():
                return self._press("ctrl", "shift", "n")
        return False
