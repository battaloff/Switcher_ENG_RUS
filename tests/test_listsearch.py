"""A name typed into a list of files (switcher/listsearch.py and the controller): nothing is erased, the name is found."""

import pytest

from switcher.layouts import EN, RU
from switcher.listsearch import meant

DAY = ["AKVAREL     4 pl", "Box tashkent     13 pl", "ГОТОВ", "Привет дом     2 pl", "Привет мир     4 pl"]


@pytest.fixture
def explorer(make_screen):
    s = make_screen(layout=EN, app="explorer")
    s.files = list(DAY)
    return s


def on(s):
    return s.files[s.on] if s.on >= 0 else None


# -- which name was meant ------------------------------------------------------------------


def test_the_names_in_the_list_tell_the_layout():
    assert meant(DAY, "ghb", "при") == 3
    assert meant(DAY, "флм", "akv") == 0                    # no word of any dictionary
    assert meant(DAY, "akv", "флм") is None                 # Explorer finds it by itself
    assert meant(DAY, "zzz", "яяя") is None                 # nobody has such a name
    assert meant([*DAY, "ghb 745"], "ghb", "при") is None   # what was typed is there
    assert meant([], "ghb", "при") is None


def test_more_letters_stay_on_a_name_that_still_fits():
    assert meant(DAY, "ghb", "при", current=4) == 4 and meant(DAY, "ghb", "при", current=0) == 3
    assert meant(DAY, "ghbdtn v", "привет м", current=3) == 4


def test_one_letter_goes_from_name_to_name():
    assert meant(DAY, "g", "п", current=-1) == 3 and meant(DAY, "g", "п", current=3) == 4
    assert meant(DAY, "gg", "пп", current=4) == 3 and meant(DAY, "ggg", "ппп", current=3) == 4
    assert meant([*DAY, "Ghost"], "gg", "пп") is None       # pressed twice there is a name with G: Explorer goes to it
    assert meant([*DAY, "ППП"], "ggg", "ппп") == 5


# -- typing into Explorer's list -------------------------------------------------------------


def test_explorer_never_goes_back(explorer):
    # 0.9.11: four times Backspace and «прив», and the window was two folders back
    explorer.keys("ghbdtn")
    assert explorer.went_back == 0
    assert on(explorer) == "Привет дом     2 pl" and explorer.layout == RU


def test_a_name_is_found_in_either_layout(explorer):
    explorer.layout = RU
    explorer.keys("akv")
    assert on(explorer) == "AKVAREL     4 pl" and explorer.layout == EN
    explorer.wait(2)
    explorer.keys("box")
    assert on(explorer) == "Box tashkent     13 pl" and explorer.layout == EN
    assert explorer.went_back == 0


def test_a_name_with_a_space_in_it(explorer):
    explorer.keys("ghbdtn vbh")
    assert on(explorer) == "Привет мир     4 pl" and explorer.went_back == 0


def test_what_explorer_finds_itself_is_left_to_it(explorer):
    explorer.files.append("ghb 745")
    explorer.keys("ghb")
    assert on(explorer) == "ghb 745" and explorer.layout == EN


def test_no_such_name_changes_nothing(explorer):
    explorer.on = 1
    explorer.keys("yjdsq")                                   # «новый»: the word is Russian, but there is no such folder
    explorer.wait(3)
    assert (explorer.on, explorer.layout, explorer.went_back) == (1, EN, 0)


def test_one_letter_is_not_a_reason_to_switch(explorer):
    explorer.keys("g")
    assert on(explorer) == "Привет дом     2 pl" and explorer.layout == EN
    explorer.keys("g")
    assert on(explorer) == "Привет мир     4 pl" and explorer.layout == EN


def test_a_pause_begins_another_name(explorer):
    explorer.keys("gh")
    explorer.wait(2)
    explorer.layout = EN
    explorer.keys("uj")
    assert on(explorer) == "ГОТОВ" and explorer.went_back == 0


def test_the_rename_box_is_a_text_again(explorer):
    explorer.keys("ghb")
    explorer.layout, explorer.files = EN, None
    explorer._event("press", "f2")
    explorer.keys("ghbdtn ")
    assert explorer.text == "привет " and explorer.went_back == 0


