"""«Внести в CRM»: one press of F9, from the checks to «ГОТОВ» (switcher/ctp_enter.py).

The share is a FakeDisk, the CRM's database the SQLite copy of test_ctp_reader, and the CRM's form a
fake that writes into that database — so the reader sees what the form "entered".  Names are made up.
"""

import dataclasses
import datetime
import sqlite3

import pytest
from test_ctp import DAY, DAY_PATH, ROOT, FakeDisk, settings
from test_ctp_number import FakeCounter, FakeFiles
from test_ctp_reader import FakeCrm as FakeDb

from switcher import ctp_enter, ctp_run
from switcher.ctp import Product, Refusal
from switcher.ctp_crm import CrmFailed, NoAnswer
from switcher.ctp_enter import Choice, Journal, NotMoved, enter
from switcher.ctp_reader import Reader, encoded

FOLDER = "ACME + обжиг     8 pl"
NOW = datetime.datetime(2026, 12, 5, 12, 0)
PDFS = ["1030-790_4_acme panch_box two.pdf", "1030-790_4_acme panch_box one.pdf"]


class FakeForm:
    """The CRM's form: a row goes into the database.  ``fail`` / ``lose``: what happens to the next posts."""

    def __init__(self, db: FakeDb):
        self.db, self.posts, self.changes, self.script = db, [], [], []
        self.asked_discount, self.sent_discount, self.discount_now = [], [], "10"

    def products(self):
        """The list of the form: the database's products, with prices."""
        return [Product(str(i), name, "50", "40") for i, name in self.db.db.execute(
            "SELECT id, product_name FROM product WHERE product_type = '1' AND status = 1")]

    def discount(self, company, payment):
        self.asked_discount.append((company, payment))
        return self.discount_now

    def add_service(self, company, product, quantity, reason, discount, payment):
        self.posts.append((company, product.id, quantity, payment))
        self.sent_discount.append(discount)
        what = self.script.pop(0) if self.script else "ok"
        if what == "refuse":
            raise CrmFailed("CRM не добавила строку: Долг предприятия больше лимита.")
        if what != "lost":             # "landed": the row is there, the answer is lost
            self.db.add(company, reason.replace("\n", "\r\n"), date="2026.12.05", product=int(product.id),
                        quantity=quantity, pay=1 if payment == "Н" else 2)
        if what in ("landed", "lost"):
            raise NoAnswer("timed out")
        return what == "over"          # entered over the company's debt limit (the CRM's over_limit=1)

    def change_service(self, row, quantity, reason, product=None):
        """The CRM's page «Изменить услугу»: the same row, another quantity, product and other names."""
        self.changes.append((row.id, quantity, *([product.id] if product else [])))
        what = self.script.pop(0) if self.script else "ok"
        if what == "refuse":
            raise CrmFailed(f"CRM не изменила строку №{row.id}: Скидка должна быть числом от 0 до 100.")
        if what != "lost":
            self.db.db.execute("UPDATE service SET product_capacity = ?, reason = ?, product_summ = ? WHERE id = ?",
                               (str(quantity), encoded(reason.replace("\n", "\r\n")), str(quantity * 1000), row.id))
            if product:
                self.db.db.execute("UPDATE service SET product_name = ? WHERE id = ?", (product.id, row.id))
        if what in ("landed", "lost"):
            raise NoAnswer("timed out")


