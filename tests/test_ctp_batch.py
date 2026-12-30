"""Ctrl+Shift+F9: several order folders into the CRM (switcher/ctp_batch.py), from the key to «ГОТОВ».

Explorer, the share and the CRM are those of test_ctp_ui; the window is a fake that only keeps the list and its button.
"""

import types

import pytest

pytest.importorskip("customtkinter")

from test_ctp import DAY_PATH
from test_ctp_enter import FOLDER, NUMBERED, World
from test_ctp_ui import Screen

from switcher import ctp_batch, ctp_enter, ctp_run, ctp_ui
from switcher.ctp import Refusal
from switcher.ctp_batch import ALONE, ENTERED, FAILED, READY, REFUSED, THERE, WAITS
from switcher.ctp_crm import CrmFailed, RowRefused
from switcher.ctp_enter import Choice

BETA, GAMMA = "BETA     4 pl", "GAMMA     4 pl"


def pdfs(*names):
    return {"PDF": {name: None for name in names}}


class Many(Screen):
    """A day with ``folders`` (name → PDFs), all of them selected.  Whatever is asked, ``answers`` gives in turn."""

    def __init__(self, folders=None, answers=(), **kw):
        w = World(enabled=True, **kw)
        for name, files in (folders or {BETA: pdfs("1030-790_4_acme panch_lid.pdf"),
                                        GAMMA: pdfs("1030-790_4_acme panch_pack.pdf")}).items():
            w.day[name] = files
        super().__init__(w)
        self._selected = [f"{DAY_PATH}\\{name}" for name in w.day]
        self.answers, self.asked, self.fronts = list(answers), [], 0
        self.keys.list_window = self.window
        self.keys.ask = self.ask

    def renamed(self, old, new):
        pass

    def window(self, batch, go):
        self.batch, self.go = batch, go
        return types.SimpleNamespace(batch=batch, close=lambda: setattr(self.keys, "_list", None),
                                     to_the_front=lambda: setattr(self, "fronts", self.fronts + 1))

    def ask(self, plan, companies, ok_text):
        self.asked.append((plan.order.name, ok_text))
        return self.answers.pop(0)

    def open(self):
        self.press(ctp_run.ENTER_MANY)
        return {item.name: item for item in self.batch.items}

    def states(self):
        return [item.state for item in self.batch.items]

    def posts(self):
        return [post[:3] for post in self.w.form.posts]


def test_the_list_is_only_read_until_enter_is_pressed():
    s = Many()
    items = s.open()
    assert s.w.form.posts == [] and s.w.counter.written == [] and list(s.w.day) == [FOLDER, BETA, GAMMA]
    assert s.batch.title == "К внесению: 3 папки, 16 пластин" and s.batch.button == "Внести 3"
    assert "Пока ничего не внесено" in s.batch.hint
    first = items["ACME + обжиг 8 pl"]
    assert (first.company, first.what, first.note) == ("ACME LLC · П", "1030 x 790 · 8 шт + обжиг", "будет внесена")
    assert first.details.startswith("Папка: «ACME + обжиг     8 pl»") and "предприятие: ACME LLC" in first.details

    s.go()
    assert s.states() == [ENTERED] * 3 and s.asked == [] and s.windows == []
    assert sorted(s.w.day["ГОТОВ"]) == [NUMBERED, "BETA   (id_63216)     4 pl", "GAMMA   (id_63217)     4 pl"]
    assert s.posts() == [("ACME LLC", "1", 8), ("ACME LLC", "2", 8), ("ACME LLC", "1", 4), ("ACME LLC", "1", 4)]
    assert s.batch.summary().startswith("Внесено 3 из 3 · 16 пластин · на 400 · за ")        # the fake CRM's sums: 100 a row
    assert s.batch.button == "" and s.batch.hint == "Всё внесено." and s.tips[-1] == s.batch.summary()
    assert first.name == "ACME + обжиг (id_63215) 8 pl" and first.note == "внесена · 200 → ГОТОВ"
    assert "id_63215" in first.details and "Строки CRM:" in first.details
    assert s.batch.as_text().split("\n")[2] == ("ACME + обжиг (id_63215) 8 pl — ACME LLC · П · 1030 x 790 · 8 шт + обжиг; "
                                                "внесена · 200 → ГОТОВ")
    assert len(s.w.journal.recent()) == 3 and all(e.spent for e in s.w.journal.recent())
    assert s.w.form.asked_discount == [("ACME LLC", "П")] * 3


