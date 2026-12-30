"""The panel's buttons in the save window RustyFiles draws (switcher/rustyfiles_save.py): a made-up window that takes keys
as the real one does (crates/rf-app: picker.rs, workspace.rs; crates/rf-ui: input), the dear ones too."""

import functools
import ntpath

import pytest

from switcher import savebar
from switcher.rustyfiles_save import SaveWindow, Seen

ORDER = r"\\srv\f\вывод\2026\ДЕКАБРЬ\30,12,26\AKVAREL тест     4 pl"
NAME = "745-605_4_acme_box.pdf"


class Window:
    """It has three places for the keyboard: the name box, the address box (open only while it has it) and the list."""

    def __init__(self, at=ORDER, name=NAME, folders=(ORDER, ORDER + r"\PDF"), files=("a.pdf",), clipboard="было"):
        self.at, self.folders, self.files, self.called = at, set(folders), files, None
        self.name, self.address, self.focus = name, "", "name"
        self.told = name                                   # to other programs: not the name of a file selected in the list
        self.caret, self.selected = len(name), False       # of the text with the keyboard
        self.saved, self.closed, self.made = [], False, []
        self.clipboard, self.before = clipboard, None
        self.touched = False                               # the user has clicked in the list: names of files go to the name box
        self.now = 0.0
        self.pressed, self.happens = [], {}                # what the user does right after that press
        self.front, self.held, self.click, self.deaf = True, 0.0, False, 0
        self.late = 0.0                                    # it takes Ctrl+L so many seconds later
        self.looks, self.asks = 0.0, 0                     # it looks at the disk so long before it goes to a typed folder
        self.later = []                                    # what happens by itself, and when
        self.mute = 0                                      # so often it does not tell the name in the name box
        self.busy = 0.0                                    # till then it answers nothing and comes to no key

    # -- the clock
    def sleep(self, seconds):
        self.now += seconds
        while self.later and self.later[0][0] <= self.now:
            self.later.pop(0)[1]()

    def _after(self, seconds, act):
        self.later.append((self.now + seconds, act))
        self.later.sort(key=lambda planned: planned[0])

    def clock(self):
        return self.now

    # -- what SaveWindow does with it
    def let_go(self, seconds):
        self.now += min(self.held, seconds)
        return self.held <= seconds

    def in_front(self):
        return self.front

    def title(self):
        return f"{self.called or ntpath.basename(self.at) or 'Главная'} - rustyfiles"

    def is_folder(self, path):
        return path in self.folders

    def clicked(self):
        clicked, self.click = self.click, False
        return clicked

    def click_name_box(self):
        if self.focus != "question":
            self.focus, self.caret, self.selected = "name", 3, False

    def click_beside(self):
        self.focus = "list" if self.focus == "address" else self.focus

    def in_a_text(self):
        return None if self.now < self.busy else self.focus in ("name", "address")

    def ask(self):
        """The user has pressed «Сохранить», and there is a file of that name: «… уже есть. Заменить?»"""
        self.focus = "question"

    def file_name(self):
        if self.mute:
            self.mute -= 1
            return None
        return self.told

    def set_file_name(self, text):
        self.name = self.told = text

    def copy(self):
        self.before, self.came = self.clipboard, False
        self.press("ctrl", "c")
        return self.clipboard if self.came else None

    def put_back(self):
        if self.before is not None:
            self.clipboard, self.before = self.before, None

    def press(self, *combo):
        assert self.front, "a key went to another window"
        self.pressed.append("+".join(combo))
        getattr(self, "_" + "_".join(combo))()
        self.happens.pop("+".join(combo), lambda: None)()

    def type(self, text):
        assert self.front, "characters went to another window"
        self.pressed.append(text)
        if self.in_a_text():                               # (its list hears no characters that are not keys)
            self._gets(text)
        self.happens.pop(text, lambda: None)()

    def _gets(self, text):
        old, at = getattr(self, self.focus), 0 if self.selected else self.caret
        setattr(self, self.focus, text if self.selected else old[:at] + text + old[at:])
        self.caret, self.selected = at + len(text), False
        if self.focus == "name":
            self.told = self.name

    # -- its keys
    def _ctrl_l(self):
        if self.deaf:                                      # it is busy
            self.deaf -= 1
        elif self.late:
            self._after(self.late, self._open_address_box)
        elif self.focus != "question":
            self._open_address_box()

    def _open_address_box(self):
        self.focus, self.address, self.selected = "address", "" if self.at == "Главная" else self.at, True

    def _ctrl_c(self):
        if self.selected and self.focus in ("name", "address") and getattr(self, self.focus):
            self.clipboard, self.came = getattr(self, self.focus), True

    def _shift_tab(self):
        assert self.focus != "question", "another answer is the one for Enter now"
        self.focus = {"address": "name", "name": "list", "list": "address"}[self.focus]
        self.selected = False
        if self.focus == "list" and self.touched:          # the first file is selected, for the keyboard to be seen
            self.name = self.files[0]

    def _ctrl_enter(self):
        if self.focus == "address":
            goes_to = ntpath.normpath(ntpath.join(self.at, self.address))
            self.asks += 1
            if goes_to in self.folders:
                self.focus = "list"
                arrives = functools.partial(self._goes, goes_to, (self.asks, self.at))
                self._after(self.looks, arrives) if self.looks else arrives()
        elif self.focus in ("name", "question"):
            self.saved.append(ntpath.join(self.at, self.name))

    def _goes(self, there, asked):
        """Not when there was one more Enter meanwhile, or another folder is open by now."""
        if asked == (self.asks, self.at):
            self.at, self.focus = there, "list"

    def _enter(self):
        if self.focus == "address":
            self._ctrl_enter()
        else:
            self.saved.append(ntpath.join(self.at, self.name))

    def _home(self):
        if self.focus == "list":
            self.name = self.files[0] if self.touched else self.name
        self.caret, self.selected = 0, False

    def _ctrl_shift_n(self):
        if self.focus == "list":
            self.made.append(ntpath.join(self.at, "Новая папка"))