class World:
    def __init__(self, folder=FOLDER, pdfs=PDFS, history=3, **kw):
        self.disk = FakeDisk({"2026": {"ДЕКАБРЬ": {"5.12.26": {folder: {"PDF": {n: None for n in pdfs}}}}}})
        self.files = FakeFiles(self.disk)
        self.counter = FakeCounter(63215)
        self.db = FakeDb()
        for _ in range(history):
            self.db.add("ACME LLC", "1030-790_4_acme panch_old (id_00007_01).pdf", pay=2)
        self.settings = settings(reader_host="crm.local", burn_classes={"1030-790": "А1"}, crm_login="op", **kw)
        self.reader = Reader(self.settings, connect=self.db.connect)
        self.form = FakeForm(self.db)
        self.journal = Journal(sqlite3.connect(":memory:"))
        self.asked = []
        self.clock = NOW

    @property
    def day(self):
        return self.disk.tree["2026"]["ДЕКАБРЬ"]["5.12.26"]

    def make_dir(self, path):
        parent, name = path.rsplit("\\", 1)
        self.disk._node(parent)[name] = {}

    def press(self, folder=FOLDER, answer=None, **kw):
        def ask(plan, companies):
            self.asked.append((plan.order.client, companies))
            self.asked_plan = plan
            self.asked_with = (plan.company, plan.payment)      # the plan takes the answer afterwards
            return answer

        return enter(f"{DAY_PATH}\\{folder}", self.settings, self.disk, self.files, self.reader, self.form,
                     self.journal, today=DAY, ask=ask, counter=self.counter, make_dir=self.make_dir,
                     sleep=lambda s: None, now=lambda: self.clock, **kw)

    def sent_before(self, count, ago=datetime.timedelta(seconds=30)):
        """``count`` rows this PC sent to the CRM ``ago`` (as the journal counts them)."""
        for _ in range(count):
            self.journal.log("send", self.clock - ago, None, "пластины")


NUMBERED = "ACME + обжиг   (id_63215)     8 pl"


def test_a_folder_goes_into_the_crm_and_into_done():
    w = World()
    result = w.press()
    assert w.counter.written == [63216]
    assert w.form.posts == [("ACME LLC", "1", 8, "П"), ("ACME LLC", "2", 8, "П")]   # plates, then burning
    assert list(w.day) == ["ГОТОВ"] and NUMBERED in w.day["ГОТОВ"]
    e = result.entry
    assert (e.order_id, e.company, e.company_from, e.payment, e.discount) == (
        "63215", "ACME LLC", "история CRM: 3 из 3 строк за полгода", "П", "10")
    assert e.number_given and e.folder_before.endswith(FOLDER) and e.folder_done.endswith("ГОТОВ\\" + NUMBERED)
    assert e.pdfs == ["1030-790_4_acme panch_box one (id_63215_01).pdf", "1030-790_4_acme panch_box two (id_63215_02).pdf"]
    assert [(r["what"], r["quantity"], r["done"], bool(r["crm_row"])) for r in e.rows] == [
        ("пластины", 8, True, True), ("обжиг", 8, True, True)]
    assert result.summary() == ("id_63215 · внесено: ACME LLC · 1030 x 790 · 8 шт + обжиг · П, скидка 10 % · "
                                "200 → ГОТОВ")                          # the fake CRM's sums: 100 a row
    rows = w.reader.entered(e.pdfs, "63215", DAY)
    assert rows[0].reason == "\r\n +\r\n".join(e.pdfs)
    line = ctp_enter.entry_line(e)
    assert "id_63215 · внесено: ACME LLC" in line and line.endswith("— в «ГОТОВ»")
    details = ctp_enter.entry_details(e)
    assert "история CRM: 3 из 3" in details and f"№{e.rows[1]['crm_row']}" in details and e.pdfs[0] in details


def test_money_and_a_tip_without_a_sum():
    assert ctp_enter.money("372600") == "372 600" and ctp_enter.money("1234.5") == "1 234,50"
    assert ctp_enter.money("") == "" and ctp_enter.money("abc") == ""
    w = World(history=0, clients={"acme panch": "ACME LLC"})
    w.db.add("ACME LLC", "old.pdf", pay=1)                          # Н, as its last plate row
    w.form.discount = lambda company, payment: "0"
    w.form.script = ["landed", "landed"]                             # landed, but no answer
    result = w.press()
    assert " · Н, без скидки · " in result.summary()


def test_a_lost_answer_is_looked_for_not_sent_again():
    w = World()
    w.form.script = ["landed"]
    w.press()
    assert len(w.form.posts) == 2 and NUMBERED in w.day["ГОТОВ"]


def test_a_row_that_did_not_land_is_sent_by_the_next_press():
    w = World()
    w.form.script = ["ok", "lost"]
    with pytest.raises(Refusal, match="строки «обжиг» в CRM нет"):
        w.press()
    assert NUMBERED in w.day and w.counter.written == [63216]      # numbered, not moved
    w.press(NUMBERED)
    assert [p[1] for p in w.form.posts] == ["1", "2", "2"]         # only the missing row again
    assert NUMBERED in w.day["ГОТОВ"] and w.counter.written == [63216]


