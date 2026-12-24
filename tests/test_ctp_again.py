"""F9 on a folder entered before (switcher/ctp_again.py, ctp_enter._again and _put_right).

The owner, 24.12.2026: «если в папке "ГОТОВ" или "НА МАШИНАХ" нажимали опять F9, то сверялось с программой и
заносило заново, если id повторяется, а количество поменялось. Бывает, клиенты отменяют один заказ из
нескольких. Может название файлов поменяться и количество тоже»; and then: «Операторы не имеют права удалять,
они могут только менять существующее».

And: «А если оператор внёс с неправильными размерами? И хочет исправить».

The share, the CRM's database and its forms are the fakes of test_ctp_enter; every name is made up.  The fakes
do what the shop's CRM does (read in its code, and tried against it with a made-up database).
"""

import datetime
import sqlite3
import sys

import pytest
from test_ctp import DAY, DAY_PATH, ROOT, disk_with, settings
from test_ctp_enter import World
from test_ctp_reader import CRLF, FakeCrm, reader_for

from switcher import ctp, ctp_again, ctp_enter, ctp_run
from switcher.ctp import ID_TAG, Refusal
from switcher.ctp_enter import FIX, SURE, Changed, Journal, NotMoved, Same

RIGHT = [("Исправить в CRM", FIX)]
SAME_ORDER = [("Тот же заказ, исправить", FIX)]
YES = [("Внести заново", SURE)]
NAMES = [f"1030-790_4_acme panch_box {n}.pdf" for n in ("one", "three", "two")]
IN = [n.replace(".pdf", f" (id_63215_0{i}).pdf") for i, n in enumerate(NAMES, 1)]      # as F9 numbers them
SMALLER = [n.replace("1030-790", "745-605") for n in IN]                             # the same jobs, another plate
SMALL, BURN_SMALL = "745 x 605 - 0.30-/10.08.2026", "обжиг офсет. форм А2"           # products 3 and 4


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

    def small_plates_too(self):
        """The CRM sells the smaller plates as well (and burning for them)."""
        self.db.db.executemany("INSERT INTO product (id, product_name) VALUES (?, ?)", [(3, SMALL), (4, BURN_SMALL)])
        self.settings.burn_classes = {"1030-790": "А1", "745-605": "А2"}
        return self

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


def copied_from(w, day, month="ДЕКАБРЬ"):
    """The entered folder lies in ``day`` (and was entered then), and today's day begins empty."""
    date = f"20{day[-2:]}.{int(day.split('.')[1]):02d}.{int(day.split('.')[0]):02d}"
    w.type(4, date=date)
    w.disk.tree["2026"].setdefault(month, {})[day] = {"ГОТОВ": w.day.pop("ГОТОВ")}
    entry = w.journal.recent()[0]
    w.journal.update(entry, **{k: getattr(entry, k).replace("ДЕКАБРЬ\\5.12.26", f"{month}\\{day}")
                               for k in ("folder_before", "folder", "folder_done")})


NOT_KNOWN = "Switcher не знает, чья это строка в CRM, и ничего не менял."


def test_the_job_in_a_name():
    # the size, the plates and the number are what is put right; the client alone says nothing (he has many jobs)
    assert ctp_again.jobs([IN[0], SMALLER[0], NAMES[0].replace("_4_", "_cmyk_").replace(" one", "  One")]) == {"acme panch_box one"}
    assert ctp_again.jobs(["1030-790_4_acme (id_63215_01).pdf", "1030-790_4_acme_.pdf", "scan.pdf"]) == set()


# --- one job of several is cancelled ------------------------------------------------------------------------