def its(window):
    return SaveWindow(window, window.sleep, window.clock)


def unharmed(window, name=NAME):
    return not window.saved and not window.closed and window.name == name


def test_a_button_reads_the_folder_opens_pdf_and_leaves_the_name_alone():
    window = Window()
    panel = its(window)
    assert panel.folder() == (ORDER, "AKVAREL тест     4 pl")
    window.clipboard = "PANCH_AKVAREL тест     4 pl"        # the button has copied its name by now
    assert panel.go_into(ORDER + r"\PDF")
    panel.caret_to_start()
    assert window.at == ORDER + r"\PDF" and unharmed(window)
    assert (window.focus, window.caret, window.selected) == ("name", 0, False)
    assert window.clipboard == "PANCH_AKVAREL тест     4 pl"
    # «PDF\», not a long path: the window looks up every letter of it
    assert window.pressed == ["ctrl+l", "ctrl+c", "shift+tab", "ctrl+l", "PDF\\", "ctrl+enter", "home"]


def test_in_pdf_the_caret_goes_before_the_name_by_keys_alone():
    """A posted click overtakes the keys a busy window has not read yet, and Shift+Tab after it goes on into the list: the
    first file's name took the place of the typed one."""
    window = Window(at=ORDER + r"\PDF")
    window.click_name_box = lambda: pytest.fail("a click after Shift+Tab")
    panel = its(window)
    assert panel.folder() == (ORDER + r"\PDF", "PDF")
    panel.caret_to_start()
    assert window.pressed == ["ctrl+l", "ctrl+c", "shift+tab", "home"]
    assert (window.focus, window.caret, window.selected) == ("name", 0, False) and unharmed(window)