def test_a_folder_the_operator_takes_out_is_left_alone():
    s = Many()
    items = s.open()
    s.batch.toggle(items["BETA 4 pl"])
    assert s.batch.button == "Внести 2"
    s.go()
    assert BETA in s.w.day and s.batch.title.startswith("Внесено 2 из 2") and len(s.w.day["ГОТОВ"]) == 2
    s.batch.toggle(items["BETA 4 pl"])                          # … and may go in after all
    assert s.batch.button == "Внести остальные (1)"
    s.go()
    assert BETA not in s.w.day and s.batch.title.startswith("Внесено 3 из 3")


def test_what_f9_has_a_question_about_is_left_to_it():
    s = Many({BETA: pdfs("1030-790_4_acme panch_lid.pdf"),
              "нет подписи": pdfs("1030-790_4_acme panch_a.pdf"),
              "WRONG     5 pl": pdfs("1030-790_4_acme panch_b.pdf"),
              "COPY     4 pl": pdfs("1030-790_4_ACME panch_lid.pdf"),
              "IN CRM   (id_00042)     4 pl": pdfs("1030-790_4_acme panch_c (id_00042_01).pdf"),
              "CHANGED   (id_00043)     8 pl": pdfs("1030-790_8_acme panch_d (id_00043_01).pdf")})
    for name, number in (("c", 42), ("d", 43)):
        s.w.db.add("ACME LLC", f"1030-790_4_acme panch_{name} (id_000{number}_01).pdf", date="2026.12.05", quantity=4)
    items = s.open()
    assert s.states() == [READY, READY, REFUSED, REFUSED, ALONE, THERE, ALONE]
    assert items["нет подписи"].note.startswith("В имени папки нет подписи") and not items["нет подписи"].may_be_chosen
    assert "По файлам 4 пл." in items["WRONG 5 pl"].details
    assert "те же файлы, что в «BETA 4 pl»" in items["COPY 4 pl"].details
    assert items["IN CRM (id_00042) 4 pl"].note == "уже в CRM" and items["IN CRM (id_00042) 4 pl"].details.startswith("Уже в CRM")
    assert "в CRM 4 шт, в папке 8 шт" in items["CHANGED (id_00043) 8 pl"].details
    s.batch.toggle(items["COPY 4 pl"])                          # there is no ✓ to put
    assert s.batch.button == "Внести 2"
    s.go()
    assert len(s.w.form.posts) == 3 and s.w.form.changes == [] and len(s.w.day["ГОТОВ"]) == 2
    assert s.batch.title.startswith("Внесено 2 из 2")


def test_a_folder_of_done_is_compared_only():
    s = Many({BETA: pdfs("1030-790_4_acme panch_lid.pdf")})
    s.press()                                                    # F9 needs one folder …
    s.select(FOLDER)
    s.press()
    s._selected = [f"{DAY_PATH}\\ГОТОВ\\{NUMBERED}", f"{DAY_PATH}\\{BETA}"]
    items = s.open()
    assert items["ACME + обжиг (id_63215) 8 pl"].note == "в CRM то же самое" and s.states() == [THERE, READY]


def test_who_the_orders_are_of_is_asked_before_the_first_is_entered():
    s = Many({BETA: pdfs("1030-790_4_acme panch_lid.pdf"), GAMMA: pdfs("1030-790_4_other one_pack.pdf"),
              "DELTA     4 pl": pdfs("1030-790_4_third_box.pdf")},
             answers=[Choice("NEW CLIENT LLC", "Н"), Choice("THIRD LLC", "П", remember=False)], history=0)
    s.w.db.company("NEW CLIENT LLC")
    s.w.db.company("THIRD LLC")
    s.w.db.add("OTHER LLC", "1030-790_4_other one_x (id_00007_01).pdf", pay=2)
    items = s.open()
    assert [item.note for item in items.values()] == ["спрошу, чей это заказ", "спрошу, чей это заказ", "будет внесена",
                                                      "спрошу, чей это заказ"]
    real, order = s.ask, []
    s.keys.ask = lambda *args: (order.append(len(s.w.form.posts)), real(*args))[1]
    s.go()
    assert s.asked == [(FOLDER, "Дальше"), ("DELTA     4 pl", "Дальше")]    # BETA: the same client, remembered
    assert order == [0, 0]                                                  # nothing was entered before the last answer
    assert s.posts() == [("NEW CLIENT LLC", "1", 8), ("NEW CLIENT LLC", "2", 8), ("NEW CLIENT LLC", "1", 4),
                         ("OTHER LLC", "1", 4), ("THIRD LLC", "1", 4)]
    assert [post[3] for post in s.w.form.posts] == ["Н", "Н", "Н", "П", "П"]
    assert s.w.settings.clients == {"acme panch": "NEW CLIENT LLC"} and s.saved == 1
    assert [e.company_from for e in s.w.journal.recent()][::-1] == ["выбор оператора", "выбор оператора",
                                                                   "история CRM: 1 из 1 строк за полгода", "выбор оператора"]


