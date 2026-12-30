"""The panel's buttons in the save window RustyFiles draws, pressed at random moments: the window hangs, or looks at a slow disk;
the user clicks, types, saves, opens another folder, goes to another window and comes back, or does not wait for the button:
Ctrl+V, Enter, each twice when nothing seems to happen.  Whatever happens, nothing is saved by itself, the question «… уже есть.
Заменить?» gets no yes, no key goes to another window, and the file has the name the user has given it, in the folder the button
opens.  And if nobody disturbs it, the button does open it.

It found a name lost up to the first build of 0.9.18: a hanging window took our click on the name box before Shift+Tab.

    python tests/test_rustyfiles_save_random.py 1 60        from seed 1 on, for 60 seconds
"""

import ntpath
import random
import sys
import time

from test_rustyfiles_save import ORDER, Window, its

from switcher import savebar
from switcher.savebar_early import PASTE, VK_RETURN, EarlyKeys, Key

DAY, PDF, DIALOG = ntpath.dirname(ORDER), ORDER + r"\PDF", 1
LETTER, ENTER = Key(frozenset(), ord("Z")), Key(frozenset(), VK_RETURN)


class Busy(Window):
    """A window takes what comes to it in this order: questions of other programs, posted messages (our clicks), then keys and
    the user's mouse.  While it hangs it takes nothing, and answers nothing."""

    def __init__(self, rng):
        super().__init__(at=rng.choice((ORDER, ORDER, PDF)), name=rng.choice(("maket.pdf", "a.pdf")),
                         folders=(DAY, ORDER, PDF), files=("a.pdf", "b.pdf"))
        self.rng, self.right_name, self.held = rng, self.name, rng.choice((0, 0, 0.1, 0.3))
        self.selected = self.touched = True                # the name offered; Tab into the list selects a file
        self.gone = False                                  # the user has saved the file, the window is closed
        self.ours = self.clipboard
        self.asked, self.posted, self.keyboard = [], [], []
        self.early = EarlyKeys(self.sleep, lambda: self.now)
        self.first_name, self.pasted_at, self.pastes_meant, self.waits = self.name, None, 0, set()
        self.entered = False
        self.looks = rng.choice((0, 0, 0, 0.3, 1.2, 2.5, 3.5))
        self.hangs = []
        for _ in range(rng.choice((0, 0, 1, 1, 2, 3))):
            begins = rng.uniform(0, 1.2)
            self.hangs.append((begins, begins + rng.choice((0.02, 0.06, 0.15, 0.4, 0.8, 1.5)) * rng.uniform(0.5, 1.5)))
        clicks = [self.picks_a_file, self.clicks_the_name, self.clicks_beside, self.opens_pdf, self.goes_up, self.saves]
        self.acts, self.in_a_hurry = [], rng.random() < 0.5            # (knows the way by heart)
        self.interferes = rng.choice((0, 0, 1, 2) if self.in_a_hurry else (0, 1, 1, 1, 2, 3))
        for _ in range(self.interferes):
            act = rng.choice([*clicks, self.clicks_the_name, self.types, self.types, None])
            self._at(rng.uniform(0, 1.5), self.goes_away if act is None else lambda act=act: self._user(act))
        self.impatient, when = self.in_a_hurry and rng.random() < 0.4, rng.uniform(0, 0.8)
        for act, how_often in ((self.pastes, 0.8), (self.enters, 0.6)):
            if self.in_a_hurry and rng.random() < how_often:
                self._at(when, lambda act=act: self._user(act))
                if self.impatient:
                    when += rng.uniform(0.1, 0.6)
                    self._at(when, lambda act=act: self._user(act))
            when += rng.uniform(0.05, 0.4)

    # -- the clock
    def _at(self, when, act):
        self.acts.append((when, act))
        self.acts.sort(key=lambda planned: planned[0])

    def _free(self, when):
        """The first moment from ``when`` on in which it does not hang."""
        while later := [ends for begins, ends in self.hangs if begins <= when < ends]:
            when = max(later)
        return when

    def sleep(self, seconds):
        end = self.now + seconds
        while True:
            waits = [queue[0][0] for queue in (self.asked, self.posted, self.keyboard) if queue]
            moments = [when for when, _ in self.acts[:1]] + ([self._free(max(self.now, min(waits)))] if waits else [])
            if not moments or min(moments) > end:
                self.now = end
                return
            self.now = max(self.now, min(moments))
            while self.acts and self.acts[0][0] <= self.now:
                self.acts.pop(0)[1]()
            self._take()

    def _take(self):
        while self._free(self.now) == self.now:
            queue = next((queue for queue in (self.asked, self.posted, self.keyboard) if queue and queue[0][0] <= self.now), None)
            if queue is None:
                return
            _, effect = queue.pop(0)
            if not self.gone:
                effect()

    def _after(self, seconds, act):
        self._at(self.now + seconds, lambda: self._comes(self.posted, act))

    def _comes(self, queue, effect):
        queue.append((self.now + self.rng.choice((0.0005, 0.001, 0.003, 0.008)), effect))

    def _answers(self, seconds):
        self.sleep(min(seconds, self._free(self.now) - self.now))
        return self._free(self.now) == self.now

    # -- the user
    def _user(self, act):
        if not self.front:
            return
        key = {self.types: LETTER, self.pastes: PASTE, self.enters: ENTER}.get(act)
        if key == PASTE:
            self.pasted_at = self.pasted_at or self.now
            self.pastes_meant += PASTE not in self.waits   # (one that waits is meant again, nothing seemed to happen)
        if key is None:
            self.click = True                              # (Windows knows of it at once)
        elif self.early.keeps(True, key, DIALOG):
            self.early.keeps(False, key, DIALOG)
            self.waits.add(key)
            return
        if key == LETTER:                                  # the user is at something else: Enter after it is a new one
            self.waits.clear()
        assert key != ENTER or key not in self.waits, "the same Enter twice"
        self.entered = self.entered or key == ENTER
        self._comes(self.keyboard, lambda: self.focus == "question" or act())

    def picks_a_file(self):
        self.focus, self.name = "list", self.rng.choice(self.files)
        self.right_name = self.name

    def clicks_the_name(self):
        self.focus, self.caret, self.selected = "name", self.rng.randrange(len(self.name) + 1), False

    def clicks_beside(self):
        Window.click_beside(self)

    def types(self):
        if self.focus in ("name", "address"):
            self._gets("z")
            self.right_name = self.name

    def pastes(self):
        if self.focus == "list":
            self.name = self.told = self.clipboard         # in the place of the name
        elif self.focus in ("name", "address"):
            self._gets(self.clipboard)
        self.right_name = self.name

    def enters(self):
        if self.focus == "address":
            self._ctrl_enter()
        elif self.focus in ("name", "list"):
            self.saves()

    def opens_pdf(self):
        if self.at == ORDER:
            self.at, self.focus = PDF, "list"

    def goes_up(self):
        if self.at != DAY:
            self.at, self.focus = ntpath.dirname(self.at), "list"

    def goes_away(self):
        self.front = False
        self._at(self.now + self.rng.uniform(0.05, 1), self.comes_back)

    def comes_back(self):
        self.front = not self.gone

    def saves(self):
        if self.name not in self.files or self.at != PDF:
            self.front, self.gone = False, True
            return
        self.hangs.append((self.now, self.now + self.rng.choice((0, 0.02, 0.1, 0.3))))   # (it looks on the disk itself)
        self.ask()
        self._at(self.now + self.rng.uniform(0.3, 1.5), self.says_no)

    def says_no(self):
        self._comes(self.keyboard, lambda: self.focus == "question" and setattr(self, "focus", "name"))

    # -- what EarlyKeys does with it
    def clipboard_rests(self):
        self.sleep(self.rng.choice((0, 0.1, 0.3)))

    def press_key(self, key):
        assert self.front, "a key went to another window"

        def comes():
            assert self.focus == "name", f"an early key came into the {self.focus}"
            {PASTE: self.pastes, ENTER: self.enters, LETTER: self.types}[key]()

        self._comes(self.keyboard, comes)

    # -- what SaveWindow does with it
    def in_a_text(self):
        return self.focus in ("name", "address", "new folder") if self._answers(0.1) else None

    def let_go(self, seconds):
        self.sleep(self.held)
        self.held = 0
        return True

    def press(self, *combo):
        assert self.front, "a key went to another window"
        self._comes(self.keyboard, getattr(self, "_" + "_".join(combo)))

    def type(self, text):
        assert self.front, "characters went to another window"
        self._comes(self.keyboard, lambda: self.focus in ("name", "address") and self._gets(text))

    def click_name_box(self):
        self._answers(0.7)
        self._comes(self.posted, lambda: Window.click_name_box(self))

    def click_beside(self):
        self._answers(0.7)
        self._comes(self.posted, lambda: Window.click_beside(self))

    def file_name(self):
        return self.told if self._answers(0.7) else None

    def set_file_name(self, text):
        self._comes(self.asked, lambda: Window.set_file_name(self, text))
        self._answers(1)

    def copy(self):
        self.before, self.came, self.ours = self.clipboard, False, self.clipboard
        self.press("ctrl", "c")
        for _ in range(30):
            self.sleep(0.015)
            if self.came:
                self.ours = self.clipboard
                return self.clipboard
        return None

    def put_back(self):
        if self.clipboard == self.ours:                    # (what is newer stays)
            super().put_back()

    def _shift_tab(self):
        assert self.focus != "new folder", f"the name of another folder is changed: {self.focus}"
        if self.focus != "question":                       # (there it goes on to «Отмена»: no harm)
            super()._shift_tab()

    def _ctrl_shift_n(self):
        super()._ctrl_shift_n()
        if self.focus == "list":
            self.focus = "new folder"                      # the box for its name