@pytest.mark.parametrize("group", ["ГОТОВ", "ГОТОВ\\НА МАШИНАХ"])
def test_a_cancelled_job_is_put_right_in_the_same_row(group):
    w = Shop()
    w.change(8, drop=[IN[2]], group=group)
    (number, _, _), = w.rows

    window = w.changed()
    text = str(window)
    assert "пластины: в CRM 12 шт, в папке 8 шт" in text and f"Есть в CRM, а в папке нет:\n  {IN[2]}" in text
    assert f"Нажмите «Исправить в CRM»: в строке №{number} будет 8 шт вместо 12 и новые имена файлов." in text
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
    assert (f"Нажмите «Исправить в CRM», и в CRM будет:\n  пластины, строка №{plates}: 8 шт вместо 12 и новые имена файлов\n"
            f"  обжиг, строка №{burning}: 8 шт вместо 12 и новые имена файлов\n") in str(w.changed())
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
            "она получит свой номер") in str(window)                          # its PDFs have no numbers yet
    assert window.buttons == SAME_ORDER
    w.f9(FIX)
    assert w.sent == [] and [r[2] for r in w.rows] == ["6"]


def test_other_names_and_the_same_quantity():
    w = Shop()
    w.change(12, drop=[IN[2]], add=["1030-790_4_acme panch_box 2 new.pdf"])
    window = w.changed()
    assert str(window).startswith("Количество в CRM то же — 12 шт, поменялись только имена файлов.")
    assert "будут новые имена файлов.\nКоличество и сумма не изменятся" in str(window) and window.buttons == RIGHT
    assert f"Есть в CRM, а в папке нет:\n  {IN[2]}" in str(window) and "box 2 new (id_63215_03).pdf" in str(window)
    result = w.f9(FIX)
    assert [r[2] for r in w.rows] == ["12"] and "box 2 new (id_63215_03).pdf" in w.reader.row(w.rows[0][0]).reason
    assert "исправлено в CRM: ACME LLC · 1030 x 790 · 12 шт · П" in result.summary()


# --- entered with a wrong size --------------------------------------------------------------------------------

def test_a_wrong_size_in_the_names_is_put_right_in_the_same_row():
    # «А если оператор внёс с неправильными размерами? И хочет исправить»
    w = Shop().small_plates_too()
    w.change(12, drop=IN, add=SMALLER)
    (number, _, _), = w.rows
    window = w.changed()
    assert "пластины: 12 шт; продукция в CRM 1030 x 790 - 0.30, по файлам 745 x 605 - 0.30" in str(window)
    assert (f"в строке №{number} будет 745 x 605 - 0.30 вместо 1030 x 790 - 0.30 и новые имена файлов.\nНовая строка не "
            "появится") in str(window)
    assert "Ни одно имя" not in str(window) and window.buttons == RIGHT              # the same jobs: the same order
    result = w.f9(FIX)
    assert w.form.changes == [(number, 12, "3")] and w.sent == [] and w.rows == [(number, "3", "12")]
    assert w.reader.row(number).reason == CRLF.join(SMALLER)
    assert "исправлено в CRM: ACME LLC · 745 x 605 (было 1030 x 790) · 12 шт · П" in result.summary()
    assert f"{SMALL} (была 1030 x 790 - 0.30-/10.08.2026)" in ctp_enter.entry_details(result.entry)
    with pytest.raises(Same, match="745 x 605 · 12 шт"):
        w.f9()


@pytest.mark.parametrize("group", ["ГОТОВ", ""])
@pytest.mark.parametrize("this_pc", [True, False])
def test_a_wrong_size_a_cancelled_job_and_burning(group, this_pc):
    w = Shop(burning=True).small_plates_too()
    w.change(8, drop=IN, add=SMALLER[:2], group=group)
    if not this_pc:
        w.journal = Journal(sqlite3.connect(":memory:"))
    plates, burning = (r[0] for r in w.rows)
    window = w.changed()
    assert f"пластины, строка №{plates}: 8 шт вместо 12, 745 x 605 - 0.30 вместо 1030 x 790 - 0.30 и новые" in str(window)
    assert f"обжиг, строка №{burning}: 8 шт вместо 12, {BURN_SMALL} вместо обжиг офсет. форм А1 и новые" in str(window)
    w.f9(FIX)
    assert w.rows == [(plates, "3", "8"), (burning, "4", "8")] and w.sent == []
    assert folder(8, burning=True) in w.day["ГОТОВ"]