def test_a_cancelled_question_enters_nothing():
    s = Many({BETA: pdfs("1030-790_4_other one_lid.pdf")}, answers=[None, Choice("NEW CLIENT LLC", "Н")], history=0)
    s.w.db.company("NEW CLIENT LLC")
    items = s.open()
    s.go()
    assert s.w.form.posts == [] and s.w.counter.written == [] and s.states() == [READY, READY] and s.tips == []
    assert s.batch.button == "Внести 1" and not items["ACME + обжиг 8 pl"].chosen          # the one it was asked about
    s.go()
    assert s.posts() == [("NEW CLIENT LLC", "1", 4)] and FOLDER in s.w.day


def test_n_or_p_is_asked_once_for_a_company():
    s = Many(answers=[Choice("ACME LLC", "Н")], history=0, clients={"acme panch": "ACME LLC"})
    s.w.db.company("ACME LLC")
    items = s.open()
    assert items["BETA 4 pl"].note == "спрошу, Н или П" and items["BETA 4 pl"].company == "ACME LLC · ?"
    s.go()
    assert len(s.asked) == 1 and [post[3] for post in s.w.form.posts] == ["Н"] * 4 and s.saved == 0


def test_a_folder_that_fails_does_not_stop_the_others():
    s = Many()
    items = s.open()
    real = s.w.form.add_service

    def refuses_beta(company, product, quantity, reason, *rest):
        if "_lid" in reason:
            raise RowRefused("CRM не вносит сверх лимита долга")
        return real(company, product, quantity, reason, *rest)

    s.w.form.add_service = refuses_beta
    s.go()
    beta = items["BETA (id_63216) 4 pl" if "BETA (id_63216) 4 pl" in items else "BETA 4 pl"]
    assert s.states() == [ENTERED, FAILED, ENTERED] and beta.note == "CRM не вносит сверх лимита долга"
    assert s.batch.title.startswith("Внесено 2 из 3") and s.batch.button == "" and s.fronts == 1
    assert s.batch.hint == "Не внесённые — в списке, с причиной."
    s.batch.toggle(beta)                                         # the limit was raised: once more
    s.w.form.add_service = real
    s.go()
    assert s.states() == [ENTERED] * 3 and s.w.counter.written == [63216, 63217, 63218]      # with the number it has
    assert sorted(s.w.day["ГОТОВ"]) == [NUMBERED, "BETA   (id_63216)     4 pl", "GAMMA   (id_63217)     4 pl"]


def test_what_every_folder_would_meet_stops_the_list():
    s = Many()
    s.open()
    real = s.w.form.add_service
    s.w.form.add_service = lambda *args: (_ for _ in ()).throw(CrmFailed("Нет связи с CRM."))
    s.go()
    assert s.states() == [FAILED, READY, READY] and s.batch.hint == "Нет связи с CRM."
    assert s.batch.button == "Внести остальные (3)" and s.w.counter.written == [63216] and s.fronts == 1
    s.w.form.add_service = real
    s.go()
    assert s.states() == [ENTERED] * 3 and len(s.w.form.posts) == 4 and s.w.counter.written == [63216, 63217, 63218]
    assert s.batch.title.startswith("Внесено 3 из 3") and s.batch.trouble == ""


def test_a_lost_answer_is_not_entered_twice():
    s = Many()
    s.open()
    s.w.form.script = ["ok", "landed", "lost"]                   # ACME's burning landed; BETA's plates did not
    s.go()
    assert s.states() == [ENTERED, FAILED, READY] and "строки «пластины» в CRM нет" in s.batch.trouble
    s.go()
    assert s.states() == [ENTERED] * 3
    rows = s.w.db.db.execute("SELECT reason FROM service WHERE date = '2026.12.05'").fetchall()
    assert len(rows) == 4 and len(set(rows)) == 3                # ACME twice (plates, burning), the others once


def test_the_crm_that_cannot_be_read_stops_the_reading():
    s = Many()
    s.w.db.fail = OSError(2003, "Can't connect")
    s.open()
    assert s.states() == [WAITS] * 3 and "Нет связи с базой CRM" in s.batch.trouble and s.batch.hint == s.batch.trouble
    assert s.batch.button == "Прочитать ещё раз" and s.batch.title == "Не удалось прочитать папки"
    s.w.db.fail = None
    s.go()
    assert s.states() == [READY] * 3 and s.batch.button == "Внести 3" and s.w.form.posts == []