def test_letters_that_go_on_into_a_search_box_make_one_word(explorer):
    # a program can move the first letter from its list into its search box
    explorer.keys("g")
    explorer.files, explorer.text = None, "g"
    explorer.keys("hbdtn ")
    assert explorer.text == "привет "


def test_nothing_is_learned_from_a_list(explorer):
    explorer.keys("ghbdtn\n")
    explorer.keys("yjdsq ")
    explorer.keys("yjdsq\n")
    assert explorer.controller.history == [] and explorer.controller.cur is None


def test_switcher_on_pause_does_nothing_there(explorer):
    explorer.controller.enabled = False
    explorer.keys("ghbdtn")
    assert (explorer.on, explorer.layout, explorer.went_back) == (-1, EN, 0)


def test_the_hotkey_changes_only_the_layout_there(explorer):
    explorer.keys("yjdsq")
    explorer.double_shift()
    assert explorer.layout == RU and explorer.went_back == 0


def test_the_hotkey_after_going_from_the_file_name_to_the_list(make_screen):
    # a word typed into the file name box, Tab, and the hotkey: Backspace would go to the list
    s = make_screen(layout=EN, app="coreldrw")
    s.keys("zebra")
    s._event("press", "tab")
    s.files = list(DAY)
    s.double_shift()
    assert s.went_back == 0 and s.text == "zebra" and s.layout == RU
    assert s.controller.learner.profile.get_rule("layout", "zebra") is None      # nobody converted that word


def test_a_word_is_not_corrected_once_a_list_has_the_keyboard(make_screen):
    # Tab out of a text that does not tell it has one line (a program that draws its window itself)
    s = make_screen(layout=RU, app="coreldrw")
    s.write("превет", RU)
    s.files = list(DAY)
    s._event("press", "tab")
    assert s.went_back == 0 and s.text == "превет"


@pytest.mark.parametrize("word, layout", [("yt", EN), ("превет", RU), ("руддщ", RU)])
def test_the_name_of_the_next_file_is_not_touched(make_screen, word, layout):
    # F2, a name, Tab: Explorer takes the name and opens the next file's.  The correction of the last word went there
    s = make_screen(layout=layout, app="explorer")
    s.leaves_on_tab = True
    s.write(word, layout)
    given, s.text = s.text, "Договор"                        # the next file's name, selected
    s._event("press", "tab")
    assert s.text == "Договор" and given in (word, "hello")
    s.text = ""
    s.write("руддщ ", RU) if s.layout == RU else s.keys("ghbdtn ")
    assert s.text in ("hello ", "привет ")                   # and the words before it stay out of it
    assert s.controller.history[0].delim == " " and len(s.controller.history) == 1


@pytest.mark.parametrize("app", ["chrome", "msedge", "browser", "EXCEL"])
def test_the_next_field_of_a_form_and_the_next_cell_are_not_touched(make_screen, app):
    s = make_screen(layout=EN, app=app)
    s.write("yt", EN)
    s.text = "150"                                           # the next field, its text selected
    s._event("press", "tab")
    assert s.text == "150"


def test_a_tab_typed_into_a_text_stays_in_it(make_screen):
    s = make_screen(layout=RU, app="notepad")
    s.write("превет", RU)
    s.text += "\t"
    s._event("press", "tab")
    assert s.text == "привет\t"


# -- programs that can't be put on a name from outside, or do not show their names ---------------


def test_rustyfiles_gets_the_name_once_it_has_forgotten_the_first_letters(explorer):
    explorer.puts_on = False
    explorer.keys("ghbdtn")
    assert explorer.layout == RU and explorer.on == -1
    explorer.wait(1.2)
    assert on(explorer) == "Привет дом     2 pl" and explorer.went_back == 0


def test_one_letter_is_not_typed_again(explorer):
    explorer.puts_on = False
    explorer.keys("g")                                       # the key again would give the same letter
    explorer.wait(3)
    assert (explorer.on, explorer.layout) == (-1, EN)


