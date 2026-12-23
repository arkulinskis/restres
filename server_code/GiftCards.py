# GiftCards — Server Module. Restaurants sell gift cards online (Stripe) and at the till; staff take them as payment.
#
# Money: the RESTAURANT sells the card. Each restaurant connects its own Stripe account (Stripe Connect, Standard
# accounts, OAuth: one "Connect Stripe" button, nothing to paste). Buyers pay on Stripe Checkout as a direct charge on
# the restaurant's account, so the money never passes through PlanPlate (no payments licence needed: a card that works
# at one restaurant is a "closed-loop" card). The restaurant handles refunds, VAT/GST and its own payouts.
#
# App Secrets (Anvil: App Secrets):
#   stripe_connect_client_id   the platform's Connect client id (ca_...; Stripe: Settings -> Connect -> Onboarding options -> OAuth)
#   stripe_giftcards_key       optional: the platform secret key used for gift cards (a TEST key while testing); without it
#                              the billing key (stripe_secret_key) is used
#   giftcard_fee_percent       optional: PlanPlate's cut of each online sale (application fee), e.g. 2. None = nothing.
# In Stripe, register the redirect  <app origin>/_/api/stripe/connect  (Connect -> Onboarding options -> OAuth -> Redirects).
# Optional: a Connect webhook (events on connected accounts, checkout.session.completed) to  <origin>/_/api/stripe/giftcards.
# Without the webhook a card is still made: when the buyer returns to the "thank you" page, and every hour (scheduled task).
#
# Codes: 16 characters from an alphabet without look-alikes (no 0/O, 1/I), shown as ABCD-EFGH-JKLM-NPQR. The code IS the
# card (like a paper voucher): it opens the card page #gift/<code> and the QR code on it. Lookups are rate-limited.
# Amounts are stored in cents. Every change of balance is a row in gift_ledger, with who did it.
import json
import secrets as pysecrets
import urllib.parse
from datetime import date, datetime, timedelta

import anvil.server
import anvil.tables as tables
import anvil.users
from anvil.tables import app_tables

from . import Billing as Bill
from . import Booking as B
from . import common as C
from . import Notify as N
from .Portal import ROLES, _nav, _rest, _role

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CURRENCIES = {"eur": "€", "cad": "$", "usd": "$", "gbp": "£", "chf": "CHF ", "sek": "SEK ", "nok": "NOK "}
EXPIRY_CHOICES = (0, 6, 12, 24, 36)
DEFAULTS = {"on": True, "amounts": [25, 50, 100, 150], "custom": True, "min": 10, "max": 500, "currency": "",
            "expiry_months": 0, "terms": "", "bonus": None}
OPEN_MAX = 48  # hours an unpaid online order is still checked with Stripe
SLOW_MAX = 14  # days for a payment Stripe is still collecting (bank debits take days): its order stays open that long
INVOICE_WAIT = (1.5, 1.5)  # seconds: Stripe writes the invoice a moment after the payment; settle looks again this often
DOUBLE_S = 10  # the same amount off the same card by the same person within these seconds = a double tap, refused
KIND ={"online": "Online", "till": "At the till", "bonus": "Bonus", "free": "From the restaurant"}


# ---------------------------------------------------------------- settings and Stripe
def _secret(name):
    return Bill._secret(name)


def _key():
    return _secret("stripe_giftcards_key") or _secret("stripe_secret_key") or _secret("stripe_live_key_secret")


def _client_id():
    return _secret("stripe_connect_client_id")


def platform_ready():
    """Can restaurants connect Stripe at all? (the platform's key + Connect client id are set)"""
    return bool(_key() and _client_id())


def _fee_pct():
    try:
        return max(0.0, min(20.0, float(_secret("giftcard_fee_percent") or 0)))
    except ValueError:
        return 0.0


def cfg(r):
    """The restaurant's gift card settings (restaurants.giftcards), with defaults. Safe while the column is missing."""
    try:
        v = r["giftcards"]
    except Exception:
        v = None
    out = dict(DEFAULTS)
    out.update(v or {})
    if out["currency"] not in CURRENCIES:
        out["currency"] = "cad" if "America" in (r["timezone"] or "") else "eur"
    return out


def _save_cfg(r, c):
    r["giftcards"] = {k: v for k, v in c.items()}


def account(r):
    try:
        return r["stripe_account"] or ""
    except Exception:
        return ""


def charges_ok(r):
    """The connected Stripe account can take payments. False only when Stripe said so (a new account whose owner hasn't
    finished Stripe's questions); unknown counts as yes. Kept in the gift settings as "_charges" (no column of its own)."""
    return cfg(r).get("_charges") is not False


def _check_account(r):
    """Ask Stripe whether the connected account can take payments, and remember the answer. Never raises."""
    acct = account(r)
    if not acct:
        return
    try:
        info = stripe("GET", "accounts/" + acct) or {}
        if "charges_enabled" in info:
            c = cfg(r)
            if c.get("_charges") != bool(info["charges_enabled"]):
                c["_charges"] = bool(info["charges_enabled"])
                _save_cfg(r, c)
    except Exception as e:
        print("account check failed:", e)


def selling(r):
    """Guests can buy online: switched on and a Stripe account connected that can take payments."""
    return bool(cfg(r)["on"] and account(r) and _key() and charges_ok(r))


class StripeNo(RuntimeError):
    """Stripe answered with an error. status 4xx = a clear no (nothing happened); anything else is not certain."""

    def __init__(self, status):
        RuntimeError.__init__(self, "Stripe said no (%s)." % status)
        self.status = status


def stripe(method, path, data=None, account_id=None):
    """Stripe's API with the platform key; account_id = act on the restaurant's connected account. Replaced in tests."""
    import anvil.http
    url = "https://api.stripe.com/v1/" + path
    body = urllib.parse.urlencode(Bill._flat(data)) if data else None
    if method == "GET" and body:
        url, body = url + "?" + body, None
    headers = {"Authorization": "Bearer " + _key(), "Content-Type": "application/x-www-form-urlencoded"}
    if account_id:
        headers["Stripe-Account"] = account_id
    try:
        return anvil.http.request(url, method=method, data=body, json=True, headers=headers)
    except anvil.http.HttpError as e:
        print("stripe error", e.status, str(getattr(e, "content", ""))[:300])
        raise StripeNo(e.status)


def oauth(path, data):
    """connect.stripe.com/oauth/<path> (token, deauthorize). Replaced in tests."""
    import anvil.http
    try:
        return anvil.http.request("https://connect.stripe.com/oauth/" + path, method="POST", json=True,
                                  data=urllib.parse.urlencode(data),
                                  headers={"Authorization": "Bearer " + _key(), "Content-Type": "application/x-www-form-urlencoded"})
    except anvil.http.HttpError as e:
        print("stripe oauth error", e.status, str(getattr(e, "content", ""))[:300])
        raise RuntimeError("Stripe said no (%s)." % e.status)


# ---------------------------------------------------------------- money, codes, views
def money(cents, cur):
    v = (cents or 0) / 100.0
    num = ("%d" % v) if v == int(v) else ("%.2f" % v)
    return "%s%s" % (CURRENCIES.get(cur, (cur or "").upper() + " "), num)


def _cents(value, lo, hi):
    """Major units from the browser (50, "50", "49.90", "49,90") -> cents within [lo, hi] (cents), or None."""
    try:
        c = int(round(float(str(value).replace(",", ".").strip()) * 100))
    except (TypeError, ValueError, OverflowError):  # OverflowError: "inf" or "1e999" from a hand-made request
        return None
    return c if lo <= c <= hi else None


def new_code():
    while True:
        code = "".join(pysecrets.choice(ALPHABET) for _ in range(16))
        if app_tables.gift_cards.get(code=code) is None:
            return code


def norm(text):
    """What staff type or scan -> the stored code: a card link (…#gift/CODE), dashes, spaces and lower case all work."""
    t = str(text or "").strip()
    if "#gift/" in t:
        t = t.split("#gift/", 1)[1]
    t = "".join(ch for ch in t.upper() if ch.isalnum())
    return t if len(t) == 16 and all(ch in ALPHABET for ch in t) else ""


def pretty(code):
    return "-".join(code[i:i + 4] for i in range(0, len(code or ""), 4))


