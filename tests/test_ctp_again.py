"""F9 on a folder entered before (switcher/ctp_again.py, ctp_enter._again and _put_right).

The owner, 24.12.2026: «если в папке "ГОТОВ" или "НА МАШИНАХ" нажимали опять F9, то сверялось с программой и
заносило заново, если id повторяется, а количество поменялось. Бывает, клиенты отменяют один заказ из
нескольких. Может название файлов поменяться и количество тоже»; and then: «Операторы не имеют права удалять,
они могут только менять существующее».

The share, the CRM's database and its forms are the fakes of test_ctp_enter; every name is made up.  The fakes
do what the shop's CRM does (read in its code, and tried against it with a made-up database).
"""

import datetime
import sqlite3

import pytest
from test_ctp import DAY, DAY_PATH, disk_with, settings
from test_ctp_enter import World
from test_ctp_reader import CRLF, FakeCrm, reader_for

from switcher import ctp_enter, ctp_run
from switcher.ctp import Refusal
from switcher.ctp_enter import FIX, SURE, Changed, Journal, NotMoved, Same

RIGHT = [("Исправить в CRM", FIX)]
SAME_ORDER = [("Тот же заказ, исправить", FIX)]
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
        """The rows of the order in the CRM: number, product, quantity."""
        return self.db.db.execute("SELECT id, product_name, product_capacity FROM service"
                                  " WHERE reason LIKE '%id_63215%' ORDER BY id").fetchall()

    @property
    def sent(self):
        """The rows F9 added since the order was entered first."""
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
        """A director deletes rows in the CRM: they are gone for good."""
        for number in numbers:
            self.db.db.execute("DELETE FROM service WHERE id = ?", (number,))

    def type(self, number, **values):
        """An operator changes a row by hand."""
        for column, value in values.items():
            self.db.db.execute(f"UPDATE service SET {column} = ? WHERE id = ?", (value, number))

    def f9(self, answer="", today=DAY):
        return ctp_enter.enter(f"{DAY_PATH}\\{self.at}", self.settings, self.disk, self.files, self.reader, self.form,
                               self.journal, today=today, counter=self.counter, make_dir=self.make_dir,
                               sleep=lambda s: None, now=lambda: self.clock, answer=answer)

    def changed(self, answer="", today=DAY) -> Changed:
        """F9 that changes nothing and shows a window."""
        before = len(self.form.posts), len(self.form.changes), self.rows, dict(self.node()["PDF"])
        with pytest.raises(Changed) as window:
            self.f9(answer, today)
        assert (len(self.form.posts), len(self.form.changes), self.rows, self.node()["PDF"]) == before
        return window.value

    def shown(self, today=DAY) -> str:
        """Shift+F9."""
        return ctp_run.describe(ctp_run.preview(f"{DAY_PATH}\\{self.at}", self.settings, self.disk, today=today,
                                                reader=self.reader))


# --- one job of several is cancelled ------------------------------------------------------------------------

@pytest.mark.parametrize("group", ["ГОТОВ", "ГОТОВ\\НА МАШИНАХ"])
def test_a_cancelled_job_is_put_right_in_the_same_row(group):
    w = Shop()
    w.change(8, drop=[IN[2]], group=group)
    (number, _, _), = w.rows

    window = w.changed()
    text = str(window)
    assert "пластины: в CRM 12 шт, в папке 8 шт" in text and f"Есть в CRM, а в папке нет:\n  {IN[2]}" in text
    assert f"Нажмите «Исправить в CRM»: в строке №{number} станет 8 шт вместо 12 и новые имена файлов" in text
    assert "Новая строка не появится" in text and "удал" not in text.lower()        # operators can't delete
    assert window.buttons == RIGHT and window.entry is None

    result = w.f9(FIX)
    assert w.form.changes == [(number, 8)] and w.sent == [] and w.rows == [(number, "1", "8")]
    assert w.reader.row(number).reason == CRLF.join(IN[:2])
    assert result.summary() == ("id_63215 · исправлено в CRM: ACME LLC · 1030 x 790 · 8 шт (было 12) · П, скидка 10 % "
                                "· 8 000")
    assert w.node()["PDF"] == {IN[0]: None, IN[1]: None}     # the folder stays where it lies
    assert w.counter.written == [63216]                      # no new number

    with pytest.raises(Same, match=r"id_63215 · в CRM то же самое: ACME LLC · 1030 x 790 · 8 шт\. Не вношу"):
        w.f9()
    assert len(w.form.changes) == 1