def test_only_what_the_list_has_shown_is_entered():
    s = Many({BETA: pdfs("1030-790_4_acme panch_lid.pdf")})
    items = s.open()
    s.w.db.add("BETA ONE", "1030-790_4_acme panch_new (id_00008_01).pdf", pay=1)      # another PC, meanwhile …
    s.w.day["BETA     8 pl"] = pdfs("1030-790_8_acme panch_lid.pdf")                 # … and F8 on a folder changed since
    del s.w.day[BETA]
    s.batch.renamed(f"{DAY_PATH}\\{BETA}", f"{DAY_PATH}\\BETA     8 pl")
    s.go()
    assert [post[0] for post in s.w.form.posts] == ["ACME LLC"] * 2                  # whose it is: as it was shown
    assert "было «ACME LLC, П · 1030 x 790 - 0.30-/10.08.2026 4 шт», стало" in list(items.values())[1].details
    assert "BETA     8 pl" in s.w.day


def test_a_question_that_comes_up_after_the_list_was_read_is_left_to_f9():
    s = Many({"SAME NUMBER   (id_00042)     4 pl": pdfs("1030-790_4_acme panch_c (id_00042_01).pdf"),
              "MORE PLATES   (id_00043)     8 pl": pdfs("1030-790_8_acme panch_d (id_00043_01).pdf"),
              "ITS TWIN   (id_00042)     4 pl": pdfs("1030-790_4_acme panch_bag (id_00042_01).pdf")})
    del s._selected[-1]
    items = s.open()
    assert s.states() == [READY] * 3
    # while the operator looked at the list another PC entered the twin, and an order as its folder was before
    s.w.db.add("ACME LLC", "1030-790_4_acme panch_bag (id_00042_01).pdf", date="2026.12.05", quantity=4)
    s.w.db.add("ACME LLC", "1030-790_4_acme panch_d (id_00043_01).pdf", date="2026.12.05", quantity=4)
    s.go()
    assert s.states() == [ENTERED, ALONE, ALONE]                 # «Внести» and «Исправить в CRM» are for the operator
    assert len(s.w.form.posts) == 2 and s.w.form.changes == [] and s.batch.button == ""
    assert "нажмите F9 на этой папке и в его окне «Внести»" in items["SAME NUMBER (id_00042) 4 pl"].details
    assert "Нажмите F9 на этой папке и в его окне «Исправить в CRM»" in items["MORE PLATES (id_00043) 8 pl"].details
    assert s.batch.title.startswith("Внесено 1 из 3") and s.fronts == 1


def test_f9_on_a_folder_of_the_list_meanwhile():
    s = Many()
    items = s.open()
    s.select(BETA)
    s.press()                                                    # entered by itself, and moved
    assert "внесено" in s.tips[-1] and items["BETA 4 pl"].path.endswith("ГОТОВ\\BETA   (id_63215)     4 pl")
    s.go()
    assert s.states() == [ENTERED, THERE, ENTERED] and len(s.w.form.posts) == 4
    assert s.batch.title.startswith("Внесено 2 из 3")


def test_stop_finishes_the_folder_at_work_and_no_more():
    s = Many()
    s.open()
    real = s.w.form.add_service

    def stops(*args):
        s.batch.stop()
        return real(*args)

    s.w.form.add_service = stops
    s.go()
    assert s.states() == [ENTERED, READY, READY] and s.batch.button == "Внести остальные (2)"
    assert s.batch.title.startswith("Внесено 1 из 3") and s.batch.hint == "Не внесены ещё 2 папки."
    s.w.form.add_service = real
    s.go()
    assert s.states() == [ENTERED] * 3


def test_a_closed_window_ends_the_list_after_the_folder_at_work():
    s = Many()
    s.open()
    real = s.w.form.add_service

    def closes(*args):
        s.batch.stop()
        s.keys._list = None
        return real(*args)

    s.w.form.add_service = closes
    s.go()
    assert s.states() == [ENTERED, READY, READY] and s.tips[-1].endswith("\nНе внесены: 2")