def test_a_wrong_product_chosen_by_hand():
    w = Shop().small_plates_too()
    number = w.rows[0][0]
    w.type(number, product_name=3)
    window = w.changed()
    assert str(window).startswith("Продукция в CRM не та, что по файлам.") and window.buttons == RIGHT
    assert "Если так и надо, ничего не делайте. Если ошибка в размере у самих файлов, переименуйте их." in str(window)
    assert f"в строке №{number} будет 1030 x 790 - 0.30 вместо 745 x 605 - 0.30.\n" in str(window)
    w.f9(FIX)
    assert w.rows == [(number, "1", "12")] and w.reader.row(number).reason == CRLF.join(IN)


def test_only_the_product_of_the_burning_is_wrong():
    w = Shop(burning=True).small_plates_too()
    plates, burning = (r[0] for r in w.rows)
    w.type(burning, product_name=4)
    assert f"в строке №{burning} будет обжиг офсет. форм А1 вместо {BURN_SMALL}." in str(w.changed())
    w.f9(FIX)
    assert w.form.changes == [(burning, 12, "2")] and w.rows == [(plates, "1", "12"), (burning, "2", "12")]


@pytest.mark.parametrize("product", [
    "1030 x 790 - 0.30-/01.12.2026",            # a newer price list
    "790 x 1030 - 0,30",                        # the other way round
    "Offset Plastina 1050",                     # not a size: an operator knows why
])
def test_a_product_that_is_not_another_one(product):
    w = Shop()
    w.db.db.execute("INSERT INTO product (id, product_name, status) VALUES (3, ?, 0)", (product,))
    w.type(w.rows[0][0], product_name=3)
    with pytest.raises(Same):
        w.f9()


def test_no_product_for_the_size_in_the_names():
    w = Shop()
    w.change(12, drop=IN, add=SMALLER)
    window = w.changed()
    assert "Размер в именах файлов другой: в CRM 1030-790, в папке 745-605. Какая для него продукция, Switcher не знает" in str(window)
    assert ("добавьте формат в настройках Switcher. Или исправьте руками. В CRM это делается кнопкой «Изменить» у строки "
            "№4.") in str(window)
    assert not window.buttons
    w.settings.products = {"745-605": "1030 x 790 - 0.30"}                           # it is charged as the larger one
    assert str(w.changed()).startswith("Количество в CRM то же — 12 шт, поменялись только имена файлов.")


def test_no_product_and_only_the_quantity_has_changed():
    w = Shop()                                               # two products of the size: which one, F9 can't tell now
    w.db.db.execute("INSERT INTO product (id, product_name) VALUES (3, '1030 x 790 - 0.30-/01.12.2026')")
    with pytest.raises(Same):
        w.f9()
    w.change(8, drop=[IN[2]])
    w.f9(FIX)
    assert w.form.changes == [(4, 8)]                        # the product stays as it is


def test_several_rows_and_a_wrong_size():
    w = World()
    w.day["ГОТОВ"] = {folder(12): {"PDF": {n: None for n in SMALLER}}}
    w.db.db.execute("INSERT INTO product (id, product_name) VALUES (3, ?)", (SMALL,))
    w.db.add("ACME LLC", CRLF.join(IN[:2]), date="2026.12.05", quantity=8)
    w.db.add("ACME LLC", IN[2], date="2026.12.05", quantity=4)
    with pytest.raises(Changed, match="чтобы вместе было 12 шт 745 x 605 - 0.30") as window:
        w.press(f"ГОТОВ\\{folder(12)}")
    assert not window.value.buttons


def test_a_wrong_size_and_burning_for_a_part_of_the_plates():
    w = Shop(burning=True).small_plates_too()
    plates, burning = (r[0] for r in w.rows)
    w.type(burning, product_capacity="4")
    w.change(12, drop=IN, add=SMALLER)
    assert f"нужна «{BURN_SMALL}», исправьте строку №{burning} руками" in str(w.changed())
    w.f9(FIX)
    assert w.rows == [(plates, "3", "12"), (burning, "2", "4")]


