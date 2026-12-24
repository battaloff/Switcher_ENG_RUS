"""F9 on a folder entered before (switcher/ctp_again.py and ctp_enter._again).

The owner, 24.12.2026: «если в папке "ГОТОВ" или "НА МАШИНАХ" нажимали опять F9, то сверялось с программой и
заносило заново, если id повторяется, а количество поменялось. Бывает, клиенты отменяют один заказ из
нескольких. Может название файлов поменяться и количество тоже».

The share, the CRM's database and its form are the fakes of test_ctp_enter; every name is made up.
"""

import datetime
import sqlite3

import pytest
from test_ctp import DAY, DAY_PATH, disk_with, settings
from test_ctp_enter import World
from test_ctp_reader import CRLF, FakeCrm, reader_for

from switcher import ctp_enter, ctp_run
from switcher.ctp import Refusal
from switcher.ctp_enter import DELETED, OTHER, SURE, Changed, Journal, NotMoved, Same

AGAIN = [("Внести заново", DELETED)]
YES = [("Внести заново", SURE)]
NAMES = [f"1030-790_4_acme panch_box {n}.pdf" for n in ("one", "three", "two")]
IN = [n.replace(".pdf", f" (id_63215_0{i}).pdf") for i, n in enumerate(NAMES, 1)]      # as F9 numbers them


def folder(plates, burning=False, number=True):
    return f"ACME{' + обжиг' if burning else ''}{'   (id_63215)' if number else ''}     {plates} pl"


class Shop(World):
    """A day in which ACME's order of three boxes (12 plates) went into the CRM and into ГОТОВ by F9."""

    def __init__(self, burning=False, **kw):
        super().__init__(folder=folder(12, burning, number=False), pdfs=NAMES, **kw)
        self.burning = burning
        self.press(folder(12, burning, number=False))
        self.posts_before = len(self.form.posts)
        self.at = f"ГОТОВ\\{folder(12, burning)}"

    @property
    def rows(self):
        """The rows of the order in the CRM: number, product, quantity, active."""
        return self.db.db.execute("SELECT id, product_name, product_capacity, active FROM service"
                                  " WHERE reason LIKE '%id_63215%' ORDER BY id").fetchall()

    @property
    def sent(self):
        """What F9 sent since the order was entered first."""
        return self.form.posts[self.posts_before:]

    def node(self):
        node = self.day
        for part in self.at.split("\\"):
            node = node[part]
        return node

    def change(self, plates, drop=(), add=(), group="ГОТОВ", burning=None):
        """The operator takes PDFs out (or adds some), counts again with F8 and maybe moves the folder on."""
        order = self.node()
        for name in drop:
            del order["PDF"][name]
        order["PDF"].update({name: None for name in add})
        parent = self.day
        *groups, name = self.at.split("\\")
        for part in groups:
            parent = parent[part]
        del parent[name]
        self.at = f"{group}\\{folder(plates, self.burning if burning is None else burning)}".lstrip("\\")
        *groups, name = self.at.split("\\")
        parent = self.day
        for part in groups:
            parent = parent.setdefault(part, {})
        parent[name] = order

    def delete(self, *numbers):
        """The operator deletes rows in the CRM."""
        for number in numbers:
            self.db.db.execute("UPDATE service SET active = 0 WHERE id = ?", (number,))

    def f9(self, answer="", today=DAY):
        return ctp_enter.enter(f"{DAY_PATH}\\{self.at}", self.settings, self.disk, self.files, self.reader, self.form,
                               self.journal, today=today, counter=self.counter, make_dir=self.make_dir,
                               sleep=lambda s: None, now=lambda: self.clock, answer=answer)

    def changed(self, answer="", today=DAY) -> Changed:
        """F9 that enters nothing and says what to do."""
        before = len(self.form.posts)
        with pytest.raises(Changed) as window:
            self.f9(answer, today)
        assert len(self.form.posts) == before
        return window.value

    def shown(self, today=DAY) -> str:
        """Shift+F9."""
        return ctp_run.describe(ctp_run.preview(f"{DAY_PATH}\\{self.at}", self.settings, self.disk, today=today,
                                                reader=self.reader))