def test_a_click_at_the_last_moment():
    """Home selects the first file of the list, and what is typed in the name box goes into the file's name."""
    def into(place):
        def click():
            window.focus, window.touched, window.click, window.selected = place, True, True, False
        return click

    def right_after_look(number, click):
        """… where the keyboard is."""
        in_a_text, looks = window.in_a_text, []

        def look():
            there = in_a_text()
            looks.append(there)
            if len(looks) == number:
                click()
            return there

        window.in_a_text = look

    window = Window(at=ORDER + r"\PDF")
    panel = its(window)
    window.happens["shift+tab"] = into("list")
    panel.folder()
    assert not panel.caret_to_start()
    assert window.pressed[-1] == "shift+tab" and window.focus == "list" and unharmed(window)
    window = Window()                                      # after our own click on the name box
    panel = its(window)
    panel.folder()
    assert panel.go_into(ORDER + r"\PDF")
    right_after_look(1, into("list"))
    assert not panel.caret_to_start()
    assert window.pressed[-1] == "ctrl+enter" and window.focus == "list" and unharmed(window)
    window = Window()                                      # before it: ours brings the keyboard back
    panel = its(window)
    panel.folder()
    window.happens["ctrl+enter"] = lambda: setattr(window, "click", True)
    assert panel.go_into(ORDER + r"\PDF")
    panel.caret_to_start()
    assert window.pressed[-1] == "home" and window.focus == "name" and unharmed(window)
    window = Window()                                      # between Ctrl+L and the name of the folder
    panel = its(window)
    panel.folder()
    window.happens["ctrl+l"] = into("name")
    assert panel.go_into(ORDER + r"\PDF") and window.pressed.count("PDF\\") == 1 and unharmed(window)
    window = Window()                                      # on «Сохранить», before Ctrl+Enter
    panel = its(window)
    panel.folder()
    right_after_look(3, into("question"))
    assert not panel.go_into(ORDER + r"\PDF", 0.3)
    assert "ctrl+enter" not in window.pressed and unharmed(window)


def test_a_window_that_answers_nothing_for_a_while():
    """It reads the files of a folder on a slow share: no answer is neither "the keyboard is elsewhere" nor "go on"."""
    window = Window()
    window.happens["ctrl+l"] = lambda: setattr(window, "busy", window.now + 1.5)
    panel = its(window)
    assert panel.folder() == (ORDER, "AKVAREL тест     4 pl") and 1.5 <= window.now < 2 and unharmed(window)
    window.happens["ctrl+enter"] = lambda: setattr(window, "busy", window.now + 1.5)
    assert panel.go_into(ORDER + r"\PDF") and panel.caret_to_start() is True
    assert window.pressed[-1] == "home" and window.now > 3 and unharmed(window)
    window = Window()
    window.busy = 1000                                     # it hangs
    panel = its(window)
    assert panel.folder() is None and window.now < 8 and unharmed(window)
    window.now = 0
    assert panel.caret_to_start() is False and window.now < 5 and "home" not in window.pressed


def test_where_the_keyboard_is_told_to_keys_that_wait():
    """Ctrl+V and Enter pressed too early (savebar_early.py) come only into the name box."""
    window = Window()
    panel = its(window)
    panel.folder()
    assert panel.go_into(ORDER + r"\PDF") and panel.caret_to_start() is True and panel.in_name_box() is True
    window.click = True                                    # it may be on its way into the list
    assert panel.in_name_box() is None and panel.in_name_box() is True
    in_a_text = window.in_a_text
    window.in_a_text = lambda: (setattr(window, "click", True), in_a_text())[1]
    assert panel.in_name_box() is None                     # … or be made while the window is asked
    window.in_a_text, window.click = in_a_text, False
    window.busy = window.now + 1
    assert panel.in_name_box() is None
    window.busy, window.focus = 0, "list"
    assert panel.in_name_box() is False
    window.focus, window.front = "name", False
    assert panel.in_name_box() is False and panel.caret_to_start() is False
    window.click = True                                    # (on that other window)
    assert panel.in_name_box() is False
    window.front, window.focus, window.busy = True, "question", 0
    assert panel.caret_to_start() is False


def test_a_disk_and_a_long_path_are_folders_too():
    long = "\\\\?\\UNC\\srv\\f\\" + "очень длинное имя заказа\\" * 11 + "BRAND     4 pl"
    plain = long.replace("\\\\?\\UNC\\", "\\\\")
    assert its(Window(at=long, folders=[plain])).folder() == (plain, "BRAND     4 pl")
    assert its(Window(at="D:\\", folders=["D:\\"])).folder() == ("D:\\", "D:\\")


def test_its_first_page_is_no_folder_and_the_clipboard_stays():
    window = Window(at="Главная")
    assert its(window).folder() is None
    assert window.clipboard == "было" and window.focus == "name" and unharmed(window)
    assert its(Window(folders=[])).folder() is None        # (somebody has deleted it)
    window = Window()
    window.deaf, window.selected = 2, True                 # Ctrl+L goes by, twice: the file's name is copied
    assert its(window).folder() is None and window.clipboard == "было"
    window = Window()
    window.deaf, window.focus = 1, "list"                  # … once
    assert its(window).folder() == (ORDER, "AKVAREL тест     4 pl")