def test_burning_changes_with_the_plates():
    w = Shop(burning=True)
    w.change(8, drop=[IN[2]])
    plates, burning = (r[0] for r in w.rows)
    assert f"в строках №{plates} и №{burning} станет 8 шт вместо 12" in str(w.changed())
    result = w.f9(FIX)
    assert w.form.changes == [(burning, 8), (plates, 8)] and w.sent == []           # the plates last
    assert "8 шт (было 12) + обжиг" in result.summary() and [r[2] for r in w.rows] == ["8", "8"]


def test_the_burnt_job_is_the_cancelled_one():
    w = Shop(burning=True)
    w.change(8, drop=[IN[2]], burning=False)                 # no «обжиг» in the names any more
    plates, burning = (r[0] for r in w.rows)
    window = w.changed()
    assert "обжиг: в CRM 12 шт, в папке обжига нет" in str(window)
    assert f"строку №{burning} может удалить только директор" in str(window)
    w.f9(FIX)
    assert w.form.changes == [(plates, 8)]
    window = w.changed()                                     # till the director has done it
    assert f"строку №{burning} может удалить только директор" in str(window) and not window.buttons
    w.delete(burning)
    with pytest.raises(Same):
        w.f9()


def test_more_plates_than_were_entered():
    w = Shop()
    w.change(17, add=["1030-790_4+k_acme panch_box four.pdf"])                    # a new PDF has no number yet
    assert "Есть в папке, а в CRM нет:\n  1030-790_4+k_acme panch_box four (id_63215_04).pdf" in str(w.changed())
    w.f9(FIX)
    assert "1030-790_4+k_acme panch_box four (id_63215_04).pdf" in w.node()["PDF"]
    (number, _, quantity), = w.rows
    assert quantity == "17" and "box four (id_63215_04).pdf" in w.reader.row(number).reason


# --- the names change too -----------------------------------------------------------------------------------

def test_every_name_has_changed_and_the_quantity_too():
    w = Shop()
    w.change(6, drop=IN, add=["1030-790_4_acme panch_crate A.pdf", "1030-790_2p_acme panch_crate B.pdf"])
    window = w.changed()
    assert "в CRM 12 шт, в папке 6 шт" in str(window) and "Ни одно имя файла не совпало" in str(window)
    assert ("Если это другой заказ, уберите из имени папки номер «(id_63215)», верните папку в корень дня и нажмите F9: "
            "она получит свой номер") in str(window)
    assert window.buttons == SAME_ORDER
    w.f9(FIX)
    assert w.sent == [] and [r[2] for r in w.rows] == ["6"]


def test_other_names_and_the_same_quantity():
    w = Shop()
    w.change(12, drop=[IN[2]], add=["1030-790_4_acme panch_box 2 new.pdf"])
    window = w.changed()
    assert str(window).startswith("Количество в CRM то же — 12 шт, поменялись только имена файлов.")
    assert "будут новые имена файлов. Количество и сумма не изменятся" in str(window) and window.buttons == RIGHT
    assert f"Есть в CRM, а в папке нет:\n  {IN[2]}" in str(window) and "box 2 new (id_63215_03).pdf" in str(window)
    result = w.f9(FIX)
    assert [r[2] for r in w.rows] == ["12"] and "box 2 new (id_63215_03).pdf" in w.reader.row(w.rows[0][0]).reason
    assert "исправлено в CRM: ACME LLC · 1030 x 790 · 12 шт · П" in result.summary()


def test_another_size_of_plate_is_for_an_operator():
    w = Shop()
    w.change(12, drop=IN, add=[n.replace("1030-790", "745-605") for n in IN])
    window = w.changed()
    assert "формат в CRM 1030-790, в папке 745-605" in str(window)
    assert "исправьте продукцию, количество и имена файлов руками" in str(window) and not window.buttons