def _today(r):
    return B.local_now(r).date()


def _local_date(r, when):
    """The restaurant's calendar day of a stored (UTC) time: 19:30 on the 24th in Montréal is already the 25th in UTC."""
    try:
        from zoneinfo import ZoneInfo
        return when.astimezone(ZoneInfo(r["timezone"] or "UTC")).date()
    except Exception:
        return when.date()


def state_of(card, today=None):
    """active | used | void | expired | later (a bonus card not usable yet)."""
    today = today or _today(card["restaurant"])
    if card["status"] == "void":
        return "void"
    if card["expires"] and card["expires"] < today:
        return "expired"
    if card["valid_from"] and card["valid_from"] > today:
        return "later"
    if (card["balance"] or 0) <= 0:
        return "used"
    return "active"


def card_url(code):
    return "%s/#gift/%s" % (N.origin(), code)


def view(card, code=False, history=False):
    r = card["restaurant"]
    cur = card["currency"]
    out = {"id": card.get_id(), "last4": card["code"][-4:], "amount": card["amount"], "balance": card["balance"],
           "currency": cur, "amount_text": money(card["amount"], cur), "balance_text": money(card["balance"], cur),
           "state": state_of(card), "kind": card["kind"] or "online", "kind_text": KIND.get(card["kind"] or "online", ""),
           "to_name": card["to_name"] or "", "from_name": card["buyer_name"] or "", "message": card["message"] or "",
           "expires": card["expires"].isoformat() if card["expires"] else "",
           "valid_from": card["valid_from"].isoformat() if card["valid_from"] else "",
           "created": card["created"].isoformat() if card["created"] else "",
           "restaurant": {"name": r["name"], "slug": r["slug"], "address": r["address"] or "", "phone": r["phone"] or "",
                          "language": B.language(r)},
           "terms": terms_text(r, card)}
    if code:
        out["code"] = card["code"]
        out["code_text"] = pretty(card["code"])
        out["url"] = card_url(card["code"])
    if history:
        out["buyer_email"] = card["buyer_email"] or ""
        out["to_email"] = card["to_email"] or ""
        out["send_on"] = card["send_on"].isoformat() if card["send_on"] else ""
        out["sent"] = bool(card["sent_at"])
        out["refundable"] = bool(card["stripe_pi"]) and card["balance"] == card["amount"] and card["status"] != "void"
        out["history"] = [{"kind": x["kind"], "amount_text": money(abs(x["amount"] or 0), cur), "minus": (x["amount"] or 0) < 0,
                           "balance_text": money(x["balance"], cur), "note": x["note"] or "",
                           "by": C.name_of(x["by"]) if x["by"] is not None else "", "at": x["at"].isoformat()}
                          for x in reversed(sorted(app_tables.gift_ledger.search(card=card), key=lambda x: x["at"]))]
    return out


def terms_text(r, card=None):
    c = cfg(r)
    lines = [c["terms"].strip()] if c["terms"].strip() else []
    if card is not None and card["kind"] == "bonus":
        lines.append("Bonus card: usable from %s." % card["valid_from"].isoformat() if card["valid_from"] else "Bonus card.")
    if card is not None:
        lines.append(("Valid until %s." % card["expires"].isoformat()) if card["expires"] else "No expiry date.")
    elif c["expiry_months"]:
        lines.append("Valid for %d months from the day it is bought." % c["expiry_months"])
    else:
        lines.append("No expiry date.")
    lines.append("Use it in one visit or several. It can't be exchanged for cash. Anyone with the code can use the card, so keep it safe.")
    return " ".join(lines)


def _ledger(card, kind, amount, note="", by=None):
    app_tables.gift_ledger.add_row(card=card, restaurant=card["restaurant"], kind=kind, amount=amount,
                                   balance=card["balance"], note=note[:300], by=by, at=C.now())


def _expiry(r, start):
    months = cfg(r)["expiry_months"] or 0
    if not months:
        return None
    y, m = divmod(start.month - 1 + months, 12)
    import calendar
    day = min(start.day, calendar.monthrange(start.year + y, m + 1)[1])
    return date(start.year + y, m + 1, day)


def _make(r, amount, kind, by=None, **f):
    today = _today(r)
    card = app_tables.gift_cards.add_row(
        restaurant=r, code=new_code(), amount=amount, balance=amount, currency=cfg(r)["currency"], kind=kind, status="active",
        buyer_name=f.get("buyer_name", ""), buyer_email=f.get("buyer_email", ""), to_name=f.get("to_name", ""),
        to_email=f.get("to_email", ""), message=f.get("message", ""), send_on=f.get("send_on"), sent_at=None,
        valid_from=f.get("valid_from"), expires=f.get("expires", _expiry(r, today)), stripe_pi=f.get("stripe_pi", ""),
        order=f.get("order", ""), note=f.get("note", ""), created=C.now(), by=by)
    _ledger(card, "sold" if kind != "bonus" else "bonus", amount, f.get("note", ""), by)
    return card


# ---------------------------------------------------------------- emails
TEXT = {
    "en": {"s_gift": "A gift card for you from {r}", "s_buyer": "Your gift card for {r}", "h_gift": "A gift card for you",
           "h_buyer": "Thank you for your gift", "from": "From {n}", "value": "Value", "code": "Code", "until": "Valid until",
           "open": "Open the gift card", "show": "Show the card (or its code) when you pay. It works for several visits until it's used up.",
           "buyer_now": "We've sent the card to {e}.", "buyer_later": "We'll send the card to {e} on {d}.",
           "buyer_self": "Here is your gift card. Print it or forward this email to the lucky person.",
           "bonus": "And a bonus card for you: {v}, to use from {f}{u}.",
           "inv": "Invoice", "inv_no": "Invoice no.", "inv_date": "Date", "inv_seller": "Sold by", "inv_item": "Gift card",
           "inv_paid": "Paid", "inv_total": "Total paid", "inv_pdf": "Stripe invoice (PDF)",
           "how_stripe": "Card (Stripe)", "how_cash": "Cash", "how_terminal": "Card at the restaurant"},
    "fr": {"s_gift": "Une carte-cadeau pour vous de {r}", "s_buyer": "Votre carte-cadeau pour {r}", "h_gift": "Une carte-cadeau pour vous",
           "h_buyer": "Merci pour votre cadeau", "from": "De la part de {n}", "value": "Valeur", "code": "Code", "until": "Valable jusqu'au",
           "open": "Ouvrir la carte-cadeau", "show": "Montrez la carte (ou son code) au moment de payer. Elle sert pour plusieurs visites jusqu'à épuisement.",
           "buyer_now": "Nous avons envoyé la carte à {e}.", "buyer_later": "Nous enverrons la carte à {e} le {d}.",
           "buyer_self": "Voici votre carte-cadeau. Imprimez-la ou transférez ce courriel à l'heureux élu.",
           "bonus": "Et une carte bonus pour vous : {v}, à utiliser à partir du {f}{u}.",
           "inv": "Facture", "inv_no": "Facture n°", "inv_date": "Date", "inv_seller": "Vendu par", "inv_item": "Carte-cadeau",
           "inv_paid": "Payé", "inv_total": "Total payé", "inv_pdf": "Facture Stripe (PDF)",
           "how_stripe": "Carte (Stripe)", "how_cash": "Comptant", "how_terminal": "Carte au restaurant"},
    "lv": {"s_gift": "Dāvanu karte jums no {r}", "s_buyer": "Jūsu dāvanu karte: {r}", "h_gift": "Dāvanu karte jums",
           "h_buyer": "Paldies par dāvanu", "from": "No: {n}", "value": "Vērtība", "code": "Kods", "until": "Derīga līdz",
           "open": "Atvērt dāvanu karti", "show": "Parādiet karti (vai tās kodu), kad maksājat. To var izmantot vairākās reizēs, līdz summa beidzas.",
           "buyer_now": "Karti nosūtījām uz {e}.", "buyer_later": "Karti nosūtīsim uz {e} {d}.",
           "buyer_self": "Lūk, jūsu dāvanu karte. Izdrukājiet to vai pārsūtiet šo e-pastu laimīgajam.",
           "bonus": "Un bonusa karte jums: {v}, izmantojama no {f}{u}.",
           "inv": "Rēķins", "inv_no": "Rēķina nr.", "inv_date": "Datums", "inv_seller": "Pārdevējs", "inv_item": "Dāvanu karte",
           "inv_paid": "Samaksāts", "inv_total": "Kopā samaksāts", "inv_pdf": "Stripe rēķins (PDF)",
           "how_stripe": "Karte (Stripe)", "how_cash": "Skaidrā naudā", "how_terminal": "Karte restorānā"},
    "ru": {"s_gift": "Подарочная карта для вас от ресторана {r}", "s_buyer": "Ваша подарочная карта: {r}", "h_gift": "Подарочная карта для вас",
           "h_buyer": "Спасибо за ваш подарок", "from": "От кого: {n}", "value": "Номинал", "code": "Код", "until": "Последний день действия",
           "open": "Открыть подарочную карту", "show": "Покажите карту (или её код) при оплате. Ею можно пользоваться несколько раз, пока не закончится сумма.",
           "buyer_now": "Мы отправили карту на {e}.", "buyer_later": "Мы отправим карту на {e}. Дата отправки: {d}.",
           "buyer_self": "Вот ваша подарочная карта. Распечатайте её или перешлите это письмо тому, кому она предназначена.",
           "bonus": "И бонусная карта для вас: {v}. Можно использовать с этой даты: {f}{u}.",
           "inv": "Счёт", "inv_no": "Счёт №", "inv_date": "Дата", "inv_seller": "Продавец", "inv_item": "Подарочная карта",
           "inv_paid": "Способ оплаты", "inv_total": "Всего оплачено", "inv_pdf": "Счёт Stripe (PDF)",
           "how_stripe": "Карта (Stripe)", "how_cash": "Наличные", "how_terminal": "Карта в ресторане"},
}