def test_it_is_not_typed_again_after_another_key_or_a_click(explorer):
    for then in (explorer.click, explorer.enter, lambda: explorer._event("press", "down"), lambda: explorer.backspace_key()):
        explorer.puts_on, explorer.on, explorer.layout, explorer.went_back = False, 0, EN, 0
        explorer.keys("ghbdtn")
        then()
        explorer.wait(3)
        assert explorer.on == 0
        explorer.click()


def test_it_is_not_typed_into_a_text(explorer):
    explorer.puts_on = False
    explorer.keys("ghbdtn")
    explorer.files = None                                    # a rename box opened by itself
    explorer.wait(3)
    assert explorer.text == ""


def test_a_list_whose_names_are_not_known(explorer):
    explorer.reads_names = False
    explorer.keys("ghbdtn")
    assert explorer.layout == RU and explorer.went_back == 0
    explorer.wait(1.2)
    assert on(explorer) == "Привет дом     2 pl"
    explorer.wait(1.2)
    explorer.write("готов", RU)                              # typed as meant
    assert on(explorer) == "ГОТОВ" and explorer.layout == RU


# -- keys the program has not got to yet ----------------------------------------------------------


def test_keys_pressed_just_before_are_not_overtaken(explorer):
    # Explorer hangs for a moment; Delete is waiting, and the list moved from outside would lose another folder
    for command in ("delete", "f2", "enter", "down", "f5"):
        explorer.on, explorer.layout = 0, EN
        explorer._event("press", command)
        explorer.keys("ghb")
        assert explorer.on == 0, command
        explorer.wait(1.2)                                   # typed again: in its turn, after those keys
        assert on(explorer) == "Привет дом     2 pl", command
        explorer.wait(1)
    explorer.on, explorer.layout = 0, EN
    explorer.wait(1)
    explorer.keys("ghb")
    assert on(explorer) == "Привет дом     2 pl"             # long ago: at once


def test_a_click_is_over_sooner(explorer):
    explorer.click()
    explorer.keys("ghb")
    assert explorer.on == -1
    explorer.click()
    explorer.wait(1)
    explorer.layout = EN
    explorer.keys("ghb")
    assert on(explorer) == "Привет дом     2 pl"


# -- the answer comes later than the next key ----------------------------------------------------


def test_a_late_answer_does_not_move_the_list(explorer):
    waiting = []
    explorer.controller._run_async = lambda work, done: waiting.append((work, done))
    explorer.keys("ghb")
    assert len(waiting) == 1                                 # one question at a time
    explorer.click()
    work, done = waiting.pop()
    done(work())
    assert explorer.on == -1 and explorer.layout == EN and not waiting


def test_letters_typed_while_it_was_looking_are_looked_for_too(explorer):
    waiting = []
    explorer.controller._run_async = lambda work, done: waiting.append((work, done))
    explorer.keys("ghbdtn vbh")
    while waiting:
        work, done = waiting.pop()
        done(work())
    assert on(explorer) == "Привет мир     4 pl" and explorer.layout == RU


def test_a_search_that_hangs_does_not_stop_the_next_one(explorer):
    # Explorer opened the folder and does not answer about the list that was there before
    waiting, run_async = [], explorer.controller._run_async
    explorer.controller._run_async = lambda work, done: waiting.append((work, done))
    explorer.keys("ghb\n")
    explorer.controller._run_async = run_async
    explorer.wait(3)
    explorer.keys("ghb")
    assert on(explorer) == "Привет дом     2 pl" and explorer.layout == RU
    explorer.click()
    explorer.on = 0
    work, done = waiting.pop()
    done(work())                                             # it does answer, at last
    assert explorer.on == 0 and explorer.controller._looking is None


def test_a_failed_search_does_not_stop_the_next_one(explorer):
    def broken(typed, meant, still):
        raise OSError("Explorer does not answer")

    find, explorer.controller.backend.find_in_list = explorer.find_in_list, broken
    explorer.keys("ghb")
    explorer.controller.backend.find_in_list = find
    explorer.wait(2)
    explorer.keys("ghb")
    assert on(explorer) == "Привет дом     2 pl"
