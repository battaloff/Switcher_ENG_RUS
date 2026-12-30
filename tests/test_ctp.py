"""«Внести в CRM» (F9): reading an order folder of the CtP share (switcher/ctp.py).

Every name here is made up; the shop's real names stay in the user's settings.
"""

import datetime

import pytest

from switcher import ctp
from switcher.ctp import Entry, Format, Product, Refusal

ROOT = r"\\nas\share\CtP out"
DAY = datetime.date(2026, 12, 5)
DAY_PATH = ROOT + r"\2026\ДЕКАБРЬ\5.12.26"


class FakeDisk:
    """Folders as a dict: path → {name: subtree (dict) or None (a file)}."""

    def __init__(self, tree: dict):
        self.tree = tree

    def _node(self, path):
        node = self.tree
        rest = path[len(ROOT):].strip("\\")
        for part in rest.split("\\") if rest else []:
            node = node[part]
            if node is None:
                raise NotADirectoryError(path)
        return node

    def list(self, path):
        try:
            node = self._node(path)
        except KeyError:
            raise FileNotFoundError(path) from None
        return [Entry(n, isinstance(v, dict)) for n, v in node.items()]


def disk_with(folder: str, pdfs, root_files=(), pdf_dir="PDF", day="5.12.26", group=None, extra_dirs=()):
    order = {pdf_dir: {n: None for n in pdfs}} if pdf_dir else {}
    order.update({n: None for n in root_files})
    order.update({d: {} for d in extra_dirs})
    day_node = {folder: order}
    if group:
        day_node = {g: {} for g in group[:-1]}
        node = day_node
        for g in group:
            node = node.setdefault(g, {})
        node[folder] = order
    return FakeDisk({"2026": {"ДЕКАБРЬ": {day: day_node}}})


def read(folder, pdfs, today=DAY, **kw):
    options = {k: kw.pop(k) for k in ("copies", "past_days") if k in kw}
    disk = disk_with(folder, pdfs, **kw)
    return ctp.read_order(f"{DAY_PATH}\\{folder}", [ROOT], disk, today=today, **options)


def refusal(folder, pdfs, **kw) -> str:
    with pytest.raises(Refusal) as e:
        read(folder, pdfs, **kw)
    return str(e.value)


# --- plates by name: F8's rules word for word --------------------------------------------------------

@pytest.mark.parametrize("name, plates", [
    ("525-459_4_x_y.pdf", 4), ("745-605_z1_x_y.pdf", 1), ("745-605_Z2_x_y.pdf", 2), ("745-605_я1_x_y.pdf", 1),
    ("510-410_4+k_x_y.pdf", 5), ("745-605_myk_x_y.pdf", 3), ("745-605_c+y+k+c+y+k_x_y.pdf", 6),
    ("745-605_k2p_x_y.pdf", 3), ("745-605_myk6_x_y.pdf", 6), ("745-605_kp8765_x_y.pdf", 2),
    ("745-605_cm8_x_y.pdf", 8), ("745-605_CK148_x_y.pdf", 148), ("745-605_2p_x_y.pdf", 2), ("745-605_P_x_y.pdf", 1),
    ("745-605_C_x_y.pdf", 1), ("745-605_смук_x_y.pdf", 4), ("745-605_Z!_x_y.pdf", 1), ("745-605_6ck_x_y.pdf", 12),
    ("745-605_4+myk6+k_x_y.pdf", 11),
])
def test_plates_are_counted_like_f8(name, plates):
    assert ctp.plates_of(name) == plates


@pytest.mark.parametrize("name", ["745-605_?_x.pdf", "abc_4_x.pdf", "745-605_4x_y.pdf", "745-605_4+_x_y.pdf"])
def test_names_f8_does_not_understand(name):
    assert ctp.plates_of(name) is None


def test_formats():
    assert ctp.parse_format("745-605") == Format(745, 605)
    assert ctp.parse_format("015-510-400") == Format(510, 400, "0.15")
    assert ctp.parse_format("03-510-400") == Format(510, 400, "0.30")
    assert ctp.parse_format("05-510-400") == Format(510, 400, "0.15")
    for bad in ("0015-510-400", "5015-510-400", "11460-1180", "11030-790", "745-065", "745", "745-605-1"):
        assert ctp.parse_format(bad) is None, bad