def test_keys_wait_until_the_hotkey_is_let_go():
    window = Window()
    window.held = 1.2
    assert its(window).folder() and window.now > 1.2
    window = Window()
    window.held = 60
    assert its(window).folder() is None and not its(window).new_folder() and not window.pressed
    window = Window()
    panel = its(window)
    panel.folder()
    window.pressed, window.held = [], 60                   # pressed again meanwhile
    assert not panel.go_into(ORDER + r"\PDF") and not window.pressed


def test_no_key_goes_to_another_window():
    window = Window()
    window.front, window.click_name_box = False, lambda: pytest.fail("a click into a window that is not in front")
    panel = its(window)
    assert panel.folder() is None and not panel.new_folder()
    assert panel.caret_to_start() is False
    assert not window.pressed


@pytest.mark.parametrize("press", ["ctrl+l", "ctrl+c"])
def test_the_user_goes_to_another_window_while_the_folder_is_read(press):
    window = Window()
    window.happens[press] = lambda: setattr(window, "front", False)
    its(window).folder()
    assert window.pressed[-1] == press and unharmed(window)        # (a key to another window: see ``press``)


@pytest.mark.parametrize("press", ["ctrl+l", "PDF\\"])
def test_the_user_goes_to_another_window_on_the_way_into_pdf(press):
    window = Window()
    panel = its(window)
    panel.folder()
    window.happens[press] = lambda: setattr(window, "front", False)
    assert not panel.go_into(ORDER + r"\PDF", 1.0)
    assert window.at == ORDER and unharmed(window) and window.pressed[-1] == press


def test_a_click_meanwhile_and_it_tries_again():
    window = Window()
    panel = its(window)
    panel.folder()

    def clicks():
        window.focus, window.selected, window.click = "name", False, True

    window.happens["PDF\\"] = clicks
    assert panel.go_into(ORDER + r"\PDF")
    assert window.at == ORDER + r"\PDF" and unharmed(window)
    assert window.pressed.count("ctrl+enter") == 1
    window = Window()
    panel = its(window)
    panel.folder()
    clicks()                                               # before anything was typed: it is asked first where it is now
    assert panel.go_into(ORDER + r"\PDF") and unharmed(window)
    assert window.pressed.count("PDF\\") == window.pressed.count("ctrl+enter") == 1


def test_a_click_in_the_name_box_while_the_folder_is_read():
    """Shift+Tab from there would go into the list, and the first file's name would take the place of the typed one."""
    window = Window()

    def clicks():
        window.focus, window.selected, window.click, window.touched = "name", False, True, True

    window.happens["ctrl+c"] = clicks
    panel = its(window)
    assert panel.folder() == (ORDER, "AKVAREL тест     4 pl")
    assert unharmed(window) and window.focus == "name"
    assert panel.go_into(ORDER + r"\PDF")
    assert window.at == ORDER + r"\PDF" and unharmed(window)


def test_nothing_is_pressed_into_the_question_whether_to_replace_a_file():
    window = Window()
    window.ask()
    panel = its(window)
    assert panel.folder() is None and not panel.new_folder()
    panel.caret_to_start()
    assert set(window.pressed) == {"ctrl+l"} and unharmed(window) and not window.made and window.now < 3
    assert window.clipboard == "было" and window.focus == "question"


@pytest.mark.parametrize("selected", [True, False])
@pytest.mark.parametrize("at", [ORDER, ORDER + r"\PDF"])
def test_a_no_to_that_question_while_a_button_is_at_work(at, selected):
    """The question takes Ctrl+L, Esc closes it, and the keyboard is in the name box, not in the address box: Shift+Tab from
    there went on into the list, and the first file's name took the place of the typed one."""
    window = Window(at=at)
    window.touched, window.selected = True, selected
    window.ask()
    window.happens["ctrl+l"] = lambda: setattr(window, "focus", "name")
    panel = its(window)
    assert panel.folder() == (at, ntpath.basename(at)) and unharmed(window)
    window.clipboard = "имя"                               # the button has copied it by now
    if at == ORDER:
        assert panel.go_into(ORDER + r"\PDF")
    panel.caret_to_start()
    assert window.at == ORDER + r"\PDF" and unharmed(window)
    assert (window.focus, window.caret, window.selected) == ("name", 0, False) and window.clipboard == "имя"