def test_a_refused_burning_row_leaves_the_folder_for_the_next_press():
    w = World()
    w.form.script = ["ok", "refuse"]
    with pytest.raises(Refusal, match="Долг предприятия"):
        w.press()
    entry = w.journal.recent()[0]
    assert [r["done"] for r in entry.rows] == [True, False]
    w.press(NUMBERED)
    assert [p[1] for p in w.form.posts] == ["1", "2", "2"]
    assert w.journal.recent()[0].entered and len(w.journal.recent()) == 1


def test_entered_but_not_moved_is_only_moved():
    w = World(folder=NUMBERED, pdfs=["1030-790_4_acme panch_box one (id_63215_01).pdf",
                                     "1030-790_4_acme panch_box two (id_63215_02).pdf"])
    w.day["ГОТОВ"] = {NUMBERED: {}}                                 # the name is taken there
    result = w.press(NUMBERED)
    assert w.counter.written == []                                  # it had its number
    assert result.left.startswith("Внесена, но не перенесена: в «ГОТОВ» уже есть") and NUMBERED in w.day
    with pytest.raises(NotMoved) as e:
        w.press(NUMBERED)
    assert len(w.form.posts) == 2
    del w.day["ГОТОВ"][NUMBERED]
    ctp_enter.finish_move(e.value.entry, w.disk, w.files, w.journal, w.make_dir)
    assert NUMBERED in w.day["ГОТОВ"] and w.journal.recent()[0].folder_done.endswith(NUMBERED)
    entry = w.journal.recent()[0]
    back = ctp_enter.take_back(entry, w.disk, w.files, w.journal)
    assert back == f"{DAY_PATH}\\{NUMBERED}" and NUMBERED in w.day
    entry = w.journal.recent()[0]
    assert (entry.folder, entry.folder_done, entry.moved) == (back, "", "возвращена в корень дня")
    assert ctp_enter.entry_line(entry).endswith("— не перенесена")
    with pytest.raises(Refusal, match="не переносилась"):
        ctp_enter.take_back(entry, w.disk, w.files, w.journal)
    with pytest.raises(NotMoved):                                    # F9 on it again: only moving is left
        w.press(NUMBERED)


def test_an_unknown_client_is_asked_about_before_the_number():
    w = World(history=0)
    w.db.company("NEW CLIENT LLC")
    with pytest.raises(Refusal, match="Отменено"):
        w.press(answer=None)
    assert w.counter.written == [] and FOLDER in w.day and w.form.posts == []
    client, companies = w.asked[0]
    assert client == "acme panch" and "NEW CLIENT LLC" in companies
    result = w.press(answer=Choice("NEW CLIENT LLC", "Н"))
    assert w.form.posts[0] == ("NEW CLIENT LLC", "1", 8, "Н")
    assert result.remembered == "acme panch" and w.settings.clients == {"acme panch": "NEW CLIENT LLC"}
    assert result.entry.company_from == "выбор оператора"


def test_payment_is_not_remembered_unless_the_settings_say_so():
    # off (the default, the owner's decision): «запомнить» keeps only the company, Н/П comes from the
    # company's last plate row every time, and a Н/П kept earlier is not used
    w = World(history=0, payments={"acme panch": "П"})
    assert not w.settings.remember_payment
    w.db.company("NEW CLIENT LLC")
    result = w.press(answer=Choice("NEW CLIENT LLC", "Н"))
    assert w.asked_with == (None, None)                              # the kept П was not offered
    assert result.remembered == "acme panch" and w.settings.clients == {"acme panch": "NEW CLIENT LLC"}
    assert w.settings.payments == {"acme panch": "П"}                # nothing new kept
    another(w, "NEXT")
    result = w.press("NEXT     4 pl")
    assert w.asked == [] and w.form.posts[-1] == ("NEW CLIENT LLC", "1", 4, "Н")      # as its last row
    assert (result.plan.payment_from, result.remembered) == ("как в последней строке-пластине предприятия", "")