def test_a_product_chosen_by_hand_is_not_a_change():
    w = Shop()
    w.db.db.execute("INSERT INTO product VALUES (3, '1050 x 795 - 0.30-/10.08.2026')")
    w.type(w.rows[0][0], product_name=3)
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
    with pytest.raises(Changed, match=r"В CRM нет строки этого заказа \(id_00077\)") as window:
        w.press(f"ГОТОВ\\{name}")
    assert "верните папку в корень дня" in str(window.value) and not window.value.buttons
    w.db.add("GAMMA", "745-605_4_gamma_job (id_00077_01).pdf", date="2026.12.05")
    with pytest.raises(Changed, match="файлы или заказчик в ней другие"):
        w.press(f"ГОТОВ\\{name}")
    w.day["ГОТОВ"] = {"BETA     4 pl": {"PDF": {"745-605_4_beta_job.pdf": None}}}
    with pytest.raises(Refusal, match="нет номера"):
        w.press("ГОТОВ\\BETA     4 pl")
    assert w.form.posts == [] and w.counter.written == []


# --- what an operator decided by hand is his ----------------------------------------------------------------

def test_a_quantity_typed_by_hand_may_be_right():
    w = Shop()                                               # the shop's own mistake: one plate is not charged
    w.type(w.rows[0][0], product_capacity="11")
    window = w.changed()
    assert str(window).startswith("Количество в CRM не то, что в папке.")
    assert "Если так и надо, ничего не делайте" in str(window) and window.buttons == RIGHT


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
    assert "какую из них менять, Switcher не знает" in str(window.value) and not window.value.buttons


def test_burning_for_a_part_of_the_plates_is_left_alone():
    w = Shop(burning=True)
    plates, burning = (r[0] for r in w.rows)
    w.type(burning, product_capacity="4")
    window = w.changed()
    assert "обжиг: в CRM 4 шт, в папке 12 шт" in str(window) and "Switcher его не трогает" in str(window)
    assert not window.buttons
    w.change(8, drop=[IN[2]])
    assert f"в строке №{plates} станет 8 шт" in str(w.changed())
    result = w.f9(FIX)
    assert w.form.changes == [(plates, 8)] and [r[2] for r in w.rows] == ["8", "4"]
    assert [(r["what"], r["quantity"], bool(r.get("fixed"))) for r in result.entry.rows] == [
        ("пластины", 8, True), ("обжиг", 4, False)]


def test_missing_burning_is_asked_about():
    w = Shop()
    w.settings.burn_classes = {"1030-790": "А1"}
    w.change(12, burning=True)
    window = w.changed()
    assert "В CRM нет строки «обжиг» этого заказа" in str(window) and window.buttons == [("Внести обжиг", SURE)]
    result = w.f9(SURE)
    assert w.sent == [("ACME LLC", "2", 12, "П")] and "12 шт + обжиг" in result.summary()


def test_burning_is_new_and_the_plates_have_changed():
    w = Shop()
    w.settings.burn_classes = {"1030-790": "А1"}
    w.change(8, drop=[IN[2]], burning=True)
    assert "Потом нажмите F9 ещё раз — внесётся обжиг 8 шт — на ACME LLC, П" in str(w.changed())
    w.f9(FIX)
    assert w.sent == []
    w.f9(SURE)
    assert w.sent == [("ACME LLC", "2", 8, "П")] and [r[2] for r in w.rows] == ["8", "8"]


def test_a_row_with_a_payment_is_not_a_deleted_one():
    # entered by hand with «Отданная сумма»: the CRM keeps active 0 for it, and 0.9.7 took it for deleted
    w = World()
    name = folder(8)
    w.day["ГОТОВ"] = {name: {"PDF": {n: None for n in IN[:2]}}}
    w.db.add("ACME LLC", CRLF.join(IN), date="2026.12.05", quantity=12, active=0)
    with pytest.raises(Changed, match="в CRM 12 шт, в папке 8 шт") as window:
        w.press(f"ГОТОВ\\{name}")
    assert window.value.buttons == RIGHT and w.form.posts == []


# --- a director deleted the row ------------------------------------------------------------------------------

def test_a_deleted_row_and_the_folder_as_it_was_is_asked_about():
    w = Shop()                                               # the whole order cancelled?
    w.delete(w.rows[0][0])
    window = w.changed()
    assert "в папке столько же, сколько было" in str(window) and "Если заказ отменили, ничего делать не нужно" in str(window)
    assert window.buttons == YES
    assert w.changed(FIX).buttons == YES                     # another window's button doesn't answer this one
    result = w.f9(SURE)
    assert w.sent == [("ACME LLC", "1", 12, "П")] and "внесено заново: ACME LLC · 1030 x 790 · 12 шт · П" in result.summary()


