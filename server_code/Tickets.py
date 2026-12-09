# Tickets — Server Module. Events sold like gift cards (2026-12-09): a wine dinner, a New Year's Eve party, a cooking
# class. Each event can have tickets (events.tickets: price per guest, how many, on/off) and a set menu (events.menu);
# the set menu also shows to guests booking a table during the event (Booking.special_menus).
#
# Money works exactly like gift cards (see GiftCards.py): the restaurant's own Stripe account (Connect), Stripe Checkout
# as a direct charge, an invoice from Stripe, nothing card-related touches PlanPlate. Orders use the same gift_orders
# table (data.type = "tickets"), so the same thank-you check, Connect webhook and hourly task settle them
# (GiftCards.settle hands ticket orders to claim/after_sale here).
#   guests:   #tickets/<slug>/<event id> (Pages/EventShop) -> get_event_shop, start_ticket_checkout, ticket_order_status
#             #ticket/<code> (Pages/TicketView) -> get_ticket
#   staff:    Events tab -> Tickets (Dialogs/TicketList) and Sell tickets (Dialogs/TicketSell): get_event_tickets,
#             sell_tickets (cash / card terminal / free), start_ticket_till + ticket_till_status + cancel_ticket_till
#             (the customer pays on Stripe at the table: QR code or this device), check_in_ticket, cancel_ticket, resend_ticket
# One row in event_tickets per sale: `qty` guests on one code (a table of four = one ticket for 4).
import secrets as pysecrets
import urllib.parse
from datetime import timedelta

import anvil.server
import anvil.tables as tables
import anvil.users
from anvil.tables import app_tables

from . import Booking as B
from . import common as C
from . import GiftCards as G
from . import Notify as N
from .Portal import ROLES, _child, _rest, _role

DEFAULTS = {"on": False, "price": 0, "capacity": 0, "max_per_order": 10, "note": ""}
HOLD_MIN = 35  # an unpaid Stripe page holds its tickets this long (Stripe pages last 30 minutes at least)

TEXT = {
    "en": {"s_buyer": "Your tickets: {e} – {r}", "h_buyer": "Your tickets", "event": "Event", "date": "Date", "time": "Time",
           "tickets": "Tickets", "code": "Ticket code", "show": "Show this email, or the ticket page, when you arrive.",
           "open": "Open your ticket", "menu": "Set menu: {t}", "for": "{n} × {e}"},
    "fr": {"s_buyer": "Vos billets : {e} – {r}", "h_buyer": "Vos billets", "event": "Événement", "date": "Date", "time": "Heure",
           "tickets": "Billets", "code": "Code du billet", "show": "Montrez cet e-mail, ou la page du billet, à votre arrivée.",
           "open": "Ouvrir votre billet", "menu": "Menu : {t}", "for": "{n} × {e}"},
    "lv": {"s_buyer": "Jūsu biļetes: {e} – {r}", "h_buyer": "Jūsu biļetes", "event": "Pasākums", "date": "Datums", "time": "Laiks",
           "tickets": "Biļetes", "code": "Biļetes kods", "show": "Ierodoties parādiet šo e-pastu vai biļetes lapu.",
           "open": "Atvērt biļeti", "menu": "Ēdienkarte: {t}", "for": "{n} × {e}"},
}


def _t(lang, key, **kw):
    s = (TEXT.get(lang) or TEXT["en"]).get(key) or TEXT["en"][key]
    for k, v in kw.items():
        s = s.replace("{" + k + "}", str(v))
    return s


# ---------------------------------------------------------------- settings, counts, views
def cfg(e):
    """The event's ticket settings with defaults (price in cents). Safe while the column is missing."""
    out = dict(DEFAULTS)
    out.update(B.col(e, "tickets") or {})
    out["currency"] = G.cfg(e["restaurant"])["currency"]
    return out


def _table_ok():
    try:
        app_tables.event_tickets  # noqa: B018 (raises while the live database lacks the table)
        return True
    except Exception:
        return False


def _tickets_of(e):
    try:
        return list(app_tables.event_tickets.search(event=e))
    except Exception:
        return []


def sold(e):
    return sum(int(t["qty"] or 0) for t in _tickets_of(e) if t["status"] != "cancelled")