@pytest.mark.parametrize("selected", [True, False])
def test_the_name_of_a_file_picked_in_the_list_is_not_lost(selected):
    """The window goes on telling the old one: when the name box takes «PDF\\», what is left of its text is the name."""
    window = Window(name="другой.pdf")
    window.told, window.selected = "другой.pdf" if selected else NAME, selected
    panel = its(window)
    panel.folder()
    window.happens["ctrl+l"] = lambda: (setattr(window, "focus", "name"), setattr(window, "selected", selected))   # (Enter, Esc)
    assert panel.go_into(ORDER + r"\PDF") and window.pressed.count("PDF\\") == 2
    assert window.at == ORDER + r"\PDF" and unharmed(window, "другой.pdf")


def test_the_address_box_is_not_left_open_after_a_click():
    window = Window()
    window.click = True                                    # on the button itself
    panel = its(window)
    panel.folder()
    assert window.pressed == ["ctrl+l", "ctrl+c", "shift+tab"] and window.focus == "name"
    window = Window()                                      # in the list, before the path was copied

    def clicks():
        window.focus, window.click, window.selected = "list", True, False

    window.happens["ctrl+l"] = clicks
    panel = its(window)
    assert panel.folder() == (ORDER, "AKVAREL тест     4 pl")
    assert window.pressed == ["ctrl+l", "ctrl+l", "ctrl+c", "shift+tab"] and window.focus == "name" and unharmed(window)


def test_a_click_while_the_keys_of_the_hotkey_are_let_go():
    """On «Сохранить», say: its question may come only when the disk has answered."""
    window = Window()

    def let_go(seconds):
        window.click = window.touched = True
        return True

    window.let_go = let_go
    panel = its(window)
    assert panel.folder() == (ORDER, "AKVAREL тест     4 pl")
    assert "shift+tab" not in window.pressed and unharmed(window)
    window.let_go = lambda seconds: True
    assert panel.go_into(ORDER + r"\PDF") and window.pressed.count("PDF\\") == 1
    panel.caret_to_start()
    assert window.focus == "name" and window.at == ORDER + r"\PDF" and unharmed(window)


@pytest.mark.parametrize("press", ["ctrl+l", "PDF\\"])
def test_the_question_comes_up_on_the_way_into_pdf(press):
    window = Window()
    panel = its(window)
    panel.folder()
    window.happens[press] = window.ask                     # the user has pressed Enter, say
    assert not panel.go_into(ORDER + r"\PDF", 1.5)
    assert unharmed(window) and window.at == ORDER and "ctrl+enter" not in window.pressed


def test_a_busy_window_is_waited_for():
    window = Window()
    window.focus, window.late = "list", 0.4
    assert its(window).folder() == (ORDER, "AKVAREL тест     4 pl")
    assert window.pressed == ["ctrl+l", "ctrl+c", "shift+tab"] and unharmed(window)


@pytest.mark.parametrize("looks", [0.5, 1.9, 2.5, 4.5])
def test_a_folder_it_looks_for_on_a_slow_disk_is_waited_for(looks):
    """One more Enter calls the look off, and begins another one as long: up to 0.9.20 "PDF" was never opened then."""
    window = Window()
    window.looks = looks
    panel = its(window)
    assert panel.folder() and panel.go_into(ORDER + r"\PDF") and panel.caret_to_start()
    assert window.at == ORDER + r"\PDF" and unharmed(window) and window.now < looks + 0.6
    assert window.pressed.count("ctrl+enter") == 1 and (window.focus, window.caret) == ("name", 0)


def test_the_user_goes_elsewhere_while_it_looks():
    def goes_up():
        window.at, window.focus = ntpath.dirname(ORDER), "list"

    window = Window(folders=(ORDER, ORDER + r"\PDF", ntpath.dirname(ORDER)))
    window.looks = 4.5
    panel = its(window)
    assert panel.folder()
    window.happens["ctrl+enter"] = lambda: window._after(1, goes_up)
    assert not panel.go_into(ORDER + r"\PDF") and window.now < 2
    window.sleep(10)
    assert window.at == ntpath.dirname(ORDER) and unharmed(window) and window.pressed.count("ctrl+enter") == 1


