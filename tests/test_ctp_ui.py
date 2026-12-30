"""F9 / Shift+F9 as the keyboard hook calls them (switcher/ctp_ui.py), with no window on screen.

Explorer, the share and the CRM are the fakes of test_ctp_enter; what would go on screen (the tip, a
window, the clipboard) is recorded instead.
"""

import datetime
import types

import pytest

pytest.importorskip("customtkinter")

from test_ctp import DAY, DAY_PATH
from test_ctp_enter import FOLDER, NUMBERED, World

from switcher import rustyfiles
from switcher.ctp_enter import Choice
from switcher.ctp_ui import CrmKeys


class Form:
    """The CRM's form of test_ctp_enter, plus the settings' «Проверить вход»."""

    def __init__(self, form):
        self.form, self.checks = form, 0

    def check(self, reader):
        self.checks += 1
        return "Вход есть"

    def __getattr__(self, name):
        return getattr(self.form, name)


class Screen:
    """The keys of one PC: an Explorer window with ``selected`` in it, and what was shown."""

    def __init__(self, world: World, selected=FOLDER):
        self.w = world
        self.select(selected)
        self.tips, self.windows, self.copied, self.saved = [], [], [], 0
        ui = types.SimpleNamespace(call=lambda fn: fn())
        app = types.SimpleNamespace(config=types.SimpleNamespace(ctp_crm=world.settings), profile=None,
                                    backend=types.SimpleNamespace(explorer_keys={}))
        keys = self.keys = CrmKeys(app, ui, platform=self)
        keys.apply()
        keys.reader, keys.crm, keys._journal = world.reader, Form(world.form), world.journal
        keys.show_tip = self.tips.append
        keys.show_window = lambda text, title="", error=False, actions=(): self.windows.append((text, error, actions))
        keys._copy = self.copied.append
        keys._save_settings = lambda: setattr(self, "saved", self.saved + 1)
        keys.in_background = lambda work: work()

    def select(self, folder):
        self._selected = [f"{DAY_PATH}\\{folder}"]

    # -- the platform ----------------------------------------------------------------------------------

    def selected(self, hwnd):
        return self._selected

    def is_folder(self, path):
        return True

    def network_path(self, path):
        return path

    def disk(self):
        return self.w.disk

    def files(self):
        return self.w.files

    def make_dir(self, path):
        self.w.make_dir(path)

    renamed = changed = None

    def counter(self, settings):
        return self.w.counter

    def today(self):
        return DAY

    # -- pressing --------------------------------------------------------------------------------------

    def press(self, action="enter"):
        self.keys.press(action, 1)


def test_f9_enters_and_shows_the_tip():
    w = World()
    s = Screen(w)
    s.press()
    assert s.windows == [] and s.tips[0] == "Вношу…"
    assert s.tips[-1].startswith("id_63215 · внесено: ACME LLC") and s.tips[-1].endswith("→ ГОТОВ")
    assert NUMBERED in w.day["ГОТОВ"] and s.keys.crm.checks == 1
    assert s.copied == [] and s.saved == 0
    s.press()                                        # the folder is gone from the root of the day
    assert s.windows[-1][1] and s.keys.crm.checks == 1          # checked once a day


def test_shift_f9_changes_nothing():
    w = World()
    s = Screen(w)
    s.press("show")
    text, error, _ = s.windows[0]
    assert not error and "ACME LLC" in text and w.form.posts == [] and FOLDER in w.day


def test_shift_f9_says_first_that_f9_is_off():
    # an operator saw what F9 would do, pressed F9 and nothing happened: «Вносить по клавише» was off
    w = World()
    s = Screen(w)
    s.press("show")
    assert s.windows[0][0].startswith("F9 сейчас выключена") and "«Вносить по клавише»" in s.windows[0][0]
    w = World(enabled=True)
    s = Screen(w)
    s.press("show")
    assert "выключена" not in s.windows[0][0] and s.windows[0][0].startswith("Папка:")


def test_f9_in_rustyfiles_shows_the_switch_that_lets_it_see():
    # RustyFiles tells other programs what is selected only when the user allows it, and this is off at first
    program, opened = r"C:\Users\op\AppData\Local\rustyfiles\current\rustyfiles.exe", []

    def off(hwnd):
        raise rustyfiles.SwitchedOff(program)

    w = World()
    s = Screen(w)
    s.selected, s.show_the_switch = off, opened.append
    s.press()
    text, error, actions = s.windows[0]
    assert error and "Настройки → Система → Инструменты → «Разрешить скриптам получать список открытых папок»" in text
    assert [label for label, _ in actions] == ["Показать переключатель"] and opened == []
    actions[0][1]()
    assert opened == [program] and w.form.posts == [] and FOLDER in w.day


def test_f9_never_enters_without_reading_the_crm():
    s = Screen(World())
    s.keys.reader = None
    s.press()
    assert "Чтение CRM" in s.windows[0][0] and s.w.form.posts == [] and s.w.counter.written == []


def test_entered_but_not_moved_offers_the_move():
    w = World(folder=NUMBERED, pdfs=["1030-790_4_acme panch_box one (id_63215_01).pdf",
                                     "1030-790_4_acme panch_box two (id_63215_02).pdf"])
    w.day["ГОТОВ"] = {NUMBERED: {}}
    s = Screen(w, NUMBERED)
    s.press()
    text, error, actions = s.windows[-1]
    assert error and "Внесена, но не перенесена" in text and [label for label, _ in actions] == ["Перенести в ГОТОВ"]
    s.press()                                        # once more: only the move is offered
    text, _error, actions = s.windows[-1]
    assert "Уже внесена" in text and len(w.form.posts) == 2
    del w.day["ГОТОВ"][NUMBERED]
    actions[0][1]()
    assert NUMBERED in w.day["ГОТОВ"] and s.tips[-1] == "Перенесена в «ГОТОВ»."


