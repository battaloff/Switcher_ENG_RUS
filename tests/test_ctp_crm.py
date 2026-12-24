"""«Внести в CRM»: the CRM's form over HTTP (switcher/ctp_crm.py), against a made-up CRM in memory."""

import http.cookiejar
import io
import urllib.error
import urllib.parse
from email.message import Message

import pytest

from switcher import secrets
from switcher.config import CtpCrm
from switcher.ctp import Product
from switcher.ctp_crm import Crm, CrmFailed, EditForm, NoAnswer, form_names
from switcher.ctp_reader import CrmRow

ERROR_PAGE = ('<div class="alert alert-error"><button class="close">&times;</button>'
              '<strong>Ошибка!</strong> Долг предприятия больше лимита. Услуга не добавлена.</div>')
LOGIN_PAGE = '<form><input name="login"><input name="password"><button name="authoriz_submit"></button></form>'
SERVICE_PAGE = ('<form class="form-horizontal" name="form_service" action="index.php?page=service&action=add_service">'
                + "".join(f'<input name="{n}">' for n in ("company_name", "product_capacity", "discount",
                                                            "paid_summ", "width", "height"))
                + '<select name="product_type"></select><select name="product_name"></select>'
                  '<select name="payment_type"></select><textarea name="reason"></textarea></form>')


class Reply:
    def __init__(self, status=200, text="", location=""):
        self.status, self.text, self.location = status, text, location
        self.headers = Message()
        if location:
            self.headers["Location"] = location

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def read(self):
        return self.text.encode("utf-8")


class FakeCrm:
    """Answers by path; records what was sent.  ``answers[path]``: a Reply, a list of them, or an exception."""

    def __init__(self, **answers):
        self.answers = {"index.php": Reply(302, location="index.php"), **answers}
        self.sent = []

    def open(self, request, timeout=None):
        path = request.full_url.split("/programm/", 1)[1]
        fields = dict(urllib.parse.parse_qsl(request.data.decode(), keep_blank_values=True)) if request.data else None
        self.sent.append((path, fields))
        answer = self.answers[path]
        if isinstance(answer, list):
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if answer.status >= 300:
            raise urllib.error.HTTPError(request.full_url, answer.status, "", answer.headers, io.BytesIO(answer.read()))
        return answer


def crm(fake, **kw):
    s = CtpCrm(crm_url="http://crm.local/programm", crm_login="op", crm_password=secrets.protect("pw"), **kw)
    return Crm(s, opener=fake)


PLATE = Product("12", "745 x 605 - 0.30-/10.08.2026", "51750", "46000")
ADD = "index.php?page=service&action=add_service"


def test_a_row_is_sent_as_the_form_sends_it():
    fake = FakeCrm(**{ADD: Reply(302, location="index.php?page=service&result=add_success")})
    crm(fake).add_service("O'ZBEK & CO", PLATE, 9, "a (id_00001_01).pdf\n +\nb (id_00001_02).pdf", "10", "П")
    assert fake.sent[0] == ("index.php", {"login": "op", "password": "pw", "authoriz_submit": ""})
    path, fields = fake.sent[1]
    assert path == ADD
    assert fields == {"company_name": "O'ZBEK & CO", "product_type": "1", "product_name": "12@51750@46000",
                      "product_capacity": "9", "surface": "", "discount": "10",
                      "reason": "a (id_00001_01).pdf\r\n +\r\nb (id_00001_02).pdf", "payment_type": "2",
                      "product_summ": "", "paid_summ": "0", "width": "0", "height": "0",
                      "over_limit_ok": "1"}