def another(w: World, name: str, last_row_pay: int | None = None) -> None:
    """One more folder of the same client; ``last_row_pay``: a newer plate row of the company (1 Н, 2 П)."""
    w.day[f"{name}     4 pl"] = {"PDF": {f"1030-790_4_acme panch_{name.lower()}.pdf": None}}
    if last_row_pay:
        w.db.add("NEW CLIENT LLC", f"{name.lower()}.pdf", pay=last_row_pay)
    w.asked.clear()


def test_payment_is_remembered_when_switched_on():
    w = World(history=0, remember_payment=True)
    w.db.company("NEW CLIENT LLC")
    result = w.press(answer=Choice("NEW CLIENT LLC", "П"))
    assert w.form.posts[0][3] == "П" and result.remembered == "acme panch"
    assert w.settings.payments == {"acme panch": "П"}
    another(w, "NEXT", last_row_pay=1)                               # its last plate row is Н now
    result = w.press("NEXT     4 pl")
    assert w.asked == [] and w.form.posts[-1] == ("NEW CLIENT LLC", "1", 4, "П")      # kept, before the row
    assert "Н/П: П (запомнено в настройках)" in ctp_run.describe(result.plan)
    # switched off again: what was kept stays in the settings, but is not used
    w.settings.remember_payment = False
    another(w, "THIRD", last_row_pay=1)
    w.press("THIRD     4 pl")
    assert w.form.posts[-1][3] == "Н" and w.settings.payments == {"acme panch": "П"}


def test_the_discount_is_the_crms_on_every_press():
    # «пусть вносит как человек»: the CRM's discount.php gives it for the chosen Н/П on every press;
    # nothing keeps it — not the journal, not the settings, not the operator's answer
    w = World(history=0)
    w.db.company("NEW CLIENT LLC")
    w.form.script = ["ok", "refuse"]                                 # the burning row is refused
    with pytest.raises(Refusal, match="Долг предприятия"):
        w.press(answer=Choice("NEW CLIENT LLC", "П"))
    assert w.form.asked_discount == [("NEW CLIENT LLC", "П")] and w.form.sent_discount == ["10", "10"]
    w.form.discount_now = "15"                                       # changed in the CRM since
    w.press(NUMBERED)                                                # the same company and Н/П as then
    assert w.form.asked_discount[-1] == ("NEW CLIENT LLC", "П") and w.form.sent_discount[-1] == "15"
    assert len(w.form.asked_discount) == 2
    assert not [f.name for f in dataclasses.fields(w.settings) if "discount" in f.name]   # no place to keep it


def test_over_the_debt_limit_is_entered_and_said_so():
    w = World()
    w.form.script = ["over", "over"]
    result = w.press()
    assert len(w.form.posts) == 2 and NUMBERED in w.day["ГОТОВ"]
    assert [r.get("over_limit") for r in result.entry.rows] == [True, True]
    assert result.summary().endswith("· долг больше лимита — внесено → ГОТОВ")
    assert "(долг больше лимита — внесено)" in ctp_enter.entry_details(result.entry)
    assert "долг больше лимита" in ctp_enter.entry_line(w.journal.recent()[0])
    w = World()                                                      # a row within the limit: no mark
    assert "лимита" not in w.press().summary()


# --- the fuse ------------------------------------------------------------------------------------------------

def test_every_row_sent_is_counted_in_the_journal():
    w = World()
    w.form.script = ["ok", "lost"]                                   # a lost answer counts too
    with pytest.raises(Refusal):
        w.press()
    assert w.journal.sends_since(NOW - datetime.timedelta(minutes=1)) == 2
    assert w.journal.sends_since(NOW + datetime.timedelta(seconds=1)) == 0


def test_more_rows_at_one_press_than_allowed_are_refused_before_the_number(monkeypatch):
    monkeypatch.setattr(ctp_enter, "ROWS_A_PRESS", 1)               # plates and burning are 2
    w = World()
    with pytest.raises(Refusal, match="за одно нажатие можно 1"):
        w.press()
    assert w.counter.written == [] and FOLDER in w.day and w.form.posts == []
    assert w.journal.fuses() == []                                   # a refusal, not the fuse