def test_the_product_did_not_change_in_the_crm():
    w = Shop().small_plates_too()
    w.change(12, drop=IN, add=SMALLER)
    w.form.script = ["lost"]
    with pytest.raises(Refusal, match="CRM не ответила .* прежняя"):
        w.f9(FIX)
    w.form.script = ["landed"]                               # no answer, but it did
    assert "745 x 605 (было 1030 x 790)" in w.f9(FIX).summary()
    w = Shop().small_plates_too()
    w.change(12, drop=IN, add=SMALLER)
    w.form.change_service = lambda *a: None                  # «changed», it says
    with pytest.raises(Refusal, match="количество или продукция в ней прежние"):
        w.f9(FIX)
    assert len(w.journal.recent()) == 1


def test_a_wrong_size_when_only_the_burning_is_left():
    w = Shop(burning=True).small_plates_too()                # a director deleted the plates' row
    plates, burning = (r[0] for r in w.rows)
    w.delete(plates)
    w.change(12, drop=IN, add=SMALLER, group="")
    window = w.changed()
    assert f"Исправьте руками обжиг: 12 шт {BURN_SMALL}. В CRM это делается кнопкой «Изменить» у строки №{burning}" in str(window)
    w.type(burning, product_name=4)                          # as told; its file names stay the old ones
    assert w.changed().buttons == [("Внести пластины", SURE)]
    w.f9(SURE)
    assert w.sent == [("ACME LLC", "3", 12, "П")] and [r[1] for r in w.rows] == ["4", "3"]       # no second burning


def test_the_same_plates_written_in_another_way():
    # not one name in common, the same job, quantity and size: before the window F9 would have entered it again
    w = Shop()
    w.change(12, drop=IN, add=[n.replace("_4_", "_cmyk_") for n in IN], group="")
    w.journal = Journal(sqlite3.connect(":memory:"))
    window = w.changed()
    assert "Количество и сумма не изменятся" in str(window) and window.buttons == RIGHT
    w.f9(FIX)
    assert w.sent == [] and "cmyk" in w.reader.row(4).reason and folder(12) in w.day["ГОТОВ"]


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
    assert f"в строке №{plates} будет 8 шт вместо 12" in str(w.changed())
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
    assert f"Исправьте руками обжиг: 8 шт. В CRM это делается кнопкой «Изменить» у строки №{burning}" in str(window)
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
    # the row is the first folder's (its files are there): not to be changed.  Before 0.9.9 the copy was entered
    # without a word; it may be the same order put right in a copy
    w = Shop()
    w.day["ГОТОВ"][folder(4)] = {"PDF": {"1030-790_4_acme panch_bag.pdf": None}}
    w.at = f"ГОТОВ\\{folder(4)}"
    window = w.changed(FIX)
    assert "уже есть строка того же заказчика" in str(window) and not window.buttons
    w.day[folder(4)] = w.day["ГОТОВ"].pop(folder(4))
    w.at = folder(4)
    assert w.changed(FIX).buttons == [("Внести", SURE)]
    w.f9(SURE)
    assert w.sent == [("ACME LLC", "1", 4, "П")] and [r[2] for r in w.rows] == ["12", "4"]


def test_yesterdays_folder_copied_with_its_number():
    w = Shop()                                               # its row is yesterday's, and so is its folder
    w.type(4, date="2026.12.04")
    w.disk.tree["2026"]["ДЕКАБРЬ"]["4.12.26"] = {"Готов": {"на машинах": w.day.pop("ГОТОВ")}}
    w.day[folder(4)] = {"PDF": {"1030-790_4_acme panch_bag.pdf": None}}
    w.at = folder(4)
    assert "«4.12.26\\Готов\\на машинах\\" in str(w.changed())
    w.f9(SURE)
    assert w.sent == [("ACME LLC", "1", 4, "П")] and [r[2] for r in w.rows] == ["12", "4"]