def test_a_debt_over_the_limit_does_not_stop_it():
    # the CRM with the owner's change enters the row anyway and says so in the redirect
    fake = FakeCrm(**{ADD: [Reply(302, location="index.php?page=service&result=add_success&over_limit=1"),
                            Reply(302, location="index.php?page=service&result=add_success")]})
    c = crm(fake)
    assert c.add_service("ACME", PLATE, 1, "x.pdf", "0", "Н") is True
    assert c.add_service("ACME", PLATE, 1, "y.pdf", "0", "Н") is False
    assert all(fields["over_limit_ok"] == "1" for path, fields in fake.sent if path == ADD)
    # an older add_service.php refuses as before: said plainly what is wrong
    fake = FakeCrm(**{ADD: Reply(200, ERROR_PAGE)})
    with pytest.raises(CrmFailed, match="CRM не вносит сверх лимита долга: на сервере старая add_service.php"):
        crm(fake).add_service("ACME", PLATE, 1, "x.pdf", "0", "Н")


def test_the_crms_own_words_are_shown():
    fake = FakeCrm(**{ADD: Reply(200, ERROR_PAGE.replace("Долг предприятия больше лимита. Услуга не добавлена.",
                                                         "Такого предприятия нет. Выберите предприятие из списка."))})
    with pytest.raises(CrmFailed, match="CRM не добавила строку: Такого предприятия нет"):
        crm(fake).add_service("ACME", PLATE, 1, "x.pdf", "0", "Н")
    fake = FakeCrm(**{ADD: Reply(200, "<html>service page</html>")})
    with pytest.raises(CrmFailed, match="нет права вносить услуги"):
        crm(fake).add_service("ACME", PLATE, 1, "x.pdf", "0", "Н")


def test_a_post_without_an_answer_is_never_sent_again():
    fake = FakeCrm(**{ADD: [TimeoutError("timed out"), Reply(302, location="x&result=add_success")]})
    with pytest.raises(NoAnswer):
        crm(fake).add_service("ACME", PLATE, 1, "x.pdf", "0", "Н")
    assert [p for p, _ in fake.sent].count(ADD) == 1


def test_an_ended_session_logs_in_again_once():
    fake = FakeCrm(**{ADD: [Reply(200, LOGIN_PAGE), Reply(302, location="index.php?page=service&result=add_success")]})
    crm(fake).add_service("ACME", PLATE, 1, "x.pdf", "0", "Н")
    assert [p for p, _ in fake.sent] == ["index.php", ADD, "index.php", ADD]


def test_a_wrong_password():
    fake = FakeCrm(**{"index.php": Reply(200, '<div class="alert alert-error"><strong>Ошибка!</strong> '
                                              'Неверный логин или пароль.</div>' + LOGIN_PAGE)})
    with pytest.raises(CrmFailed, match="Неверный логин или пароль"):
        crm(fake).login()


def test_products_and_discount():
    options = ('<option value="">--Наименование продукции--</option>'
               '<option value="12@51750@46000">745 x 605 - 0.30-/10.08.2026</option>'
               '<option value="7@1@2">обжиг офсет. форм А1</option>')
    fake = FakeCrm(**{"pages/load_action/product_type.php": Reply(200, options),
                      "pages/load_action/discount.php": [Reply(200, " 10 "), Reply(200, "Warning: oops")]})
    c = crm(fake)
    assert c.products() == [PLATE, Product("7", "обжиг офсет. форм А1", "1", "2")]
    assert fake.sent[0][1] == {"_do": "faculty", "product_type": "1", "servise": "1"}
    assert c.discount("ACME", "Н") == "10"
    assert fake.sent[1][1] == {"_do": "discount", "company_name": "ACME", "product_type": "1", "payment_type": "1"}
    with pytest.raises(CrmFailed, match="не дала скидку"):
        c.discount("ACME", "П")


def test_the_form_must_still_have_every_field():
    assert "reason" in form_names(SERVICE_PAGE)
    crm(FakeCrm(**{"index.php?page=service": Reply(200, SERVICE_PAGE)})).check_form()
    page = SERVICE_PAGE.replace('<textarea name="reason"></textarea>', "")
    with pytest.raises(CrmFailed, match="нет полей: reason"):
        crm(FakeCrm(**{"index.php?page=service": Reply(200, page)})).check_form()


class Types:
    def __init__(self, **types):
        self.types = types

    def user_type(self, login):
        return self.types.get(login)