def _held(e):
    """Tickets on Stripe pages opened in the last HOLD_MIN minutes and not paid yet."""
    since = C.now() - timedelta(minutes=HOLD_MIN)
    n = 0
    for o in app_tables.gift_orders.search(restaurant=e["restaurant"], status="open"):
        d = o["data"] or {}
        if d.get("type") == "tickets" and d.get("event") == e.get_id() and o["created"] and o["created"] > since:
            n += int(d.get("qty") or 0)
    return n


def left(e):
    c = cfg(e)
    return max(0, int(c["capacity"] or 0) - sold(e) - _held(e)) if c["capacity"] else 0


def _today(r):
    return B.local_now(r).date()


def selling(e):
    """Guests can buy online: tickets on, a price and a number, the event still ahead, Stripe connected."""
    c = cfg(e)
    r = e["restaurant"]
    return bool(c["on"] and c["price"] and c["capacity"] and e["date"] and e["date"] >= _today(r) and G.account(r) and G._key()
                and _table_ok())


def shop_url(e):
    return "%s/#tickets/%s/%s" % (N.origin(), e["restaurant"]["slug"], e.get_id())


def ticket_url(code):
    return "%s/#ticket/%s" % (N.origin(), code)


def new_code():
    while True:
        code = "".join(pysecrets.choice(G.ALPHABET) for _ in range(10))
        if app_tables.event_tickets.get(code=code) is None:
            return code


def norm(text):
    t = str(text or "").strip()
    if "#ticket/" in t:
        t = t.split("#ticket/", 1)[1]
    t = "".join(ch for ch in t.upper() if ch.isalnum())
    return t if len(t) == 10 and all(ch in G.ALPHABET for ch in t) else ""


def pretty(code):
    return "%s-%s" % (code[:5], code[5:]) if code else ""


def summary(e):
    """For the Events tab card."""
    c = cfg(e)
    n = sold(e)
    return {"on": bool(c["on"]), "price": c["price"], "price_text": G.money(c["price"], c["currency"]) if c["price"] else "",
            "capacity": int(c["capacity"] or 0), "max_per_order": int(c["max_per_order"] or 10), "note": c["note"] or "",
            "sold": n, "left": max(0, int(c["capacity"] or 0) - n), "selling": selling(e), "url": shop_url(e),
            "currency": c["currency"], "symbol": G.CURRENCIES.get(c["currency"], "")}


def ticket_view(t, code=False):
    e = t["event"]
    out = {"id": t.get_id(), "last4": t["code"][-4:], "qty": int(t["qty"] or 0), "amount": t["amount"] or 0,
           "amount_text": G.money(t["amount"] or 0, t["currency"]), "status": t["status"], "kind": t["kind"] or "",
           "buyer_name": t["buyer_name"] or "", "buyer_email": t["buyer_email"] or "", "checked_in": int(t["checked_in"] or 0),
           "created": B.iso(t["created"]), "note": t["note"] or "",
           "event": {"id": e.get_id(), "title": e["title"] or "", "date": B.iso(e["date"]), "start": B.hm(int(e["start_min"] or 0)),
                     "end": B.hm(int(e["end_min"] or 0))} if e is not None else None,
           "refundable": bool(t["stripe_pi"]) and t["status"] != "cancelled"}
    if code:
        out.update(code=t["code"], code_text=pretty(t["code"]), url=ticket_url(t["code"]))
    return out


def _event_public(e):
    r = e["restaurant"]
    c = cfg(e)
    m = B.menu_of(e)
    from . import Media as MD
    return {"id": e.get_id(), "title": e["title"] or "", "date": B.iso(e["date"]), "start": B.hm(int(e["start_min"] or 0)),
            "end": B.hm(int(e["end_min"] or 0)), "description": e["description"] or "", "photo": MD.view(e["photo"], N.origin()),
            "menu": dict(m) if m else None, "price": c["price"], "price_text": G.money(c["price"], c["currency"]),
            "currency": c["currency"], "symbol": G.CURRENCIES.get(c["currency"], ""), "left": left(e),
            "max_per_order": int(c["max_per_order"] or 10), "note": c["note"] or "",
            "restaurant": {"name": r["name"], "slug": r["slug"], "address": r["address"] or "", "language": B.language(r),
                           "languages": B.languages(r)}}