# --- one job of several is cancelled ------------------------------------------------------------------------

@pytest.mark.parametrize("group", ["ГОТОВ", "ГОТОВ\\НА МАШИНАХ"])
def test_a_cancelled_job_goes_in_again_once_the_old_row_is_deleted(group):
    w = Shop()
    w.change(8, drop=[IN[2]], group=group)
    (old, _, _, _), = w.rows

    window = w.changed()                                     # the company must not be charged for both
    text = str(window)
    assert "пластины: в CRM 12 шт, в папке 8 шт" in text and IN[2] in text and IN[0] not in text
    assert f"Удалите в CRM строку №{old}" in text and "внесёт пластины 8 шт — на ACME LLC, П" in text
    assert window.buttons == AGAIN and window.entry is None
    assert str(w.changed(DELETED)).startswith("Старая строка ещё в CRM")          # pressed too early

    w.delete(old)
    w.form.discount_now = "15"                               # the CRM gives it anew, as on every press
    result = w.f9(DELETED)
    assert w.sent == [("ACME LLC", "1", 8, "П")] and w.form.sent_discount[-1] == "15"
    assert [(q, active) for _, _, q, active in w.rows] == [("12", 0), ("8", 1)]
    assert result.summary() == "id_63215 · внесено заново: ACME LLC · 1030 x 790 · 8 шт (было 12) · П, скидка 15 % · 100"
    assert w.node()["PDF"] == {IN[0]: None, IN[1]: None}     # the folder stays where it lies
    assert w.counter.written == [63216]                      # no new number

    with pytest.raises(Same, match=r"id_63215 · в CRM то же самое: ACME LLC · 1030 x 790 · 8 шт\. Не вношу"):
        w.f9()
    assert len(w.sent) == 1


def test_f9_after_the_deletion_needs_no_window():
    w = Shop()
    w.change(8, drop=[IN[2]])
    w.delete(w.rows[0][0])
    w.f9()
    assert w.sent == [("ACME LLC", "1", 8, "П")]


def test_burning_changes_with_the_plates():
    w = Shop(burning=True)
    w.change(8, drop=[IN[2]])
    plates, burning = (r[0] for r in w.rows)
    assert f"Удалите в CRM строки №{plates} и №{burning}" in str(w.changed())
    w.delete(plates)                                         # the burning row was forgotten
    text = str(w.changed(DELETED))
    assert "пластины: в CRM строка удалена (было 12 шт), в папке 8 шт" in text
    assert f"Удалите в CRM строку №{burning}:" in text and "внесёт пластины 8 шт, обжиг 8 шт" in text
    w.delete(burning)
    result = w.f9(DELETED)
    assert w.sent == [("ACME LLC", "1", 8, "П"), ("ACME LLC", "2", 8, "П")]
    assert "8 шт (было 12) + обжиг" in result.summary()


def test_the_burnt_job_is_the_cancelled_one():
    w = Shop(burning=True)
    w.change(8, drop=[IN[2]], burning=False)                 # no «обжиг» in the names any more
    text = str(w.changed())
    assert "обжиг: в CRM 12 шт, в папке обжига нет" in text and "внесёт пластины 8 шт — на" in text
    w.delete(*(r[0] for r in w.rows))
    w.f9()
    assert w.sent == [("ACME LLC", "1", 8, "П")]


def test_more_plates_than_were_entered():
    w = Shop()
    w.change(17, add=["1030-790_4+k_acme panch_box four.pdf"])                    # a new PDF has no number yet
    assert "Есть в папке, а в CRM нет:\n  1030-790_4+k_acme panch_box four (id_63215_04).pdf" in str(w.changed())
    assert "1030-790_4+k_acme panch_box four.pdf" in w.node()["PDF"]             # nothing is renamed meanwhile
    w.delete(w.rows[0][0])
    w.f9()
    assert w.sent == [("ACME LLC", "1", 17, "П")]
    assert "1030-790_4+k_acme panch_box four (id_63215_04).pdf" in w.node()["PDF"]
    assert "box four (id_63215_04).pdf" in w.reader.order_rows("63215", DAY)[-1].reason