def test_the_fuse_a_minute():
    w = World(enabled=True)
    w.sent_before(18)                                                # 18 + plates + burning = 20: allowed
    w.press()
    assert len(w.form.posts) == 2 and w.settings.enabled
    w = World(enabled=True)
    w.sent_before(19)                                                # 19 + 2 > 20
    with pytest.raises(ctp_enter.Fuse, match="за последнюю минуту с этого компьютера уже 19 строк"):
        w.press()
    assert not w.settings.enabled                                    # F9 is off until switched on by hand
    assert w.counter.written == [] and FOLDER in w.day and w.form.posts == []
    assert [why for _, why in w.journal.fuses()] == [
        "за последнюю минуту с этого компьютера уже 19 строк в CRM (можно 20 в минуту)"]
    w = World(enabled=True)
    w.sent_before(19, ago=datetime.timedelta(minutes=2))             # longer ago: the minute is free again
    w.press()
    assert w.settings.enabled


def test_a_folder_waits_for_the_minute_instead_of_the_fuse():
    # folders wait in a line and go in one after another: ten quick presses of F9 would have switched it off
    w = World(enabled=True)
    w.sent_before(19)                                                # 30 seconds ago
    told = []

    def wait(why):
        told.append(why)
        if why:
            w.clock += datetime.timedelta(seconds=10)

    w.press(wait=wait)
    assert told[0] == "за последнюю минуту с этого компьютера уже 19 строк в CRM (можно 20 в минуту)"
    assert told == [told[0]] * 4 + [""]                              # until 19 rows are more than a minute old
    assert len(w.form.posts) == 2 and w.settings.enabled and w.journal.fuses() == []
    w = World(enabled=True, sends_a_day=20)                          # a day's limit isn't waited for
    w.sent_before(19)
    with pytest.raises(ctp_enter.Fuse):
        w.press(wait=wait)
    assert not w.settings.enabled and len(told) == 5


def test_the_fuse_limits_come_from_the_settings():
    from switcher.config import CtpCrm

    assert (CtpCrm().sends_a_minute, CtpCrm().sends_a_day) == (20, 400)       # the owner's defaults
    w = World(enabled=True, sends_a_minute=5)
    w.sent_before(3)                                                 # 3 + plates + burning = 5: allowed
    w.press()
    assert w.settings.enabled
    w = World(enabled=True, sends_a_minute=5)
    w.sent_before(4)
    with pytest.raises(ctp_enter.Fuse, match=r"уже 4 строк в CRM \(можно 5 в минуту\)") as fuse:
        w.press()
    assert "Пределы меняются в настройках Switcher" in str(fuse.value) and w.form.posts == []
    w = World(enabled=True, sends_a_minute=100, sends_a_day=3)
    w.sent_before(2, ago=datetime.timedelta(hours=2))
    with pytest.raises(ctp_enter.Fuse, match=r"сегодня с этого компьютера уже 2 строк в CRM \(можно 3 в день\)"):
        w.press()


def test_the_fuse_limits_never_go_past_the_hard_bounds():
    # the settings page refuses such numbers; a config.json edited by hand still can't lift the fuse
    from switcher.config import CtpCrm

    assert ctp_enter.fuse_limits(CtpCrm(sends_a_minute=100000, sends_a_day=10**9)) == (100, 5000)
    assert ctp_enter.fuse_limits(CtpCrm(sends_a_minute=0, sends_a_day=-5)) == (2, 2)     # stricter, not freer
    assert ctp_enter.fuse_limits(CtpCrm(sends_a_minute="many", sends_a_day=None)) == (2, 2)
    assert ctp_enter.fuse_limits(CtpCrm(sends_a_minute=1, sends_a_day=1)) == (2, 2)
    w = World(enabled=True, sends_a_minute=2, sends_a_day=2)        # the lowest: one press with burning
    w.press()
    assert len(w.form.posts) == 2 and w.settings.enabled
    w = World(enabled=True, sends_a_minute=100000)
    w.sent_before(99)
    with pytest.raises(ctp_enter.Fuse, match=r"\(можно 100 в минуту\)"):
        w.press()