@pytest.mark.parametrize("what", ["a click has closed the box", "not heard", "heard later"])
def test_enter_that_did_nothing_is_pressed_again(what):
    window = Window()
    panel, enter = its(window), window._ctrl_enter

    def first():
        window._ctrl_enter = enter
        if what == "heard later":
            window._after(1.5, enter)
        elif what != "not heard":
            window.focus, window.click = "list", True

    assert panel.folder()
    window._ctrl_enter = first
    assert panel.go_into(ORDER + r"\PDF") and window.now < 3.5
    assert window.at == ORDER + r"\PDF" and unharmed(window)
    assert window.pressed.count("ctrl+enter") == (1 if what == "heard later" else 2)


def test_what_the_name_box_took_is_taken_out_of_it_and_nothing_is_saved():
    window = Window()
    panel = its(window)
    panel.folder()
    window.deaf = 1                                        # it did not hear Ctrl+L: the name box has the keyboard
    assert panel.go_into(ORDER + r"\PDF")
    assert window.at == ORDER + r"\PDF" and unharmed(window)
    assert window.pressed.count("ctrl+enter") == 1


@pytest.mark.parametrize("told", [0, 1])
def test_enter_is_not_pressed_without_knowing_where_the_text_went(told):
    """The window does not say what is in the name box (before the typing, after it): the text may be there."""
    window = Window()
    panel = its(window)
    panel.folder()
    window.deaf, names = 1, [NAME] * told
    window.file_name = lambda: names.pop() if names else None
    assert not panel.go_into(ORDER + r"\PDF", 0.3)
    assert window.at == ORDER and not window.saved and "ctrl+enter" not in window.pressed
    window = Window()
    panel = its(window)
    panel.folder()
    window.deaf, window.mute = 1, 2 - told                 # … and then it does
    assert panel.go_into(ORDER + r"\PDF") and window.at == ORDER + r"\PDF" and unharmed(window)


def test_it_does_not_come_back_from_a_folder_the_user_has_opened():
    window = Window(folders=[ORDER, ORDER + r"\PDF", r"D:\другая"])
    panel = its(window)
    panel.folder()
    window.at = r"D:\другая"
    assert not panel.go_into(ORDER + r"\PDF")
    assert window.at == r"D:\другая" and unharmed(window) and window.now < 2


def test_a_tab_with_a_name_of_its_own():
    window = Window()
    window.called = "мои заказы"
    panel = its(window)
    assert panel.folder() == (ORDER, "AKVAREL тест     4 pl")
    window.clipboard = "PANCH_AKVAREL тест     4 pl"
    assert panel.go_into(ORDER + r"\PDF", 6)
    assert window.at == ORDER + r"\PDF" and window.pressed.count("ctrl+enter") == 1
    assert window.clipboard == "PANCH_AKVAREL тест     4 pl"


def test_a_folder_that_does_not_open_is_not_waited_for_for_ever():
    window = Window(folders=[ORDER])
    panel = its(window)
    panel.folder()
    assert not panel.go_into(ORDER + r"\PDF")
    assert window.at == ORDER and unharmed(window) and window.now < 10


def test_home_is_never_pressed_in_the_list():
    """There it selects the first file, and the file's name takes the place of the typed one."""
    window = Window()
    window.touched, window.focus = True, "list"
    window.click_name_box = lambda: None                   # (the click went by)
    its(window).caret_to_start()
    assert unharmed(window) and not window.pressed
    del window.click_name_box
    its(window).caret_to_start()
    assert unharmed(window) and window.focus == "name" and window.caret == 0


def test_a_new_folder_is_made_from_the_list_alone():
    window = Window()
    window.clipboard = kept = object()                     # a picture the user has copied
    window.touched = True                                  # … and came here with the mouse
    assert its(window).new_folder()
    assert window.made == [ORDER + r"\Новая папка"] and window.clipboard is kept and unharmed(window)
    window = Window()
    window.deaf = 1                                        # it did not hear Ctrl+L: the name box has the keyboard
    assert not its(window).new_folder()
    assert not window.made and unharmed(window) and window.pressed == ["ctrl+l"] and window.now < 3