def test_the_client_is_the_third_part_of_the_name():
    assert ctp.client_of_file("745-605_4_abc print для xyz_job.pdf") == "abc print"
    assert ctp.client_of_file("745-605_4_abc print - xyz_job.pdf") == "abc print"
    assert ctp.client_of_file("745-605_4_ACME for Big Co_job (id_12345_01).pdf") == "ACME"
    assert ctp.client_of_file("745-605_4__acme_job.pdf") == "acme"
    assert ctp.client_of_file("745-605_4_acme (id_12345_01).pdf") == "acme"


# --- a good folder -----------------------------------------------------------------------------------

def test_a_signed_folder_without_a_number():
    order = read("ACME     9 pl", ["745-605_4+k_acme panch_box two.pdf", "745-605_4_acme panch_box one.pdf"])
    assert order.signed == 9 and order.plates == 9 and order.order_id is None
    assert order.format == Format(745, 605) and not order.burn and order.client == "acme panch"
    # F7's order: by name
    assert [p.name for p in order.pdfs] == ["745-605_4+k_acme panch_box two.pdf", "745-605_4_acme panch_box one.pdf"]
    ctp.number_pdfs(order, "63215")
    assert ctp.folder_with_id(order.name, "63215") == "ACME   (id_63215)     9 pl"
    assert ctp.reason(order) == ("745-605_4+k_acme panch_box two (id_63215_01).pdf\n +\n"
                                 "745-605_4_acme panch_box one (id_63215_02).pdf")


@pytest.mark.parametrize("name, new", [
    ("Acme     4 pl", "Acme   (id_63215)     4 pl"),
    ("Some design для other 0,15     2 pl", "Some design для other 0,15   (id_63215)     2 pl"),
    ("Box city     13 pl", "Box city   (id_63215)     13 pl"),
    ("box 13pl", "box   (id_63215)     13pl"),
])
def test_the_number_goes_where_f7_puts_it(name, new):
    assert ctp.folder_with_id(name, "63215") == new


def test_a_folder_that_already_has_its_number():
    order = read("ACME   (id_00042)     5 pl", ["745-605_4+k_acme_box (id_00042_01).pdf"])
    assert order.order_id == "00042" and order.pdfs[0].new_name == order.pdfs[0].name
    assert ctp.reason(order) == "745-605_4+k_acme_box (id_00042_01).pdf"


def test_pdfs_without_a_number_continue_after_the_highest():
    order = read("ACME   (id_00042)     9 pl", ["745-605_4_acme_b (id_00042_02).pdf", "745-605_4_acme_a.pdf",
                                                 "745-605_z1_acme_c (id_00042_01).pdf"])
    assert [p.new_name for p in order.pdfs] == ["745-605_z1_acme_c (id_00042_01).pdf",
                                                "745-605_4_acme_b (id_00042_02).pdf",
                                                "745-605_4_acme_a (id_00042_03).pdf"]


def test_signatures_f8_writes():
    assert read("ACME     13 PL", ["015-510-400_13_acme_x.pdf"]).signed == 13
    assert read("ACME 3pl", ["015-510-400_myk_acme_x.pdf"]).signed == 3


def test_thumbs_db_and_the_clients_own_pdfs_are_left_alone():
    order = read("ACME     4 pl", ["745-605_4_acme_x.pdf", "Thumbs.db"], root_files=["client artwork.pdf", "job.cdr"])
    assert order.plates == 4 and len(order.pdfs) == 1


def test_any_case_of_pdf_folder():
    assert read("ACME     4 pl", ["745-605_4_acme_x.pdf"], pdf_dir="pdf").pdf_folder == "pdf"


def test_a_copy_is_one_more_set_by_default():
    order = read("ACME 2 шт     8 pl", ["745-605_4_acme_x.pdf", "745-605_4_acme_x — копия.pdf"])
    assert order.plates == 8 and order.notes == ["учтена копия"]
    assert "копия" in refusal("ACME 2 шт     8 pl", ["745-605_4_acme_x.pdf", "745-605_4_acme_x — копия.pdf"],
                              copies="refuse")