def test_the_fuse_a_day():
    w = World(enabled=True)
    w.sent_before(399, ago=datetime.timedelta(hours=3))              # this morning
    w.sent_before(50, ago=datetime.timedelta(hours=13))              # yesterday: not counted
    with pytest.raises(ctp_enter.Fuse, match="сегодня с этого компьютера уже 399 строк"):
        w.press()
    assert not w.settings.enabled and w.form.posts == [] and w.counter.written == []
    w = World(enabled=True)
    w.sent_before(398, ago=datetime.timedelta(hours=3))
    w.press()
    assert len(w.form.posts) == 2 and w.settings.enabled


def test_only_payment_asked_keeps_the_company_as_it_was_found():
    w = World(history=0, clients={"acme panch": "ACME LLC"}, remember_payment=True)
    w.db.company("ACME LLC")                                         # no plate rows: Н/П is asked
    result = w.press(answer=Choice("ACME LLC", "Н"))
    assert w.asked_with == ("ACME LLC", None)
    assert result.entry.company_from == "таблица настроек"
    assert w.settings.payments == {"acme panch": "Н"} and w.settings.clients == {"acme panch": "ACME LLC"}


def test_a_client_entered_on_two_companies_is_asked_with_both_first():
    w = World(history=1)
    w.db.add("OTHER CO", "1030-790_4_acme panch_x (id_00008_01).pdf", pay=1)
    with pytest.raises(Refusal, match="Отменено"):
        w.press(answer=None)
    assert w.asked_plan.company_seen == ["ACME LLC", "OTHER CO"]
    assert "вносили на разные предприятия" in w.asked_plan.company_note


def test_a_folder_entered_by_hand_is_refused_before_anything():
    w = World(folder="ACME   (id_00042)     8 pl", pdfs=["1030-790_8_acme panch_box (id_00042_01).pdf"])
    w.db.add("ACME LLC", "1030-790_8_acme panch_box (id_00042_01).pdf", date="2026.12.05", quantity=8)
    with pytest.raises(Refusal, match="Уже в CRM"):
        w.press("ACME   (id_00042)     8 pl")
    assert w.form.posts == [] and w.journal.recent() == []


def test_a_journal_of_an_older_version_goes_on():
    # 0.9.14 had no «spent»; and it reads and writes this one after a rollback
    db, columns = sqlite3.connect(":memory:"), [c for c in Journal.COLUMNS if c not in ("id", "spent")]
    db.execute(f"CREATE TABLE crm_entries (id INTEGER PRIMARY KEY, {', '.join(f'{c} TEXT NOT NULL' for c in columns)})")
    before = ["2026-12-05T14:31:00", "00042", "f", "f", "", 1, "[]", "[]", "ACME LLC", "история CRM", "П", "10",
              '[{"what": "пластины", "product": "1030 x 790", "quantity": 8, "crm_row": 7, "summ": "100", "done": true}]',
              "op", ""]
    add = f"INSERT INTO crm_entries ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})"
    db.execute(add, before)
    for _ in range(2):                                               # (it is opened at every start)
        journal = Journal(db)
        old, = journal.recent()
        assert (old.order_id, old.company, old.spent) == ("00042", "ACME LLC", "")
        assert "Время" not in ctp_enter.entry_details(old)
    journal.update(old, spent="1,4 с")
    db.execute(add, before)
    assert [e.spent for e in Journal(db).recent()] == ["", "1,4 с"]


def test_the_journal_finds_a_folder_by_number_and_a_pdf():
    j = Journal(sqlite3.connect(":memory:"))
    j.add(order_id="00042", folder_before="a", folder="a", number_given=False, pdfs_before=[], pdfs=["x (id_00042_01).pdf"],
          company="C", company_from="таблица настроек", payment="П", discount="0", rows=[], login="op")
    assert j.find("00042", ["X (id_00042_01).pdf"]) is not None
    assert j.find("00042", ["y (id_00042_01).pdf"]) is None          # the number repeated in another folder
    assert [e.order_id for e in j.recent(search="0004")] == ["00042"]
    assert ROOT  # the share's root is the tests' made-up one