def test_a_repeat_order_with_burning_copied_on_another_pc():
    # found by random presses: entered before the days F9 compares, the plates were taken for entered, and only
    # the burning of the repeat order went into the CRM
    w = Shop(burning=True)
    w.delete(w.rows[1][0])
    copied_from(w, "20.11.26", "НОЯБРЬ")
    w.journal = Journal(sqlite3.connect(":memory:"))
    w.day[folder(12, burning=True)] = {"PDF": {n: None for n in IN}}
    w.at = folder(12, burning=True)
    with pytest.raises(Refusal, match="уже есть строка, внесённая раньше") as why:
        w.f9()
    assert "(строка №4)" in str(why.value) and "внесите остальное (обжиг 12 шт) в CRM руками" in str(why.value)
    assert "Если это новый заказ, а папку скопировали вместе с номером, уберите" in str(why.value) and w.sent == []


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
            assert "Switcher не знает, чья это строка в CRM, и ничего не менял" in str(window) and not window.buttons
    assert (f"Ни одно имя файла не совпало. С номером id_63215 есть ещё одна папка: «5.12.26\\{folder(4)}». Строка в CRM "
            "может быть и не этой папки.") in str(window)
    assert "Если это один заказ в разных папках, исправьте строку №4 в CRM руками" in str(window)
    assert "уберите из имени папки номер «(id_63215)»" in str(window)
    w.day["ACME     4 pl"] = w.day.pop(folder(4))            # as told
    w.at = "ACME     4 pl"
    w.f9()
    assert w.sent == [("ACME LLC", "1", 4, "П")] and "ACME   (id_63216)     4 pl" in w.day["ГОТОВ"]
    w.at = first
    assert w.changed().buttons == SAME_ORDER                 # now there is no doubt whose the row is


@pytest.mark.parametrize("day, month", [("4.12.26", "ДЕКАБРЬ"), ("5.11.26", "НОЯБРЬ")])
@pytest.mark.parametrize("files", [IN[:2], IN[:2] + ["1030-790_4_acme panch_bag.pdf"], IN])
def test_a_repeat_order_copied_with_its_number_and_some_of_the_files(files, day, month):
    # 0.9.8 offered «Исправить в CRM»: the first order's row would have got the second one's plates
    w = Shop()
    copied_from(w, day, month)
    name = folder(4 * len(files))
    w.day[name] = {"PDF": {n: None for n in files}}
    w.at = name
    for answer in ("", FIX, SURE):
        window = w.changed(answer)
        assert str(window).startswith(NOT_KNOWN) and not window.buttons and window.entry is None
    assert f"С номером id_63215 есть ещё одна папка: «{day}\\ГОТОВ\\{folder(12)}»" in str(window)
    assert ("Если это новый заказ, а папку скопировали вместе с номером, уберите из имени папки номер «(id_63215)», а из "
            "имён PDF такие же и нажмите F9") in str(window)
    del w.day[name]                                          # as told
    name = name.replace("   (id_63215)", "")
    w.day[name] = {"PDF": {ID_TAG.sub("", n).replace(" .pdf", ".pdf"): None for n in files}}
    w.at = name
    w.f9()
    assert w.sent == [("ACME LLC", "1", 4 * len(files), "П")] and w.reader.row(4).quantity == "12"


def test_an_old_row_of_this_pc_and_the_old_folder_is_gone():
    w = Shop()
    copied_from(w, "5.11.26", "НОЯБРЬ")
    w.disk.tree["2026"].pop("НОЯБРЬ")                        # the archive is elsewhere
    w.day[folder(8)] = {"PDF": {n: None for n in IN[:2]}}
    w.at = folder(8)
    window = w.changed(FIX)
    assert "Строка №4 внесена 05.11.2026, а папка от 05.12.2026." in str(window) and not window.buttons
    assert "Если заказ тот же, исправьте строку №4 в CRM руками" in str(window)
    w.day.clear()
    w.day["ГОТОВ"] = {folder(12): {"PDF": {n: None for n in IN}}}                    # nothing differs
    w.at = f"ГОТОВ\\{folder(12)}"
    assert "Если заказ тот же, он уже в CRM." in str(w.changed())


def test_a_folder_carried_over_to_the_next_day_is_the_same_order():
    w = Shop()
    copied_from(w, "4.12.26")
    w.disk.tree["2026"]["ДЕКАБРЬ"]["4.12.26"] = {}
    w.day["ГОТОВ"] = {folder(8): {"PDF": {n: None for n in IN[:2]}}}
    w.at = f"ГОТОВ\\{folder(8)}"
    assert w.changed().buttons == RIGHT


