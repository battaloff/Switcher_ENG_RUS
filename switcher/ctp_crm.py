"""Entering a row into the CRM the way its form «Обслуживание клиентов» does: HTTP as the operator.

The CRM then does everything itself — its checks, the sum from its own prices, the stock, the client's
balance and debt limit, its audit log (``pages/action/add_service.php``).  Switcher never writes into
the CRM's database and never changes its code.

The addresses and fields are those of the CRM's own pages:
- login — POST ``index.php``: ``login``, ``password``, ``authoriz_submit`` (``pages/signin.php``), then
  the session cookie;
- products — POST ``pages/load_action/product_type.php``: ``_do=faculty``, ``product_type=1``,
  ``servise=1`` → ``<option value="<id>@<price Н>@<price П>">name</option>``;
- discount — POST ``pages/load_action/discount.php``: ``_do=discount``, ``company_name``,
  ``product_type``, ``payment_type`` → the number (``discount4`` for Н, ``discount1`` for П; 0 for a
  company it doesn't know — so the company is checked through the database first);
- a row — POST ``index.php?page=service&action=add_service`` (the form ``form_service``).  Success is a
  redirect to ``result=add_success``; anything else is an error, its text from the page's
  ``alert-error`` block.  The redirect is not followed.  Switcher also sends ``over_limit_ok=1`` (the
  owner: a debt over the company's limit must not stop F9): a CRM that knows it enters the row anyway
  and says so with ``over_limit=1`` in the redirect; an older add_service.php refuses as before.

A POST that got no answer is never sent again: the row may be in the CRM already (``NoAnswer``; the
caller looks for it through the database).
"""

from __future__ import annotations

import html
import http.cookiejar
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .ctp import Product, Refusal

TIMEOUT = 20
# who the CRM lets add services (pages/action/add_service.php); in this shop «menezher» are the operators
# and «operator» the managers
MAY_ENTER = ("menezher", "director", "accountant")
ROLE_NAMES = {"menezher": "оператор", "director": "директор", "accountant": "бухгалтер", "operator": "менеджер"}
FORM_FIELDS =("company_name", "product_type", "product_name", "product_capacity", "reason", "discount",
               "payment_type", "paid_summ", "width", "height")
PLATES = "1"
PAYMENT_CODE = {"Н": "1", "П": "2"}
LOGIN_PAGE = re.compile(r"""name=["']?authoriz_submit""", re.IGNORECASE)
OPTION = re.compile(r"""<option\s+value=["']([^"']*)["'][^>]*>(.*?)</option>""", re.IGNORECASE | re.DOTALL)
ALERT_ERROR = re.compile(r"""alert-error.*?</strong>(.*?)</div>""", re.IGNORECASE | re.DOTALL)
OVER_LIMIT = re.compile(r"[?&]over_limit=1(?:&|$)")
LIMIT_REFUSED = re.compile(r"больше\s+лимита", re.IGNORECASE)    # «Долг предприятия больше лимита. …»
TAG = re.compile(r"<[^>]+>")


class CrmFailed(Refusal):
    """The CRM said no (its own words), or could not be reached before anything was sent."""


class NoAnswer(Exception):
    """A POST that changes the CRM got no answer: it may have landed.  Never send it again blindly."""


@dataclass
class Response:
    status: int
    location: str
    text: str


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _page_error(text: str) -> str:
    m = ALERT_ERROR.search(text)
    return " ".join(html.unescape(TAG.sub(" ", m.group(1))).split()) if m else ""


def form_names(page: str, form: str = "form_service") -> set[str]:
    """The names of the fields of one form of a page."""
    m = re.search(rf"""<form[^>]*name=["']?{form}["']?[^>]*>(.*?)</form>""", page, re.IGNORECASE | re.DOTALL)
    if not m:
        return set()
    return set(re.findall(r"""<(?:input|select|textarea)[^>]*\bname=["']?([\w\[\]]+)""", m.group(1), re.IGNORECASE))