# --- the names change too -----------------------------------------------------------------------------------

def test_every_name_has_changed_and_the_quantity_too():
    w = Shop()
    w.change(6, drop=IN, add=["1030-790_4_acme panch_crate A.pdf", "1030-790_2p_acme panch_crate B.pdf"])
    text = str(w.changed())
    assert "в CRM 12 шт, в папке 6 шт" in text and "Ни одно имя файла не совпало" in text
    assert "Если это другой заказ с таким же номером, верните папку в корень дня" in text
    w.delete(w.rows[0][0])
    w.f9(DELETED)
    assert w.sent == [("ACME LLC", "1", 6, "П")]


def test_other_names_and_the_same_quantity_are_not_entered_again():
    w = Shop()
    w.change(12, drop=[IN[2]], add=["1030-790_4_acme panch_box 2 new.pdf"])
    window = w.changed()
    assert str(window).startswith("Количество в CRM то же — 12 шт, заново не вношу.") and not window.buttons
    assert f"Есть в CRM, а в папке нет:\n  {IN[2]}" in str(window) and "box 2 new (id_63215_03).pdf" in str(window)


def test_another_size_of_plate_is_a_change_too():
    w = Shop()
    w.change(12, drop=IN, add=[n.replace("1030-790", "745-605") for n in IN])
    assert "формат в CRM 1030-790, в папке 745-605" in str(w.changed())


def test_a_product_chosen_by_hand_is_not_a_change():
    w = Shop()
    w.db.db.execute("INSERT INTO product VALUES (3, '1050 x 795 - 0.30-/10.08.2026')")
    w.db.db.execute("UPDATE service SET product_name = 3 WHERE id = ?", (w.rows[0][0],))
    with pytest.raises(Same):
        w.f9()


# --- the number alone proves nothing ------------------------------------------------------------------------

def test_the_same_number_on_another_clients_order():
    w = Shop()
    w.db.add("BETA ONE", "745-605_4_beta_job (id_63215_01).pdf", date="2026.12.05", quantity=4)
    with pytest.raises(Same):                                # not counted, not mentioned
        w.f9()
    w.change(8, drop=[IN[2]])
    w.delete(w.rows[0][0])
    window = w.changed()                                     # its own row is gone: whose is the other one?
    assert "С этим номером в CRM есть ещё строка, но с другими файлами" in str(window) and "BETA ONE" in str(window)
    assert window.buttons == YES
    w.f9(SURE)
    assert w.sent == [("ACME LLC", "1", 8, "П")]


def test_a_row_entered_by_hand_with_the_folders_name_is_not_passed_over():
    w = Shop()
    w.change(8, drop=[IN[2]])
    w.delete(w.rows[0][0])
    w.db.add("ACME LLC", "ACME (id_63215) 8 pl", date="2026.12.05", quantity=8)   # no PDF names in it
    assert "есть ещё строка" in str(w.changed())


def test_a_folder_the_crm_never_saw_is_not_entered_from_done():
    name = "BETA   (id_00077)     4 pl"
    w = World()
    w.day["ГОТОВ"] = {name: {"PDF": {"745-605_4_beta_job (id_00077_01).pdf": None}}}
    with pytest.raises(Changed) as window:
        w.press(f"ГОТОВ\\{name}")
    assert "ни внесённой, ни удалённой" in str(window.value) and not window.value.buttons
    w.db.add("GAMMA", "745-605_4_gamma_job (id_00077_01).pdf", date="2026.12.05")
    with pytest.raises(Changed, match="файлы или заказчик в ней другие"):
        w.press(f"ГОТОВ\\{name}")
    w.day["ГОТОВ"] = {"BETA     4 pl": {"PDF": {"745-605_4_beta_job.pdf": None}}}
    with pytest.raises(Refusal, match="нет номера"):
        w.press("ГОТОВ\\BETA     4 pl")
    assert w.form.posts == [] and w.counter.written == []