def test_an_order_divided_into_two_folders():
    # 0.9.8 offered to leave only the first folder's plates in the row; the second one's were never charged
    w = Shop()
    w.change(8, drop=[IN[2]])
    w.day["ГОТОВ"]["НА МАШИНАХ"] = {folder(4): {"PDF": {IN[2]: None}}}
    for w.at in (f"ГОТОВ\\{folder(8)}", f"ГОТОВ\\НА МАШИНАХ\\{folder(4)}"):
        window = w.changed(FIX)
        assert str(window).startswith(NOT_KNOWN) and not window.buttons
        assert "Если это один заказ в разных папках, исправьте строку №4 в CRM руками (кнопка «Изменить»)." in str(window)


@pytest.mark.parametrize("again", [[n.replace("_4_", "_5_") for n in SMALLER],     # the same jobs …
                                   ["745-605_15_acme panch_crate.pdf"]])           # … and not one in common
def test_the_size_is_put_right_in_a_copy_and_the_first_folder_is_left(again):
    # 0.9.8 entered the copy as an order of its own, and the company paid twice
    w = Shop().small_plates_too()
    w.day[folder(15)] = {"PDF": {n: None for n in again}}
    first, w.at = w.at, folder(15)
    window = w.changed()
    assert str(window).startswith("С номером id_63215 в CRM уже есть строка того же заказчика:\n  05.12.2026, ACME LLC")
    assert f"С этим номером есть ещё одна папка: «5.12.26\\{first}»" in str(window) and "(строка №4)" in str(window)
    assert ("уберите другую папку или номер из её имени и нажмите F9 ещё раз: Switcher исправит строку №4, новая не "
            "появится") in str(window)
    assert window.buttons == [("Внести", SURE)] and "в его окне «Внести»" in w.shown()
    node = w.day.pop(folder(15))                             # in ГОТОВ F9 enters nothing the CRM hasn't seen
    w.day["ГОТОВ"]["НА МАШИНАХ"] = {folder(15): node}
    w.at = f"ГОТОВ\\НА МАШИНАХ\\{folder(15)}"
    window = w.changed(SURE)
    assert "верните эту папку в корень дня и нажмите F9 там: добавится новая строка" in str(window) and not window.buttons
    w.day["ГОТОВ"].pop(folder(12))                           # the first folder goes away, as told
    assert w.changed().buttons in (RIGHT, SAME_ORDER)
    w.f9(FIX)
    assert w.rows == [(4, "3", "15")] and w.sent == []


def test_one_job_on_two_sizes_of_plate():
    # F9 takes one size a folder: the operator divides the order, and both folders have its number
    w = Shop().small_plates_too()
    w.day[folder(4)] = {"PDF": {SMALLER[0]: None}}
    first, w.at = w.at, folder(4)
    assert w.changed().buttons == [("Внести", SURE)]
    w.f9(SURE)
    assert w.rows == [(4, "1", "12"), (5, "3", "4")] and folder(4) in w.day["ГОТОВ"]
    second = f"ГОТОВ\\{folder(4)}"
    for journal in (w.journal, Journal(sqlite3.connect(":memory:"))):              # this PC, and another one
        w.journal = journal
        for w.at in (first, second):
            with pytest.raises(Same):
                w.f9()
    w.at = first
    w.change(8, drop=[IN[2]])
    w.f9(FIX)
    assert w.rows == [(4, "1", "8"), (5, "3", "4")]          # each folder has a row of its own


def test_two_folders_with_the_number_and_one_row_change_nothing():
    # found by random presses: an order divided into two folders, the second one's PDF then exported again under
    # another name — nothing said that the row was for its plates too
    w = Shop()
    w.change(8, drop=[IN[2]])
    w.day["ГОТОВ"]["НА МАШИНАХ"] = {folder(4): {"PDF": {"1030-790_4_acme panch_lid.pdf": None}}}
    window = w.changed(FIX)
    assert str(window).startswith(NOT_KNOWN) and "Строка в CRM может быть и не этой папки." in str(window) and not window.buttons
    w.day["ГОТОВ"]["НА МАШИНАХ"] = {}
    assert w.changed().buttons == RIGHT


