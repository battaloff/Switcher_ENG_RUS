"""F9 / Shift+F9 as the keyboard hook calls them (switcher/ctp_ui.py), with no window on screen.

Explorer, the share and the CRM are the fakes of test_ctp_enter; what would go on screen (the tip, a
window, the clipboard) is recorded instead.
"""

import datetime
import re
import sqlite3
import threading
import time
import types

import pytest

pytest.importorskip("customtkinter")

from test_ctp import DAY, DAY_PATH
from test_ctp_enter import FOLDER, NUMBERED, World

from switcher import ctp_enter, ctp_run, ctp_ui, rustyfiles
from switcher.ctp_crm import CrmFailed
from switcher.ctp_enter import Choice, Journal, entry_details
from switcher.ctp_ui import CrmKeys, Tip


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
        keys.show_work = lambda text: text and self.tips.append(text)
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
    assert s.keys.line.first(s.keys.line.join())     # the key works again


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
    w = World(enabled=True, sends_a_day=20)
    w.clock = datetime.datetime.now()                     # the press itself counts by the real clock
    w.sent_before(20, ago=datetime.timedelta())
    s = Screen(w)
    s.keys.app.backend.explorer_keys = {(0, 0x78): "enter"}
    s.press()
    text, error, _ = s.windows[-1]
    assert error and text.startswith("Предохранитель:") and "F9 выключена" in text
    assert not w.settings.enabled and s.saved == 1 and w.form.posts == []
    assert "enter" not in s.keys.app.backend.explorer_keys.values()          # F9 is an ordinary key again

def test_a_press_waits_when_the_minute_has_had_its_rows(monkeypatch):
    why, looks = "за последнюю минуту с этого компьютера уже 20 строк в CRM (можно 20 в минуту)", iter([1, 1, 0])
    monkeypatch.setattr(ctp_ui, "ROOM_SECONDS", 0)
    monkeypatch.setattr(ctp_enter, "_over", lambda *args: (why if next(looks, 0) else "", ""))
    s = Screen(World(enabled=True))
    s.press()
    assert s.tips[:4] == ["Вношу…", f"Жду ({why})…", f"Жду ({why})…", "Вношу…"] and "внесено" in s.tips[-1]
    assert s.windows == [] and s.w.settings.enabled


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


# --- one folder after another ----------------------------------------------------------------------------------

BETA, GAMMA = "BETA     4 pl", "GAMMA"


class Line(Screen):
    """Folders of the same client; every key is pressed on a thread of its own, as the hook does it.  The CRM answers
    the first row only when ``go_on`` is set."""

    def __init__(self, **kw):
        w = World(**kw)
        w.journal = Journal(sqlite3.connect(":memory:", check_same_thread=False))
        w.day[BETA] = {"PDF": {"1030-790_4_acme panch_lid.pdf": None}}
        w.day[GAMMA] = {"PDF": {"1030-790_4_acme panch_pack.pdf": None}}
        super().__init__(w)
        self.go_on, self.at_the_crm, self.threads = threading.Event(), threading.Event(), []
        real = w.form.add_service

        def slow(*args):
            self.at_the_crm.set()
            assert self.go_on.wait(5)
            return real(*args)

        w.form.add_service = slow

    def key(self, folder, action="enter"):
        """The key pressed on the folder, and the operator is on the next one before anything is answered."""
        self.select(folder)
        waiting = len(self.keys.line._turns)
        self.threads.append(thread := threading.Thread(target=self.keys.press, args=(action, 1)))
        thread.start()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not (          # its folder is known: the selection may go on
                len(self.keys.line._turns) <= waiting or self.keys.line._turns[-1].folder or action != "enter"):
            time.sleep(.001)
        time.sleep(.03)

    def end(self):
        self.go_on.set()
        for thread in self.threads:
            thread.join(5)
        assert self.keys.line._turns == []