# ---------------------------------------------------------------- making tickets, emails
def _make(e, qty, kind, by=None, **f):
    c = cfg(e)
    return app_tables.event_tickets.add_row(
        restaurant=e["restaurant"], event=e, code=new_code(), qty=qty, amount=f.get("amount", qty * int(c["price"] or 0)),
        currency=c["currency"], status="valid", kind=kind, buyer_name=f.get("buyer_name", ""), buyer_email=f.get("buyer_email", ""),
        stripe_pi=f.get("stripe_pi", ""), order=f.get("order", ""), checked_in=0, note=f.get("note", ""), created=C.now(), by=by)


def invoice_of(t, how, stripe_inv=None):
    si = stripe_inv or {}
    made = t["created"] or C.now()
    return {"no": si.get("number") or "EV-%s-%s" % (made.strftime("%Y%m%d"), t["code"][-4:]), "date": made.date().isoformat(),
            "how": how, "url": si.get("url") or "", "pdf": si.get("pdf") or ""}


def _invoice_html(t, inv, lang):
    r, e = t["restaurant"], t["event"]
    amt = G.money(t["amount"] or 0, t["currency"])
    seller = ", ".join(x for x in (r["name"], r["address"] or "") if x)
    item = _t(lang, "for", n=int(t["qty"] or 0), e=e["title"] if e is not None else "")
    rows = [(G._t(lang, "inv_no"), inv["no"]), (G._t(lang, "inv_date"), N.fmt_date(B.parse_date(inv["date"]), lang)),
            (G._t(lang, "inv_seller"), seller), (G._t(lang, "inv_item"), "%s · %s" % (item, amt)),
            (G._t(lang, "inv_paid"), G._t(lang, "how_" + inv["how"])), (G._t(lang, "inv_total"), amt)]
    html = "<b>%s</b><br>" % N._esc(G._t(lang, "inv")) + "<br>".join("%s: %s" % (N._esc(k), N._esc(v)) for k, v in rows)
    link = inv.get("pdf") or inv.get("url")
    if link:
        html += '<br><a href="%s">%s</a>' % (N._esc(link), N._esc(G._t(lang, "inv_pdf")))
    text = G._t(lang, "inv") + "\n" + "\n".join("%s: %s" % kv for kv in rows) + (("\n%s: %s" % (G._t(lang, "inv_pdf"), link)) if link else "")
    return html, text


def _ticket_email(t, to, invoice=None, lang=None):
    r, e = t["restaurant"], t["event"]
    lang = lang or B.language(r)
    esc = N._esc
    facts = [(_t(lang, "date"), N.fmt_date(e["date"], lang)), (_t(lang, "time"), B.hm(int(e["start_min"] or 0))),
             (_t(lang, "tickets"), str(int(t["qty"] or 0)))]
    paras = ["<b>%s</b>" % esc(e["title"] or ""), "%s: <b>%s</b>" % (esc(_t(lang, "code")), esc(pretty(t["code"]))), esc(_t(lang, "show"))]
    m = B.menu_of(e)
    if m:
        paras.append(esc(_t(lang, "menu", t=m["title"] + ((" (%s)" % m["price"]) if m.get("price") else ""))) +
                     (("<br>" + esc(m["description"]).replace("\n", "<br>")) if m.get("description") else ""))
    inv_text = ""
    if invoice:
        ih, inv_text = _invoice_html(t, invoice, lang)
        paras.append(ih)
    contact = " · ".join(x for x in (r["address"], r["phone"]) if x)
    html = N._page(_t(lang, "h_buyer"), paras, facts, (_t(lang, "open"), ticket_url(t["code"])), footer=esc(contact))
    text = "\n\n".join([_t(lang, "h_buyer"), e["title"] or "", "%s: %s" % (_t(lang, "code"), pretty(t["code"])), _t(lang, "show")] +
                       ["%s: %s" % kv for kv in facts] + [ticket_url(t["code"])] + ([inv_text] if inv_text else []) + [contact])
    N._send(to, _t(lang, "s_buyer", e=e["title"] or "", r=r["name"]), text, html, r)


