"""Ctrl+V and Enter pressed before a button of the panel «Сохранить как» has done its work (switcher/savebar_early.py)."""

import pytest

from switcher.savebar_early import (
    AT_MOST,
    LATE,
    LET_GO,
    PASTE,
    REPEATS,
    VK_BACK,
    VK_ESCAPE,
    VK_INSERT,
    VK_RETURN,
    VK_V,
    EarlyKeys,
    Key,
)

COPIED, DIALOG, OTHER = "Заказ PANCH ", 7, 8
CTRL_V, ENTER, ESC = Key(frozenset({"ctrl"}), VK_V), Key(frozenset(), VK_RETURN), Key(frozenset(), VK_ESCAPE)
F5 = Key(frozenset(), 0x74)


class Dialog:
    """A save window and the user at the keyboard: a key goes to the window unless ``early`` keeps it."""

    def __init__(self):
        self.now, self.name, self.told, self.saved, self.elsewhere = 0.0, "maket.pdf", None, [], []
        self.early = EarlyKeys(self.sleep, lambda: self.now)
        self.caret_is_there = False                        # what the button does last
        self.front, self.held, self.empty = DIALOG, 0.0, False
        self.after = []                                    # (when, what happens)
        self.rested, self.given = False, []

    def sleep(self, seconds):
        self.now += seconds
        while self.after and self.after[0][0] <= self.now:
            self.after.pop(0)[1]()

    # -- the user
    def press(self, *keys, let_go=True):
        for key in keys:
            if not (self.early.busy and self.early.keeps(True, key, self.front)):      # (as the hook asks)
                self.comes(key)
            if let_go:
                self.early.keeps(False, key, self.front)

    def types(self, text):
        self.press(*(Key(frozenset(), ord(letter)) for letter in text))

    def is_over(self):
        """A second later the keyboard is the window's, and nobody is asked any more."""
        self.sleep(LATE + 0.1)
        self.press(F5)
        assert self.elsewhere.pop() == F5
        return not self.early.busy

    # -- the window
    def comes(self, key):
        if key.vk == 0xA2:
            return
        if not self.caret_is_there or key in (ESC, F5):
            self.elsewhere.append(key)
        elif key.vk == VK_RETURN:
            self.saved.append(self.name)
        elif key.pastes:
            self.name = self.name if self.empty else COPIED + self.name
        elif key.vk == VK_BACK:
            self.name = self.name[:len(COPIED) - 1] + self.name[len(COPIED):]
        else:
            self.name += chr(key.vk)

    # -- what ``give`` asks of it
    def clipboard_rests(self):
        self.sleep(0.1)
        self.rested = True

    def let_go(self, seconds):
        self.sleep(min(self.held, seconds))
        return self.held <= seconds

    def in_name_box(self, dialog):
        assert dialog == DIALOG
        return self.caret_is_there and self.front == DIALOG

    def file_name(self, dialog):
        return self.name

    def press_key(self, key):
        assert self.rested and self.front == DIALOG
        self.given.append(key)
        self.comes(key)

    # -- the button
    def works(self, *keys, does_it=True):
        """It is pressed, the user presses ``keys`` meanwhile, and it is done (or not)."""
        work = self.early.begin(DIALOG)
        self.press(*keys)
        self.sleep(0.4)
        self.is_done(work, does_it)

    def is_done(self, work, does_it=True):
        self.caret_is_there = does_it
        if does_it:
            self.early.give(work, self, DIALOG)
        self.early.end(work)


@pytest.fixture
def dialog():
    return Dialog()


def test_the_name_goes_before_the_file_name_and_then_enter_saves(dialog):
    dialog.works(CTRL_V, ENTER)
    assert dialog.saved == [COPIED + "maket.pdf"]
    assert not dialog.elsewhere and dialog.is_over()
    dialog.press(CTRL_V, ENTER)                            # the button is done: keys like any other
    assert dialog.saved == [COPIED + "maket.pdf", COPIED * 2 + "maket.pdf"]


@pytest.mark.parametrize("pasted", [
    CTRL_V, Key(frozenset({"ctrl", "shift"}), VK_V), Key(frozenset({"shift"}), VK_INSERT, extended=True),
], ids=["Ctrl+V", "Shift is still held from the panel's key", "Shift+Insert"])
def test_all_that_pastes(dialog, pasted):
    dialog.works(pasted)
    assert dialog.name == COPIED + "maket.pdf" and dialog.given == [PASTE]


def test_enter_alone_waits_too(dialog):
    """«PANCH» and Enter: the file goes into "PDF", not beside it."""
    dialog.works(ENTER)
    assert (dialog.saved, dialog.elsewhere) == (["maket.pdf"], [])


