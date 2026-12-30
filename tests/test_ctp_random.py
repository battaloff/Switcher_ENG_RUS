"""Random weeks of a shop against «Внести в CRM»: what operators do with folders, in any order.

The other tests check what somebody thought of; this found the rest: a copied folder's plates put into the first
order's row, a second row beside a living one, burning entered without its plates.  The truth about whose every row
of the CRM is, is kept aside: a *unit* is what one folder stands for, ``Week.scope[row]`` — the units the row was
entered for (an order divided into two folders: both).

Whatever is clicked, F9 never adds a row of a kind the unit already has and never changes a row that is not this
unit's alone.  The careful operator reads the window; the careless one presses its first button, and a second row
is his own doing only if the window told him about the first.  Several folders go in from the list of Ctrl+Shift+F9
too, while the others go on with their work.  Every name is made up.

    python tests/test_ctp_random.py careless 1 60        # longer: the operator, the first seed, seconds
"""

import datetime
import random
import re
import sqlite3
import sys
import time

import pytest
from test_ctp import ROOT, FakeDisk, settings
from test_ctp_enter import FakeForm
from test_ctp_number import FakeCounter, FakeFiles
from test_ctp_reader import FakeCrm

from switcher import (
    ctp,
    ctp_again,
    ctp_batch,
    ctp_enter,
    ctp_number,
    ctp_plates,
    ctp_reader,
    ctp_run,
)
from switcher.ctp import Refusal
from switcher.ctp_enter import FIX, SURE, Changed, Choice, Journal, NotMoved, Same
from switcher.ctp_reader import Reader

MONTHS = {12: "ДЕКАБРЬ", 1: "ЯНВАРЬ", 2: "ФЕВРАЛЬ"}
COMPANY = {"acme panch": "ACME LLC", "beta": "BETA ONE"}
SIZES = ["1030-790", "745-605"]
PLATES, BURNING = {"1030-790": "1", "745-605": "3"}, {"1030-790": "2", "745-605": "4"}        # the CRM's products
INKS = ["4", "4", "k", "4+k", "2p", "cmyk"]
JOBS = ["box one", "box two", "box three", "bag", "crate", "obl", "blok 1", "blok 2"]
TOLD = ("уже есть строка того же заказчика", "есть ещё строка")       # the window names the rows that are there


class Form(FakeForm):
    """The CRM's form; a row is dated by the day it is entered."""
    today = datetime.date(2026, 12, 5)

    def add_service(self, *args):
        last = self.db.db.execute("SELECT MAX(id) FROM service").fetchone()[0]
        try:
            return super().add_service(*args)
        finally:
            self.db.db.execute("UPDATE service SET date = ? WHERE id > ?", (f"{self.today:%Y.%m.%d}", last))


class Unit:
    def __init__(self, number):
        self.name, self.path = f"U{number}", None
        self.live = True               # False: a folder that was put right in a copy and forgotten
        self.copied = False            # its number is another unit's

    def __repr__(self):
        return self.name


def without_numbers(files):
    return [ctp.ID_TAG.sub("", f).replace(" .pdf", ".pdf") for f in files]


def resized(files, size):
    return [size + f[len(ctp.file_head(f)):] for f in files]