def test_a_deleted_row_and_a_changed_folder_is_entered_again():
    w = Shop(burning=True)
    w.change(8, drop=[IN[2]])
    plates, burning = (r[0] for r in w.rows)
    w.delete(plates)                                         # the burning is still there: put right by hand
    window = w.changed()
    assert "пластины: в CRM строку удалили (было 12 шт), в папке 8 шт" in str(window) and not window.buttons
    assert f"Исправьте руками количество обжига: 8 шт. В CRM это делается кнопкой «Изменить» у строки №{burning}" in str(window)
    w.delete(burning)
    w.form.discount_now = "15"                               # the CRM gives it anew, as on every press
    result = w.f9()
    assert w.sent == [("ACME LLC", "1", 8, "П"), ("ACME LLC", "2", 8, "П")] and w.form.sent_discount[-1] == "15"
    assert result.summary() == ("id_63215 · внесено заново: ACME LLC · 1030 x 790 · 8 шт (было 12) + обжиг · П, скидка 15 % "
                                "· 200")
    assert result.entry.company_from == f"как в прежней строке CRM №{burning}"
    with pytest.raises(Same):
        w.f9()


# --- another day ----------------------------------------------------------------------------------------------

def test_a_folder_of_another_day_is_put_right_but_entered_only_if_the_settings_allow_it():
    tomorrow = DAY + datetime.timedelta(1)
    w = Shop()
    with pytest.raises(Same):
        w.f9(today=tomorrow)
    w.change(8, drop=[IN[2]])
    assert w.changed(today=tomorrow).buttons == RIGHT        # the row keeps its date
    w.f9(FIX, today=tomorrow)
    assert [r[2] for r in w.rows] == ["8"]
    w.change(4, drop=[IN[1]])
    w.delete(w.rows[0][0])
    window = w.changed(today=tomorrow)                       # a new row would get today's
    assert "Заново внесите руками: папка от 05.12.2026" in str(window) and not window.buttons
    assert "«Вносить папки прошлых дней»" in str(window)
    w.settings.past_days = True
    w.f9(today=tomorrow)
    assert w.sent == [("ACME LLC", "1", 4, "П")]


# --- failures on the way --------------------------------------------------------------------------------------

def test_a_lost_answer_is_looked_for_in_the_crm():
    w = Shop(burning=True)
    w.change(8, drop=[IN[2]])
    plates = w.rows[0][0]
    w.form.script = ["landed", "lost"]                       # no answer to either; the plates did not change
    with pytest.raises(Refusal, match=rf"CRM не ответила \(timed out\), строка №{plates} прежняя"):
        w.f9(FIX)
    assert [r[2] for r in w.rows] == ["12", "8"] and len(w.journal.recent()) == 1
    window = w.changed()                                     # the order is still «changed»
    assert "пластины: в CRM 12 шт, в папке 8 шт" in str(window) and "обжиг: 8 шт — то же самое" in str(window)
    w.f9(FIX)
    assert [r[2] for r in w.rows] == ["8", "8"] and w.sent == []
    w.change(8, drop=[IN[1]], add=["1030-790_4_acme panch_box new.pdf"])
    w.form.script = ["lost"]                                 # only the names: the quantity proves nothing
    with pytest.raises(Refusal, match="прежняя"):
        w.f9(FIX)


def test_the_crm_refuses_the_change():
    w = Shop()
    w.change(8, drop=[IN[2]])
    w.form.script = ["refuse"]
    with pytest.raises(Refusal, match="CRM не изменила строку"):
        w.f9(FIX)
    assert w.changed().buttons == RIGHT and len(w.journal.recent()) == 1


def test_the_fuse_counts_changes_too():
    w = Shop(enabled=True)
    w.change(8, drop=[IN[2]])
    w.sent_before(19)                                        # and the one that entered the order: 20
    with pytest.raises(ctp_enter.Fuse, match="уже 20 строк"):
        w.f9(FIX)
    assert w.form.changes == [] and not w.settings.enabled
    w = Shop()
    w.change(8, drop=[IN[2]])
    w.f9(FIX)
    assert w.journal.sends_since(w.clock - datetime.timedelta(seconds=1)) == 2     # entered, then changed


