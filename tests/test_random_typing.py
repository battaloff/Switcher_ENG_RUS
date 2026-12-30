"""Random typing with every feature on must never raise: an exception there means a key goes unanswered."""

import random

from switcher.config import Config
from switcher.layouts import EN, RU, text_lang
from test_controller import FakeAI

KEYS = list("qwertyuiop[]asdfghjkl;'zxcvbnm,./`1234567890-=") + ["SPACE"] * 8 + ["BS"] * 3 + ["ENTER", "SHIFT2",
       "QUOTE", "AT", "DOUBLE", "SEL", "SWITCH", "UPPER"]


def test_fuzz(make_screen):
    rng = random.Random(1)
    for uz in (False, True):
        for round_ in range(150):
            config = Config()
            config.writes_uzbek = uz
            s = make_screen(config, layout=rng.choice([EN, RU]), ai=FakeAI("x") if round_ % 3 == 0 else None)
            for _ in range(rng.randint(5, 80)):
                k = rng.choice(KEYS)
                if k == "SPACE":
                    s.keys(" ")
                elif k == "BS":
                    s.keys("\b")
                elif k == "ENTER":
                    s.keys("\n")
                elif k == "QUOTE":
                    s.keys('"')
                elif k == "AT":
                    s.keys("@")
                elif k == "DOUBLE":
                    s.double_shift()
                elif k == "SEL":
                    s.selection = s.text[-rng.randint(1, 20):] if s.text else ""
                    s.controller.convert_selection()
                elif k == "SWITCH":
                    s.switch_layout(RU if s.layout == EN else EN)
                elif k == "UPPER":
                    s.keys(rng.choice("QWERTYASDFG"))
                elif k == "SHIFT2":
                    s.keys(rng.choice("!@#$%^&*()"))
                else:
                    s.keys(k)


def test_a_correction_never_goes_where_the_word_was_not_typed(make_screen):
    """Fields of one line, names of files, a web form, a list of files: Tab and Enter take the keyboard from one to another.

    What the next one holds stays as it is until the user types there, whatever word was left and whatever is pressed."""
    words = ["yt", "lf", "ghbdtn", "ntrcn", "teh", "e vtyz", "YF", "01", "превет", "руддщ", "спсибо", "ЗДравствуйте", "не"]
    rng = random.Random(3)
    for _ in range(300):
        config = Config(convert_on_enter=rng.random() < 0.3, snippets_only_in_save_dialogs=False,
                        snippets={"015": "015-510-400_4_", "01": "01-ТЕСТ"})
        s = make_screen(config, layout=rng.choice([EN, RU]), app=rng.choice(["explorer", "coreldrw", "chrome"]))
        s.leaves_on_tab = s.app != "chrome"
        for _ in range(rng.randint(2, 12)):
            word = rng.choice(words)
            s.write(word, RU if text_lang(word) == RU else EN)
            if rng.random() < 0.3:
                s.space()
                continue
            s.text = there = rng.choice(["", "150", "Договор"])
            s.files = ["Договор", "Привет", "Zebra"] if rng.random() < 0.3 else None
            s._event("press", rng.choice(["tab", "enter"]) if s.leaves_on_tab else "tab")
            for _ in range(rng.randint(0, 2)):
                s.double_shift()
            assert (s.text, s.went_back) == (there, 0), (word, s.app)
            if s.files is not None:
                s.keys(rng.choice(["g", "ghbd", "zeb", "yt "]))
                s.wait(rng.choice([0, 2]))
                s.files = None
                s.click()