def test_check_login_wants_a_login_that_may_enter():
    form = {"index.php?page=service": Reply(200, SERVICE_PAGE)}
    assert "Вход есть: op (оператор)" in crm(FakeCrm(**form)).check(Types(op="menezher"))
    with pytest.raises(CrmFailed, match="менеджер: CRM не даёт ему вносить услуги"):
        crm(FakeCrm(**form)).check(Types(op="operator"))           # in this shop «operator» are managers
    with pytest.raises(CrmFailed, match="такого входа не видно"):
        crm(FakeCrm(**form)).check(Types())


def test_no_network_before_anything_is_sent():
    fake = FakeCrm(**{"index.php": urllib.error.URLError("refused")})
    with pytest.raises(CrmFailed, match=r"Нет связи с CRM \(http://crm.local/programm/\)"):
        crm(fake).login()
    with pytest.raises(CrmFailed, match="Не задан адрес CRM"):
        Crm(CtpCrm()).products()


# --- the page «Изменить услугу» ----------------------------------------------------------------------------------

ROW = CrmRow(42, "05.12.2026", 'O\'ZBEK & "CO"', PLATE.name, "12", "a (id_00001_01).pdf", "П", company_id=7)
EDIT = "index.php?page=edit_service&id=7&service_id=42&back=index.php%3Fpage%3Dservice"
SAVE = "index.php?page=service&action=update_service&id=42&back=index.php%3Fpage%3Dservice"
# made up, with everything that is easy to read wrong: another form before it, a field in a comment, quotes in the
# names, a list without a chosen line, two radio buttons, a text box with entities
EDIT_HTML = f"""<form action="index.php?page=info"><input name="search" value="x"></form>
<form action="{SAVE.replace('&', '&amp;')}" method="POST"><table>
<tr><td><input type="text" name="company_name" value="O&#039;ZBEK &amp; &quot;CO&quot;" data-source="[&quot;A&quot;]"></td></tr>
<!--tr><td><input type="checkbox" name="change_summ" checked /></td></tr-->
<tr><td><select name="product_name"><option value="">--</option><option value="3@1@2">other</option>
<option value="12@51750@46000" selected>745 x 605</option></select></td></tr>
<tr><td><input type="radio" name="payment_type"  value="1" /><input type="radio" name="payment_type" value="2" checked/></td></tr>
<tr><td><input name="discount" value="10"><input type="checkbox" name="off"><input name="product_capacity" value="12"></td></tr>
<tr><td><textarea name="reason" rows="4">a&#039;s (id_00001_01).pdf
 +
b (id_00001_02).pdf</textarea><select name="kind"><option value="k1">one</option></select></td></tr>
<tr><td><input name="date" value="2026.12.05"><input type="submit" name="ok" value="Ок"></td></tr></table></form>"""


def test_the_edit_form_is_read_as_a_browser_reads_it():
    form = EditForm(EDIT_HTML)
    assert form.action == SAVE
    assert form.fields == {"company_name": 'O\'ZBEK & "CO"', "product_name": "12@51750@46000", "payment_type": "2",
                           "discount": "10", "product_capacity": "12", "kind": "k1", "date": "2026.12.05",
                           "reason": "a's (id_00001_01).pdf\n +\nb (id_00001_02).pdf"}
    assert EditForm("<form action='index.php?page=info'><input name='a'></form>").fields == {}


@pytest.mark.parametrize("answer", ["index.php?page=service&result=edit_success", "index.php?page=info&result=add_success",
                                    "index.php?page=info&result=edit_success#s42"])
def test_a_row_is_changed_as_its_page_does_it(answer):
    fake = FakeCrm(**{EDIT: Reply(200, EDIT_HTML), SAVE: Reply(302, location=answer)})
    crm(fake).change_service(ROW, 8, "a (id_00001_01).pdf\n +\nc (id_00001_02).pdf")
    path, fields = fake.sent[-1]
    assert path == SAVE and fields == {**EditForm(EDIT_HTML).fields, "product_capacity": "8",
                                       "reason": "a (id_00001_01).pdf\r\n +\r\nc (id_00001_02).pdf"}