# --- what an operator decided by hand is his ----------------------------------------------------------------

def test_a_row_deleted_and_the_folder_as_it_was_is_asked_about():
    w = Shop()                                               # the whole order cancelled?
    w.delete(w.rows[0][0])
    window = w.changed()
    assert "в папке столько же, сколько было" in str(window) and "Если заказ отменили, ничего делать не нужно" in str(window)
    assert window.buttons == YES
    assert w.changed(DELETED).buttons == YES                 # the other window's button doesn't answer this one
    result = w.f9(SURE)
    assert w.sent == [("ACME LLC", "1", 12, "П")] and "внесено заново: ACME LLC · 1030 x 790 · 12 шт · П" in result.summary()


def test_an_order_entered_by_hand_in_two_rows():
    w = World()
    name = folder(12)
    w.day["ГОТОВ"] = {name: {"PDF": {n: None for n in IN}}}
    w.db.add("ACME LLC", CRLF.join(IN[:2]), date="2026.12.05", quantity=8, pay=1)
    w.db.add("ACME LLC", IN[2], date="2026.12.05", quantity=4, pay=1)
    with pytest.raises(Same):
        w.press(f"ГОТОВ\\{name}")
    w.db.add("ACME LLC", CRLF.join(IN), date="2026.12.05", quantity=12, pay=1)    # and once more by mistake
    with pytest.raises(Changed, match="в CRM 24 шт, в папке 12 шт") as window:
        w.press(f"ГОТОВ\\{name}")
    assert "Если лишняя только одна из строк, удалите только её" in str(window.value)


def test_burning_for_a_part_of_the_plates_is_left_alone():
    w = Shop(burning=True)
    plates, burning = (r[0] for r in w.rows)
    w.db.db.execute("UPDATE service SET product_capacity = '4' WHERE id = ?", (burning,))
    text = str(w.changed())
    assert "обжиг: в CRM 4 шт, в папке 12 шт" in text and "Switcher его не трогает" in text
    w.change(8, drop=[IN[2]])
    text = str(w.changed())
    assert f"Удалите в CRM строку №{plates}:" in text and "внесёт пластины 8 шт — на" in text
    w.delete(plates)
    w.f9()
    assert w.sent == [("ACME LLC", "1", 8, "П")]             # not the burning


def test_a_quantity_typed_by_hand_may_be_right():
    w = Shop()                                               # the shop's own mistake: one plate is not charged
    w.db.db.execute("UPDATE service SET product_capacity = '11' WHERE id = ?", (w.rows[0][0],))
    text = str(w.changed())
    assert text.startswith("Количество в CRM не то, что в папке.") and "Если так и надо, ничего не делайте" in text
    assert "Если это ошибка:\n  1. Удалите" in text


def test_missing_burning_is_asked_about():
    w = Shop()
    w.settings.burn_classes = {"1030-790": "А1"}
    w.change(12, burning=True)
    window = w.changed()
    assert "В CRM нет строки «обжиг» этого заказа" in str(window) and window.buttons == [("Внести обжиг", SURE)]
    result = w.f9(SURE)
    assert w.sent == [("ACME LLC", "2", 12, "П")] and "12 шт + обжиг" in result.summary()


def test_the_company_and_payment_are_those_of_the_old_row():
    w = Shop()                                               # corrected in the CRM after it was entered
    old = w.rows[0][0]
    w.db.db.execute("UPDATE service SET company = ?, payment_type = 1 WHERE id = ?", (w.db.company("ACME TWO"), old))
    w.change(8, drop=[IN[2]])
    assert "на ACME TWO, Н" in str(w.changed())
    w.delete(old)
    entry = w.f9().entry
    assert w.sent == [("ACME TWO", "1", 8, "Н")] and entry.company_from == f"как в прежней строке CRM №{old}"


# --- another day ----------------------------------------------------------------------------------------------