def test_burning_adds_a_row_but_not_without_it():
    assert read("ACME + обжиг     4 pl", ["1030-790_4_acme_x.pdf"]).burn
    assert read("ACME     4 pl", ["1030-790_4_acme objig_x.pdf"]).burn
    assert read("ACME     4 pl", ["1030-790_4_acme С лёгким ОБЖИГОМ_x.pdf"]).burn
    assert not read("ACME БЕЗ обжига     4 pl", ["1030-790_4_acme_x.pdf"]).burn
    assert not read("ACME     4 pl", ["1030-790_4_acme_БЕЗ_ОБЖИГА_x.pdf"]).burn


# --- where the folder is ------------------------------------------------------------------------------

def test_only_inside_the_main_folder_and_in_the_root_of_a_day():
    disk = disk_with("ACME     4 pl", ["745-605_4_acme_x.pdf"])
    with pytest.raises(Refusal, match="только внутри основной папки"):
        ctp.read_order(r"C:\Users\me\Desktop\ACME     4 pl", [ROOT], disk, today=DAY)
    with pytest.raises(Refusal, match="Не задана основная папка"):
        ctp.read_order(f"{DAY_PATH}\\ACME     4 pl", [], disk, today=DAY)
    for path in (ROOT + r"\2026", ROOT + r"\2026\ДЕКАБРЬ", DAY_PATH):
        with pytest.raises(Refusal, match="папка года, месяца или дня"):
            ctp.read_order(path, [ROOT], disk, today=DAY)
    with pytest.raises(Refusal, match="саму папку заказа"):
        ctp.read_order(f"{DAY_PATH}\\ACME     4 pl\\PDF", [ROOT], disk, today=DAY)


@pytest.mark.parametrize("set_in_settings", [
    ROOT + r"\2026", ROOT + r"\2026\\", ROOT + r"\2026\ДЕКАБРЬ", ROOT + r"\2026\CЕНТЯБРЬ", DAY_PATH,
])
def test_a_year_month_or_day_folder_in_the_settings_works_as_the_main_folder(set_in_settings):
    # an operator set «…\2026» as the main folder: every order folder of a day was refused as «папка года,
    # месяца или дня», and a folder in «готов» as not in a day folder
    disk = disk_with("ACME     4 pl", ["745-605_4_acme_x.pdf"])
    order = ctp.read_order(f"{DAY_PATH}\\ACME     4 pl", [set_in_settings], disk, today=DAY)
    assert order.plates == 4 and order.location.root == ROOT and order.location.day_path == DAY_PATH
    with pytest.raises(Refusal, match="папка года, месяца или дня"):
        ctp.read_order(DAY_PATH, [set_in_settings], disk, today=DAY)
    loc = ctp.locate(f"{DAY_PATH}\\ГОТОВ\\ACME     4 pl", [set_in_settings])
    assert loc.done and loc.day_path == DAY_PATH


def test_main_folder_is_above_the_year_only_when_the_names_say_so():
    assert ctp.main_folder(r"\\nas\f\CtP\2026") == r"\\nas\f\CtP"
    assert ctp.main_folder(r"\\nas\f\CtP\2026\ДЕКАБРЬ\7.12.26") == r"\\nas\f\CtP"
    assert ctp.main_folder(r"D:\2026") == "D:"
    # a folder below a year that is not a month, or a month without a day after it: the folder as set
    assert ctp.main_folder(r"\\nas\f\2026\CtP out") == r"\\nas\f\2026\CtP out"
    assert ctp.main_folder(r"\\nas\f\2026\ДЕКАБРЬ\CtP") == r"\\nas\f\2026\ДЕКАБРЬ\CtP"
    assert ctp.main_folder(ROOT) == ROOT


def test_case_and_slashes_of_the_main_folder_do_not_matter():
    disk = disk_with("ACME     4 pl", ["745-605_4_acme_x.pdf"])
    order = ctp.read_order(f"{DAY_PATH.upper()}\\ACME     4 pl", [ROOT.lower() + "\\"], disk, today=DAY)
    assert order.plates == 4