def test_the_row_changes_meanwhile():
    w = Shop()
    w.change(8, drop=[IN[2]], add=["1030-790_4_acme panch_box four.pdf"])
    w.change(12)
    (number, _, _), = w.rows
    rename = w.files.rename

    def another_pc(old, new):                                # between the comparison and the change
        w.type(number, product_capacity="9")
        rename(old, new)

    w.files.rename = another_pc
    with pytest.raises(Refusal, match="этот заказ в CRM изменился. Ничего не исправлено"):
        w.f9(FIX)
    assert w.form.changes == []


def test_the_crm_is_not_read():
    w = Shop()
    w.db.fail = OSError(2003, "Can't connect")
    with pytest.raises(Refusal, match="Нет связи с базой CRM"):
        w.f9()


# --- the folder is back in the root of its day ---------------------------------------------------------------

def test_in_the_root_of_the_day_a_changed_order_is_put_right_and_the_folder_moves():
    w = Shop()
    w.change(8, drop=[IN[2]], group="")
    window = w.changed()
    assert window.entry is not None and window.buttons == RIGHT                    # the move is offered too
    result = w.f9(FIX)
    assert [r[2] for r in w.rows] == ["8"] and w.sent == []
    assert folder(8) in w.day["ГОТОВ"] and folder(8) not in w.day
    assert result.summary().endswith("→ ГОТОВ")


def test_in_the_root_of_the_day_nothing_changed_only_the_move_is_left():
    w = Shop()
    w.change(12, group="")
    with pytest.raises(NotMoved):
        w.f9()
    w.db.fail = OSError(2003, "Can't connect")               # the journal is enough for that
    with pytest.raises(NotMoved):
        w.f9()


def test_in_the_root_of_the_day_a_deleted_row_is_entered_like_any_other():
    # before: «Уже внесена …, но не перенесена» for ever, though the row was not in the CRM any more
    w = Shop(burning=True)
    w.change(8, drop=[IN[2]], group="")
    w.delete(*(r[0] for r in w.rows))
    result = w.f9()
    assert w.sent == [("ACME LLC", "1", 8, "П"), ("ACME LLC", "2", 8, "П")] and folder(8, burning=True) in w.day["ГОТОВ"]
    assert w.journal.recent()[1].deleted and result.summary().endswith("→ ГОТОВ")


def test_in_the_root_of_the_day_other_files_are_not_entered_beside_the_old_row():
    # found by random presses: every PDF replaced, the folder back in the root — nothing in the CRM had these
    # names, so F9 entered the order a second time beside its living row
    w = Shop()
    w.change(6, drop=IN, add=["1030-790_4_acme panch_crate A.pdf", "1030-790_2p_acme panch_crate B.pdf"], group="")
    window = w.changed()
    assert "в CRM 12 шт, в папке 6 шт" in str(window) and "Ни одно имя файла не совпало" in str(window)
    assert window.buttons == SAME_ORDER and "в его окне «Тот же заказ, исправить»" in w.shown()          # Shift+F9
    w.f9(FIX)
    assert w.sent == [] and [r[2] for r in w.rows] == ["6"] and folder(6) in w.day["ГОТОВ"]


def test_in_the_root_of_the_day_only_the_names_are_other_all_of_them():
    w = Shop()
    w.change(12, drop=IN, add=["1030-790_12_acme panch_crate.pdf"], group="")
    window = w.changed()
    assert str(window).startswith("Количество в CRM то же — 12 шт") and window.buttons == SAME_ORDER
    assert w.shown().startswith("Количество в CRM то же — 12 шт")                  # not «F9 will enter it»
    w.f9(FIX)
    assert w.sent == [] and "crate" in w.reader.row(4).reason and folder(12) in w.day["ГОТОВ"]


def test_a_folder_copied_with_its_number_for_a_new_order():
    # the row is the first folder's (its files are there): not to be changed, and not in the way
    w = Shop()
    w.day["ГОТОВ"][folder(4)] = {"PDF": {"1030-790_4_acme panch_bag.pdf": None}}
    w.at = f"ГОТОВ\\{folder(4)}"
    window = w.changed(FIX)
    assert "В CRM нет строки этого заказа" in str(window) and not window.buttons
    w.day[folder(4)] = w.day["ГОТОВ"].pop(folder(4))
    w.at = folder(4)
    w.f9()
    assert w.sent == [("ACME LLC", "1", 4, "П")] and [r[2] for r in w.rows] == ["12", "4"]