def test_other_keys_go_their_way(dialog):
    alt_tab, letter = Key(frozenset({"alt"}), 0x09), Key(frozenset(), ord("Q"))
    dialog.works(letter, alt_tab, F5)
    assert dialog.elsewhere == [letter, alt_tab, F5] and dialog.name == "maket.pdf"


def test_what_is_pressed_after_ctrl_v_comes_after_it(dialog):
    alt_tab, win = Key(frozenset({"alt"}), 0x09), Key(frozenset({"cmd"}), ord("D"))
    dialog.works(CTRL_V, Key(frozenset(), VK_BACK), alt_tab, F5, win, Key(frozenset(), ord("2")), ENTER)
    assert dialog.saved == [COPIED[:-1] + "maket.pdf2"]
    assert dialog.elsewhere == [alt_tab, F5, win]          # not keys of a text


def test_twice_is_once(dialog):
    """Nothing seemed to happen: pressed again.  A second Enter would answer «… уже есть. Заменить?»."""
    dialog.works(CTRL_V, CTRL_V, ENTER, ENTER, CTRL_V)
    assert dialog.saved == [COPIED + "maket.pdf"]
    assert dialog.name == COPIED + "maket.pdf"


def test_twice_is_once_when_the_first_has_just_come_too(dialog):
    """The user has not seen it yet, nor the question «… уже есть. Заменить?» Enter has brought up."""
    dialog.works(CTRL_V)
    dialog.sleep(0.3)
    dialog.press(CTRL_V, Key(frozenset(), VK_V), ENTER)    # (the letter V is another key)
    assert dialog.saved == [COPIED + "maket.pdfV"] and not dialog.elsewhere
    dialog.name = "maket.pdf"
    dialog.works(CTRL_V, ENTER)
    dialog.press(ENTER, ENTER)
    dialog.sleep(LATE - 0.1)
    dialog.press(ENTER, CTRL_V)
    assert dialog.saved[1:] == [COPIED + "maket.pdf"] and dialog.name == COPIED + "maket.pdf"
    dialog.front = OTHER                                   # (the next window of the program is another matter)
    dialog.press(ENTER)
    dialog.front = DIALOG
    assert dialog.saved.pop() and dialog.is_over()
    dialog.press(ENTER)
    assert dialog.saved[1:] == [COPIED + "maket.pdf"] * 2


@pytest.mark.parametrize("other", [Key(frozenset(), 0x25), Key(frozenset(), ord("Q")), ESC, Key(frozenset({"ctrl"}), ord("A"))],
                         ids=["an arrow", "a letter", "Esc", "Ctrl+A"])
def test_twice_with_another_key_between(dialog, other):
    """The user has seen what the first ones did."""
    dialog.works(CTRL_V, ENTER)
    dialog.press(Key(frozenset(), 0xA2), F5, ENTER, CTRL_V)            # (0xA2: Ctrl itself)
    assert dialog.saved == [COPIED + "maket.pdf"] and dialog.elsewhere == [F5]
    dialog.press(other, ENTER)
    assert len(dialog.saved) == 2
    dialog.name = "maket.pdf"
    dialog.press(CTRL_V)
    assert dialog.name == COPIED + "maket.pdf"


def test_enter_does_not_come_when_nothing_was_pasted(dialog):
    dialog.empty = True                                    # a picture in the clipboard, or somebody has it open
    dialog.works(CTRL_V, ENTER)
    assert not dialog.saved
    dialog.press(ENTER)                                    # on its way already
    assert not dialog.saved
    dialog.sleep(LATE + 0.1)
    dialog.press(ENTER)
    assert dialog.saved == ["maket.pdf"]


def test_a_button_that_fails_takes_the_keys_along(dialog):
    """The name is not copied, or "PDF" is not open: Enter would save the file beside it.  So would the one that comes right
    after the button has given up."""
    dialog.works(CTRL_V, does_it=False)
    assert (dialog.name, dialog.saved, dialog.elsewhere) == ("maket.pdf", [], [])
    dialog.press(ENTER, let_go=False)
    dialog.sleep(0.5)
    dialog.press(ENTER)                                    # it repeats
    assert dialog.elsewhere == []
    dialog.press(CTRL_V)
    dialog.sleep(LATE + 0.1)
    dialog.press(ENTER)
    assert dialog.elsewhere == [CTRL_V, ENTER] and dialog.is_over()


def test_enter_pressed_again_and_again(dialog):
    """Not one of them saves the file beside "PDF", until the user stops for a second, or for good."""
    dialog.works(CTRL_V, does_it=False)
    for _ in range(5):
        dialog.sleep(0.6)
        dialog.press(ENTER)
    assert not dialog.elsewhere
    dialog.sleep(LATE + 0.1)
    dialog.press(ENTER)
    assert dialog.elsewhere == [ENTER]
    dialog.elsewhere.clear()
    dialog.works(CTRL_V, does_it=False)
    for _ in range(30):
        dialog.sleep(0.6)
        dialog.press(ENTER)
    assert dialog.elsewhere                                # (whatever happens, the keyboard is the user's in the end)


