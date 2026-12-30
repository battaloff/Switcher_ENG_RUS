"""Shift+Pause and the clipboard of Windows (switcher/platform/win_clipboard.py): the program in front, the programs that
follow the clipboard and the time are made up; the real ones are tried by tools/windows_smoke.py."""

import heapq
import random

import pytest

from switcher.platform.win_clipboard import (
    BUSY_SECONDS,
    PUT_BACK_SECONDS,
    TYPED_AT_MOST,
    Selection,
    can_be_typed,
)

TYPED, MEANT = "vfibyf? rfr ltkf", "машина, как дела"             # a line: typed over what is selected
LINES, LINES_MEANT = "vfibyf?\r\nrfr ltkf", "машина,\r\nкак дела"  # … several: pasted
OTHER = {TYPED: MEANT, MEANT: TYPED, LINES: LINES_MEANT, LINES_MEANT: LINES}
BY = {TYPED: "typed", LINES: "v"}
USERS = "what the user copied"
#: what CI showed after a change: Explorer, then the history of Windows
ON_CI = [("explorer", 0.074, 0.105), ("history", 0.211, 0.212)]


class Desk:
    """The clipboard, a program with a text (``selected`` of it is selected), and ``followers``: after every change each
    has the clipboard open from … to … seconds after it.  The program gets a key ``slow`` seconds after it was sent."""

    def __init__(self, field=TYPED, was=USERS, followers=(), slow=0.004, drawn=False):
        self.now, self.events, self.count = 0.0, [], 0
        self.text, self.changes, self._holder = was, 100, None
        self.drawn, self.picture = drawn, False                  # a drawing: what is copied there comes with a picture
        self.followers, self.slow = followers, slow
        self.field, self.selected, self.keys, self.wasted = field, field, [], 0
        self.selection = Selection(self.press, self.type_text, self, clock=lambda: self.now, sleep=self.sleep,
                                   later=self.later)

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
        self.picture = self.drawn and by == "program"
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

    def has_picture(self):
        return self.picture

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

    def type_text(self, text):
        self.keys.append("typed")
        self.later(self.slow, lambda: self.gets(text))

    def copies(self):
        if self.selected and self._holder is None:
            self.change(self.selected, "program")
        elif self.selected:
            self.wasted += 1

    def pastes(self):
        if self._holder is None:
            self.gets(self.text)
        else:
            self.wasted += 1

    def gets(self, text):
        self.field = self.field.replace(self.selected, text) if self.selected else self.field + text
        self.selected = ""

    def swap(self):
        """Shift+Pause, as the controller does it."""
        text = self.selection.copy()
        if text is None:
            return None
        done = self.selection.replace(OTHER[text])
        if done:
            self.later(self.slow, lambda: setattr(self, "selected", self.field))  # Shift+Left: the result stays selected
        return done

    def swapped(self):
        """… and a moment later the program has got it all."""
        done = self.swap()
        self.sleep(self.slow + 0.001)
        return done


def test_a_line_is_typed_over_what_is_selected():
    d = Desk()
    assert d.swapped() and d.field == MEANT and d.keys == ["c", "typed"]
    assert d.now < 0.05                                          # nobody waits for nothing
    assert d.text == TYPED                                       # (Ctrl+C put it there)
    d.sleep(1)
    assert d.text == USERS


def test_nothing_is_typed_over_an_object_of_a_drawing():
    """A text selected as an object in CorelDRAW or Illustrator: letters are commands there."""
    d = Desk(drawn=True)
    assert d.swapped() and d.keys == ["c", "v"] and d.field == MEANT
    d.drawn = False                                              # … then letters of it are selected
    assert d.swapped() and d.keys == ["c", "v", "c", "typed"] and d.field == TYPED


def test_several_lines_are_pasted():
    d = Desk(LINES)
    assert d.swapped() and d.field == LINES_MEANT and d.keys == ["c", "v"]
    assert d.now < 0.6
    d.sleep(2)
    assert d.text == USERS


def test_what_can_be_typed():
    for text in ("привет", "Hello", "a", "привет, как дела? (да)", "что=это", "привет " * 25, "Ёлка 😀"):
        assert can_be_typed(text), text
    for text in ("привет\n", "привет\r\nдела", "привет\tдела", "a\u00a0b",      # Enter sends, Tab goes on
                 '"привет"', "(привет)", "[привет]", "1. привет", "- привет", " привет", "", "=привет",
                 "п" * (TYPED_AT_MOST + 1)):
        assert not can_be_typed(text), text