def test_the_tip_presses_nothing():
    window = Window()
    assert its(window).name_there() == "AKVAREL тест     4 pl"
    window.at = ORDER + r"\PDF"
    assert its(window).name_there() == "«папка»"
    assert not window.pressed


def seen(title="Сохранить как — chrome", asks="Имя файла:", button="Сохранить", window=(147, 91, 878, 636), counts=True):
    return Seen(title, asks, button, NAME, window, (229, 526, 844, 560), (625, 571, 729, 607), counts)


@pytest.mark.parametrize("title, asks, button, saves", [
    ("Сохранить как — chrome", "Имя файла:", "Сохранить", True),
    ("Сохранить как", "Имя файла:", "Сохранить", True),           # (it does not know the program)
    ("Экспорт — Photoshop", "Имя файла:", "Сохранить", True),
    ("Куда положить макет? — acrobat", "Имя файла:", "Сохранить", True),
    ("Зберегти як — chrome", "Ім’я файлу:", "Зберегти", True),
    ("Save as — chrome", "File name:", "Save", True),
    ("Открыть — ExportTool", "Имя файла:", "Открыть", False),     # the program's own name says nothing
    ("Открыть — chrome", "Имя файла:", "Открыть", False),
    ("Выбор папки — chrome", "Папка:", "Выбрать", False),
    ("Сохранить как — chrome", "Папка:", "Сохранить", False),     # «save all pictures of the page into…»
    ("Save to folder — chrome", "Folder:", "Save", False),
])
def test_only_a_window_that_saves_a_file_gets_the_panel(title, asks, button, saves):
    assert seen(title, asks, button).saves is saves


def place(window, moved=None, size=(412, 24), counts=True):
    """Where the panel of that size stands; the window tells of its parts when it is at ``window``, and is ``moved`` then."""
    g = seen(window=window, counts=counts).geometry(moved or window, 1.0)
    return savebar.place_bar(g.dialog, g.row, g.after_x, size, "inside", g.scale, reserve=g.reserve, at_right=g.at_right)


def test_the_panel_stands_over_the_name_box_right_of_the_number_of_files():
    # the window as it opens on a screen of 1920×1080 (tools/windows_rustyfiles_save_check.py): «2 элемента» at y 718…749
    it = Seen("Сохранить как — powershell", "Имя файла:", "Сохранить", NAME, (403, 166, 1517, 873), (485, 763, 1483, 797),
              (1264, 808, 1368, 844))
    assert it.geometry(it.window, 1.0).row == (485, 717, 1483, 749)
    twice = Seen(it.title, it.asks, it.button, NAME, *(tuple(2 * at for at in part) for part in (it.window, it.name_box, it.save)))
    assert twice.geometry(twice.window, 2.0).row == (970, 1434, 2966, 1498)
    # it keeps to the right end; in a small window the number needs its room, and the panel is over the window
    window = (147, 91, 878, 636)
    assert place(window, (0, 0, 1500, 900)) == (1500 - (878 - 844) - 412, 900 - (636 - 526) - 14 - 32 + 4, "inside")
    assert place(window) == (155, 63, "above")
    assert place(window, (0, 0, 828, 900))[2] == "inside" and place(window, (0, 0, 827, 900))[2] == "above"


def test_with_the_number_of_files_switched_off_the_panel_is_in_the_lowest_row_if_there_is_room():
    window, size = (147, 91, 878, 636), (412, 28)
    assert place(window, counts=False, size=size) == (155, 59, "above")            # 731 wide: 12 are free
    # the same window made wider and moved: its parts are asked for anew, or go with its corners until then
    x, y, where = place(window, (0, 0, 1500, 900), size, counts=False)
    assert where == "inside" and (x, y) == (82 + 384, 835 + 4)
    right = 1500 - (878 - 625)
    assert x + size[0] <= right - 12
    least = 1500 - (right - 12 - x - size[0])
    assert place(window, (0, 0, least, 900), size, counts=False)[2] == "inside"
    assert place(window, (0, 0, least - 1, 900), size, counts=False)[2] == "above"