def test_three_folders_with_the_number_and_two_rows():
    # found by random presses: a copy put right and entered beside the first folder, then copied for a repeat
    # order.  Both rows seemed to be the first folder's, and the copy of the copy was offered the free one
    w = Shop().small_plates_too()
    w.db.add("ACME LLC", SMALLER[0], date="2026.12.05", product=3, quantity=4)
    w.day["ГОТОВ"]["НА МАШИНАХ"] = {folder(4): {"PDF": {IN[0]: None}}}               # its size is put right once more
    w.day[folder(4)] = {"PDF": {"1030-790_4_acme panch_lid.pdf": None}}
    w.at = folder(4)
    window = w.changed(FIX)
    assert str(window).startswith(NOT_KNOWN) and not window.buttons
    assert f"есть ещё папки: «5.12.26\\ГОТОВ\\{folder(12)}» и «5.12.26\\ГОТОВ\\НА МАШИНАХ\\{folder(4)}»" in str(window)


def test_the_burning_left_from_another_folder():
    # found by random presses: the first folder is burnt no more, its row waits for a director; the job is the same
    w = Shop(burning=True)
    w.change(12, drop=IN, add=[n.replace("box", "lid") for n in IN], burning=False)
    w.f9(FIX)                                                # the plates' names; the burning's row keeps the old ones
    again = [n.replace("_4_", "_cmyk_") for n in IN]
    w.db.add("ACME LLC", CRLF.join(again), date="2026.12.05", quantity=12)         # a repeat order in a copy …
    w.day["ГОТОВ"]["НА МАШИНАХ"] = {folder(8, burning=True): {"PDF": {n: None for n in again[:2]}}}
    w.at = f"ГОТОВ\\НА МАШИНАХ\\{folder(8, burning=True)}"                         # … and one job of it is cancelled
    window = w.changed(FIX)
    assert str(window).startswith(NOT_KNOWN) and not window.buttons
    w.day["ГОТОВ"].pop(folder(12))
    assert w.changed().buttons == RIGHT


def test_another_clients_folder_with_the_number_is_no_matter():
    w = Shop()
    beta = "1030-790_4_beta_lid (id_63215_01).pdf"
    w.day["BETA   (id_63215)     4 pl"] = {"PDF": {beta: None}}                                        # not entered yet
    w.change(8, drop=[IN[2]])
    assert w.changed().buttons == RIGHT
    w.db.add("BETA ONE", beta, date="2026.12.05")            # and its row is not for a copy of this client
    assert w.changed().buttons == RIGHT
    w.day[folder(4)] = {"PDF": {"1030-790_4_acme panch_lid.pdf": None}}
    window = w.changed()
    assert not window.buttons and "BETA" not in str(window)


@pytest.mark.parametrize("late, found", [(ctp_again.ENTERED_LATE, True), (ctp_again.ENTERED_LATE + 1, False)])
def test_how_far_back_the_other_folders_are_looked_for(late, found):
    w = Shop()                                               # a folder of a past day, entered days later
    day = DAY - datetime.timedelta(late)
    w.disk.tree["2026"]["НОЯБРЬ"] = {f"{day.day}.{day.month}.26": {folder(4): {"PDF": {IN[2]: None}}}}
    w.change(8, drop=[IN[2]])
    assert bool(w.changed().buttons) != found
    entry = w.journal.recent()[0]                            # where this PC entered it, the journal knows
    w.journal.update(entry, folder_done=f"{ROOT}\\2026\\НОЯБРЬ\\{day.day}.{day.month}.26\\{folder(4)}")
    assert not w.changed().buttons