class Early:
    """What EarlyKeys asks of the window."""

    def __init__(self, window, panel):
        self.clipboard_rests, self.let_go, self.press_key = window.clipboard_rests, window.let_go, window.press_key
        self.in_name_box, self.file_name = lambda _: panel.in_name_box(), lambda _: window.file_name()


def press_buttons(seed):
    """What SaveBarPanel does for «PANCH», «Копировать имя папки» without "PDF", and «Новая папка»."""
    rng = random.Random(seed)
    window, copied, folders = Busy(rng), None, 0
    panel, buttons = its(window), rng.choice((1, 1, 1, 2, 3))
    for _ in range(buttons):
        button = rng.choice(("PANCH", "PANCH", "PANCH", "name", "new folder"))
        if button == "new folder":
            folders += panel.new_folder()
        else:
            work, opens, failed_at = window.early.begin(DIALOG), window.at, None
            window.waits.clear()
            found = panel.folder()
            if found:
                what = savebar.plan(*found, button == "PANCH")
                window.clipboard = copied = f"{what.name} {button}"
                opens = what.go_to or opens
                if (not what.go_to or panel.go_into(what.go_to)) and panel.caret_to_start():
                    window.early.give(work, Early(window, panel), DIALOG)
                    failed_at = window.now
            window.early.end(work)
            failed_at = None if failed_at else window.now
        window.sleep(rng.choice((0, 0.01, 0.3)))
    window.sleep(10)                                       # what is late comes now
    assert not window.saved, f"seed {seed}: saved by itself, {window.saved}"
    assert window.name == window.right_name, f"seed {seed}: the name is {window.name}, not {window.right_name}"
    assert len(window.made) <= folders, f"seed {seed}: {len(window.made)} folders made, {folders} asked for"
    if not window.hangs:                                   # (one that hangs may copy the path after we have given it up)
        assert window.clipboard == (copied or "было"), f"seed {seed}: the clipboard has {window.clipboard}"
    if button == "PANCH" and found and not window.interferes and window.looks + sum(e - b for b, e in window.hangs) < 4.5:
        assert window.at == PDF and failed_at is None, f"seed {seed}: \"PDF\" is not opened"
    if window.in_a_hurry and not window.interferes and buttons == 1 and button != "new folder":
        if failed_at is None:                              # the keys have waited for the button, or came after it
            name, entered = copied * window.pastes_meant + window.first_name, window.entered or ENTER in window.waits
            assert window.name == name, f"seed {seed}: the name is {window.name}, not {name}"
            assert window.gone == (entered and not (name in window.files and opens == PDF)), f"seed {seed}: saved?"
            assert not window.gone or window.at == opens, f"seed {seed}: saved in {window.at}, not in {opens}"
        elif window.pasted_at is not None and window.pasted_at < failed_at and not window.impatient:
            assert not window.gone and window.name == window.first_name, f"seed {seed}: the button failed, and {window.name}"


def test_random_moments():
    for seed in range(4000):
        press_buttons(seed)


if __name__ == "__main__":
    first, seconds = int(sys.argv[1]), float(sys.argv[2])
    seed, end = first, time.monotonic() + seconds
    while time.monotonic() < end:
        press_buttons(seed)
        seed += 1
    print(f"{seed - first} presses, nothing wrong")