def test_the_product_of_a_row_is_changed():
    fake = FakeCrm(**{EDIT: Reply(200, EDIT_HTML), SAVE: Reply(302, location="x&result=edit_success")})
    crm(fake).change_service(ROW, 12, "a.pdf", Product("3", "1030 x 790 - 0.30-/10.08.2026"))
    assert fake.sent[-1] == (SAVE, {**EditForm(EDIT_HTML).fields, "product_name": "3@1@2", "reason": "a.pdf"})
    with pytest.raises(CrmFailed, match="На странице строки №42 в CRM нет продукции «1050 x 795»"):
        crm(fake).change_service(ROW, 12, "a.pdf", Product("33", "1050 x 795"))
    assert [p for p, _ in fake.sent].count(SAVE) == 1


@pytest.mark.parametrize("page, says", [
    (EDIT_HTML.replace('name="product_capacity" value="12"', 'name="product_capacity" value="9"'), "уже другое количество .9 шт"),
    (EDIT_HTML.replace('name="date"', 'name="day"'), "нет: date"),
    (EDIT_HTML.replace("checked/>", "/>"), "нет: payment_type"),
    (EDIT_HTML.replace("id=42", "id=43"), "CRM не открыла строку №42"),
    ('<div class="alert alert-block"><strong>Внимание!</strong> Такой услуги не существует!</div>', "Такой услуги не существует"),
    ("<html>home</html>", "нет права менять услуги"),
])
def test_a_page_that_is_not_what_it_was_changes_nothing(page, says):
    fake = FakeCrm(**{EDIT: Reply(200, page)})
    with pytest.raises(CrmFailed, match=says):
        crm(fake).change_service(ROW, 8, "a.pdf")
    assert not [p for p, _ in fake.sent if "update_service" in p]


def test_the_crm_refuses_a_change_or_does_not_answer():
    fake = FakeCrm(**{EDIT: Reply(200, EDIT_HTML), SAVE: Reply(200, ERROR_PAGE.replace("Услуга не добавлена", "Услуга не изменена"))})
    with pytest.raises(CrmFailed, match="CRM не изменила строку №42: Долг предприятия больше лимита. Услуга не изменена"):
        crm(fake).change_service(ROW, 8, "a.pdf")
    fake = FakeCrm(**{EDIT: Reply(200, EDIT_HTML), SAVE: Reply(302, location="index.php?page=info&result=add_error")})
    with pytest.raises(CrmFailed, match="CRM не изменила строку №42"):
        crm(fake).change_service(ROW, 8, "a.pdf")
    fake = FakeCrm(**{EDIT: Reply(200, EDIT_HTML), SAVE: [TimeoutError("timed out"), Reply(302, location="x&result=edit_success")]})
    with pytest.raises(NoAnswer):
        crm(fake).change_service(ROW, 8, "a.pdf")
    assert [p for p, _ in fake.sent].count(SAVE) == 1                               # never sent again
    fake = FakeCrm(**{EDIT: Reply(200, EDIT_HTML), SAVE: [Reply(200, LOGIN_PAGE), Reply(302, location="x&result=edit_success")]})
    crm(fake).change_service(ROW, 8, "a.pdf")                                       # the session had ended
    assert [p for p, _ in fake.sent] == ["index.php", EDIT, SAVE, "index.php", SAVE]


def test_the_next_morning_logs_in_afresh():
    # with the evening's session still alive the CRM shows its first page instead of taking the login: every F9
    # of the day was refused as «CRM не пускает: ответ 200»
    fake = FakeCrm()
    c = crm(fake)
    c.jar.set_cookie(http.cookiejar.Cookie(0, "PHPSESSID", "old", None, False, "crm.local", True, False, "/", True, False,
                                           None, False, None, None, {}))
    answered, fake.open = fake.open, lambda request, timeout=None: (
        Reply(200, "<html>home</html>") if list(c.jar) else answered(request, timeout))
    c.login()
    assert c.logged_in and list(c.jar) == []