@pytest.mark.skipif(sys.platform != "win32", reason="the share's paths are Windows ones")
def test_on_a_real_disk_a_folder_is_not_another_one_to_itself(tmp_path):
    day = tmp_path / "2026" / "ДЕКАБРЬ" / "5.12.26"
    mine, copy = day / "ГОТОВ" / "НА МАШИНАХ" / folder(8), day / folder(12)
    for path, files in ((mine, IN[:2]), (copy, IN)):
        (path / "PDF").mkdir(parents=True)
        for name in files:
            (path / "PDF" / name).write_bytes(b"")
    disk = ctp.LocalDisk()
    order = ctp.read_order(str(mine).upper(), [str(tmp_path)], disk, today=DAY)
    days = {DAY, DAY + datetime.timedelta(40), DAY - datetime.timedelta(20)}         # a year and a month not there
    assert ctp_again.folders_with_the_number(order, days, disk) == {f"5.12.26\\{folder(12)}": [n.casefold() for n in IN]}
    copy.rename(copy.with_name(folder(12, number=False)))
    assert ctp_again.folders_with_the_number(order, days, disk) == {}


def test_burning_is_not_added_while_it_is_not_known_whose_the_plates_are():
    w = Shop().small_plates_too()
    w.change(12, burning=True)
    w.day["ГОТОВ"]["НА МАШИНАХ"] = {folder(12): {"PDF": {n: None for n in IN}}}
    for answer in ("", SURE):
        window = w.changed(answer)
        assert "обжиг: в CRM нет, в папке 12 шт" in str(window) and not window.buttons
        assert "Если это один заказ в разных папках, внесите руками обжиг 12 шт — на ACME LLC, П." in str(window)
    w.change(16, add=["1030-790_4_acme panch_lid.pdf"], burning=True)
    assert "исправьте строку №4 в CRM руками (кнопка «Изменить») и внесите руками обжиг 16 шт" in str(w.changed())


def test_the_plates_are_in_the_row_of_the_other_folder():
    # found by random presses: the burning was this folder's, the plates' row another's by its files — the button
    # «Внести пластины» said nothing about it
    w = Shop(burning=True).small_plates_too()
    plates, burning = (r[0] for r in w.rows)
    w.day["ГОТОВ"]["НА МАШИНАХ"] = {folder(12): {"PDF": {n: None for n in IN}}}      # the copy that was left
    w.change(12, drop=IN, add=SMALLER)
    w.type(burning, reason=CRLF.join(SMALLER), product_name=4)
    window = w.changed()
    assert "С этим номером в CRM есть ещё строка, но с другими файлами:" in str(window) and f"(строка №{plates})" in str(window)
    assert window.buttons == [("Внести пластины", SURE)]


def test_a_copy_with_the_files_the_first_folder_had():
    # the first folder's sizes were put right and not yet entered, the copy still has the old names: they are the
    # CRM's, but the row is the first folder's
    w = Shop().small_plates_too()
    w.day[folder(8)] = {"PDF": {n: None for n in IN[:2]}}
    w.change(12, drop=IN, add=SMALLER)
    first, w.at = w.at, folder(8)
    window = w.changed(FIX)
    assert str(window).startswith(NOT_KNOWN) and f"«5.12.26\\{first}»" in str(window) and not window.buttons
    w.at = first
    window = w.changed(SURE)
    assert "уже есть строка того же заказчика" in str(window) and not window.buttons
    del w.day[folder(8)]                                     # as told
    w.f9(FIX)
    assert w.rows == [(4, "3", "12")] and w.sent == []


def test_the_rest_of_an_order_goes_where_its_first_row_went():
    # plates entered for GAMMA by hand, «обжиг» appears later: on a PC without the entry F9 would have asked the
    # history, and the burning went to another company
    w = World()
    w.db.add("GAMMA", CRLF.join(IN), date="2026.12.05", quantity=12, pay=1)
    w.day.clear()
    w.day[folder(12, burning=True)] = {"PDF": {n: None for n in IN}}
    result = w.press(folder(12, burning=True))
    assert w.form.posts == [("GAMMA", "2", 12, "Н")] and result.entry.company_from == "как в строке CRM №4"


def test_the_new_year_has_no_folder_yet():
    w = Shop()                                               # the days around the row's date are looked through
    w.type(4, date="2026.12.31")
    w.change(8, drop=[IN[2]])
    w.f9(FIX)
    assert w.rows == [(4, "1", "8")]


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