class Week:
    def __init__(self, seed, careless):
        self.rnd, self.careless, self.log = random.Random(seed), careless, []
        self.day = Form.today
        self.disk = FakeDisk({})
        self.files, self.counter, self.crm = FakeFiles(self.disk), FakeCounter(63215), FakeCrm()
        self.sql = self.crm.db.execute
        for client, company in COMPANY.items():
            for _ in range(3):
                self.crm.add(company, f"1030-790_4_{client}_old (id_00007_01).pdf")
        self.first = self.sql("SELECT MAX(id) FROM service").fetchone()[0]
        self.crm.db.executemany("INSERT INTO product (id, product_name) VALUES (?, ?)", [
            (3, "745 x 605 - 0.30-/10.08.2026"), (4, "обжиг офсет. форм А2")])
        self.settings = settings(reader_host="crm.local", burn_classes={"1030-790": "А1", "745-605": "А2"},
                                 crm_login="op", past_days=self.rnd.random() < .3, sends_a_minute=100, sends_a_day=5000)
        self.reader, self.form = Reader(self.settings, connect=self.crm.connect), Form(self.crm)
        self.pcs = [Journal(sqlite3.connect(":memory:")) for _ in range(2)]
        self.units, self.scope = [], {}
        self.messy = set()             # numbers a careless click has entered twice: nothing to check there any more
        self.list = None               # the open list of Ctrl+Shift+F9 …
        self.listed = 0                # … and how many folders have gone in from such lists
        self.wrong = None
        ctp_number._days_read.clear()

    # --- the share ---------------------------------------------------------------------------------------------

    def day_path(self, day):
        return f"{ROOT}\\{day.year}\\{MONTHS[day.month]}\\{day.day}.{day.month}.{day:%y}"

    def pdfs(self, unit):
        return list(self.disk._node(unit.path)["PDF"])

    def number(self, unit):
        tag = ctp.FOLDER_ID.search(unit.path)
        return tag.group(1) if tag else None

    def client(self, unit):
        return ctp.client_of_file(self.pdfs(unit)[0])

    def day_of(self, unit):
        return ctp_again._day_of(unit.path)

    def put(self, unit, parent, files, client, burning, number):
        """The folder of the unit is now in ``parent`` with these files, counted by F8 (the operator knows which files
        are new); False: such a folder is there."""
        found = ctp_plates.count(ROOT, FakeDisk({"PDF": dict.fromkeys(files)}), new_files=True)
        name = ctp_plates.signed(f"{client.upper()}{' + обжиг' if burning else ''}{f'   (id_{number})' if number else ''}",
                                 found.plates)
        node = self.disk.tree
        for part in parent[len(ROOT) + 1:].split("\\"):
            node = node.setdefault(part, {})
        if name in node and f"{parent}\\{name}" != unit.path:
            return False
        if unit.path:
            self.take_away(unit)
        node[name] = {"PDF": dict.fromkeys(files)}
        unit.path = f"{parent}\\{name}"
        self.log.append((unit, unit.path[len(ROOT):], files))
        return True

    def take_away(self, unit):
        parent, name = unit.path.rsplit("\\", 1)
        del self.disk._node(parent)[name]

    def make_dir(self, path):
        parent, name = path.rsplit("\\", 1)
        self.disk._node(parent)[name] = {}

    # --- the truth ---------------------------------------------------------------------------------------------

    def rows(self):
        """The CRM's rows of this week: number → (product, quantity)."""
        return {i: (product, int(quantity)) for i, product, quantity in self.sql(
            "SELECT id, product_name, product_capacity FROM service WHERE id > ?", (self.first,))}

    def living(self, unit, burning):
        return [i for i, (product, _) in self.rows().items()
                if unit in self.scope[i] and (product in BURNING.values()) == burning]

    def swapped(self, row, unit):
        """Two copies got each other's sizes, and so each other's file names: F9 gives the unit the other one's row,
        and the other one gets this unit's.  Each folder still has one row, and the sum is right."""
        reasons = {i: ctp_reader.text(reason) for i, reason in self.sql("SELECT id, reason FROM service")}
        burning = self.rows()[row][0] in BURNING.values()
        for other in self.scope[row] - {unit}:
            for mine in self.living(unit, burning):
                if self.scope[mine] == {unit} and other in self.units and any(f in reasons[mine] for f in self.pdfs(other)):
                    self.scope[row], self.scope[mine] = {unit}, {other}
                    return True
        return False

    # --- what happens in a shop --------------------------------------------------------------------------------

    def file(self, client, size):
        job = self.rnd.choice(JOBS) + self.rnd.choice(["", "", f" {len(self.log)}"])
        return f"{size}_{self.rnd.choice(INKS)}_{client}_{job}.pdf"

    def new_order(self, client=None, number=None):
        client, size = client or self.rnd.choice(["acme panch", "acme panch", "beta"]), self.rnd.choice(SIZES)
        files = sorted({self.file(client, size) for _ in range(self.rnd.randint(1, 4))})
        unit = Unit(len(self.units) + 1)
        if self.put(unit, self.day_path(self.day), files, client, self.rnd.random() < .35, number):
            self.units.append(unit)

    def changed(self, files, client):
        """The files as an operator leaves them: jobs cancelled or added, sizes, plates and names put right."""
        rnd, other = self.rnd, SIZES[1 - SIZES.index(ctp.file_head(files[0]))]
        what = rnd.random()
        if what < .30:
            files = [f for f in files if rnd.random() < .6] or files[:1]
        elif what < .45:
            files = resized(files, other)
        elif what < .60:
            files = [re.sub(r"_[^_]*_", f"_{rnd.choice(INKS)}_", f, count=1) if rnd.random() < .6 else f for f in files]
        elif what < .72:
            files = [re.sub("|".join(JOBS), rnd.choice(JOBS), f) if rnd.random() < .7 else f for f in files]
        elif what < .84:
            files = [*files, self.file(client, ctp.file_head(files[0]))]
        elif what < .92:
            files = [self.file(client, rnd.choice(SIZES))]
        else:
            files = resized([f for f in files if rnd.random() < .7] or files[:1], other)
        if rnd.random() < .15:                                   # exported again, without their numbers
            files = without_numbers(files)
        return sorted({(ctp.PDF_ID.search(f) or re.search(r".*", f)).group(0): f for f in files}.values())

    def group(self):
        return self.rnd.choice(["", "\\ГОТОВ", "\\ГОТОВ", "\\ГОТОВ\\НА МАШИНАХ"])

    def edit(self, unit):
        burning, client = ("обжиг" in unit.path) != (self.rnd.random() < .15), self.client(unit)
        parent = unit.path.rsplit("\\", 1)[0]
        if self.number(unit) and self.rnd.random() < .5:
            parent = self.day_path(self.day_of(unit)) + self.group()
        self.put(unit, parent, self.changed(self.pdfs(unit), client), client, burning, self.number(unit))

    def copy(self, unit, put_right=False):
        """A repeat order begun as a copy of the folder, number and all; or the same order put right in a copy,
        and the first folder left where it is."""
        number, client, files = self.number(unit), self.client(unit), self.pdfs(unit)
        if put_right or self.rnd.random() < .8:
            files = self.changed(files, client)
        if not number or put_right and files == self.pdfs(unit):
            return
        copy = Unit(len(self.units) + 1)
        day = self.day_of(unit) if put_right or self.rnd.random() < .5 else self.day
        parent = self.day_path(day) + ("" if self.rnd.random() < .8 else self.group())
        if not self.put(copy, parent, files, client, "обжиг" in unit.path, number):
            return
        self.units.append(copy)
        if put_right:                                            # the new folder is the unit, the old one is left
            unit.path, copy.path, copy.live = copy.path, unit.path, False
        else:
            copy.copied = True
        self.log.append(("put right in a copy; left:" if put_right else "a repeat order:", copy, "of", unit))

    def divide(self, unit):
        """Some of the files go into a folder of their own, with the same number."""
        number, client, files, burning = self.number(unit), self.client(unit), self.pdfs(unit), "обжиг" in unit.path
        self.rnd.shuffle(files)
        cut = self.rnd.randint(1, max(1, len(files) - 1))
        part = Unit(len(self.units) + 1)
        if not number or len(files) < 2 or not self.put(
                part, self.day_path(self.day_of(unit)) + self.group(), files[cut:], client, burning, number):
            return
        if not self.put(unit, unit.path.rsplit("\\", 1)[0], files[:cut], client, burning, number):
            self.take_away(part)
            return
        self.units.append(part)
        part.copied = unit.copied
        for units in self.scope.values():
            if unit in units:
                units.add(part)
        self.log.append(("divided:", unit, part))

    def give_its_own_number(self, unit):
        """As the window told: the number out of the names, the folder in the root of its day."""
        files = without_numbers(self.pdfs(unit))
        if len(set(files)) == len(files) and self.put(unit, self.day_path(self.day_of(unit)), files, self.client(unit),
                                                      "обжиг" in unit.path, None):
            unit.copied = False

    def by_hand(self):
        """A director deletes a row; an operator types another quantity or takes another product."""
        rows = self.rows()
        if not rows:
            return
        row, what = self.rnd.choice(sorted(rows)), self.rnd.random()
        if what < .45:
            self.sql("DELETE FROM service WHERE id = ?", (row,))
        elif what < .75:
            self.sql("UPDATE service SET product_capacity = ? WHERE id = ?", (self.rnd.choice(["4", "8", "11"]), row))
        else:
            other = {"1": "3", "3": "1", "2": "4", "4": "2"}[rows[row][0]]
            self.sql("UPDATE service SET product_name = ? WHERE id = ?", (other, row))
        self.log.append(("by hand: row", row, "→", self.rows().get(row, "deleted")))

    def next_day(self):
        self.day = min(self.day + datetime.timedelta(self.rnd.choice([1, 1, 1, 3, 5, 30])), datetime.date(2027, 2, 20))
        self.log.append(("day", self.day))

    # --- F9 ----------------------------------------------------------------------------------------------------

    def f9(self, path, journal, answer="", shown=None):
        self.form.script = [self.rnd.choice(["ok"] * 7 + ["landed", "lost", "refuse"]) for _ in range(2)]

        def renamed(old, new):
            for unit in self.units:
                if unit.path == old:
                    unit.path = new
            if self.list:
                self.list.renamed(old, new)

        return ctp_enter.enter(
            path, self.settings, self.disk, self.files, self.reader, self.form, journal, today=self.day,
            ask=lambda plan, companies: Choice(COMPANY[plan.order.client], "П"), counter=self.counter, renamed=renamed,
            make_dir=self.make_dir, sleep=lambda s: None,
            now=lambda: datetime.datetime.combine(self.day, datetime.time(12)), answer=answer, shown=shown)

    def order(self, unit):
        return ctp.read_order(unit.path, self.settings.roots, self.disk, today=self.day, past_days=True)

    def answer(self, unit, window, journal, before):
        """What the operator presses, "" — nothing (the careful one may then do as the window says)."""
        offered, others = [answer for _, answer in window.buttons], [
            u for u in self.units if u is not unit and self.number(u) == self.number(unit)]
        if "чья это строка" in str(window) and "внесена" not in str(window):
            assert others, "there is no other folder with the number, and F9 is not sure"
        if self.careless:
            return offered[0] if offered and self.rnd.random() < .85 else ""
        order = self.order(unit)
        check = ctp_again.check(order, self.reader, self.settings, self.day, self.disk,
                                journal.find(order.order_id, [p.name for p in order.pdfs]))
        if FIX in offered:
            return FIX if all(self.scope[row.id] == {unit} for row, *_ in check.fix) else ""
        if SURE in offered and not any(before[part.what == ctp_again.BURN] for part in check.missing):
            return SURE
        forgotten = [u for u in others if not u.live]
        copies = [u for u in [unit, *others] if u.copied and not self.living(u, False) + self.living(u, True)]
        if self.rnd.random() < .8 and forgotten:
            self.take_away(forgotten[0])
            self.units.remove(forgotten[0])
            self.log.append(("thrown away:", forgotten[0]))
        elif self.rnd.random() < .8 and copies:
            self.give_its_own_number(copies[0])
        return ""

    def too_late(self, unit):
        """Nobody enters a folder two weeks later."""
        return (self.day - self.day_of(unit)).days > 12 and not self.living(unit, False) + self.living(unit, True)

    def press(self, unit):
        if self.too_late(unit):
            return
        journal, self.form.today = self.rnd.choice(self.pcs), self.day
        rows, before = self.rows(), {burning: self.living(unit, burning) for burning in (False, True)}
        posts, changes = len(self.form.posts), len(self.form.changes)
        try:                                                     # Shift+F9 may only refuse
            ctp_run.describe(ctp_run.preview(unit.path, self.settings, self.disk, today=self.day, reader=self.reader))
        except Refusal:
            pass
        assert self.rows() == rows and len(self.form.posts) == posts
        answer, told, done = "", False, True
        try:
            self.f9(unit.path, journal)
        except Changed as window:
            told, done = any(text in str(window) for text in TOLD), False
            answer = self.answer(unit, window, journal, before)
            if answer:
                try:
                    self.f9(unit.path, journal, answer)
                    done = True
                except (Changed, Same, NotMoved, Refusal) as why:
                    self.log.append(("then:", str(why)[:90]))
        except (Same, NotMoved, Refusal) as why:
            done = False
            self.log.append(("F9:", str(why)[:90]))
        self.pressed("F9", unit, journal, rows, before, self.form.posts[posts:], self.form.changes[changes:], answer,
                     told and answer == SURE and self.careless, done)

    def pressed(self, key, unit, journal, rows, before, sent, changed, answer="", his_own_doing=False, done=True):
        for row in self.rows():
            if row not in rows:
                self.scope[row] = {unit}
        self.log.append((key, unit, f"PC{self.pcs.index(journal) + 1}", answer, "sent", sent, "changed", changed,
                         {row: (*what, self.scope[row]) for row, what in self.rows().items()}))
        self.check(unit, rows, before, sent, changed, answer, his_own_doing, done)

    # --- Ctrl+Shift+F9 -----------------------------------------------------------------------------------------

    def press_many(self):
        """Some of the folders, in one list; the shop doesn't stand still while it is open."""
        journal, self.form.today = self.rnd.choice(self.pcs), self.day
        chosen = [u for u in self.units if not self.too_late(u) and self.rnd.random() < .6]
        rows, posts = self.rows(), len(self.form.posts)
        batch = self.list = ctp_batch.Batch([unit.path for unit in chosen])
        batch.begin()
        batch.look(lambda path: ctp_batch.read(path, self.settings, self.disk, self.day, self.form.products(), self.reader))
        assert self.rows() == rows and len(self.form.posts) == posts and not batch.unread
        self.log.append(("list", [(unit, item.state) for unit, item in zip(chosen, batch.items)]))
        for item in batch.chosen:
            if self.rnd.random() < .1:
                batch.toggle(item)
        for _ in range(3):                                       # «Внести», then «Внести остальные»
            for _ in range(self.rnd.choice([0, 0, 1, 2])):
                self.anything(self.rnd.choice([u for u in self.units if u.live]))
            self.form.today = self.day
            if not batch.begin():
                break
            batch.enter(lambda plan: Choice(COMPANY[plan.order.client], "П"), lambda item: self.from_list(item, journal),
                        self.settings)
            if self.wrong:                                       # (the list takes it for a folder that did not go in)
                raise self.wrong
            assert batch.stage == ctp_batch.LIST
        self.listed += len(batch.entered)
        self.list = None

    def from_list(self, item, journal):
        try:
            return self._from_list(item, journal)
        except Refusal:
            raise
        except Exception as wrong:
            self.wrong = wrong
            raise

    def _from_list(self, item, journal):
        if self.rnd.random() < .1:                               # a moment before its turn
            self.anything(self.rnd.choice([u for u in self.units if u.live]))
        unit = next((u for u in self.units if u.path == item.path), None)
        rows, posts, changes = self.rows(), len(self.form.posts), len(self.form.changes)
        before = {burning: unit is not None and self.living(unit, burning) for burning in (False, True)}
        done = False
        try:
            result = self.f9(item.path, journal, shown=item.plan)
            done = True
            return result
        finally:
            sent, changed = self.form.posts[posts:], self.form.changes[changes:]
            assert not changed, "a list only adds"
            assert unit or not sent, "entered, and there is no such folder"
            if unit:
                self.pressed("from the list", unit, journal, rows, before, sent, changed, done=done)

    def check(self, unit, rows, before, sent, changed, answer, his_own_doing, done):
        if his_own_doing and sent:
            for row, units in self.scope.items():                # an order in two folders: now each has a row
                if row in rows and unit in units and len(units) > 1:
                    units.discard(unit)
            if any(before.values()):
                self.messy.add(self.number(unit))
        if self.number(unit) in self.messy or not (sent or changed):
            return
        plates, size = self.order(unit).plates, ctp.file_head(self.pdfs(unit)[0])
        for company, product, quantity, _ in sent:
            burning = product in BURNING.values()
            assert not before[burning], "a row beside a living one of the same order"
            assert (company, quantity) == (COMPANY[self.client(unit)], plates)
            assert product == (BURNING if burning else PLATES)[size]
        for row, quantity, *product in changed:
            assert self.scope[row] == {unit} or self.swapped(row, unit), f"row {row} is for {self.scope[row]}, not for {unit}"
            assert quantity == plates
            assert product in ([], [(BURNING if rows[row][0] in BURNING.values() else PLATES)[size]])
        assert not (sent and answer == FIX), "«Исправить в CRM» added a row"
        mine = [self.rows()[row] for row in self.living(unit, False)]
        if done and answer != SURE and all(self.scope[row] == {unit} for row in self.living(unit, False)):
            assert mine and sum(quantity for _, quantity in mine) == plates
            assert {product for product, _ in mine} == {PLATES[size]}

    def anything(self, unit):
        what = self.rnd.random()
        if what < .07:
            self.new_order()
        elif what < .24:
            self.edit(unit)
        elif what < .34:
            self.copy(unit, put_right=what >= .30)
        elif what < .37:
            self.divide(unit)
        elif what < .42:
            self.by_hand()
        elif what < .44:                                         # the counter began again
            self.new_order("beta" if self.client(unit) != "beta" else "acme panch", self.number(unit))
        elif what < .49:
            self.next_day()
        elif what < .56 and not self.list:
            for _ in range(self.rnd.randint(0, 3)):
                self.new_order()
            self.press_many()
        else:                                                    # now and then on the folder that was left
            self.press(self.rnd.choice(self.units) if self.careless and self.rnd.random() < .07 else unit)

    def run(self):
        self.new_order()
        for _ in range(self.rnd.randint(8, 26)):
            self.anything(self.rnd.choice([u for u in self.units if u.live]))


def weeks(careless, seeds):
    """Runs the weeks; the first that goes wrong is an AssertionError with what led to it.  Returns how many folders have
    gone in from lists."""
    listed = 0
    for seed in seeds:
        week = Week(seed, careless)
        try:
            week.run()
        except Exception as wrong:
            story = "\n".join("  ".join(map(str, line)) for line in week.log[-12:])
            raise AssertionError(f"week {seed}: {type(wrong).__name__}: {wrong}\n{story}") from wrong
        listed += week.listed
    return listed


@pytest.mark.parametrize("careless", [False, True])
def test_random_weeks(careless):
    assert weeks(careless, range(150)) > 50


if __name__ == "__main__":
    how, start, seconds = sys.argv[1] == "careless", int(sys.argv[2]), float(sys.argv[3])
    seed, end, listed = start, time.monotonic() + seconds, 0
    while time.monotonic() < end:
        listed += weeks(how, [seed])
        seed += 1
    print(f"{seed - start} weeks, {listed} folders from lists, nothing wrong")