@pytest.mark.parametrize("group", [["готов"], ["ГОТОВ", "НА МАШИНАХ"], ["Готов", "на машинах"], ["НА МАШИНАХ"]])
def test_a_folder_in_done_is_read_whatever_its_day(group):
    # F9 there compares the folder with the CRM (ctp_again)
    name = "ACME   (id_00042)     4 pl"
    disk = disk_with(name, ["745-605_4_acme_x (id_00042_01).pdf"], group=group)
    path = "\\".join([DAY_PATH, *group, name])
    for today in (DAY, DAY + datetime.timedelta(3)):
        loc = ctp.read_order(path, [ROOT], disk, today=today).location
        assert (loc.done, loc.day_path, loc.day, loc.name) == (True, DAY_PATH, DAY, name)
    with pytest.raises(Refusal, match="саму папку заказа"):
        ctp.read_order(path + "\\PDF", [ROOT], disk, today=DAY)
    assert not read("ACME     4 pl", ["745-605_4_acme_x.pdf"]).location.done


@pytest.mark.parametrize("group", ["НЕ ГОТОВ", "не готов"])
def test_not_done(group):
    disk = disk_with("ACME     4 pl", ["745-605_4_acme_x.pdf"], group=[group])
    with pytest.raises(Refusal, match="НЕ ГОТОВ"):
        ctp.read_order(f"{DAY_PATH}\\{group}\\ACME     4 pl", [ROOT], disk, today=DAY)


def test_the_group_folders_themselves():
    disk = disk_with("ACME     4 pl", ["745-605_4_acme_x.pdf"], group=["ГОТОВ", "НА МАШИНАХ"])
    for path in (DAY_PATH + r"\ГОТОВ", DAY_PATH + r"\ГОТОВ\НА МАШИНАХ"):
        with pytest.raises(Refusal, match="саму папку заказа"):
            ctp.read_order(path, [ROOT], disk, today=DAY)


def test_day_folders_with_commas_and_one_digit_days():
    for day, date in (("21.10,26", datetime.date(2026, 10, 21)), ("30,11,26", datetime.date(2026, 11, 30)),
                      ("5.12.26", DAY)):
        disk = disk_with("ACME     4 pl", ["745-605_4_acme_x.pdf"], day=day)
        order = ctp.read_order(f"{ROOT}\\2026\\ДЕКАБРЬ\\{day}\\ACME     4 pl", [ROOT], disk, today=date)
        assert order.location.day == date


def test_another_day_only_when_allowed():
    assert "не сегодняшнего дня" in refusal("ACME     4 pl", ["745-605_4_acme_x.pdf"], today=DAY + datetime.timedelta(1))
    assert read("ACME     4 pl", ["745-605_4_acme_x.pdf"], today=DAY + datetime.timedelta(1), past_days=True).plates == 4


# --- refusals -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("folder, pdfs, why", [
    ("ACME", ["745-605_4_acme_x.pdf"], "сначала посчитайте пластины"),
    ("ACME     4 зд", ["745-605_4_acme_x.pdf"], "сначала посчитайте пластины"),
    ("ACME     4 p", ["745-605_4_acme_x.pdf"], "сначала посчитайте пластины"),
    ("ACME  4  pl", ["745-605_4_acme_x.pdf"], "сначала посчитайте пластины"),
    ("BIG ONE 485×400 KL 25", ["745-605_4_acme_x.pdf"], "сначала посчитайте пластины"),
    ("ACME     5 pl", ["745-605_4_acme_x.pdf"], "По файлам 4 пл., в имени папки 5"),
    ("отмена ACME     4 pl", ["745-605_4_acme_x.pdf"], "отмена"),
    ("ACME perevivod     4 pl", ["745-605_4_acme_x.pdf"], "Перевывод или брак"),
    ("перевывод ACME     4 pl", ["745-605_4_acme_x.pdf"], "Перевывод или брак"),
    ("ACME brak     4 pl", ["745-605_4_acme_x.pdf"], "Перевывод или брак"),
    ("ACME     4 pl", ["745-605_4_acme_x отмена.pdf"], "отмена"),
    ("ACME     4 pl", ["745-605_4_acme_x_Part1.pdf"], "разбит на части"),
    ("ACME     4 pl", ["745-605_4_acme_x_Часть1.pdf"], "разбит на части"),
    ("ACME     4 pl", ["-745-605_4_acme_x.pdf"], "начинается с «-»"),
    ("ACME     4 pl", ["0015-510-400_4_acme_x.pdf"], "Лишняя цифра"),
    ("ACME     4 pl", ["11460-1180_4_acme_x.pdf"], "Лишняя цифра"),
    ("ACME     4 pl", ["745-065_4_acme_x.pdf"], "Лишняя цифра"),
    ("ACME     4 pl", ["745-605_?_acme_x.pdf"], "Не понял число пластин"),
    ("ACME     4 pl", ["acme.pdf"], "Лишняя цифра"),
    ("ACME     8 pl", ["745-605_4_acme_x.pdf", "1030-790_4_acme_y.pdf"], "разных форматов"),
    ("ACME     4 pl", ["745-605_4_acme_x (id_12345_01).pdf"], "У папки нет номера, а у PDF есть"),
    ("ACME   (id_00042)     4 pl", ["745-605_4_acme_x (id_00041_01).pdf"], "Номер у PDF не тот"),
    ("ACME   (id_00042)     8 pl", ["745-605_4_acme_x (id_00042_01).pdf", "745-605_4_acme_y (id_00042_01).pdf"],
     "Два PDF с одним номером"),
    ("ACME   (id_00042)     4 pl", ["745-605_4_acme_x (id_00042).pdf"], "Непонятный номер"),
    ("ACME     4 pl", ["745-605_4_acme_x.pdf", "job.cdr"], "не только PDF"),
    ("ACME     4 pl", [], "нет PDF"),
])
def test_refusals(folder, pdfs, why):
    assert why in refusal(folder, pdfs)


