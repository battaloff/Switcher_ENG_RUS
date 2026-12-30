"""Shift+Pause and the clipboard of Windows (switcher/platform/win_clipboard.py): the program in front, the programs that
follow the clipboard and the time are made up; the real ones are tried by tools/windows_smoke.py."""

import heapq
import random

import pytest

from switcher.platform.win_clipboard import BUSY_SECONDS, PUT_BACK_SECONDS, Selection

TYPED, MEANT = "vfibyf? rfr ltkf", "машина, как дела"
USERS = "what the user copied"


class Desk:
    """The clipboard, a program with a text (``selected`` of it is selected), and ``followers``: after every change each
    has the clipboard open from … to … seconds after it.  The program gets a key ``slow`` seconds after it was sent."""

    def __init__(self, was=USERS, followers=(), slow=0.004):
        self.now, self.events, self.count = 0.0, [], 0
        self.text, self.changes, self._holder = was, 100, None
        self.followers, self.slow = followers, slow
        self.field, self.selected, self.keys, self.wasted = TYPED, TYPED, [], 0
        self.selection = Selection(self.press, self, clock=lambda: self.now, sleep=self.sleep, later=self.later)

    # time
    def later(self, seconds, work):
        self.count += 1
        heapq.heappush(self.events, (self.now + seconds, self.count, work))

    def sleep(self, seconds):
        end = self.now + seconds
        while self.events and self.events[0][0] <= end:
            self.now, _, work = heapq.heappop(self.events)
            work()
        self.now = end

    # the clipboard
    def change(self, text, by):
        self.text, self.changes = text, self.changes + 2
        for name, opens, closes in self.followers:
            if name != by:
                self.later(opens, lambda name=name, hold=closes - opens: self.follow(name, hold))

    def follow(self, name, hold):
        if self._holder is None:
            self.opened_by(name)
            self.later(hold, self.closed)
        else:
            self.later(0.002, lambda: self.follow(name, hold))

    def opened_by(self, name):
        self._holder = name

    def closed(self):
        self._holder = None

    def number(self):
        return self.changes

    def is_open(self):
        return self._holder is not None

    def holder(self):
        return self._holder or ""

    def free(self):
        return self._holder is None

    def _ours(self):                                             # as pyperclip: tries for half a second
        end = self.now + 0.5
        while self._holder is not None and self.now < end:
            self.sleep(0.01)
        return self._holder is None

    def read(self):
        return self.text if self._ours() else None

    def write(self, text):
        if self._ours():
            self.change(text, "Switcher")
            return True
        return False

    # the program in front
    def press(self, key):
        self.keys.append(key)
        self.later(self.slow, {"c": lambda: self.copies(), "v": lambda: self.pastes()}[key])

    def copies(self):
        if self.selected and self._holder is None:
            self.change(self.selected, "program")
        elif self.selected:
            self.wasted += 1

    def pastes(self):
        if self._holder is not None:
            self.wasted += 1
            return
        self.field = self.field.replace(self.selected, self.text) if self.selected else self.field + self.text
        self.selected = ""

    def swap(self):
        """Shift+Pause, as the controller does it."""
        text = self.selection.copy()
        if text is None:
            return None
        done = self.selection.paste({TYPED: MEANT, MEANT: TYPED}[text])
        if done:
            self.selected = self.field                           # Shift+Left: the result stays selected
        return done


def test_the_selected_text_is_replaced_and_the_clipboard_comes_back():
    d = Desk()
    assert d.swap() and d.field == MEANT and d.keys == ["c", "v"]
    assert d.now < 0.35                                          # nobody waits for nothing
    d.sleep(2)
    assert d.text == USERS


def test_nothing_is_selected_and_the_clipboard_is_left_alone():
    # up to 0.9.15 it was lost: a mark of Switcher's own was put there, and stayed
    d = Desk()
    d.selected = ""
    before = d.number()
    assert d.swap() is None and d.keys == ["c"] and not d.selection.kept
    d.sleep(2)
    assert d.text == USERS and d.number() == before