def test_what_is_forgotten_does_not_come_with_the_next_button(dialog):
    dialog.works(CTRL_V, ENTER, does_it=False)
    dialog.press(ENTER)
    dialog.works()
    assert (dialog.name, dialog.saved, dialog.elsewhere) == ("maket.pdf", [], [])


def test_the_next_button_has_its_own_enter(dialog):
    dialog.works(CTRL_V, does_it=False)
    dialog.works(CTRL_V)
    dialog.press(ENTER)
    assert dialog.saved == [COPIED + "maket.pdf"]


def test_a_button_that_fails_alone_leaves_enter(dialog):
    dialog.works(does_it=False)
    dialog.press(ENTER)
    assert dialog.elsewhere == [ENTER]


def test_esc_goes_through_and_nothing_comes_after_it(dialog):
    dialog.works(CTRL_V, ENTER, ESC)
    assert dialog.elsewhere == [ESC]
    assert (dialog.name, dialog.saved) == ("maket.pdf", [])


def test_esc_while_the_keys_are_given(dialog):
    dialog.held = 0.5
    dialog.after = [(0.6, lambda: dialog.press(ESC))]      # Ctrl is still held
    dialog.works(CTRL_V, ENTER)
    assert (dialog.name, dialog.saved) == ("maket.pdf", [])


def test_a_key_pressed_while_the_others_are_given(dialog):
    dialog.after = [(0.45, lambda: dialog.press(ENTER))]   # the clipboard has its rest
    dialog.works(CTRL_V)
    assert dialog.saved == [COPIED + "maket.pdf"] and not dialog.elsewhere


def test_a_key_pressed_just_as_ctrl_v_is_given(dialog):
    """It does not overtake it."""
    gives = dialog.press_key

    def press_key(key):
        dialog.press_key = gives
        dialog.types("Z")
        gives(key)

    dialog.press_key = press_key
    dialog.works(CTRL_V)
    assert dialog.name == COPIED + "maket.pdfZ" and not dialog.elsewhere and dialog.is_over()


def test_ctrl_v_once_more_after_esc(dialog):
    """Just as the first one is given: Esc has not forgotten the second."""
    gives = dialog.press_key

    def press_key(key):
        dialog.press_key = gives
        dialog.press(ESC, CTRL_V, ENTER)
        gives(key)

    dialog.press_key = press_key
    dialog.works(CTRL_V)
    assert dialog.saved == [COPIED * 2 + "maket.pdf"] and dialog.elsewhere == [ESC]


def test_after_the_last_one_the_window_gets_its_keys_itself(dialog):
    """At once, not when the button is done with everything."""
    work = dialog.early.begin(DIALOG)
    dialog.press(CTRL_V)
    dialog.caret_is_there = True
    dialog.early.give(work, dialog, DIALOG)
    dialog.press(ENTER)
    dialog.early.end(work)
    assert dialog.saved == [COPIED + "maket.pdf"] and dialog.given == [PASTE]


def test_another_window(dialog):
    work = dialog.early.begin(DIALOG)
    dialog.press(CTRL_V)
    dialog.front = OTHER
    dialog.press(CTRL_V, ENTER)
    assert dialog.elsewhere == [CTRL_V, ENTER]
    dialog.is_done(work)
    assert (dialog.name, dialog.saved) == ("maket.pdf", [])


def test_the_keyboard_is_somewhere_else(dialog):
    """The user has clicked in the list meanwhile."""
    dialog.in_name_box = lambda _: False
    dialog.works(CTRL_V, ENTER)
    assert (dialog.name, dialog.saved, dialog.elsewhere) == ("maket.pdf", [], [])


def busy(dialog, end, start=0.0):
    """It answers nothing (None) in that time, and comes to a key only after the first answer."""
    tells, name, comes = dialog.in_name_box, dialog.file_name, dialog.comes

    def late(key):
        if dialog.now < end:
            dialog.after.append((end + 0.2, lambda: comes(key)))
        else:
            comes(key)

    def answers(what):
        if not start <= dialog.now < end:
            return what(DIALOG)
        dialog.sleep(0.1)
        return None

    dialog.in_name_box, dialog.file_name, dialog.comes = lambda _: answers(tells), lambda _: answers(name), late


def test_a_busy_window_has_its_time(dialog):
    """It reads the files of the folder the button has opened: neither key comes blind, neither is lost."""
    dialog.in_name_box = lambda _: dialog.now > 0.9        # it answers, and comes to the button's last key a moment later
    dialog.works(CTRL_V, ENTER)
    assert dialog.saved == [COPIED + "maket.pdf"]