def test_a_folder_of_another_day_is_compared_but_entered_only_if_the_settings_allow_it():
    tomorrow = DAY + datetime.timedelta(1)
    w = Shop()
    with pytest.raises(Same):
        w.f9(today=tomorrow)
    w.change(8, drop=[IN[2]])
    window = w.changed(today=tomorrow)
    assert "в CRM 12 шт, в папке 8 шт" in str(window) and "«Вносить папки прошлых дней»" in str(window)
    assert "папка от 05.12.2026" in str(window) and not window.buttons
    w.delete(w.rows[0][0])
    window = w.changed(today=tomorrow)
    assert "Заново внесите руками" in str(window) and not window.buttons
    w.settings.past_days = True
    w.f9(today=tomorrow)
    assert w.sent == [("ACME LLC", "1", 8, "П")]


# --- failures on the way --------------------------------------------------------------------------------------

def test_a_lost_answer_is_not_sent_again():
    w = Shop(burning=True)
    w.change(8, drop=[IN[2]])
    w.delete(*(r[0] for r in w.rows))
    w.form.script = ["landed", "lost"]                       # plates landed without an answer, burning did not
    with pytest.raises(Refusal, match="строки «обжиг» в CRM нет"):
        w.f9()
    assert w.sent == [("ACME LLC", "1", 8, "П"), ("ACME LLC", "2", 8, "П")]
    result = w.f9()                                          # only the burning is left
    assert w.sent[2:] == [("ACME LLC", "2", 8, "П")] and "8 шт (было 12) + обжиг" in result.summary()
    assert len(w.journal.recent()) == 2 and w.journal.recent()[0].entered
    with pytest.raises(Same):
        w.f9()


def test_the_fuse_counts_these_rows_too():
    w = Shop(enabled=True)
    w.change(8, drop=[IN[2]])
    w.delete(w.rows[0][0])
    w.sent_before(19)                                        # and the one that entered the order: 20
    with pytest.raises(ctp_enter.Fuse, match="уже 20 строк"):
        w.f9()
    assert w.sent == [] and not w.settings.enabled


def test_a_row_that_appears_meanwhile_stops_it():
    w = Shop()
    w.change(8, drop=[IN[2]])
    w.delete(w.rows[0][0])
    discount = w.form.discount

    def another_pc(company, payment):                        # between the comparison and the sending
        w.db.add("ACME LLC", CRLF.join(IN[:2]), date="2026.12.05", quantity=8)
        return discount(company, payment)

    w.form.discount = another_pc
    with pytest.raises(Refusal, match="этот заказ в CRM изменился"):
        w.f9()
    assert w.sent == []


def test_the_crm_is_not_read():
    w = Shop()
    w.db.fail = OSError(2003, "Can't connect")
    with pytest.raises(Refusal, match="Нет связи с базой CRM"):
        w.f9()


# --- the folder is back in the root of its day ---------------------------------------------------------------

def test_in_the_root_of_the_day_a_deleted_row_is_entered_again_and_the_folder_moves():
    # before: «Уже внесена …, но не перенесена» for ever, though the row was deleted in the CRM
    w = Shop()
    w.change(8, drop=[IN[2]], group="")
    window = w.changed()
    assert window.entry is not None and window.buttons == AGAIN                    # the move is offered too
    w.delete(w.rows[0][0])
    result = w.f9()
    assert w.sent == [("ACME LLC", "1", 8, "П")] and folder(8) in w.day["ГОТОВ"] and folder(8) not in w.day
    assert result.summary().endswith("→ ГОТОВ")


def test_in_the_root_of_the_day_nothing_changed_only_the_move_is_left():
    w = Shop()
    w.change(12, group="")
    with pytest.raises(NotMoved):
        w.f9()
    w.db.fail = OSError(2003, "Can't connect")               # the journal is enough for that
    with pytest.raises(NotMoved):
        w.f9()