def changed_in_done():
    """An order F9 entered and moved into ГОТОВ, and then one of its two PDFs was taken out: 8 → 4 plates."""
    w = World()
    w.press()
    order = w.day["ГОТОВ"].pop(NUMBERED)
    del order["PDF"]["1030-790_4_acme panch_box two (id_63215_02).pdf"]
    now = NUMBERED.replace("8 pl", "4 pl")
    w.day["ГОТОВ"][now] = order
    w.settings.copy_names = True
    return w, Screen(w, f"ГОТОВ\\{now}")


def test_f9_in_done_compares_and_says_so_with_a_tip():
    w = World()
    w.press()
    s = Screen(w, f"ГОТОВ\\{NUMBERED}")
    s.press()
    assert s.tips == ["Сверяю с CRM…", "id_63215 · в CRM то же самое: ACME LLC · 1030 x 790 · 8 шт + обжиг. Не вношу"]
    assert s.windows == [] and len(w.form.posts) == 2


def test_a_changed_order_is_put_right_by_the_windows_button():
    w, s = changed_in_done()
    s.press("show")
    assert "Нажмите F9 на этой папке" in s.windows[-1][0] and s.windows[-1][0].startswith("F9 сейчас выключена")
    s.press()
    text, error, actions = s.windows[-1]
    assert not error and "пластины: в CRM 8 шт, в папке 4 шт" in text
    assert [label for label, _ in actions] == ["Исправить в CRM"] and w.form.changes == []
    actions[0][1]()
    assert w.form.changes == [(5, 4), (4, 4)] and len(w.form.posts) == 2             # the same rows, none added
    assert s.tips[-1].startswith("id_63215 · исправлено в CRM: ACME LLC · 1030 x 790 · 4 шт (было 8) + обжиг")
    assert s.copied == ["1030-790_4_acme panch_box one (id_63215_01).pdf"]
    assert s.keys._busy.acquire(blocking=False)      # the key works again


def test_a_changed_order_in_the_root_of_the_day_offers_the_move_too():
    w, _ = changed_in_done()
    (name, order), = w.day["ГОТОВ"].items()
    del w.day["ГОТОВ"][name]
    w.day[name] = order
    s = Screen(w, name)
    s.press()
    _text, _error, actions = s.windows[-1]
    assert [label for label, _ in actions] == ["Исправить в CRM", "Перенести в ГОТОВ"]
    actions[1][1]()                                  # the CRM is right, the operator says: only the move is left
    assert name in w.day["ГОТОВ"] and s.tips[-1] == "Перенесена в «ГОТОВ»." and len(w.form.posts) == 2


def test_the_operators_answer_is_remembered_and_names_copied():
    w = World(history=0, copy_names=True)
    w.db.company("NEW CLIENT LLC")
    s = Screen(w)
    s.keys.ask = lambda plan, companies: Choice("NEW CLIENT LLC", "Н")
    s.press()
    assert s.tips[-1].startswith("id_63215 · внесено: NEW CLIENT LLC") and s.saved == 1
    assert w.settings.clients == {"acme panch": "NEW CLIENT LLC"}
    assert s.copied == [("1030-790_4_acme panch_box one (id_63215_01).pdf\r\n       +       "
                         "1030-790_4_acme panch_box two (id_63215_02).pdf")]


def test_the_payments_table_takes_only_n_or_p():
    from switcher.ctp_settings import parse_payments

    assert parse_payments("acme panch = п\nbeta = H\n\ngamma = Н", "t") == {"acme panch": "П", "beta": "Н", "gamma": "Н"}
    with pytest.raises(ValueError, match="нужно Н или П"):
        parse_payments("acme panch = нал", "t")

def test_the_fuse_switches_f9_off_and_says_why():
    w = World(enabled=True)
    w.clock = datetime.datetime.now()                     # the press itself counts by the real clock
    w.sent_before(20)
    s = Screen(w)
    s.keys.app.backend.explorer_keys = {(0, 0x78): "enter"}
    s.press()
    text, error, _ = s.windows[-1]
    assert error and text.startswith("Предохранитель:") and "F9 выключена" in text
    assert not w.settings.enabled and s.saved == 1 and w.form.posts == []
    assert "enter" not in s.keys.app.backend.explorer_keys.values()          # F9 is an ordinary key again

def test_fuse_limits_out_of_bounds_are_not_saved():
    from switcher.ctp_enter import DAY_LIMITS, MINUTE_LIMITS
    from switcher.ctp_settings import parse_limit

    assert (MINUTE_LIMITS, DAY_LIMITS) == ((2, 100), (2, 5000))      # 2: a press with burning
    assert parse_limit(" 30 ", "t", MINUTE_LIMITS) == 30 and parse_limit("5000", "t", DAY_LIMITS) == 5000
    assert parse_limit("2", "t", MINUTE_LIMITS) == 2
    for wrong in ("0", "1", "101", "-5", "20.5", "много", ""):
        with pytest.raises(ValueError, match="можно от 2 до 100"):
            parse_limit(wrong, "t", MINUTE_LIMITS)
    with pytest.raises(ValueError, match="можно от 2 до 5000"):
        parse_limit("5001", "t", DAY_LIMITS)