def test_refusals_about_folders():
    assert "нет папки «PDF»" in refusal("ACME     4 pl", [], pdf_dir=None)
    assert "а здесь «PD»" in refusal("ACME     4 pl", ["745-605_4_acme_x.pdf"], pdf_dir="PD")
    assert "одна папка «PDF», а их 2" in refusal("ACME     4 pl", ["745-605_4_acme_x.pdf"], extra_dirs=["TIFF"])
    assert "PDF с номером лежит в самой папке" in refusal("ACME     4 pl", ["745-605_4_acme_x.pdf"],
                                                         root_files=["745-605_4_acme_x (id_12345_01).pdf"])


def test_a_name_windows_would_not_take():
    long = "745-605_4_acme_" + "x" * 230 + ".pdf"
    order = read("ACME     4 pl", [long])
    with pytest.raises(Refusal, match="длиннее 255"):
        ctp.number_pdfs(order, "63215")


# --- the CRM row --------------------------------------------------------------------------------------

PRODUCTS = [Product("1", "510 x 400 - 0.15-/10.08.2026"), Product("2", "510 x 400 - 0.30-/10.08.2026"),
            Product("3", "745 x 605 - 0.30-/10.08.2026"), Product("4", "588 x 340 - 0.30-/10.08.2026"),
            Product("5", "1280 x 1060 - 0.30-/10.08.2026"), Product("6", "Offset Plastina 745 x 605 - 0.30/10.08.26"),
            Product("7", "обжиг офсет. форм А1"), Product("8", "обжиг офсет. форм В0"),
            Product("9", "525 x 459 - 0.15-/10.08.2026")]


def test_the_product_is_found_by_its_sizes():
    assert ctp.plate_product(Format(745, 605), "745-605", {}, PRODUCTS).id == "3"   # not the empty plates for sale
    assert ctp.plate_product(Format(340, 588), "340-588", {}, PRODUCTS).id == "4"   # the other way round
    assert ctp.plate_product(Format(525, 459), "525-459", {}, PRODUCTS).id == "9"   # one thickness only
    assert ctp.plate_product(Format(510, 400, "0.15"), "015-510-400", {}, PRODUCTS).id == "1"
    assert ctp.plate_product(Format(510, 400, "0.30"), "03-510-400", {}, PRODUCTS).id == "2"


def test_the_settings_table_comes_first():
    table = {"1280-1160": "1280 x 1060 - 0.30"}
    assert ctp.plate_product(Format(1280, 1160), "1280-1160", table, PRODUCTS).id == "5"
    with pytest.raises(Refusal, match="добавьте формат"):
        ctp.plate_product(Format(1280, 1160), "1280-1160", {}, PRODUCTS)
    with pytest.raises(Refusal, match="несколько продукций"):
        ctp.plate_product(Format(510, 400), "510-400", {}, PRODUCTS)


def test_burning():
    table = {"1030-790": "А1", "1280-1060": "B0"}
    assert ctp.burn_product(ctp.burn_class(Format(1030, 790), "1030-790", table), PRODUCTS).id == "7"
    assert ctp.burn_product(ctp.burn_class(Format(1280, 1060), "1280-1060", table), PRODUCTS).id == "8"
    with pytest.raises(Refusal, match="нет класса обжига"):
        ctp.burn_class(Format(745, 605), "745-605", table)