def sale_emails(t, buyer_email, inv, online=False, lang=None):
    """After a paid sale: the customer gets the ticket + the invoice, the restaurant a note with the invoice."""
    r, e = t["restaurant"], t["event"]
    if buyer_email:
        try:
            _ticket_email(t, buyer_email, inv, lang)
        except Exception as ex:
            print("ticket email failed:", ex)
    try:
        to = r["notify_email"] or r["email"] or (r["owner"]["email"] if r["owner"] is not None else "")
        if not to:
            return
        amt = G.money(t["amount"] or 0, t["currency"])
        who = t["buyer_name"] or buyer_email or "A customer"
        line = "%s bought %d ticket%s for %s (%s)%s." % (who, int(t["qty"] or 0), "" if int(t["qty"] or 0) == 1 else "s", e["title"] or "",
                                                        amt, " online" if online else " at the restaurant")
        if inv["how"] == "stripe":
            line += " The money is in your Stripe account."
        left_now = max(0, int(cfg(e)["capacity"] or 0) - sold(e))
        ih, it = _invoice_html(t, inv, "en")
        N._send(to, "Tickets sold: %s, %s" % (e["title"] or "", amt), "%s\n%d tickets left.\n\n%s" % (line, left_now, it),
                N._page("Tickets sold", [N._esc(line), "%d tickets left." % left_now, ih],
                        button=("See the event", "%s/#events/%s" % (N.origin(), urllib.parse.quote(r.get_id(), safe="")))), r)
    except Exception as ex:
        print("restaurant ticket email failed:", ex)


@tables.in_transaction
def claim(order_id, pi_id):
    """A paid ticket order -> its ticket, exactly once (called by GiftCards.settle). ([ticket], new)."""
    order = app_tables.gift_orders.get_by_id(order_id)
    if order is None:
        return [], False
    if order["status"] == "done":
        return [x for x in (app_tables.event_tickets.get_by_id(i) for i in (order["cards"] or [])) if x is not None], False
    d = order["data"] or {}
    e = app_tables.events.get_by_id(d.get("event") or "")
    if e is None:
        order["status"] = "failed"
        return [], False
    till = bool(d.get("till"))
    by = app_tables.users.get_by_id(d["by"]) if till and d.get("by") else None
    t = _make(e, int(d.get("qty") or 1), "till" if till else "online", by=by, amount=order["amount"], buyer_name=d.get("buyer_name", ""),
              buyer_email=d.get("buyer_email", ""), stripe_pi=pi_id or "", order=order["token"],
              note="Paid by card (Stripe) at the restaurant" if till else "Paid online")
    if t["currency"] != order["currency"]:
        t["currency"] = order["currency"]
    order["cards"] = [t.get_id()]
    order["status"] = "done"
    order["updated"] = C.now()
    return [t], True


def after_sale(order, tickets):
    d = order["data"] or {}
    t = tickets[0]
    if d.get("buyer_email") and not t["buyer_email"]:
        t["buyer_email"] = d["buyer_email"]
    sale_emails(t, d.get("buyer_email") or "", invoice_of(t, "stripe", d.get("invoice")), online=not d.get("till"),
                lang=d.get("lang") if d.get("lang") in B.LANGS else None)