@pytest.mark.parametrize("end", [0.6, 2.0, AT_MOST - 1])
def test_a_window_that_answers_nothing_for_a_while(dialog, end):
    busy(dialog, end)
    dialog.works(CTRL_V, ENTER)
    assert dialog.saved == [COPIED + "maket.pdf"] and not dialog.elsewhere


@pytest.mark.parametrize("empty", [False, True])
@pytest.mark.parametrize("answers", [0.0, 0.02])
def test_a_window_that_gets_busy_after_ctrl_v(dialog, answers, empty):
    """Its name has not changed yet, for it has not come to Ctrl+V: that is not "nothing was pasted".  Nor "it has"."""
    gives, dialog.empty = dialog.press_key, empty

    def press_key(key):
        dialog.press_key = gives
        busy(dialog, dialog.now + 1.5, dialog.now + answers)
        gives(key)

    dialog.press_key = press_key
    dialog.works(CTRL_V, ENTER)
    assert dialog.saved == ([] if empty else [COPIED + "maket.pdf"])


def test_a_window_that_does_not_tell_the_name(dialog):
    dialog.file_name = lambda _: None
    dialog.works(CTRL_V, ENTER)
    assert (dialog.name, dialog.saved) == ("maket.pdf", [])
    assert dialog.now <= AT_MOST + 1


def test_ctrl_is_held_for_long(dialog):
    dialog.held = 1.0
    dialog.works(CTRL_V)
    assert dialog.name == COPIED + "maket.pdf"
    dialog.held = LET_GO + 1
    dialog.works(CTRL_V)
    assert dialog.name == COPIED + "maket.pdf"


def test_two_buttons_at_once(dialog):
    """The second one is at work still: the keys wait for it too."""
    first, second = dialog.early.begin(DIALOG), dialog.early.begin(DIALOG)
    dialog.press(CTRL_V, ENTER)
    dialog.is_done(first)
    assert not dialog.saved
    dialog.is_done(second)
    assert dialog.saved == [COPIED + "maket.pdf"]


def test_a_button_that_hangs(dialog):
    """A share does not answer: the keyboard is the user's again, and what waited is not given any more."""
    work = dialog.early.begin(DIALOG)
    dialog.press(CTRL_V)
    dialog.sleep(AT_MOST + 1)
    dialog.press(ENTER)
    assert dialog.elsewhere == [ENTER]
    dialog.is_done(work)
    assert dialog.name == "maket.pdf"


def test_a_button_in_another_dialog_forgets_the_last_one(dialog):
    dialog.early.begin(OTHER)                              # hangs for good
    dialog.works(CTRL_V)
    assert dialog.name == COPIED + "maket.pdf" and dialog.is_over()
    dialog.early.begin(OTHER)
    dialog.front = OTHER
    dialog.press(CTRL_V, ENTER)
    dialog.front = DIALOG
    dialog.works()
    assert (dialog.name, dialog.saved) == (COPIED + "maket.pdf", [])


def test_the_next_button_after_one_that_hangs_for_good(dialog):
    dialog.early.begin(DIALOG)
    dialog.press(CTRL_V, ENTER)
    dialog.sleep(AT_MOST + 1)
    dialog.works(CTRL_V)
    assert (dialog.name, dialog.saved) == (COPIED + "maket.pdf", []) and dialog.is_over()


def test_a_key_that_is_held_down(dialog):
    """It repeats: one Ctrl+V.  Its release is not the window's business either, whenever that comes."""
    work = dialog.early.begin(DIALOG)
    for _ in range(3):
        dialog.press(CTRL_V, let_go=False)
        dialog.sleep(0.03)
    dialog.is_done(work)
    for _ in range(3):
        dialog.press(CTRL_V, let_go=False)
        dialog.sleep(REPEATS - 0.1)
    assert dialog.name == COPIED + "maket.pdf" and not dialog.elsewhere and not dialog.is_over()
    assert dialog.early.keeps(False, CTRL_V, DIALOG) and not dialog.early.busy
    assert not dialog.early.keeps(False, CTRL_V, DIALOG)


def test_a_release_nobody_told_of(dialog):
    """The lock screen takes it: V is not dead from then on."""
    work = dialog.early.begin(DIALOG)
    dialog.press(CTRL_V, let_go=False)
    dialog.is_done(work)
    dialog.sleep(REPEATS + 1)
    dialog.press(Key(frozenset(), VK_V))
    assert dialog.name == COPIED + "maket.pdfV"


def test_letters_and_shortcuts():
    assert Key(frozenset({"shift"}), ord("A")).writes and Key(frozenset(), 0xBC).writes
    assert not CTRL_V.writes and not ENTER.writes