@pytest.mark.parametrize("field", [TYPED, LINES])
def test_nothing_is_selected_and_the_clipboard_is_left_alone(field):
    # up to 0.9.15 it was lost: a mark of Switcher's own was put there, and stayed
    d = Desk(field)
    d.selected = ""
    before = d.number()
    assert d.swap() is None and d.keys == ["c"] and not d.selection.kept
    d.sleep(2)
    assert d.text == USERS and d.number() == before


@pytest.mark.parametrize("field", [TYPED, LINES])
@pytest.mark.parametrize("followers", [ON_CI] + [[("history", 0.001, closes)] for closes in (0.01, 0.04, 0.15, 0.4, 0.5)])
def test_programs_that_open_the_clipboard_after_every_change(field, followers):
    d = Desk(field, followers=followers)
    for press in range(6):
        assert d.swapped() and d.field == (field if press % 2 else OTHER[field])
        d.sleep(3)
    assert d.wasted == 0 and d.keys == ["c", BY[field]] * 6
    d.sleep(5)
    assert d.text == USERS


@pytest.mark.parametrize("field", [TYPED, LINES])
def test_pressed_again_at_any_moment(field):
    """The history of Windows has the clipboard open for a millisecond, 211 ms after a change: a Ctrl+C just then comes
    to nothing, and nobody is seen between two looks."""
    wasted = 0
    for pause in [ms / 1000 for ms in range(0, 1100, 7)] + [ms / 10000 for ms in range(1850, 2050)]:
        d = Desk(field, followers=ON_CI, slow=0.0045 + round(pause * 10000) % 5 / 1000)
        assert d.swapped() and d.field == OTHER[field], pause
        d.sleep(pause)
        assert d.swapped() and d.field == field, pause
        wasted += d.wasted
        d.sleep(3)
        assert d.text == USERS, pause
    assert wasted > 5 or field == LINES                          # (nobody is at it any more when the lines are there)


def test_random_followers():
    rnd = random.Random(7)
    pressed = wasted = 0
    for _ in range(400):
        followers = []
        for name in range(rnd.randint(1, 3)):
            opens = rnd.choice((rnd.uniform(0, 0.02), rnd.uniform(0, 0.22)))
            followers.append((f"follower {name}", opens, opens + rnd.uniform(0.001, 0.08)))
        field = rnd.choice((TYPED, LINES))
        d = Desk(field, followers=followers, slow=rnd.uniform(0.001, 0.012))
        for press in range(4):
            assert d.swapped() and d.field == (field if press % 2 else OTHER[field]), (followers, press)
            d.sleep(rnd.choice((0, 0.05, rnd.uniform(0.2, 0.8), 1.5)))
            pressed += 1
        d.sleep(5)
        assert d.text == USERS
        wasted += d.wasted
    assert pressed == 1600 and wasted > 5                        # Ctrl+C is lost sometimes, and sent again


def test_ctrl_c_that_came_to_nothing_is_sent_again():
    d = Desk()
    d.later(0.002, lambda: d.opened_by("a manager that looks by itself"))
    d.later(0.05, d.closed)
    assert d.swapped() and d.wasted == 1 and d.keys == ["c", "c", "typed"] and d.field == MEANT


def test_ctrl_c_is_sent_again_when_nobody_was_seen():
    # the clipboard was open for a millisecond, between two looks at it: it happens while the programs that follow it
    # are still at the last change of ours
    d = Desk(slow=0.0055)
    d.swapped()
    d.sleep(0.7)                                                 # what the user had came back 0.4 s ago
    d.later(0.0045, lambda: d.opened_by("explorer"))
    d.later(0.0065, d.closed)
    assert d.swapped() and d.wasted == 1 and d.keys == ["c", "typed", "c", "c", "typed"] and d.field == TYPED


@pytest.mark.parametrize("field", [TYPED, LINES])
def test_a_program_that_empties_the_clipboard_first(field):
    d = Desk(field)
    d.copies = lambda: (d.change("", "program"), d.later(0.05, lambda: d.change(d.selected, "program")))
    assert d.swapped() and d.field == OTHER[field]
    d.sleep(2)
    assert d.text == USERS