def test_the_list_keeps_to_the_minute_and_f8_goes_on(monkeypatch):
    monkeypatch.setattr(ctp_ui, "ROOM_SECONDS", 0)
    why, notes = "за последнюю минуту уже 20 строк", []
    s = Many()
    items = s.open()
    full = iter([0, 0, 1, 1, 0, 0])                              # (looked at once more just before the row goes)
    monkeypatch.setattr(ctp_enter, "_over", lambda *args: (why if next(full, 0) else "", ""))
    ways = []
    monkeypatch.setattr(s.keys.line, "give_way", lambda turn: ways.append(turn.folder))
    s.batch.changed = lambda: notes.append(([item.note for item in items.values()][1], s.batch.hint))
    s.go()
    assert s.states() == [ENTERED] * 3 and len(ways) == 2 and ways[0].endswith(BETA)
    at = [note for note, _ in notes].index("жду следующую минуту…")
    assert notes[at][1].startswith(f"Жду: {why}. Предел меняется") and notes[at + 1] == notes[at]
    assert notes[at + 2][0] == "вношу…" and notes[at + 2][1].startswith("Можно работать дальше")
    assert s.w.journal.recent()[1].spent                         # («пауза предохранителя», when it is worth telling)


def test_the_fuse_of_the_day_stops_the_list_and_switches_f9_off():
    s = Many(sends_a_day=3)
    s.open()
    s.go()
    assert s.states() == [ENTERED, ENTERED, FAILED] and "Предохранитель" in s.batch.trouble
    assert not s.w.settings.enabled and s.saved == 1 and len(s.w.form.posts) == 3
    s.go()                                                       # still off: nothing goes in from the list either
    assert "сейчас выключена" in s.batch.trouble and len(s.w.form.posts) == 3


def test_what_can_be_selected():
    yes, same = (lambda path: "." not in path), (lambda path: path.replace("Z:", r"\\nas\ctp"))
    assert ctp_batch.pick([r"Z:\a", r"Z:\ГОТОВ", r"Z:\b", r"Z:\list.txt", r"Z:\не готов"], yes, same) == (
        [r"\\nas\ctp\a", r"\\nas\ctp\b"], ["ГОТОВ", "list.txt", "не готов"])
    for paths, why in ((None, "Не вижу"), ([], "Ничего не выделено"), ([r"Z:\ГОТОВ", ""], "нет папок заказов"),
                       ([r"Z:\a"] * 101, "Выделено 101, а за один раз можно 100 папок")):
        with pytest.raises(Refusal, match=why):
            ctp_batch.pick(paths, yes, same)


def test_the_days_own_folders_and_files_are_passed_over():
    s = Many()
    s._selected += [f"{DAY_PATH}\\ГОТОВ", f"{DAY_PATH}\\НЕ ГОТОВ"]
    s.open()
    assert len(s.batch.items) == 3 and s.batch.hint.endswith("Не папки заказов, пропущены: «ГОТОВ», «НЕ ГОТОВ».")
    s._selected = [f"{DAY_PATH}\\ГОТОВ"]
    s.press(ctp_run.ENTER_MANY)
    assert s.windows[-1][0] == "Среди выделенного нет папок заказов."


def test_f9_on_several_folders_offers_the_list():
    s = Many()
    for action in ("enter", "show"):
        s.press(action)
        text, error, actions = s.windows[-1]
        assert not error and "сейчас выделено 3" in text and "Ctrl+Shift+F9" in text and s.w.form.posts == []
        assert [label for label, _ in actions] == ["Открыть список"]
        actions[0][1]()
        assert s.states() == [READY] * 3
    s.w.settings.enabled = False                                 # Shift+F9 only: there is nothing to enter with
    s.press("show")
    assert s.windows[-1][1:] == (True, ())


def test_one_list_at_a_time():
    s = Many()
    s.open()
    first = s.batch
    s.open()
    assert s.batch is not first                                  # only read: the new selection takes its place
    s.batch.stage = ctp_batch.ENTERING
    kept = s.batch
    s.open()
    assert s.batch is kept and s.fronts == 1 and s.tips[-1] == "Сначала закончится этот список."


def test_the_button_pressed_twice_enters_once():
    # Enter is held, or pressed again before the list has begun
    s = Many()
    s.open()
    later = []
    s.keys.in_background = later.append
    s.go()
    s.go()
    assert len(later) == 1 and s.batch.button == "" and s.batch.busy
    later[0]()
    assert s.states() == [ENTERED] * 3 and len(s.w.form.posts) == 4
    s.go()                                                       # nothing is left
    assert len(later) == 1


def test_words_for_numbers():
    assert [ctp_batch.plural(n, "папка", "папки", "папок") for n in (1, 2, 5, 11, 12, 21, 22, 111)] == [
        "1 папка", "2 папки", "5 папок", "11 папок", "12 папок", "21 папка", "22 папки", "111 папок"]