def _t(lang, key, **kw):
    s = (TEXT.get(lang) or TEXT["en"]).get(key) or TEXT["en"][key]
    for k, v in kw.items():
        s = s.replace("{" + k + "}", str(v))
    return s


def invoice_of(card, how, stripe_inv=None):
    """The sale as an invoice: {"no", "date", "how", "url", "pdf"}. how = stripe | cash | terminal. stripe_inv = the Stripe
    invoice Checkout made ({"number", "url", "pdf"}), whose number is used when there is one."""
    si = stripe_inv or {}
    made = card["created"] or C.now()
    return {"no": si.get("number") or "GC-%s-%s" % (made.strftime("%Y%m%d"), card["code"][-4:]),
            "date": made.date().isoformat(), "how": how, "url": si.get("url") or "", "pdf": si.get("pdf") or ""}


def _invoice_html(card, inv, lang):
    """The invoice as one email paragraph (lines), and the same as plain text."""
    r = card["restaurant"]
    amt = money(card["amount"], card["currency"])
    seller = ", ".join(x for x in (r["name"], r["address"] or "") if x)
    rows = [(_t(lang, "inv_no"), inv["no"]), (_t(lang, "inv_date"), N.fmt_date(B.parse_date(inv["date"]), lang)),
            (_t(lang, "inv_seller"), seller), (_t(lang, "inv_item"), amt), (_t(lang, "inv_paid"), _t(lang, "how_" + inv["how"])),
            (_t(lang, "inv_total"), amt)]
    html = "<b>%s</b><br>" % N._esc(_t(lang, "inv")) + "<br>".join("%s: %s" % (N._esc(k), N._esc(v)) for k, v in rows)
    link = inv.get("pdf") or inv.get("url")
    if link:
        html += '<br><a href="%s">%s</a>' % (N._esc(link), N._esc(_t(lang, "inv_pdf")))
    text = _t(lang, "inv") + "\n" + "\n".join("%s: %s" % kv for kv in rows) + (("\n%s: %s" % (_t(lang, "inv_pdf"), link)) if link else "")
    return html, text


def sale_emails(cards, buyer_email, inv, online=False):
    """After a paid sale: the customer gets the card(s) + the invoice, the restaurant gets a note with the invoice."""
    main = cards[0]
    r = main["restaurant"]
    lang = B.language(r)
    if buyer_email:
        try:
            _card_email(main, buyer_email, "buyer", extra=_bonus_line(cards, lang), invoice=inv)
        except Exception as e:
            print("buyer email failed:", e)
    try:
        to = r["notify_email"] or r["email"] or (r["owner"]["email"] if r["owner"] is not None else "")
        if not to:
            return
        amt = money(main["amount"], main["currency"])
        who = main["buyer_name"] or buyer_email or "A customer"
        line = "%s bought a %s gift card%s%s." % (who, amt, (" for " + main["to_name"]) if main["to_name"] else "",
                                                 " online" if online else " at the restaurant")
        if inv["how"] == "stripe":
            line += " The money is in your Stripe account."
        ih, it = _invoice_html(main, inv, "en")
        N._send(to, "Gift card sold%s: %s" % (" online" if online else "", amt),
                "%s\n\n%s" % (line, it),
                N._page("A gift card was sold", [N._esc(line), ih],
                        button=("See your gift cards", "%s/#giftcards/%s" % (N.origin(), urllib.parse.quote(r.get_id(), safe="")))), r)
    except Exception as e:
        print("restaurant email failed:", e)