def _open_order(r, e, qty, data, till=False, by=None):
    """A gift_orders row + a Stripe Checkout page for qty tickets. Returns (order, session) or raises RuntimeError."""
    c = cfg(e)
    amount = qty * int(c["price"])
    token = B.new_token()
    order = app_tables.gift_orders.add_row(
        restaurant=r, token=token, session="", account=G.account(r), amount=amount, currency=c["currency"], status="open",
        data={"type": "tickets", "event": e.get_id(), "qty": qty, "till": till, "by": by.get_id() if by is not None else "",
              "buyer_name": str(data.get("buyer_name") or "").strip()[:100], "buyer_email": str(data.get("buyer_email") or "").strip()[:200],
              "lang": str(data.get("lang") or "")[:2]},
        cards=[], created=C.now(), updated=C.now())
    origin = N.origin()
    name = "%s · %s" % (e["title"] or "Event", r["name"])
    pi: dict = {"description": "%d × %s" % (qty, name), "metadata": {"planplate_order": token}}
    fee = int(round(amount * G._fee_pct() / 100.0))
    if fee > 0:
        pi["application_fee_amount"] = fee
    back = "%s/#tickets/%s/%s" % (origin, r["slug"], e.get_id())
    req = {"mode": "payment", "client_reference_id": token,
           "line_items": [{"quantity": qty, "price_data": {"currency": c["currency"], "unit_amount": int(c["price"]),
                                                           "product_data": {"name": name}}}],
           "success_url": back + "/done/" + token, "cancel_url": back, "metadata": {"planplate_order": token},
           "payment_intent_data": pi, "invoice_creation": {"enabled": True}}
    if order["data"]["buyer_email"]:
        req["customer_email"] = order["data"]["buyer_email"]
    if till:
        req["expires_at"] = int((C.now() + timedelta(minutes=G.TILL_MINUTES, seconds=30)).timestamp())
    lang = order["data"]["lang"] or B.language(r)
    if lang in ("en", "fr", "lv"):
        req["locale"] = lang
    try:
        s = G.stripe("POST", "checkout/sessions", req, G.account(r))
    except Exception as ex:
        order["status"] = "failed"
        raise RuntimeError("Stripe couldn't open the payment page. Try again in a minute. (%s)" % ex)
    order["session"] = s.get("id") or ""
    return order, s


# ---------------------------------------------------------------- guests
def _event_by(slug, eid):
    r = app_tables.restaurants.get(slug=str(slug or "").strip().lower()) if slug else None
    try:
        e = app_tables.events.get_by_id(str(eid or "")) if eid else None
    except Exception:
        e = None
    return (r, e) if r is not None and e is not None and e["restaurant"] == r else (r, None)


@anvil.server.callable
def get_event_shop(slug, eid):
    r, e = _event_by(slug, eid)
    if e is None:
        return {"ok": False, "error": "not_found"}
    out = {"ok": True, "event": _event_public(e)}
    if not selling(e):
        out.update(ok=False, error="sold_out" if cfg(e)["on"] and cfg(e)["capacity"] and left(e) <= 0 and e["date"] >= _today(r) else "closed")
    elif left(e) <= 0:
        out.update(ok=False, error="sold_out")
    return out


@anvil.server.callable
def start_ticket_checkout(slug, eid, data):
    r, e = _event_by(slug, eid)
    if e is None or not selling(e):
        return C.fail("closed")
    if C.rate_limited("ticketbuy", 8, 600):
        return C.fail("Too many tries. Wait a few minutes and try again.")
    data = dict(data or {})
    c = cfg(e)
    try:
        qty = int(data.get("qty"))
    except (TypeError, ValueError):
        return C.fail("bad_qty")
    if not 1 <= qty <= int(c["max_per_order"] or 10):
        return C.fail("bad_qty")
    if qty > left(e):
        return C.fail("sold_out")
    if not str(data.get("buyer_name") or "").strip() or not G.EMAIL_OK(str(data.get("buyer_email") or "").strip()):
        return C.fail("bad_buyer")
    if not data.get("agree"):
        return C.fail("agree")
    try:
        order, s = _open_order(r, e, qty, data)
    except RuntimeError as ex:
        return C.fail(str(ex))
    return C.ok(url=s.get("url"))


@anvil.server.callable
def ticket_order_status(token):
    order = app_tables.gift_orders.get(token=str(token or "")) if token else None
    if order is None or (order["data"] or {}).get("type") != "tickets":
        return {"state": "unknown"}
    got = G.settle(order)
    if not got:
        return {"state": "expired" if order["status"] == "expired" else "waiting"}
    return {"state": "paid", "ticket": ticket_view(got[0], code=True)}


@anvil.server.callable
def get_ticket(code):
    """#ticket/<code>: the ticket for whoever has the code. Signed-in staff of the restaurant can check guests in."""
    c = norm(code)
    if not c or C.rate_limited("ticket", 30, 300) or not _table_ok():
        return {"ok": False}
    t = app_tables.event_tickets.get(code=c)
    if t is None:
        return {"ok": False}
    u = anvil.users.get_user()
    role = _role(t["restaurant"], u) if u is not None else None
    e = t["event"]
    out = {"ok": True, "ticket": ticket_view(t, code=True), "staff": bool(role),
           "event": _event_public(e) if e is not None else None,
           "restaurant": {"name": t["restaurant"]["name"], "language": B.language(t["restaurant"]),
                          "languages": B.languages(t["restaurant"])}}
    if role:
        out["rid"] = t["restaurant"].get_id()
    return out