@pytest.mark.parametrize("field", [TYPED, LINES])
def test_a_busy_program_still_gets_the_new_text(field):
    # up to 0.9.15 the old clipboard was back after a quarter of a second, and went into the text instead
    d = Desk(field, slow=0.5)
    d.swap()
    d.sleep(3)
    assert d.field == OTHER[field] and d.text == USERS


@pytest.mark.parametrize("field", [TYPED, LINES])
def test_a_late_second_copy_does_not_come_between(field):
    d = Desk(field)
    d.selection._press = lambda key: (d.press(key), key == "c" and d.later(0.03, lambda: d.change(field, "program")))
    assert d.swapped() and d.field == OTHER[field]
    d.sleep(3)
    assert d.text == USERS


def test_a_program_that_tidies_up_what_is_copied():
    d = Desk(LINES)

    def change(text, by, real=d.change):
        real(text, by)
        if by != "tidier" and text.endswith(" "):
            d.later(0.005, lambda: change(text.rstrip(), "tidier"))

    d.change = change
    assert d.selection.copy() == LINES and d.selection.replace(LINES_MEANT + " ")
    assert d.field == LINES_MEANT and d.keys == ["c", "v"]
    d.sleep(3)
    assert d.text == USERS


@pytest.mark.parametrize("field", [TYPED, LINES])
def test_what_the_user_copies_meanwhile_stays(field):
    d = Desk(field)
    d.swapped()
    d.change("something newer", "user")
    d.sleep(PUT_BACK_SECONDS + 1)
    assert d.text == "something newer"
    d.selected = ""                                              # … and a press with nothing selected leaves it too
    before = d.number()
    d.swap()
    assert d.text == "something newer" and d.number() == before


def test_the_result_copied_at_once_stays():
    # Shift+Pause and then Ctrl+C, before what was in the clipboard is back
    d = Desk()
    d.swapped()
    d.press("c")
    d.sleep(3)
    assert d.text == MEANT


@pytest.mark.parametrize("field", [TYPED, LINES])
@pytest.mark.parametrize("answers", [True, False])
def test_what_the_user_copies_while_claude_thinks_comes_back(answers, field):
    d = Desk(field)
    assert d.selection.copy() == field
    d.sleep(3)
    d.change("something newer", "user")
    d.sleep(3)
    if answers:
        assert d.selection.replace(OTHER[field])
        d.sleep(d.slow)
        assert d.field == OTHER[field]
    else:
        d.selection.put_back()
    d.sleep(3)
    assert d.text == "something newer"


@pytest.mark.parametrize("field", [TYPED, LINES])
def test_pressed_again_before_the_clipboard_is_back(field):
    d = Desk(field)
    assert d.swapped() and d.text != USERS
    assert d.swapped() and d.field == field                      # «Нажмите ещё раз — вернётся как было»
    d.sleep(2)
    assert d.text == USERS
    d.swapped()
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


@pytest.mark.parametrize("field", [TYPED, LINES])
@pytest.mark.parametrize("every, hold", [(0.05, 0.005), (0.1, 0.005), (0.2, 0.05), (0.24, 0.002)])
def test_a_program_that_looks_at_the_clipboard_all_the_time(every, hold, field):
    """It never leaves it alone for a quarter of a second: Ctrl+V goes right after a look of it."""
    for start in range(10):
        d = Desk(field, slow=0.002)

        def look(d=d):
            d.follow("a manager", hold)
            d.later(every, look)

        d.later(every * start / 10, look)
        for press in range(4):
            assert d.swapped() and d.field == (field if press % 2 else OTHER[field]), (start, press)
            assert not d.selection.kept
            d.sleep(1.5)
        assert d.text == USERS and d.now < 4 * (BUSY_SECONDS + 1 + 1.5)