def _card_email(card, to, who, extra="", invoice=None):
    """who = "recipient" (the card itself) or "buyer" (receipt + card, and the invoice when given)."""
    r = card["restaurant"]
    lang = B.language(r)
    esc = N._esc
    facts = [(_t(lang, "value"), money(card["amount"], card["currency"])), (_t(lang, "code"), pretty(card["code"]))]
    if card["expires"]:
        facts.append((_t(lang, "until"), N.fmt_date(card["expires"], lang)))
    paras = []
    if who == "recipient":
        subject, title = _t(lang, "s_gift", r=r["name"]), _t(lang, "h_gift")
        if card["buyer_name"]:
            paras.append("<b>%s</b>" % esc(_t(lang, "from", n=card["buyer_name"])))
        if card["message"]:
            paras.append("<i>“%s”</i>" % esc(card["message"]))
    else:
        subject, title = _t(lang, "s_buyer", r=r["name"]), _t(lang, "h_buyer")
        if card["to_email"] and card["to_email"].lower() != (card["buyer_email"] or "").lower():
            later = card["send_on"] and card["send_on"] > _today(r)
            paras.append(esc(_t(lang, "buyer_later", e=card["to_email"], d=N.fmt_date(card["send_on"], lang)) if later
                             else _t(lang, "buyer_now", e=card["to_email"])))
        else:
            paras.append(esc(_t(lang, "buyer_self")))
    paras.append(esc(_t(lang, "show")))
    if extra:
        paras.append(esc(extra))
    inv_text = ""
    if invoice and who == "buyer":
        ih, inv_text = _invoice_html(card, invoice, lang)
        paras.append(ih)
    html = N._page(title, paras, facts, (_t(lang, "open"), card_url(card["code"])), footer=esc(terms_text(r, card)))
    plain = [p for p in paras if not (inv_text and p.startswith("<b>%s</b>" % esc(_t(lang, "inv"))))]
    text = "\n\n".join([title] + [p.replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", "") for p in plain] +
                       ["%s: %s" % kv for kv in facts] + [card_url(card["code"])] + ([inv_text] if inv_text else []) + [terms_text(r, card)])
    N._send(to, subject, text, html, r)


def _bonus_line(order_cards, lang):
    bonus = [c for c in order_cards if c["kind"] == "bonus"]
    if not bonus:
        return ""
    b = bonus[0]
    until = (" – " + N.fmt_date(b["expires"], lang)) if b["expires"] else ""
    return _t(lang, "bonus", v=money(b["amount"], b["currency"]), f=N.fmt_date(b["valid_from"] or _today(b["restaurant"]), lang), u=until)


def send_card(card, force=False):
    """Email the card to its recipient (if it has one and it's time), once. Never raises."""
    try:
        if card["sent_at"] and not force:
            return False
        to = card["to_email"]
        if not to or (card["send_on"] and card["send_on"] > _today(card["restaurant"]) and not force):
            return False
        _card_email(card, to, "recipient")
        card["sent_at"] = C.now()
        return True
    except Exception as e:
        print("gift card email failed:", e)
        return False


# ---------------------------------------------------------------- the manager's page
def _cards_of(r, query=None):
    rows = list(app_tables.gift_cards.search(restaurant=r))
    q = (query or "").strip().lower()
    if q:
        code = norm(q)
        rows = [c for c in rows if (code and c["code"] == code) or q.replace("-", "").upper() == c["code"][-4:] or
                q in (c["to_name"] or "").lower() or q in (c["buyer_name"] or "").lower() or
                q in (c["buyer_email"] or "").lower() or q in (c["to_email"] or "").lower()]
    return sorted(rows, key=lambda c: c["created"], reverse=True)


def _totals(r):
    c = cfg(r)
    cur = c["currency"]
    sold = used = left = n = 0
    today = _today(r)
    for card in app_tables.gift_cards.search(restaurant=r):
        if card["kind"] in ("bonus", "free"):
            continue
        n += 1
        sold += card["amount"] or 0
        st = state_of(card, today)
        if st in ("active", "later", "used"):
            left += card["balance"] or 0
    for x in app_tables.gift_ledger.search(restaurant=r, kind="used"):
        used += -(x["amount"] or 0)
    return {"count": n, "sold": money(sold, cur), "used": money(used, cur), "left": money(left, cur)}


def _reply(r, query=None):
    u = anvil.users.get_user()
    role = _role(r, u)
    c = cfg(r)
    manager = ROLES[role] >= ROLES["manager"]
    pub = {k: c[k] for k in ("on", "amounts", "custom", "min", "max", "currency", "expiry_months", "terms", "bonus")}
    acct = account(r)
    return {"nav": _nav(r), "role": role, "manager": manager, "owner": role == "owner", "settings": pub,
            "symbol": CURRENCIES[c["currency"]], "connected": bool(acct), "account": acct[-6:] if acct else "",
            "charges": charges_ok(r), "platform": platform_ready(), "selling": selling(r), "shop_url": "%s/#giftcard/%s" % (N.origin(), r["slug"]),
            "origin": N.origin(), "slug": r["slug"], "totals": _totals(r) if manager else None,
            "cards": [view(x) for x in _cards_of(r, query)[:100]] if (manager or query) else [],
            "default_terms": terms_text(r)}


@anvil.server.callable(require_user=True)
def get_giftcards(rid, query=None):
    r = _rest(rid, "staff")
    _settle_open(r, limit=5)
    if not charges_ok(r):  # the owner may have finished setting up Stripe since: look again
        _check_account(r)
    return _reply(r, query)


@anvil.server.callable(require_user=True)
def get_giftcard_detail(rid, card_id):
    r = _rest(rid, "manager")
    card = C.row_by_id(app_tables.gift_cards, card_id)
    if card is None or card["restaurant"] != r:
        return C.fail("That card isn't here.")
    return C.ok(card=view(card, code=True, history=True))


@anvil.server.callable(require_user=True)
def save_giftcard_settings(rid, data):
    r = _rest(rid, "manager")
    c = cfg(r)
    data = data or {}
    try:
        amounts = sorted({int(round(float(a))) for a in (data.get("amounts") or []) if str(a).strip()})
    except (TypeError, ValueError):
        return C.fail("The amounts must be numbers, like 25, 50, 100.")
    if not amounts or len(amounts) > 6 or amounts[0] < 1 or amounts[-1] > 5000:
        return C.fail("Give 1 to 6 amounts between 1 and 5000.")
    try:
        lo, hi = int(data.get("min") or 10), int(data.get("max") or 500)
    except (TypeError, ValueError):
        return C.fail("The smallest and largest amounts must be whole numbers.")
    if not (1 <= lo <= hi <= 5000):
        return C.fail("The smallest amount must be at least 1 and not more than the largest (at most 5000).")
    cur = str(data.get("currency") or c["currency"]).lower()
    if cur not in CURRENCIES:
        return C.fail("Pick a currency from the list.")
    try:
        months = int(data.get("expiry_months") or 0)
    except (TypeError, ValueError):
        months = -1
    if months not in EXPIRY_CHOICES:
        return C.fail("Pick how long cards stay valid from the list.")
    bonus = None
    b = data.get("bonus") or {}
    if b.get("on"):
        try:
            every, give = int(b.get("every") or 0), int(b.get("give") or 0)
            start, end = B.parse_date(b.get("from")), B.parse_date(b.get("to"))
            until = B.parse_date(b.get("until")) if b.get("until") else None
        except (TypeError, ValueError):
            return C.fail("Check the bonus offer: amounts are whole numbers and dates are days.")
        if not (1 <= give < every <= 5000) or start is None or end is None or end < start:
            return C.fail("Bonus offer: the bonus must be smaller than the amount it rewards, and the last day after the first.")
        if until is not None and until <= end:  # bonus cards start the day after the offer: an earlier end = never usable
            return C.fail("Bonus offer: bonus cards can be used from the day after the offer ends, so their last day must be later than that.")
        bonus = {"on": True, "every": every, "give": give, "from": start.isoformat(), "to": end.isoformat(),
                 "until": until.isoformat() if until is not None else ""}
    # "chosen" only when the manager really picked another currency: otherwise connecting Stripe may still set the
    # account's own currency (a New York restaurant must not stay on the guessed Canadian dollars; both show "$")
    chosen = bool(c.get("currency_chosen")) or cur != c["currency"]
    c.update({"on": bool(data.get("on", True)), "amounts": amounts, "custom": bool(data.get("custom")), "min": lo, "max": hi,
              "currency": cur, "currency_chosen": chosen, "expiry_months": months, "terms": str(data.get("terms") or "").strip()[:1500], "bonus": bonus})
    _save_cfg(r, c)
    return C.ok(**_reply(r))


# ---------------------------------------------------------------- connecting Stripe (owner only)
@anvil.server.callable(require_user=True)
def connect_stripe(rid):
    """The address of Stripe's "connect your account" page. The owner signs in to Stripe (or signs up) and clicks Allow;
    Stripe sends them back to /_/api/stripe/connect, which stores the account."""
    r = _rest(rid, "owner")
    if not platform_ready():
        return C.fail("Online gift cards aren't switched on for PlanPlate yet (the Stripe Connect settings are missing).")
    u = anvil.users.get_user()
    if u is None:
        return C.fail("Sign in first.")
    c = cfg(r)
    nonce = pysecrets.token_urlsafe(18)
    c["_state"] = {"n": nonce, "u": u.get_id(), "at": C.iso(C.now())}
    _save_cfg(r, c)
    q = {"response_type": "code", "client_id": _client_id(), "scope": "read_write", "state": "%s.%s" % (r.get_id(), nonce),
         "redirect_uri": N.origin() + "/_/api/stripe/connect", "stripe_user[business_name]": r["name"],
         "stripe_user[email]": u["email"] or "", "stripe_user[url]": r["website"] or ""}
    if r["phone"]:
        q["stripe_user[phone_number]"] = r["phone"]
    return C.ok(url="https://connect.stripe.com/oauth/authorize?" + urllib.parse.urlencode({k: v for k, v in q.items() if v}))


def _back(rid, what):
    target = "%s/#giftcards/%s/%s" % (N.origin(), urllib.parse.quote(rid or "", safe=""), what)
    return anvil.server.HttpResponse(302, "", headers={"Location": target})


# cross_site_session: the browser arrives here from stripe.com, and Anvil gives such a request an empty session unless
# asked. We need the real one to see who is signed in; the one-time code in `state` is what guards against forged calls.
@anvil.server.http_endpoint("/stripe/connect", cross_site_session=True)
def stripe_connect_return(code=None, state=None, error=None, error_description=None, **kw):
    rid, _, nonce = str(state or "").partition(".")
    r = C.row_by_id(app_tables.restaurants, rid)
    if r is None:
        return anvil.server.HttpResponse(400, "This link has expired. Open PlanPlate and press Connect Stripe again.")
    c = cfg(r)
    st = c.get("_state") or {}
    fresh = st.get("n") and pysecrets.compare_digest(str(st.get("n")), nonce or "")
    try:
        fresh = fresh and (C.now() - datetime.fromisoformat(st["at"])).total_seconds() < 3600
    except Exception:
        fresh = False
    # the person finishing at Stripe must be the owner who pressed Connect, in the same browser: someone sent an
    # owner's link would otherwise connect THEIR Stripe account to that owner's restaurant
    u = anvil.users.get_user()
    if fresh and (u is None or not st.get("u") or u.get_id() != st.get("u")):
        print("stripe connect: started by %s, finished by %s" % (st.get("u"), u.get_id() if u is not None else "nobody signed in"))
        fresh = False
        c.pop("_state", None)  # that link is used up either way
        _save_cfg(r, c)
    if not fresh:
        return _back(rid, "connect-expired")
    c.pop("_state", None)
    _save_cfg(r, c)
    if error or not code:
        print("stripe connect cancelled:", error, error_description)
        return _back(rid, "connect-cancelled")
    try:
        tok = oauth("token", {"grant_type": "authorization_code", "code": code})
        acct = str(tok.get("stripe_user_id") or "")
        if not acct.startswith("acct_"):
            raise RuntimeError("no account in Stripe's answer")
        r["stripe_account"] = acct
        c.pop("_charges", None)
        try:
            info = stripe("GET", "accounts/" + acct)
            cur = str(info.get("default_currency") or "").lower()
            if cur in CURRENCIES and not c.get("currency_chosen"):
                c["currency"] = cur
            if "charges_enabled" in info:  # False: a brand-new Stripe account that can't take payments yet (charges_ok)
                c["_charges"] = bool(info["charges_enabled"])
        except Exception as e:
            print("account lookup failed:", e)
        c["on"] = True
        _save_cfg(r, c)
    except Exception as e:
        print("stripe connect failed:", e)
        return _back(rid, "connect-failed")
    return _back(rid, "connected")


@anvil.server.callable(require_user=True)
def disconnect_stripe(rid):
    r = _rest(rid, "owner")
    acct = account(r)
    if acct and _client_id():
        try:
            oauth("deauthorize", {"client_id": _client_id(), "stripe_user_id": acct})
        except Exception as e:
            print("deauthorize failed (the account is unlinked here anyway):", e)
    r["stripe_account"] = ""
    c = cfg(r)
    if "_charges" in c:
        c.pop("_charges")
        _save_cfg(r, c)
    return C.ok(**_reply(r))


# ---------------------------------------------------------------- at the till (staff)
@anvil.server.callable(require_user=True)
def issue_giftcard(rid, data):
    """A card sold at the counter (paid in cash or on the card terminal), or given by the restaurant (managers)."""
    r = _rest(rid, "staff")
    u = anvil.users.get_user()
    data = data or {}
    paid = data.get("paid")
    if paid not in ("cash", "terminal", "free"):
        return C.fail("Say how it was paid.")
    if paid == "free" and ROLES[_role(r, u)] < ROLES["manager"]:
        return C.fail("Only managers can give a card away.")
    amount = _cents(data.get("amount"), 100, 500000)
    if amount is None:
        return C.fail("Type the card's value (1 to 5000).")
    to_email = str(data.get("to_email") or "").strip()[:200]
    buyer_email = str(data.get("buyer_email") or "").strip()[:200] if paid != "free" else ""
    if (to_email and not EMAIL_OK(to_email)) or (buyer_email and not EMAIL_OK(buyer_email)):
        return C.fail("That email address doesn't look right.")
    card = _make(r, amount, "free" if paid == "free" else "till", by=u, buyer_name=str(data.get("from_name") or "").strip()[:100],
                 buyer_email=buyer_email,
                 to_name=str(data.get("to_name") or "").strip()[:100], to_email=to_email,
                 message=str(data.get("message") or "").strip()[:300],
                 note={"cash": "Paid in cash", "terminal": "Paid by card at the till", "free": "Given by the restaurant"}[paid])
    if to_email and to_email.lower() != buyer_email.lower():
        send_card(card)
    elif buyer_email:
        card["sent_at"] = C.now()  # the buyer gets it with the invoice
    if paid != "free":  # a sale: the customer (when they gave an email) and the restaurant get the invoice
        sale_emails([card], buyer_email, invoice_of(card, paid))
    return C.ok(card=view(card, code=True))


# ---------------------------------------------------------------- at the table: the customer pays by card on Stripe
# The waiter starts it from "Sell a card" (paid = "Card now (Stripe)"). It's a normal Stripe Checkout on the restaurant's
# connected account (a direct charge, like online sales), so no card details ever touch PlanPlate. The customer either
# scans the QR code and pays on their own phone (Apple Pay / Google Pay work there), or types the card on the waiter's
# device. The dialog asks till_payment_status every few seconds; the card is made once, by the same _claim as online.
TILL_MINUTES = 30  # Stripe's shortest Checkout lifetime


def till_ready(r):
    return bool(account(r) and _key() and charges_ok(r))


NOT_READY = "The restaurant's Stripe account can't take payments yet. The owner has to finish setting it up at stripe.com."


@anvil.server.callable(require_user=True)
def start_till_payment(rid, data):
    r = _rest(rid, "staff")
    if not till_ready(r):
        return C.fail(NOT_READY if account(r) and _key() else "Connect the restaurant's Stripe account first (Gift cards, owner).")
    u = anvil.users.get_user()
    data = data or {}
    amount = _cents(data.get("amount"), 100, 500000)
    if amount is None:
        return C.fail("Type the card's value (1 to 5000).")
    to_email = str(data.get("to_email") or "").strip()[:200]
    buyer_email = str(data.get("buyer_email") or "").strip()[:200]
    if (to_email and not EMAIL_OK(to_email)) or (buyer_email and not EMAIL_OK(buyer_email)):
        return C.fail("That email address doesn't look right.")
    c = cfg(r)
    token = B.new_token()
    order = app_tables.gift_orders.add_row(
        restaurant=r, token=token, session="", account=account(r), amount=amount, currency=c["currency"], status="open",
        data={"till": True, "by": u.get_id() if u is not None else "", "buyer_name": str(data.get("from_name") or "").strip()[:100], "buyer_email": buyer_email,
              "to_name": str(data.get("to_name") or "").strip()[:100], "to_email": to_email,
              "message": str(data.get("message") or "").strip()[:300], "send_on": "", "lang": B.language(r)},
        cards=[], created=C.now(), updated=C.now())
    origin = N.origin()
    name = "Gift card · %s" % r["name"]
    pi: dict = {"description": "%s (%s, at the restaurant)" % (name, money(amount, c["currency"])),
                "metadata": {"planplate_order": token}}
    fee = int(round(amount * _fee_pct() / 100.0))
    if fee > 0:
        pi["application_fee_amount"] = fee
    req = {"mode": "payment", "client_reference_id": token, **({"customer_email": buyer_email} if buyer_email else {}),
           "line_items": [{"quantity": 1, "price_data": {"currency": c["currency"], "unit_amount": amount,
                                                         "product_data": {"name": name}}}],
           "success_url": "%s/#giftcard/%s/done/%s" % (origin, r["slug"], token),
           "cancel_url": "%s/#giftcard/%s" % (origin, r["slug"]), "metadata": {"planplate_order": token},
           "payment_intent_data": pi, "invoice_creation": {"enabled": True}, "expires_at": int((C.now() + timedelta(minutes=TILL_MINUTES, seconds=30)).timestamp())}
    if B.language(r) in B.LANGS:
        req["locale"] = B.language(r)
    try:
        s = stripe("POST", "checkout/sessions", req, account(r))
    except Exception as e:
        order["status"] = "failed"
        _check_account(r)  # if the account can't take payments (any more), say so from now on instead of failing each time
        return C.fail("Stripe couldn't open the payment page. Try again in a minute. (%s)" % e)
    order["session"] = s.get("id") or ""
    return C.ok(token=token, url=s.get("url"), minutes=TILL_MINUTES)


def _till_order(r, token):
    order = app_tables.gift_orders.get(token=str(token or "")) if token else None
    if order is None or order["restaurant"] != r or not (order["data"] or {}).get("till") or (order["data"] or {}).get("type") == "tickets":
        raise anvil.server.PermissionDenied("Not found")
    return order


@anvil.server.callable(require_user=True)
def till_payment_status(rid, token):
    """{"state": "paid", "card": ...} | "waiting" | "expired" | "cancelled"."""
    r = _rest(rid, "staff")
    order = _till_order(r, token)
    if order["status"] == "cancelled":
        return {"ok": True, "state": "cancelled"}
    cards = settle(order)
    if not cards:
        return {"ok": True, "state": "expired" if order["status"] == "expired" else "waiting"}
    return {"ok": True, "state": "paid", "card": view(cards[0], code=True), "emailed": cards[0]["buyer_email"] or ""}


@anvil.server.callable(require_user=True)
def cancel_till_payment(rid, token):
    """The customer changed their mind: close the Stripe page so it can't be paid any more (unless it already was)."""
    r = _rest(rid, "staff")
    order = _till_order(r, token)
    cards = settle(order)
    if cards:
        return {"ok": True, "state": "paid", "card": view(cards[0], code=True), "emailed": cards[0]["buyer_email"] or ""}
    if order["status"] == "open" and order["session"]:
        if not close_page(order):
            cards = settle(order)  # paid this very second?
            if cards:
                return {"ok": True, "state": "paid", "card": view(cards[0], code=True), "emailed": cards[0]["buyer_email"] or ""}
            if order["status"] == "open":  # Stripe didn't answer, so the page can still be paid: see close_page
                return {"ok": True, "state": "cancelled", "still_open": True}
            return {"ok": True, "state": "cancelled"}
    order["status"] = "cancelled"
    order["updated"] = C.now()
    return {"ok": True, "state": "cancelled"}


def close_page(order):
    """Close an order's Stripe page so it can't be paid any more. True when Stripe did it (the order is then marked
    cancelled by the caller). False when Stripe refused or didn't answer: the page may still be payable, or was just paid,
    so the order must stay as it is: marked cancelled it would never be checked again and a payment would make no card."""
    try:
        stripe("POST", "checkout/sessions/%s/expire" % urllib.parse.quote(order["session"]), None, order["account"])
        return True
    except Exception as e:
        print("expire failed:", e)
        return False


def EMAIL_OK(s):
    import re
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", s or ""))


def _find_card(r, code):
    c = norm(code)
    card = app_tables.gift_cards.get(code=c) if c else None
    return card if card is not None and card["restaurant"] == r else None


@anvil.server.callable(require_user=True)
def lookup_giftcard(rid, code):
    r = _rest(rid, "staff")
    if C.rate_limited("giftlookup", 40, 300):
        return C.fail("Too many tries. Wait a few minutes.")
    if not norm(code):
        return C.fail("A gift card code has 16 letters and numbers, like ABCD-EFGH-JKLM-NPQR.")
    card = _find_card(r, code)
    if card is None:
        return C.fail("No gift card of this restaurant has that code.")
    return C.ok(card=view(card, code=True))


@tables.in_transaction
def _take(card_id, cents, note, by):
    card = app_tables.gift_cards.get_by_id(card_id)
    if card is None:
        return "That card isn't here."
    st = state_of(card)
    if st != "active":
        return {"used": "This card is used up.", "void": "This card was cancelled.", "expired": "This card has expired.",
                "later": "This bonus card can be used from %s." % (card["valid_from"].isoformat() if card["valid_from"] else "later")}[st]
    if cents > card["balance"]:
        return "Only %s is left on this card." % money(card["balance"], card["currency"])
    # a double tap on "Use" sends the same amount twice, and money taken off a card can't be put back
    since = C.now() - timedelta(seconds=DOUBLE_S)
    for x in app_tables.gift_ledger.search(card=card, kind="used"):
        if x["amount"] == -cents and x["by"] == by and x["at"] and x["at"] > since:
            return "%s was just taken off this card. If you mean to take it again, wait a few seconds." % money(cents, card["currency"])
    card["balance"] = card["balance"] - cents
    _ledger(card, "used", -cents, note, by)
    return None


@anvil.server.callable(require_user=True)
def redeem_giftcard(rid, code, amount, note=""):
    """Take `amount` (the bill, or part of it) off the card."""
    r = _rest(rid, "staff")
    card = _find_card(r, code)
    if card is None:
        return C.fail("No gift card of this restaurant has that code.")
    cents = _cents(amount, 1, 500000)
    if cents is None:
        return C.fail("Type the amount to take off the card.")
    problem = _take(card.get_id(), cents, str(note or "").strip(), anvil.users.get_user())
    if problem:
        return C.fail(problem)
    card = app_tables.gift_cards.get_by_id(card.get_id())
    if card is None:
        return C.fail("That card isn't here.")
    return C.ok(card=view(card, code=True), taken=money(cents, card["currency"]))


@anvil.server.callable(require_user=True)
def void_giftcard(rid, card_id, reason="", refund=False):
    """Cancel a card (lost, sold by mistake). refund=True also refunds the buyer on Stripe (only an unused online card)."""
    r = _rest(rid, "manager")
    card = C.row_by_id(app_tables.gift_cards, card_id)
    if card is None or card["restaurant"] != r:
        return C.fail("That card isn't here.")
    u = anvil.users.get_user()
    note = str(reason or "").strip()[:200]
    # The card is cancelled FIRST, in one step, and only then is Stripe asked for the money: nobody can spend the card
    # (or refund it twice) while Stripe answers. If Stripe clearly says no, the card is put back.
    problem, undo = _void(card.get_id(), bool(refund), ("Refunded. " + note).strip() if refund else note, u)
    if problem:
        return C.fail(problem)
    warn = ""
    if refund:
        try:
            stripe("POST", "refunds", {"payment_intent": card["stripe_pi"], "metadata": {"planplate_card": card["code"][-4:]}},
                   _paid_on(card, r))
        except Exception as e:
            if 400 <= (getattr(e, "status", None) or 0) < 500:  # a clear no from Stripe: nothing was refunded
                _unvoid(undo, "Stripe didn't refund it", u)
                return C.fail("Stripe couldn't refund it (%s). Nothing was changed." % e)
            # no answer, or a Stripe fault: the money may or may not have gone back. The card stays cancelled, so a
            # refunded card can never be spent; the manager checks Stripe.
            print("refund not confirmed:", e)
            warn = ("Stripe didn't confirm the refund. The card is cancelled. Look at this payment in your Stripe account: "
                    "if it isn't refunded there, refund it there.")
    card = app_tables.gift_cards.get_by_id(card.get_id())
    return C.ok(card=view(card, code=True, history=True), warning=warn)


def _paid_on(card, r):
    """The Stripe account the card was paid on: the one on its order (the restaurant may have connected another since)."""
    order = app_tables.gift_orders.get(token=card["order"]) if card["order"] else None
    return (order["account"] if order is not None else "") or account(r)


@tables.in_transaction
def _void(card_id, refund, note, by):
    """Cancel a card in one step. A refund also cancels the bonus card that came free with it (same order), and is
    refused when either was already used. Returns (problem, [(card id, balance before)]) so a failed refund can undo it."""
    card = app_tables.gift_cards.get_by_id(card_id)
    if card is None:
        return "That card isn't here.", []
    if card["status"] == "void":
        return "This card is already cancelled.", []
    cards = [card]
    if refund:
        if not card["stripe_pi"] or card["balance"] != card["amount"]:
            return "Only an unused card bought online can be refunded here. Refund the rest yourself, then cancel the card.", []
        for b in (app_tables.gift_cards.search(order=card["order"], kind="bonus") if card["order"] else []):
            if b["status"] == "void":
                continue
            if b["balance"] != b["amount"]:
                return ("The bonus card that came with this one (…%s) has already been used, so it can't be refunded here. "
                        "Refund what's fair in your Stripe account, then cancel this card." % b["code"][-4:]), []
            cards.append(b)
    undo = []
    for x in cards:
        left = x["balance"]
        undo.append((x.get_id(), left))
        x["status"] = "void"
        x["balance"] = 0
        _ledger(x, "refund" if refund else "void", -left, note if x == card else "Came free with a card that was refunded", by)
    return None, undo


@tables.in_transaction
def _unvoid(undo, note, by):
    for card_id, left in undo:
        card = app_tables.gift_cards.get_by_id(card_id)
        if card is not None and card["status"] == "void":
            card["status"] = "active"
            card["balance"] = left
            _ledger(card, "restored", left, note, by)


@anvil.server.callable(require_user=True)
def resend_giftcard(rid, card_id, to_email=None):
    r = _rest(rid, "manager")
    card = C.row_by_id(app_tables.gift_cards, card_id)
    if card is None or card["restaurant"] != r:
        return C.fail("That card isn't here.")
    to = str(to_email or "").strip() or card["to_email"] or card["buyer_email"]
    if not EMAIL_OK(to):
        return C.fail("Type an email address to send it to.")
    try:
        _card_email(card, to, "recipient")
    except Exception as e:
        return C.fail("The email couldn't be sent (%s)." % e)
    if not card["to_email"]:
        card["to_email"] = to
    card["sent_at"] = C.now()
    return C.ok(sent_to=to)


# ---------------------------------------------------------------- guests: buying online
def _shop_view(r):
    c = cfg(r)
    b = c["bonus"] if c["bonus"] and c["bonus"].get("on") else None
    today = _today(r)
    if b and not (B.parse_date(b["from"]) <= today <= B.parse_date(b["to"])):
        b = None
    return {"name": r["name"], "slug": r["slug"], "address": r["address"] or "", "language": B.language(r),
            "languages": B.languages(r), "amounts": c["amounts"], "custom": c["custom"], "min": c["min"], "max": c["max"],
            "currency": c["currency"], "symbol": CURRENCIES[c["currency"]], "terms": terms_text(r),
            "bonus": ({"every": b["every"], "give": b["give"], "from": b["from"], "to": b["to"],
                       "use_from": _bonus_start(r, b).isoformat(), "until": b.get("until") or ""} if b else None),
            "today": today.isoformat()}


@anvil.server.callable
def get_gift_shop(slug):
    r = app_tables.restaurants.get(slug=str(slug or "").strip().lower()) if slug else None
    if r is None:
        return {"ok": False, "error": "not_found"}
    if not selling(r):
        return {"ok": False, "error": "closed", "shop": {"name": r["name"], "slug": r["slug"], "language": B.language(r),
                                                         "languages": B.languages(r)}}
    return {"ok": True, "shop": _shop_view(r)}


@anvil.server.callable
def start_gift_checkout(slug, data):
    r = app_tables.restaurants.get(slug=str(slug or "").strip().lower()) if slug else None
    if r is None or not selling(r):
        return C.fail("This restaurant isn't selling gift cards online right now.")
    if C.rate_limited("giftbuy", 8, 600):
        return C.fail("Too many tries. Wait a few minutes and try again.")
    c = cfg(r)
    data = data or {}
    # a listed amount is always fine; smallest/largest only limit the "other amount" (a 600 button with largest 500 must work)
    amount = _cents(data.get("amount"), 100, 500000)
    listed = amount in [a * 100 for a in c["amounts"]]
    if amount is None or not (listed or (c["custom"] and c["min"] * 100 <= amount <= c["max"] * 100)):
        return C.fail("bad_amount")
    buyer_name = str(data.get("buyer_name") or "").strip()[:100]
    buyer_email = str(data.get("buyer_email") or "").strip()[:200]
    to_name = str(data.get("to_name") or "").strip()[:100]
    to_email = str(data.get("to_email") or "").strip()[:200]
    if not buyer_name or not EMAIL_OK(buyer_email):
        return C.fail("bad_buyer")
    if to_email and not EMAIL_OK(to_email):
        return C.fail("bad_to")
    if not data.get("agree"):
        return C.fail("agree")
    today = _today(r)
    send_on = B.parse_date(data.get("send_on")) if data.get("send_on") else None
    if send_on is not None and not (today <= send_on <= today + timedelta(days=366)):
        return C.fail("bad_date")
    token = B.new_token()
    order = app_tables.gift_orders.add_row(
        restaurant=r, token=token, session="", account=account(r), amount=amount, currency=c["currency"], status="open",
        data={"buyer_name": buyer_name, "buyer_email": buyer_email, "to_name": to_name, "to_email": to_email,
              "message": str(data.get("message") or "").strip()[:300], "send_on": send_on.isoformat() if send_on else "",
              "lang": str(data.get("lang") or "")[:2]},
        cards=[], created=C.now(), updated=C.now())
    origin = N.origin()
    name = "Gift card · %s" % r["name"]
    pi: dict = {"description": "%s (%s)" % (name, money(amount, c["currency"])), "metadata": {"planplate_order": token}}
    fee = int(round(amount * _fee_pct() / 100.0))
    if fee > 0:
        pi["application_fee_amount"] = fee
    req = {"mode": "payment", "customer_email": buyer_email, "client_reference_id": token,
           "line_items": [{"quantity": 1, "price_data": {"currency": c["currency"], "unit_amount": amount,
                                                         "product_data": {"name": name}}}],
           "success_url": "%s/#giftcard/%s/done/%s" % (origin, r["slug"], token),
           "cancel_url": "%s/#giftcard/%s" % (origin, r["slug"]), "metadata": {"planplate_order": token},
           "payment_intent_data": pi, "invoice_creation": {"enabled": True}}
    lang = str(data.get("lang") or "")
    if lang in B.LANGS:
        req["locale"] = lang
    try:
        s = stripe("POST", "checkout/sessions", req, account(r))
    except Exception as e:
        order["status"] = "failed"
        _check_account(r)  # an account that can't take payments closes the shop instead of failing every buyer
        return C.fail("Stripe couldn't open the payment page. Try again in a minute. (%s)" % e)
    order["session"] = s.get("id") or ""
    return C.ok(url=s.get("url"))


def _bonus_start(r, b):
    """Bonus cards can be used from the day after the offer ends (e.g. bought for Christmas, used in January)."""
    end = B.parse_date(b["to"])
    return end + timedelta(days=1) if end else _today(r)


@tables.in_transaction
def _claim(order_id, pi_id):
    """Turn a paid order into its card(s), exactly once. Returns the card rows (new or already made)."""
    order = app_tables.gift_orders.get_by_id(order_id)
    if order is None:
        return [], False
    if order["status"] == "done":
        return [x for x in (app_tables.gift_cards.get_by_id(i) for i in (order["cards"] or [])) if x is not None], False
    r = order["restaurant"]
    d = order["data"] or {}
    send_on = B.parse_date(d.get("send_on")) if d.get("send_on") else None
    till = bool(d.get("till"))
    by = app_tables.users.get_by_id(d["by"]) if till and d.get("by") else None
    card = _make(r, order["amount"], "till" if till else "online", by=by, buyer_name=d.get("buyer_name", ""),
                 buyer_email=d.get("buyer_email", ""), to_name=d.get("to_name", ""), to_email=d.get("to_email", ""),
                 message=d.get("message", ""), send_on=send_on, stripe_pi=pi_id or "", order=order["token"],
                 note="Paid by card (Stripe) at the restaurant" if till else "Paid online")
    if order["currency"] != card["currency"]:
        card["currency"] = order["currency"]
    cards = [card]
    b = cfg(r)["bonus"]
    if b and b.get("on") and not till:  # the bonus offer is for online sales (like cash sales at the till, none here)
        bought = order["created"]
        start, end = B.parse_date(b["from"]), B.parse_date(b["to"])
        when = B.local_now(r).date() if bought is None else _local_date(r, bought)  # the day the shop showed the offer
        times = order["amount"] // (b["every"] * 100)
        if start and end and start <= when <= end and times > 0:
            use_from = _bonus_start(r, b)
            until = B.parse_date(b.get("until")) if b.get("until") else None
            bonus = _make(r, times * b["give"] * 100, "bonus", buyer_name=d.get("buyer_name", ""), buyer_email=d.get("buyer_email", ""),
                          to_name=d.get("buyer_name", ""), to_email="", valid_from=use_from,
                          expires=until or _expiry(r, use_from) or (use_from + timedelta(days=90)), order=order["token"],
                          note="Bonus offer")
            bonus["currency"] = order["currency"]
            cards.append(bonus)
    order["cards"] = [x.get_id() for x in cards]
    order["status"] = "done"
    order["updated"] = C.now()
    return cards, True


def settle(order):
    """Ask Stripe whether this order is paid; if so make its card(s) and send the emails. Returns the cards or [].
    Event ticket orders (data.type "tickets", Tickets.py) go the same way and return their ticket."""
    tickets = (order["data"] or {}).get("type") == "tickets"
    if tickets:
        from . import Tickets
    if order["status"] == "done":
        return Tickets.claim(order.get_id(), "")[0] if tickets else _claim(order.get_id(), "")[0]
    if order["status"] == "failed" or not order["session"]:
        return []
    # Stripe decides, not our status: an order we marked cancelled or expired can still have been paid (its Stripe page
    # was still open, or a bank debit arrived days later). Paid money always becomes its card.
    late = order["status"] != "open"
    try:
        s = stripe("GET", "checkout/sessions/" + urllib.parse.quote(order["session"]), None, order["account"])
    except Exception as e:
        print("checkout lookup failed:", e)
        return []
    if s.get("payment_status") != "paid":
        if s.get("status") == "expired" and not late:
            order["status"] = "expired"
        elif s.get("status") == "complete" and not (order["data"] or {}).get("slow"):
            # the buyer finished Stripe's page with a payment that takes days (bank debit): _settle_open keeps waiting
            order["data"] = dict(order["data"] or {}, slow=True)
        return []
    d = dict(order["data"] or {})
    if not d.get("buyer_email"):
        d["buyer_email"] = str((s.get("customer_details") or {}).get("email") or "")[:200]
    for wait in INVOICE_WAIT:  # the invoice number and PDF belong in the emails, and those go out only once
        if s.get("invoice") or d.get("invoice"):
            break
        import time
        time.sleep(wait)
        try:
            s = stripe("GET", "checkout/sessions/" + urllib.parse.quote(order["session"]), None, order["account"])
        except Exception as e:
            print("checkout lookup failed:", e)
            break
    inv = s.get("invoice")
    if inv and not d.get("invoice"):
        try:
            iv = inv if isinstance(inv, dict) else stripe("GET", "invoices/" + urllib.parse.quote(inv), None, order["account"])
            d["invoice"] = {"number": iv.get("number") or "", "url": iv.get("hosted_invoice_url") or "", "pdf": iv.get("invoice_pdf") or ""}
        except Exception as e:
            print("invoice lookup failed:", e)
    if d != (order["data"] or {}):
        order["data"] = d
    pi = s.get("payment_intent")
    pi_id = pi if isinstance(pi, str) else (pi or {}).get("id", "")
    if tickets:
        got, new = Tickets.claim(order.get_id(), pi_id)
        if new:
            Tickets.after_sale(order, got)
        elif not got:
            Tickets.lost_sale(order, pi_id)  # paid, but the event is gone: the restaurant is told to refund it
        return got
    cards, new = _claim(order.get_id(), pi_id)
    if new:
        _after_sale(order, cards)
    return cards


def _after_sale(order, cards):
    d = order["data"] or {}
    main = cards[0]
    buyer = d.get("buyer_email") or ""
    if main["to_email"] and main["to_email"].lower() != buyer.lower():
        send_card(main)
    elif buyer:
        main["sent_at"] = C.now()  # the buyer has it
    sale_emails(cards, buyer, invoice_of(main, "stripe", d.get("invoice")), online=not d.get("till"))


def _settle_open(r=None, limit=20):
    since = C.now() - timedelta(hours=OPEN_MAX)
    rows = app_tables.gift_orders.search(status="open", restaurant=r) if r is not None else app_tables.gift_orders.search(status="open")
    slow_since = C.now() - timedelta(days=SLOW_MAX)
    n = 0
    for o in rows:
        if n >= limit:
            break
        if o["session"]:
            n += 1
            if settle(o) or o["status"] != "open":  # paid (also late), or Stripe says its page has expired
                continue
        # still unpaid: an old order is given up, but never without that last look at Stripe just above
        old = since if not (o["data"] or {}).get("slow") else slow_since
        if o["created"] and o["created"] < old:
            o["status"] = "expired"


def close_open_orders(r, event=None):
    """Before a restaurant (or one event) is deleted: nobody may be left on a Stripe page for it. Each open order is
    checked (a paid one becomes its card or ticket) and its page closed. True when none is left open."""
    clear = True
    for o in app_tables.gift_orders.search(restaurant=r, status="open"):
        d = o["data"] or {}
        if event is not None and not (d.get("type") == "tickets" and d.get("event") == event.get_id()):
            continue
        if not o["session"]:
            o["status"] = "expired"
            continue
        if settle(o) or o["status"] != "open":
            continue
        if close_page(o):
            o["status"] = "cancelled"
            o["updated"] = C.now()
        elif not settle(o) and o["status"] == "open":
            clear = False
    return clear


def delete_blocker(r):
    """Why this restaurant can't be deleted yet: its guests would lose money. None when it can (Portal.delete_restaurant).
    Tables the live database doesn't have yet block nothing."""
    try:
        _settle_open(r, limit=50)  # a payment that just came in counts below as its card or ticket
        today = _today(r)
        live = [c for c in app_tables.gift_cards.search(restaurant=r) if state_of(c, today) in ("active", "later")]
        if live:
            total = money(sum(c["balance"] or 0 for c in live), live[0]["currency"])
            return ("%d gift card%s still %s money on %s (%s). Cancel or refund them first (Gift cards), then delete the restaurant."
                    % (len(live), "" if len(live) == 1 else "s", "has" if len(live) == 1 else "have", "it" if len(live) == 1 else "them", total))
    except Exception as e:
        print("delete_blocker (gift cards):", e)
    try:
        from . import Tickets
        n = sum(Tickets.unrefunded(e) for e in app_tables.events.search(restaurant=r))
        if n:
            return ("Tickets paid on Stripe for %d guest%s of coming events are not refunded. Cancel and refund them first "
                    "(Events, Tickets), then delete the restaurant." % (n, "" if n == 1 else "s"))
    except Exception as e:
        print("delete_blocker (tickets):", e)
    try:  # last, so a buyer's payment page is only closed when the restaurant really goes
        if not close_open_orders(r):
            return "Someone is paying for a gift card or tickets right now. Try again in half an hour."
    except Exception as e:
        print("delete_blocker (orders):", e)
    return None


@anvil.server.callable
def gift_order_status(token):
    """The "thank you" page after Stripe: {"state": "paid", cards: [...]} | "waiting" | "unknown"."""
    order = app_tables.gift_orders.get(token=str(token or "")) if token else None
    if order is None or (order["data"] or {}).get("type") == "tickets":
        return {"state": "unknown"}
    cards = settle(order)
    if not cards:
        return {"state": "expired" if order["status"] == "expired" else "waiting"}
    return {"state": "paid", "cards": [view(c, code=True) for c in cards], "to_email": (order["data"] or {}).get("to_email", ""),
            "send_on": (order["data"] or {}).get("send_on", "")}


@anvil.server.http_endpoint("/stripe/giftcards", methods=["POST"])
def stripe_webhook(**kw):
    """Stripe's Connect webhook. The body is only a hint: the order is checked with Stripe's API before a card is made,
    so a forged call can't create one."""
    try:
        req = anvil.server.request
        b = req.body
        raw = getattr(b, "get_bytes", lambda: b or b"")()
        ev = json.loads(raw.decode("utf-8", "replace") if isinstance(raw, bytes) else (raw or "null")) or {}
        obj = ((ev.get("data") or {}).get("object") or {})
        if ev.get("type", "").startswith("checkout.session.") and obj.get("id"):
            order = app_tables.gift_orders.get(session=str(obj["id"]))
            if order is not None:
                settle(order)
    except Exception as e:
        print("gift card webhook:", e)
    return anvil.server.HttpResponse(200, "ok")


# ---------------------------------------------------------------- guests: the card page
@anvil.server.callable
def get_gift_card(code):
    """#gift/<code>: the card for the person who has it. Staff of the restaurant (signed in) can take money off it here."""
    c = norm(code)
    if not c or C.rate_limited("giftcard", 30, 300):
        return {"ok": False}
    card = app_tables.gift_cards.get(code=c)
    if card is None or card["restaurant"] is None:  # no restaurant: a card left behind by a deleted restaurant
        return {"ok": False}
    u = anvil.users.get_user()
    role = _role(card["restaurant"], u) if u is not None else None
    out = {"ok": True, "card": view(card, code=True), "staff": bool(role)}
    if role:
        out["rid"] = card["restaurant"].get_id()
    return out


# ---------------------------------------------------------------- every hour: cards to send today, unpaid orders
@anvil.server.background_task
def giftcards_hourly():
    _settle_open(None, limit=50)
    for card in app_tables.gift_cards.search(sent_at=None, status="active"):
        if card["to_email"]:
            send_card(card)