def test_the_next_folder_waits_for_its_turn():
    # up to 0.9.14 the second press was lost: «Вношу…  подождите»
    s = Line()
    s.key(FOLDER)
    assert s.at_the_crm.wait(5) and s.tips == ["Вношу…"]
    s.key(BETA)
    assert s.tips[-1] == "Вношу «ACME + обжиг 8 pl»…\nСледом: «BETA 4 pl»"
    s.select(GAMMA)                                              # the operator goes on; that folder is not touched
    s.end()
    assert [name for name in s.w.day if name != "ГОТОВ"] == [GAMMA] and s.windows == []
    assert sorted(s.w.day["ГОТОВ"]) == [NUMBERED, "BETA   (id_63216)     4 pl"]
    assert [post[1:3] for post in s.w.form.posts] == [("1", 8), ("2", 8), ("1", 4)]
    done = [tip for tip in s.tips if "внесено" in tip]
    assert [tip[:8] for tip in done] == ["id_63215", "id_63216"]


def test_the_same_folder_pressed_twice_is_entered_once():
    s = Line()
    s.key(FOLDER)
    s.at_the_crm.wait(5)
    s.key(NUMBERED)                                              # Explorer shows its new name already
    s.end()
    assert s.tips.count("«ACME + обжиг (id_63215) 8 pl» уже вносится.") == 1
    assert len(s.w.form.posts) == 2 and s.windows == [] and s.w.counter.written == [63216]


def test_a_folder_f8_signs_while_it_waits_is_entered_under_its_new_name():
    s = Line()
    s.key(FOLDER)
    s.at_the_crm.wait(5)
    s.select_again = lambda hwnd, path: None
    s.key(GAMMA, ctp_run.COUNT)
    s.key(GAMMA)                                                 # not signed yet: F8 waits for its turn too
    s.end()
    assert s.windows == [] and "GAMMA   (id_63216)     4 pl" in s.w.day["ГОТОВ"]


def test_what_stops_one_stops_those_that_wait():
    # the CRM can't be reached: every folder would wait for that answer in vain, each with a window of its own
    s = Line()

    def gone(*args):
        s.at_the_crm.set()
        s.go_on.wait(5)
        raise CrmFailed("Нет связи с CRM.")

    s.w.form.add_service = gone
    s.key(FOLDER)
    s.at_the_crm.wait(5)
    s.key(BETA)
    s.end()
    text, = [text for text, _, _ in s.windows]
    assert text == f"Нет связи с CRM.\n\nПоэтому не внесены и те, что ждали своей очереди:\n• {BETA}"
    assert BETA in s.w.day and s.w.counter.written == [63216]


def test_a_folder_refused_for_itself_does_not_stop_the_next():
    s = Line()
    s.w.day["DELTA     4 pl"] = {"PDF": {}}
    s.key(FOLDER)
    s.at_the_crm.wait(5)
    s.key("DELTA     4 pl")
    s.key(BETA)
    s.end()
    assert [text for text, _, _ in s.windows] == ["В папке «PDF» нет PDF."]
    assert sorted(s.w.day["ГОТОВ"]) == [NUMBERED, "BETA   (id_63216)     4 pl"]


# --- getting ready, and where the time goes ------------------------------------------------------------------------

def test_what_the_first_press_would_wait_for_is_done_before_it():
    w = World()
    s = Screen(w)
    s.keys.get_ready(DAY)
    asked, checks = len(w.db.queries), s.keys.crm.checks
    assert checks == 1 and any("AND s.date >=" in q for q in w.db.queries)
    s.press()
    assert s.keys.crm.checks == 1 and NUMBERED in w.day["ГОТОВ"]
    whole = [q for q in w.db.queries[asked:] if "SELECT s.id, s.reason, c.name" in q and "s.id >" not in q]
    assert whole == [] and w.db.connections == 2                  # the history's own, and one for all the rest
    s.keys._checked = None
    w.db.fail = OSError(2003, "Can't connect")                    # nothing is shown: the press will tell
    checks = s.keys.crm.checks
    assert not s.keys.get_ready(DAY) and not s.keys.get_ready(DAY) and s.windows == []
    assert s.keys.crm.checks == checks + 1                        # asked once: a wrong password isn't tried all day long
    w.db.fail = None
    assert not s.keys.get_ready(DAY)
    w.day[FOLDER] = {"PDF": {"1030-790_4_acme panch_new.pdf": None, "1030-790_4_acme panch_newer.pdf": None}}
    s.press()                                                     # it is answered again: so may the rest be
    assert "id_63216 · внесено" in s.tips[-1] and s.keys.get_ready(DAY)