class Crm:
    """The CRM as its operator sees it.  ``opener`` (tests): an urllib opener that doesn't follow redirects."""

    def __init__(self, settings, opener=None, timeout: float = TIMEOUT):
        self.settings = settings
        self.timeout = timeout
        self.jar = http.cookiejar.CookieJar()
        self.opener = opener or urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar),
                                                            _NoRedirect())
        self.logged_in = False

    @property
    def base(self) -> str:
        url = self.settings.crm_url.strip()
        if not url:
            raise CrmFailed("Не задан адрес CRM: укажите его в настройках Switcher.")
        return url if url.endswith("/") else url + "/"

    def _send(self, path: str, fields: dict | None = None) -> Response:
        data = urllib.parse.urlencode(fields).encode("utf-8") if fields is not None else None
        request = urllib.request.Request(urllib.parse.urljoin(self.base, path), data=data)
        if data is not None:
            request.add_header("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
        try:
            with self.opener.open(request, timeout=self.timeout) as r:
                return Response(r.status, r.headers.get("Location", ""), r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:     # a redirect (not followed) or an HTTP error
            body = e.read().decode("utf-8", "replace") if e.fp else ""
            return Response(e.code, e.headers.get("Location", "") if e.headers else "", body)

    def _call(self, path: str, fields: dict | None = None) -> Response:
        """A request that changes nothing: a failure is a refusal."""
        try:
            return self._send(path, fields)
        except OSError as exc:      # no network, a timeout (URLError and TimeoutError are OSErrors)
            raise CrmFailed(f"Нет связи с CRM ({self.base}): {getattr(exc, 'reason', exc)}. Нажмите ещё раз.") from None

    # -- what doesn't change the CRM ------------------------------------------------------------------

    def login(self) -> None:
        from . import secrets

        s = self.settings
        if not s.crm_login.strip() or not s.crm_password:
            raise CrmFailed("Не заданы логин и пароль CRM: укажите их в настройках Switcher.")
        r = self._call("index.php", {"login": s.crm_login.strip(), "password": secrets.reveal(s.crm_password),
                                     "authoriz_submit": ""})
        if r.status in (301, 302, 303) and "signin" not in r.location:
            self.logged_in = True
            return
        error = _page_error(r.text)
        raise CrmFailed("CRM не пускает: " + (error or f"ответ {r.status}") + " Проверьте логин и пароль в "
                        "настройках Switcher.")

    def _page(self, path: str) -> str:
        """A page behind the login (logs in once more if the session has ended)."""
        if not self.logged_in:
            self.login()
        r = self._call(path)
        if LOGIN_PAGE.search(r.text) or r.status in (301, 302, 303):
            self.logged_in = False
            self.login()
            r = self._call(path)
            if LOGIN_PAGE.search(r.text):
                raise CrmFailed("CRM не входит: после входа снова страница входа.")
        return r.text

    def check_form(self) -> None:
        """The service form still has every field Switcher sends (the CRM on the server may be newer)."""
        missing = [f for f in FORM_FIELDS if f not in form_names(self._page("index.php?page=service"))]
        if missing:
            raise CrmFailed("Форма «Обслуживание клиентов» в CRM изменилась (нет полей: " + ", ".join(missing)
                            + "). Внесение выключено, пока Switcher не обновят.")

    def check(self, reader) -> str:
        """The settings' «Проверить вход»: the login works, the CRM lets it add services (its type, read
        through the database) and the service form has every field Switcher sends."""
        self.login()
        login = self.settings.crm_login.strip()
        kind = reader.user_type(login)
        if kind is None:
            raise CrmFailed(f"CRM пускает «{login}», но в её базе такого входа не видно — проверьте «Чтение CRM».")
        if kind not in MAY_ENTER:
            raise CrmFailed(f"Вход «{login}» — {ROLE_NAMES.get(kind, kind)}: CRM не даёт ему вносить услуги. "
                            "Нужен вход оператора.")
        self.check_form()
        return f"Вход есть: {login} ({ROLE_NAMES[kind]}), форма «Обслуживание клиентов» на месте."

    def products(self) -> list[Product]:
        r = self._call("pages/load_action/product_type.php", {"_do": "faculty", "product_type": PLATES, "servise": "1"})
        products = []
        for value, name in OPTION.findall(r.text):
            parts = value.split("@")
            if len(parts) == 3 and parts[0].strip():
                products.append(Product(parts[0].strip(), " ".join(html.unescape(TAG.sub("", name)).split()),
                                        parts[1], parts[2]))
        if not products:
            raise CrmFailed("CRM не дала список продукции (пластины).")
        return products

    def discount(self, company: str, payment: str) -> str:
        r = self._call("pages/load_action/discount.php", {"_do": "discount", "company_name": company,
                                                          "product_type": PLATES, "payment_type": PAYMENT_CODE[payment]})
        value = r.text.strip()
        if not re.fullmatch(r"\d+(?:[.,]\d+)?", value):
            raise CrmFailed(f"CRM не дала скидку предприятия «{company}» (ответ «{value[:40]}»).")
        return value

    # -- the one that does ---------------------------------------------------------------------------

    def add_service(self, company: str, product: Product, quantity: int, reason: str, discount: str,
                    payment: str) -> bool:
        """One row, as the form sends it; True: entered over the company's debt limit.  CrmFailed: the CRM
        refused (nothing added); NoAnswer: unknown."""
        if not self.logged_in:
            self.login()
        fields = {"company_name": company, "product_type": PLATES, "product_name": product.option,
                  "product_capacity": str(quantity), "surface": "", "discount": discount,
                  # a browser sends a text box's lines with CRLF, and the CRM keeps them so
                  "reason": reason.replace("\r\n", "\n").replace("\n", "\r\n"),
                  "payment_type": PAYMENT_CODE[payment], "product_summ": "", "paid_summ": "0",
                  "width": "0", "height": "0",
                  "over_limit_ok": "1"}     # not in the form: the CRM's own addition for F9
        for attempt in (1, 2):
            try:
                r = self._send("index.php?page=service&action=add_service", fields)
            except OSError as exc:      # no network, a timeout (URLError and TimeoutError are OSErrors)
                raise NoAnswer(str(getattr(exc, "reason", exc))) from None
            if r.status in (301, 302, 303) and "result=add_success" in r.location:
                return bool(OVER_LIMIT.search(r.location))
            if LOGIN_PAGE.search(r.text) and attempt == 1:
                # the session had ended: the CRM showed the login page and ran nothing — log in, send again
                self.logged_in = False
                self.login()
                continue
            error = _page_error(r.text)
            if LIMIT_REFUSED.search(error):
                raise CrmFailed(f"CRM не вносит сверх лимита долга: на сервере старая add_service.php "
                                f"(ответ CRM: «{error}»).")
            raise CrmFailed("CRM не добавила строку: " + (error or f"ответ {r.status} без текста ошибки — "
                                                          "похоже, у этого входа нет права вносить услуги."))
        raise CrmFailed("CRM не входит: после входа снова страница входа.")