def test_yesterdays_folder_copied_with_its_number():
    w = Shop()                                               # its row is yesterday's, and so is its folder
    w.type(4, date="2026.12.04")
    w.disk.tree["2026"]["ДЕКАБРЬ"]["4.12.26"] = {"Готов": {"на машинах": w.day.pop("ГОТОВ")}}
    w.day[folder(4)] = {"PDF": {"1030-790_4_acme panch_bag.pdf": None}}
    w.at = folder(4)
    w.f9()
    assert w.sent == [("ACME LLC", "1", 4, "П")] and [r[2] for r in w.rows] == ["12", "4"]


def test_the_same_number_and_client_and_no_folder_to_tell_whose_the_row_is():
    w = Shop()
    w.day.pop("ГОТОВ")                                       # the first folder is not there any more
    w.day[folder(4)] = {"PDF": {"1030-790_4_acme panch_bag.pdf": None}}
    w.at = folder(4)
    window = w.changed()
    assert window.buttons == SAME_ORDER
    assert "Если это другой заказ, уберите из имени папки номер «(id_63215)» и нажмите F9" in str(window)
    w.day["ACME     4 pl"] = w.day.pop(folder(4))            # as told: an order has a number of its own
    w.at = "ACME     4 pl"
    w.f9()
    assert w.sent == [("ACME LLC", "1", 4, "П")] and "ACME   (id_63216)     4 pl" in w.day["ГОТОВ"]


def test_two_folders_with_the_number_and_the_row_names_neither():
    # found by random presses of a careless operator: the first folder's files were all replaced, the second is a
    # copy of it — the first button would have put the second order into the first one's row
    w = Shop()
    w.change(6, drop=IN, add=["1030-790_6_acme panch_crate.pdf"])
    first = w.at
    w.day[folder(4)] = {"PDF": {"1030-790_4_acme panch_bag.pdf": None}}
    for w.at in (folder(4), first):
        for answer in ("", FIX, SURE):
            window = w.changed(answer)
            assert "Чья это строка в CRM, Switcher не знает" in str(window) and not window.buttons
    assert f"папка с номером id_63215 есть ещё одна: «{folder(4)}»" in str(window)
    assert "Если заказ тот же, исправьте строку №4 в CRM руками" in str(window)
    assert "уберите из имени папки номер «(id_63215)»" in str(window)
    w.day["ACME     4 pl"] = w.day.pop(folder(4))            # as told
    w.at = "ACME     4 pl"
    w.f9()
    assert w.sent == [("ACME LLC", "1", 4, "П")] and "ACME   (id_63216)     4 pl" in w.day["ГОТОВ"]
    w.at = first
    assert w.changed().buttons == SAME_ORDER                 # now there is no doubt whose the row is


def test_only_the_burning_is_left_and_every_file_is_new():
    # found by random presses: a director deleted the plates' row, the files were replaced
    w = Shop(burning=True)
    w.delete(w.rows[0][0])
    w.change(12, drop=IN, add=["1030-790_12_acme panch_crate.pdf"], group="")
    window = w.changed(SURE)
    assert not window.buttons and "перенесите папку в «ГОТОВ» и нажмите F9 там — внесётся пластины 12 шт" in str(window)
    w.change(12, group="ГОТОВ")
    assert w.changed().buttons == [("Внести пластины", SURE)]
    w.f9(SURE)
    assert w.sent == [("ACME LLC", "1", 12, "П")] and [r[1] for r in w.rows] == ["2", "1"]      # no second burning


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
    window = w.changed()
    assert "пластины: в CRM 12 шт, в папке 16 шт" in str(window) and "Потом нажмите F9 ещё раз — внесётся обжиг 16 шт" in str(window)
    w.f9(FIX)
    assert [r[2] for r in w.rows] == ["16"]
    w.at = f"ГОТОВ\\{w.at}"
    w.f9(SURE)
    assert w.sent[2:] == [("ACME LLC", "2", 16, "П")] and [r[2] for r in w.rows] == ["16", "16"]


