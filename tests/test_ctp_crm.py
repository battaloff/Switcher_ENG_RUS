"""«Внести в CRM»: the CRM's form over HTTP (switcher/ctp_crm.py), against a made-up CRM in memory."""

import io
import urllib.error
import urllib.parse
from email.message import Message

import pytest

from switcher import secrets
from switcher.config import CtpCrm
from switcher.ctp import Product
from switcher.ctp_crm import Crm, CrmFailed, NoAnswer, form_names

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