def test_the_company_table():
    table = {"ACME Panch": "ACME LLC (city)"}
    assert ctp.company_from_table("acme  panch", table) == "ACME LLC (city)"
    assert ctp.company_from_table("other", table) is None
    assert ctp.company_from_table("", table) is None


# --- one press (ctp_run) ------------------------------------------------------------------------------

def settings(**kw):
    from switcher.config import CtpCrm

    return CtpCrm(roots=[ROOT], **kw)


def test_the_keys_work_only_once_a_main_folder_is_set():
    from switcher.config import CtpCrm
    from switcher.ctp_run import explorer_keys

    f8 = {(frozenset(), 0x77): "count", (frozenset({"shift"}), 0x77): "show-count"}
    assert explorer_keys(CtpCrm()) == {}
    assert explorer_keys(settings()) == {(frozenset({"shift"}), 0x78): "show", **f8}     # F9 itself stays Explorer's
    assert explorer_keys(settings(enabled=True)) == {(frozenset({"shift"}), 0x78): "show",
                                                     (frozenset(), 0x78): "enter",
                                                     (frozenset({"ctrl", "shift"}), 0x78): "enter-many", **f8}
    assert explorer_keys(settings(count_plates=False)) == {(frozenset({"shift"}), 0x78): "show"}
    assert explorer_keys(settings(enabled=True, hotkey="<f8>"))[(frozenset(), 0x77)] == "enter"     # the user's choice


def test_one_folder_must_be_selected():
    from switcher.ctp_run import pick

    yes, same = (lambda p: True), (lambda p: p)
    assert pick([r"Z:\CtP\x"], yes, lambda p: p.replace("Z:", r"\\nas\share")) == r"\\nas\share\CtP\x"
    for paths, why in ((None, "Не вижу"), ([], "Ничего не выделено"), (["a", "b"], "одну папку"),
                       ([""], "не папка")):
        with pytest.raises(Refusal, match=why):
            pick(paths, yes, same)
    with pytest.raises(Refusal, match="не папка"):
        pick(["a.pdf"], lambda p: False, same)


def test_what_shift_f9_shows():
    from switcher import ctp_run

    disk = disk_with("ACME + обжиг     9 pl", ["1030-790_4+k_acme panch_box two.pdf", "1030-790_4_acme panch_box one.pdf"])
    s = settings(burn_classes={"1030-790": "А1"}, clients={"Acme Panch": "ACME LLC (city)"})
    plan = ctp_run.preview(f"{DAY_PATH}\\ACME + обжиг     9 pl", s, disk, today=DAY)
    assert plan.new_number and plan.order_id == ctp_run.NO_NUMBER
    assert plan.folder_name == "ACME + обжиг   (id_NNNNN)     9 pl"
    assert [(r.what, r.quantity) for r in plan.rows] == [("пластины", 9), ("обжиг", 9)]
    assert plan.company == "ACME LLC (city)" and plan.company_from == "таблица настроек"
    text = ctp_run.describe(plan)
    assert "обжиг офсет. форм А1 · 9 шт" in text and "1030-790_4_acme panch_box one (id_NNNNN_02).pdf" in text
    assert "номер — следующий по счётчику" in text
    # with the CRM's products and the counter's number
    products = [Product("1", "1030 x 790 - 0.30-/10.08.2026"), Product("2", "обжиг офсет. форм А1")]
    plan = ctp_run.preview(f"{DAY_PATH}\\ACME + обжиг     9 pl", s, disk, today=DAY, products=products,
                           next_id="63215")
    assert [r.product.id for r in plan.rows] == ["1", "2"]
    assert plan.reason.startswith("1030-790_4+k_acme panch_box two (id_63215_01).pdf\n +\n")
    assert "номер" not in " ".join(plan.waits)


def test_burning_without_a_class_is_refused_before_anything():
    from switcher import ctp_run

    disk = disk_with("ACME + обжиг     4 pl", ["1030-790_4_acme_x.pdf"])
    with pytest.raises(Refusal, match="нет класса обжига"):
        ctp_run.preview(f"{DAY_PATH}\\ACME + обжиг     4 pl", settings(), disk, today=DAY)