def test_plates_and_burning_with_different_names_in_the_crm():
    # found by random presses: every file replaced, the burning put right, no answer about the plates — the
    # plates' row (old names) was taken for another order's and could be entered a second time beside it
    w = Shop(burning=True)
    plates, burning = (r[0] for r in w.rows)
    w.change(8, drop=IN, add=["1030-790_8_acme panch_crate.pdf"], group="")
    w.form.script = ["ok", "lost"]
    with pytest.raises(Refusal, match=f"строка №{plates} прежняя"):
        w.f9(FIX)
    assert [r[2] for r in w.rows] == ["12", "8"] and "crate" in w.reader.row(burning).reason
    for journal in (w.journal, Journal(sqlite3.connect(":memory:"))):              # this PC, and another one
        w.journal = journal
        window = w.changed()
        assert "пластины: в CRM 12 шт, в папке 8 шт" in str(window) and window.buttons == SAME_ORDER
    w.day[folder(4)] = {"PDF": {"1030-790_4_acme panch_bag.pdf": None}}            # a copy of the folder
    mine, w.at = w.at, folder(4)
    assert not w.changed(FIX).buttons                                              # not its row to change
    del w.day[folder(4)]
    w.at = mine
    w.f9(FIX)
    assert [r[2] for r in w.rows] == ["8", "8"] and w.sent == []


def test_a_changed_folder_that_was_entered_by_hand():
    crm = FakeCrm()
    crm.add("ACME LLC", CRLF.join(IN), date="2026.12.05", quantity=12)
    disk = disk_with(folder(8), IN[:2])

    def show():
        return ctp_run.describe(ctp_run.preview(f"{DAY_PATH}\\{folder(8)}", settings(), disk, today=DAY,
                                                reader=reader_for(crm)))

    assert "в CRM 12 шт, в папке 8 шт" in show() and "Нажмите F9 на этой папке и в его окне «Исправить в CRM»" in show()
    crm.db.execute("DELETE FROM service")
    crm.add("ACME LLC", IN[0], date="2026.12.05", quantity=4)
    crm.add("ACME LLC", IN[1], date="2026.12.05", quantity=4)                      # by hand in two rows
    with pytest.raises(Refusal, match="Уже в CRM — второй раз не вношу"):
        show()


# --- the journal -----------------------------------------------------------------------------------------------

def test_our_row_is_found_by_its_number_whatever_its_text():
    w = Shop()
    number = w.rows[0][0]
    w.type(number, reason="пластины, исправлено")
    window = w.changed()                                     # not «deleted»: it is there, only its text is other
    assert "12 шт — то же самое" in str(window) and window.buttons == RIGHT
    w.type(number, company=w.db.company("GAMMA"))
    window = w.changed()                                     # number 4 of another CRM (a test copy): asked
    assert "Строку этого заказа в CRM удалили" in str(window) and window.buttons == YES


def test_entered_keeps_both_entries():
    w = Shop()
    w.change(8, drop=[IN[2]], group="ГОТОВ\\НА МАШИНАХ")
    w.f9(FIX)
    right, first = w.journal.recent()
    assert first.crm_rows == right.crm_rows and not first.deleted
    assert "исправлено в CRM" in ctp_enter.entry_line(right) and "8 шт (было 12)" in ctp_enter.entry_line(right)
    assert "№4, сумма 8 000 (исправлена)" in ctp_enter.entry_details(right)
    assert right.where == f"{DAY_PATH}\\{w.at}"
    back = ctp_enter.take_back(right, w.disk, w.files, w.journal)                 # from НА МАШИНАХ, not into ГОТОВ
    assert back == f"{DAY_PATH}\\{folder(8)}" and folder(8) in w.day
    w.at = folder(8)
    w.delete(4)
    w.f9()
    again, right, first = w.journal.recent()
    assert first.deleted and right.deleted and not again.deleted
    assert ctp_enter.entry_line(first).endswith("— в CRM удалена")
    assert "потом удалена в CRM" in ctp_enter.entry_details(first)


# --- Shift+F9 ---------------------------------------------------------------------------------------------------

def test_shift_f9_compares_and_changes_nothing():
    w = Shop()
    assert w.shown().startswith("В CRM то же самое, вносить нечего.")
    w.change(8, drop=[IN[2]])
    text = w.shown()
    assert "в CRM 12 шт, в папке 8 шт" in text and "Нажмите F9 на этой папке и в его окне «Исправить в CRM»" in text
    assert w.sent == [] and w.form.changes == [] and [r[2] for r in w.rows] == ["12"]
    with pytest.raises(Refusal, match="заполните «Чтение CRM»"):
        ctp_run.preview(f"{DAY_PATH}\\{w.at}", w.settings, w.disk, today=DAY)