@pytest.mark.parametrize("closes", [0.01, 0.04, 0.15, 0.4, 0.7])
def test_a_program_that_opens_the_clipboard_after_every_change(closes):
    d = Desk(followers=[("history", 0.001, closes)])
    for press in range(6):
        assert d.swap() and d.field == (TYPED if press % 2 else MEANT)
        d.sleep(3)
    assert d.wasted == 0 and d.keys == ["c", "v"] * 6
    d.sleep(5)
    assert d.text == USERS


def test_random_followers():
    rnd = random.Random(7)
    pressed = 0
    for _ in range(300):
        followers = []
        for name in range(rnd.randint(1, 3)):
            opens = rnd.uniform(0, 0.02)
            followers.append((f"follower {name}", opens, opens + rnd.uniform(0.001, 0.08)))
        d = Desk(followers=followers, slow=rnd.uniform(0.001, 0.012))
        for press in range(4):
            assert d.swap() and d.field == (TYPED if press % 2 else MEANT), (followers, press)
            d.sleep(rnd.choice((0, 0.05, 0.3, 1.5)))
            pressed += 1
        d.sleep(5)
        assert d.text == USERS and d.wasted == 0
    assert pressed == 1200


def test_ctrl_c_that_came_to_nothing_is_sent_again():
    d = Desk()
    d.later(0.002, lambda: d.opened_by("a manager that looks by itself"))
    d.later(0.05, d.closed)
    assert d.swap() and d.wasted == 1 and d.keys == ["c", "c", "v"] and d.field == MEANT


def test_a_program_that_empties_the_clipboard_first():
    d = Desk()
    d.copies = lambda: (d.change("", "program"), d.later(0.05, lambda: d.change(d.selected, "program")))
    assert d.swap() and d.field == MEANT
    d.sleep(2)
    assert d.text == USERS


def test_a_busy_program_still_gets_the_new_text():
    # up to 0.9.15 the old clipboard was back after a quarter of a second, and went into the text instead
    d = Desk(slow=0.5)
    d.swap()
    d.sleep(3)
    assert d.field == MEANT and d.text == USERS


def test_a_late_second_copy_does_not_come_between():
    d = Desk()
    d.selection._press = lambda key: (d.press(key), key == "c" and d.later(0.03, d.copies))
    assert d.swap() and d.field == MEANT
    d.sleep(3)
    assert d.text == USERS


def test_a_program_that_tidies_up_what_is_copied():
    d = Desk()

    def change(text, by, real=d.change):
        real(text, by)
        if by != "tidier" and text.endswith(" "):
            d.later(0.005, lambda: change(text.rstrip(), "tidier"))

    d.change = change
    assert d.selection.copy() == TYPED and d.selection.paste(MEANT + " ")
    assert d.field == MEANT and d.keys == ["c", "v"]
    d.sleep(3)
    assert d.text == USERS


def test_what_the_user_copies_meanwhile_stays():
    d = Desk()
    d.swap()
    d.change("something newer", "user")
    d.sleep(PUT_BACK_SECONDS + 1)
    assert d.text == "something newer"
    d.selected = ""                                              # … and a press with nothing selected leaves it too
    before = d.number()
    d.swap()
    assert d.text == "something newer" and d.number() == before


@pytest.mark.parametrize("answers", [True, False])
def test_what_the_user_copies_while_claude_thinks_comes_back(answers):
    d = Desk()
    assert d.selection.copy() == TYPED
    d.sleep(3)
    d.change("something newer", "user")
    d.sleep(3)
    if answers:
        assert d.selection.paste(MEANT) and d.field == MEANT
    else:
        d.selection.put_back()
    d.sleep(3)
    assert d.text == "something newer"