def test_the_others_come_right_after_a_slow_one():
    """Explorer waits while a slow program has the clipboard: this is no moment for Ctrl+V."""
    for closes in [ms / 1000 for ms in (1200, 1400, *range(1500, 1560), 1700, 1740, 1800)]:
        d = Desk(LINES, slow=0.006)
        assert d.selection.copy() == LINES
        d.followers = [("slow", 0.001, closes), ("explorer", 0.0507, 0.08)]      # (it is seen free for a moment)
        done = d.selection.replace(LINES_MEANT)
        d.sleep(d.slow + 0.001)
        assert d.field == (LINES_MEANT if done else LINES) and d.wasted == 0, closes
        assert done or d.selection.kept
        d.followers = []
        d.sleep(20)
        assert d.text == USERS, closes


def test_a_program_that_keeps_the_clipboard():
    d = Desk(LINES)
    d.opened_by("Hanging")
    assert d.swap() is None and d.selection.kept and d.selection.keeper == "Hanging"
    assert d.keys == [] and d.now < BUSY_SECONDS + 0.1           # nothing was pressed, and it did not take long
    d.closed()
    assert d.selection.copy() == LINES and not d.selection.kept
    d.opened_by("Hanging")
    assert d.selection.replace(LINES_MEANT) is False and d.selection.kept and d.selection.keeper == "Hanging"
    assert d.keys == ["c"] and d.field == LINES
    d.sleep(1)
    d.closed()
    d.sleep(5)
    assert d.text == USERS                                       # it comes back as soon as it can
    d.selected = ""
    assert d.swap() is None and not d.selection.kept             # nothing is selected: that is something else


def test_a_line_does_not_mind_who_keeps_the_clipboard_by_then():
    d = Desk()
    assert d.selection.copy() == TYPED
    d.opened_by("Hanging")
    assert d.selection.replace(MEANT) and not d.selection.kept and d.now < 0.05
    d.sleep(1)
    assert d.field == MEANT and d.keys == ["c", "typed"]
    d.closed()
    d.sleep(5)
    assert d.text == USERS


@pytest.mark.parametrize("field", [TYPED, LINES])
def test_a_program_that_opens_the_clipboard_for_good_after_ctrl_c(field):
    d = Desk(field, followers=[("Hanging", 0, 4)])               # it is there before anybody else
    assert d.swap() is None and d.selection.kept and d.selection.keeper == "Hanging"
    assert d.keys == ["c"] and d.field == field
    d.followers = []
    d.sleep(10)
    assert d.text == USERS


def test_a_program_that_opens_the_clipboard_for_good_after_the_new_text():
    d = Desk(LINES)
    assert d.selection.copy() == LINES
    d.followers = [("Hanging", 0.001, 4)]
    assert d.selection.replace(LINES_MEANT) is False and d.keys == ["c"] and d.field == LINES
    d.followers = []
    d.sleep(10)
    assert d.text == USERS


@pytest.mark.parametrize("field", [TYPED, LINES])
def test_a_program_that_never_lets_go(field):
    d = Desk(field)
    d.swap()
    d.opened_by("Hanging")
    d.sleep(60)
    assert not d.events                                          # it is not asked for ever


@pytest.mark.parametrize("field", [TYPED, LINES])
def test_a_program_that_is_slower_with_the_clipboard_than_anybody_waits(field):
    # either the text is replaced or the user is told that it is not; what they had comes back in any case
    outcomes = set()
    for closes in (0.9, 1.2, 1.4, 2.5):
        d, swapped = Desk(field, followers=[("history", 0.001, closes)]), False
        for _ in range(5):
            done = d.swapped()
            assert done or d.selection.kept and d.selection.keeper == "history"
            outcomes.add(bool(done))
            swapped ^= bool(done)
            assert d.field == (OTHER[field] if swapped else field)
            d.sleep(20)
            assert d.text == USERS
            d.selected = d.field
    assert (False in outcomes) == (field == LINES)               # a line is typed before anybody has come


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


@pytest.mark.parametrize("field", [TYPED, LINES])
@pytest.mark.parametrize("followers", [[(0.001, 0.1)], [(0.2, 0.3), (0.32, 0.35)]])
def test_opened_without_a_window(field, followers):
    # Windows does not tell who has it open then: only trying to open it does
    d = Desk(field, followers=[("nameless", *times) for times in followers], slow=0.02)
    d.is_open, d.holder = lambda: False, lambda: ""
    for press in range(4):
        assert d.swapped() and d.field == (field if press % 2 else OTHER[field]) and d.wasted == 0
        d.sleep(2)