# ---------------------------------------------------------------- staff
def _ev(r, eid):
    return _child(app_tables.events, r, eid)


def _list(r, e):
    rows = sorted(_tickets_of(e), key=lambda t: t["created"] or C.now(), reverse=True)
    return {"ok": True, "event": dict(_event_public(e), tickets=summary(e)), "tickets": [ticket_view(t, code=True) for t in rows],
            "guests": sum(int(t["qty"] or 0) for t in rows if t["status"] != "cancelled"),
            "checked_in": sum(int(t["checked_in"] or 0) for t in rows if t["status"] != "cancelled"),
            "till": bool(G.account(r) and G._key()), "table_ok": _table_ok()}


@anvil.server.callable(require_user=True)
def get_event_tickets(rid, eid):
    r = _rest(rid, "staff")
    return _list(r, _ev(r, eid))


def _qty(e, value, staff=True):
    try:
        q = int(value)
    except (TypeError, ValueError):
        return None
    return q if 1 <= q <= 200 else None


@anvil.server.callable(require_user=True)
def sell_tickets(rid, eid, data):
    """Tickets sold at the restaurant: paid in cash or on the card terminal, or given away (managers)."""
    r = _rest(rid, "staff")
    if not _table_ok():
        return C.fail("Tickets need a database update: open the app in the Anvil editor and accept the schema change.")
    e = _ev(r, eid)
    u = anvil.users.get_user()
    data = dict(data or {})
    paid = data.get("paid")
    if paid not in ("cash", "terminal", "free"):
        return C.fail("Say how it was paid.")
    if paid == "free" and ROLES[_role(r, u)] < ROLES["manager"]:
        return C.fail("Only managers can give tickets away.")
    qty = _qty(e, data.get("qty"))
    if qty is None:
        return C.fail("How many tickets? (1 to 200)")
    c = cfg(e)
    if c["capacity"] and qty > left(e) and not data.get("over"):
        return C.fail("Only %d tickets are left." % left(e))
    email = str(data.get("buyer_email") or "").strip()[:200]
    if email and not G.EMAIL_OK(email):
        return C.fail("That email address doesn't look right.")
    t = _make(e, qty, "free" if paid == "free" else paid, by=u, amount=0 if paid == "free" else qty * int(c["price"] or 0),
              buyer_name=str(data.get("buyer_name") or "").strip()[:100], buyer_email=email,
              note={"cash": "Paid in cash", "terminal": "Paid by card at the till", "free": "Given by the restaurant"}[paid])
    if paid != "free":
        sale_emails(t, email, invoice_of(t, paid))
    elif email:
        try:
            _ticket_email(t, email)
        except Exception as ex:
            print("ticket email failed:", ex)
    return dict(_list(r, e), ticket=ticket_view(t, code=True))


@anvil.server.callable(require_user=True)
def start_ticket_till(rid, eid, data):
    r = _rest(rid, "staff")
    if not (G.account(r) and G._key()):
        return C.fail("Connect the restaurant's Stripe account first (Gift cards, owner).")
    if not _table_ok():
        return C.fail("Tickets need a database update: accept the schema change in Anvil.")
    e = _ev(r, eid)
    data = dict(data or {})
    qty = _qty(e, data.get("qty"))
    if qty is None:
        return C.fail("How many tickets? (1 to 200)")
    if not int(cfg(e)["price"] or 0):
        return C.fail("Give the tickets a price first (edit the event).")
    if cfg(e)["capacity"] and qty > left(e):
        return C.fail("Only %d tickets are left." % left(e))
    email = str(data.get("buyer_email") or "").strip()[:200]
    if email and not G.EMAIL_OK(email):
        return C.fail("That email address doesn't look right.")
    try:
        order, s = _open_order(r, e, qty, dict(data, lang=B.language(r)), till=True, by=anvil.users.get_user())
    except RuntimeError as ex:
        return C.fail(str(ex))
    return C.ok(token=order["token"], url=s.get("url"), minutes=G.TILL_MINUTES)