def test_settings_saved_without_a_change_keep_what_was_read():
    # saving any page of the settings threw away the login, the check of the form and half a year of rows
    w = World()
    s = Screen(w)
    s.keys.apply()
    reader, crm = s.keys.reader, s.keys.crm
    s.keys.apply()
    assert s.keys.reader is reader and s.keys.crm is crm
    w.settings.crm_login = "op2"
    s.keys.apply()
    assert s.keys.reader is not reader and s.keys.crm is not crm


def test_the_journal_says_where_the_time_went():
    w = World()
    s = Screen(w)
    s.press()
    entry = w.journal.recent()[0]
    assert re.match(r"\d+,\d с", entry.spent) and f"Время: {entry.spent}" in entry_details(entry)


# --- the tip --------------------------------------------------------------------------------------------------------

class Root:
    """What Tip needs of Tk: a clock and its timer."""

    def __init__(self):
        self.now, self.timer = 0.0, None

    def after(self, ms, work):
        self.timer = self.now + ms / 1000, work
        return "timer"

    def after_cancel(self, _):
        self.timer = None

    def pass_(self, seconds):
        self.now += seconds
        while self.timer and self.timer[0] <= self.now:
            work, self.timer = self.timer[1], None
            work()


@pytest.fixture
def tip(monkeypatch):
    root = Root()
    tip = Tip(types.SimpleNamespace(root=root), clock=lambda: root.now)
    tip.opened = 0

    def opened():
        tip.opened += 1
        tip.window = types.SimpleNamespace(winfo_exists=lambda: True, destroy=lambda: None)
        tip._label = types.SimpleNamespace(configure=lambda text: None)

    monkeypatch.setattr(tip, "_open", opened)
    monkeypatch.setattr(tip, "_place", lambda: None)
    tip.root = root
    return tip


def test_the_tip_stays_until_the_answer_and_then_for_a_while(tip):
    tip.work("Вношу…")
    tip.root.pass_(60)
    assert tip.text == "Вношу…" and tip.window
    tip.answer("id_1 · внесено")
    tip.work("")
    assert tip.text == "id_1 · внесено" and tip.opened == 1
    tip.root.pass_(ctp_ui.TIP_SECONDS + .1)
    assert tip.text == "" and tip.window is None


def test_the_answers_of_a_line_are_not_lost_behind_each_other(tip):
    tip.work("Вношу «A»…\nСледом: «B»")
    tip.answer("id_1 · внесено")
    tip.work("Внесу следом: «B»")
    tip.work("Вношу…")
    tip.root.pass_(2)
    tip.answer("id_2 · внесено")
    tip.work("")
    assert tip.text == "id_1 · внесено\nid_2 · внесено" and tip.opened == 1
    tip.root.pass_(3)
    assert tip.text == "id_2 · внесено"
    tip.answer("«C» 4 pl")                                        # F8 on another folder: at the cursor, instead of the old
    assert tip.text == "«C» 4 pl" and tip.opened == 2


def test_a_long_name_keeps_its_plates_in_the_tip():
    name = "ACME print   box, lid and   a very long description of the work   (id_63215)     8 pl"
    short = ctp_ui._short(f"{DAY_PATH}\\{name}")
    assert len(short) == 50 and short.startswith("ACME print box, lid") and short.endswith("(id_63215) 8 pl"[-14:])