def test_pressed_again_before_the_clipboard_is_back():
    d = Desk()
    assert d.swap() and d.text == MEANT
    assert d.swap() and d.field == TYPED                         # «Нажмите ещё раз — вернётся как было»
    d.sleep(2)
    assert d.text == USERS
    d.swap()
    d.selected = ""
    assert d.swap() is None and d.text == USERS
    d.sleep(3)
    assert d.text == USERS


def test_files_are_selected():
    d = Desk()
    d.copies = lambda: d.change("", "program")                   # (pyperclip reads anything but a text as "")
    assert d.swap() is None and d.text == USERS
    d = Desk(was="")                                             # files there before: not a change more than Ctrl+C's own
    d.copies = lambda: d.change("", "program")
    before = d.number()
    assert d.swap() is None and d.number() == before + 2


def test_a_program_that_keeps_the_clipboard():
    d = Desk()
    d.opened_by("Hanging")
    assert d.swap() is None and d.selection.kept and d.selection.keeper == "Hanging"
    assert d.keys == [] and d.now < BUSY_SECONDS + 0.1           # nothing was pressed, and it did not take long
    d.closed()
    assert d.selection.copy() == TYPED and not d.selection.kept
    d.opened_by("Hanging")
    assert d.selection.paste(MEANT) is False and d.selection.kept and d.selection.keeper == "Hanging"
    assert d.keys == ["c"] and d.field == TYPED
    d.sleep(1)
    d.closed()
    d.sleep(5)
    assert d.text == USERS                                       # it comes back as soon as it can
    d.selected = ""
    assert d.swap() is None and not d.selection.kept             # nothing is selected: that is something else


def test_a_program_that_opens_the_clipboard_for_good_after_ctrl_c():
    d = Desk(followers=[("Hanging", 0, 4)])                      # it is there before anybody else
    assert d.swap() is None and d.selection.kept and d.selection.keeper == "Hanging"
    assert d.keys == ["c"] and d.field == TYPED
    d.followers = []
    d.sleep(10)
    assert d.text == USERS


def test_a_program_that_opens_the_clipboard_for_good_after_the_new_text():
    d = Desk()
    assert d.selection.copy() == TYPED
    d.followers = [("Hanging", 0.001, 4)]
    assert d.selection.paste(MEANT) is False and d.keys == ["c"] and d.field == TYPED
    d.followers = []
    d.sleep(10)
    assert d.text == USERS


def test_a_program_that_never_lets_go():
    d = Desk()
    d.swap()
    d.opened_by("Hanging")
    d.sleep(60)
    assert not d.events                                          # it is not asked for ever


def test_a_program_that_is_slower_with_the_clipboard_than_anybody_waits():
    # either the text is replaced or the user is told that it is not; what they had comes back in any case
    for closes in (0.9, 1.2, 1.4, 2.5):
        d, swapped = Desk(followers=[("history", 0.001, closes)]), False
        for _ in range(5):
            done = d.swap()
            assert done or d.selection.kept and d.selection.keeper == "history"
            swapped ^= bool(done)
            assert d.field == (MEANT if swapped else TYPED)
            d.sleep(20)
            assert d.text == USERS
            d.selected = d.field


def test_the_clipboard_is_not_touched_when_ctrl_c_brings_nothing():
    # there may be more there than its text (cells of Excel): writing the text back would lose the rest
    d = Desk()
    d.copies = lambda: None
    d.later(0.05, lambda: d.opened_by("history"))
    before = d.number()
    d.later(0.3, d.closed)
    assert d.swap() is None and d.keys == ["c", "c"] and d.number() == before
    d.later(0.05, lambda: d.opened_by("history"))
    assert d.swap() is None and d.selection.kept and d.number() == before


def test_opened_without_a_window():
    # Windows does not tell who has it open then: only trying to open it does
    d = Desk(followers=[("nameless", 0.001, 0.1)])
    d.is_open, d.holder = lambda: False, lambda: ""
    for press in range(4):
        assert d.swap() and d.field == (TYPED if press % 2 else MEANT) and d.wasted == 0
        d.sleep(2)