@pytest.mark.parametrize("group", ["ГОТОВ", ""])
def test_a_row_the_crm_has_no_trace_of(group):
    # should the CRM delete rows for good: the journal said «Уже внесена», and there was no way on
    w = Shop(burning=True)
    w.change(8, drop=[IN[2]], group=group)
    w.db.db.execute("DELETE FROM service WHERE id = ?", (w.rows[0][0],))
    assert "пластины: в CRM строка удалена (было 12 шт)" in str(w.changed())       # the burning is still there
    w.db.db.execute("DELETE FROM service WHERE id > 3")
    w.f9()
    assert w.sent == [("ACME LLC", "1", 8, "П"), ("ACME LLC", "2", 8, "П")]
    assert w.journal.recent()[1].deleted


def test_our_row_is_found_by_its_number_whatever_its_text():
    w = Shop()
    w.db.db.execute("UPDATE service SET reason = 'пластины, исправлено' WHERE id = 4")
    with pytest.raises(Changed, match="12 шт — то же самое"):                      # not «deleted»: it is there
        w.f9()
    w.db.db.execute("UPDATE service SET company = ? WHERE id = 4", (w.db.company("GAMMA"),))
    window = w.changed()                                                           # number 4 of another CRM (a
    assert "Строку этого заказа в CRM удалили" in str(window) and window.buttons == YES        # test copy): asked


def test_in_the_root_of_the_day_other_files_are_not_entered_beside_the_old_row():
    # found by random presses: every PDF replaced, the folder back in the root — nothing in the CRM had these
    # names, so F9 entered the order a second time beside its living row
    w = Shop()
    w.change(6, drop=IN, add=["1030-790_4_acme panch_crate A.pdf", "1030-790_2p_acme panch_crate B.pdf"], group="")
    window = w.changed()
    assert "в CRM 12 шт, в папке 6 шт" in str(window) and "Ни одно имя файла не совпало" in str(window)
    assert window.buttons == [*AGAIN, ("Это другой заказ", OTHER)]
    assert "нажмите F9 и в его окне нажмите «Это другой заказ»" in w.shown()                     # Shift+F9
    w.delete(w.rows[0][0])
    w.f9(DELETED)
    assert w.sent == [("ACME LLC", "1", 6, "П")] and folder(6) in w.day["ГОТОВ"]


def test_in_the_root_of_the_day_another_order_with_the_same_number():
    w = Shop()                                               # one number on two folders of one client
    w.day[folder(4)] = {"PDF": {"1030-790_4_acme panch_bag.pdf": None}}
    w.at = folder(4)
    window = w.changed()
    assert window.buttons == [*AGAIN, ("Это другой заказ", OTHER)]
    w.f9(OTHER)
    assert w.sent == [("ACME LLC", "1", 4, "П")] and folder(4) in w.day["ГОТОВ"]
    assert [r[2:] for r in w.rows] == [("12", 1), ("4", 1)]
    w.day[folder(12)] = {"PDF": {"1030-790_12_acme panch_bags.pdf": None}}         # as many plates as the first
    w.at = folder(12)
    del w.day["ГОТОВ"][folder(12)]
    w.delete(w.rows[1][0])
    window = w.changed()
    assert "заново не вношу" in str(window) and window.buttons == [("Это другой заказ", OTHER)]


def test_half_entered_and_then_changed():
    # found by random presses: the CRM took the plates and refused the burning, a PDF was added — the next
    # press believed the journal and entered the burning for the new number of plates beside the old plates
    name = folder(12, burning=True, number=False)
    w = Shop.__new__(Shop)
    World.__init__(w, folder=name, pdfs=NAMES)
    w.burning, w.posts_before, w.at = True, 0, folder(12, burning=True)
    w.form.script = ["ok", "refuse"]
    with pytest.raises(Refusal, match="Долг предприятия"):
        w.press(name)
    w.change(16, add=["1030-790_4_acme panch_box four.pdf"], group="")
    assert "пластины: в CRM 12 шт, в папке 16 шт" in str(w.changed())
    w.delete(w.rows[0][0])
    w.f9(DELETED)
    assert w.sent[2:] == [("ACME LLC", "1", 16, "П"), ("ACME LLC", "2", 16, "П")]