def _till(r, token):
    order = app_tables.gift_orders.get(token=str(token or "")) if token else None
    d = (order["data"] or {}) if order is not None else {}
    if order is None or order["restaurant"] != r or d.get("type") != "tickets" or not d.get("till"):
        raise anvil.server.PermissionDenied("Not found")
    return order


@anvil.server.callable(require_user=True)
def ticket_till_status(rid, token):
    r = _rest(rid, "staff")
    order = _till(r, token)
    if order["status"] == "cancelled":
        return {"ok": True, "state": "cancelled"}
    got = G.settle(order)
    if not got:
        return {"ok": True, "state": "expired" if order["status"] == "expired" else "waiting"}
    return {"ok": True, "state": "paid", "ticket": ticket_view(got[0], code=True), "emailed": got[0]["buyer_email"] or ""}


@anvil.server.callable(require_user=True)
def cancel_ticket_till(rid, token):
    r = _rest(rid, "staff")
    order = _till(r, token)
    got = G.settle(order)
    if got:
        return {"ok": True, "state": "paid", "ticket": ticket_view(got[0], code=True), "emailed": got[0]["buyer_email"] or ""}
    if order["status"] == "open" and order["session"]:
        try:
            G.stripe("POST", "checkout/sessions/%s/expire" % urllib.parse.quote(order["session"]), None, order["account"])
        except Exception as ex:
            print("expire failed:", ex)
            got = G.settle(order)
            if got:
                return {"ok": True, "state": "paid", "ticket": ticket_view(got[0], code=True), "emailed": got[0]["buyer_email"] or ""}
    order["status"] = "cancelled"
    order["updated"] = C.now()
    return {"ok": True, "state": "cancelled"}


def _find(r, code_or_id):
    t = None
    c = norm(code_or_id)
    if c:
        t = app_tables.event_tickets.get(code=c)
    else:
        try:
            t = app_tables.event_tickets.get_by_id(str(code_or_id or ""))
        except Exception:
            t = None
    if t is None or t["restaurant"] != r:
        raise anvil.server.PermissionDenied("That ticket isn't from this restaurant.")
    return t


@anvil.server.callable(require_user=True)
def check_in_ticket(rid, code, guests=None):
    """Mark guests of a ticket as arrived (all of them by default)."""
    r = _rest(rid, "staff")
    t = _find(r, code)
    if t["status"] == "cancelled":
        return C.fail("This ticket was cancelled.")
    q = int(t["qty"] or 0)
    t["checked_in"] = q if guests is None else max(0, min(q, int(guests)))
    return C.ok(ticket=ticket_view(t, code=True))


@anvil.server.callable(require_user=True)
def cancel_ticket(rid, tid, refund=False):
    """Cancel a ticket (the seats go back on sale). refund=True also refunds it on Stripe (managers, Stripe sales only)."""
    r = _rest(rid, "manager")
    t = _find(r, tid)
    if t["status"] == "cancelled":
        return dict(_list(r, t["event"]))
    if refund and t["stripe_pi"]:
        try:
            G.stripe("POST", "refunds", {"payment_intent": t["stripe_pi"]}, G.account(r))
        except Exception as ex:
            return C.fail("Stripe couldn't refund it (%s). Nothing was changed." % ex)
        t["note"] = ((t["note"] or "") + " · Refunded on Stripe").strip(" ·")
    t["status"] = "cancelled"
    return _list(r, t["event"])


@anvil.server.callable(require_user=True)
def resend_ticket(rid, tid, to_email=None):
    r = _rest(rid, "staff")
    t = _find(r, tid)
    to = str(to_email or t["buyer_email"] or "").strip()
    if not G.EMAIL_OK(to):
        return C.fail("Type an email address.")
    try:
        _ticket_email(t, to)
    except Exception as ex:
        return C.fail("The email couldn't be sent (%s)." % ex)
    if not t["buyer_email"]:
        t["buyer_email"] = to
    return C.ok(sent_to=to)