def test_plates_and_burning_with_different_names_in_the_crm():
    # found by random presses: the files were replaced between the plates and the burning, then one was taken
    # out — the plates row (old names) was not seen as the order's
    w = Shop()
    w.settings.burn_classes = {"1030-790": "А1"}
    new = ["1030-790_4_acme panch_crate A.pdf", "1030-790_8_acme panch_crate B.pdf"]
    w.change(12, drop=IN, add=new, burning=True)
    w.f9(SURE)
    assert w.sent == [("ACME LLC", "2", 12, "П")]
    w.burning = True
    w.change(8, drop=["1030-790_4_acme panch_crate A (id_63215_01).pdf"], group="")
    plates, burning = (r[0] for r in w.rows)
    assert f"Удалите в CRM строки №{plates} и №{burning}" in str(w.changed())      # the journal knows its rows
    w.journal = Journal(sqlite3.connect(":memory:"))                              # another PC
    window = w.changed()
    assert f"строка №{plates}" in str(window) and window.buttons == YES            # asked, not entered beside it


def test_a_changed_folder_that_was_entered_by_hand():
    crm = FakeCrm()
    crm.add("ACME LLC", CRLF.join(IN), date="2026.12.05", quantity=12)
    disk = disk_with(folder(8), IN[:2])

    def show():
        return ctp_run.describe(ctp_run.preview(f"{DAY_PATH}\\{folder(8)}", settings(), disk, today=DAY,
                                                reader=reader_for(crm)))

    assert "в CRM 12 шт, в папке 8 шт" in show()
    crm.db.execute("UPDATE service SET active = 0")
    crm.add("ACME LLC", IN[0], date="2026.12.05", quantity=4)
    crm.add("ACME LLC", IN[1], date="2026.12.05", quantity=4)                      # by hand in two rows
    with pytest.raises(Refusal, match="Уже в CRM — второй раз не вношу"):
        show()


# --- the journal -----------------------------------------------------------------------------------------------

def test_entered_keeps_both_and_says_which_is_deleted():
    w = Shop()
    w.change(8, drop=[IN[2]], group="ГОТОВ\\НА МАШИНАХ")
    old = w.rows[0][0]
    w.delete(old)
    w.f9()
    again, first = w.journal.recent()
    assert first.deleted and ctp_enter.entry_line(first).endswith("— в CRM удалена")
    assert "потом удалена в CRM" in ctp_enter.entry_details(first)
    assert not again.deleted and "внесено заново" in ctp_enter.entry_line(again) and "8 шт (было 12)" in ctp_enter.entry_line(again)
    assert again.where == f"{DAY_PATH}\\{w.at}"
    back = ctp_enter.take_back(again, w.disk, w.files, w.journal)                 # from НА МАШИНАХ, not into ГОТОВ
    assert back == f"{DAY_PATH}\\{folder(8)}" and folder(8) in w.day
    w.db.db.execute("UPDATE service SET active = 1 WHERE id = ?", (old,))         # put back in the CRM
    with pytest.raises(Changed):
        w.at = folder(8)
        w.f9()
    assert not w.journal.recent()[1].deleted


# --- Shift+F9 ---------------------------------------------------------------------------------------------------

def test_shift_f9_compares_and_changes_nothing():
    w = Shop()
    assert w.shown().startswith("В CRM то же самое, вносить нечего.")
    w.change(8, drop=[IN[2]])
    text = w.shown()
    assert "в CRM 12 шт, в папке 8 шт" in text and "2. Нажмите F9 на этой папке" in text
    w.delete(w.rows[0][0])
    assert "Будет внесено: пластины 8 шт — на ACME LLC, П." in w.shown()
    assert w.sent == [] and not w.journal.recent()[0].deleted
    with pytest.raises(Refusal, match="заполните «Чтение CRM»"):
        ctp_run.preview(f"{DAY_PATH}\\{w.at}", w.settings, w.disk, today=DAY)
