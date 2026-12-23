# GuestNews — Server Module. PlanPlate's own agreement with the guests who book through its form (EU rules, Nov 2026).
#   The line above the Book button (no tick since 2026-11-19, the user's choice: a booking runs on the contract, so
#     it needs information, not consent): "By booking, you accept <restaurant>'s privacy notice and PlanPlate's
#     Privacy Policy..." Stored on the reservation: pp_consent, pp_consent_text (the exact words), pp_consent_at.
#   Optional tick, NEVER pre-ticked (CJEU Planet49, GDPR Recital 32): PlanPlate may email news and offers, which may
#     include discounts on future bookings (never this one). Stored in pp_contacts (one row per email
#     address, PlanPlate's own list, kept apart from the restaurants' data) and reservations.pp_news.
#     Guests stop it on their booking page (#r/<token>) or with the stop link (/_/api/news/stop/<token>);
#     a stopped address keeps its row (subscribed False + stopped_at) so it is never emailed again.
#   Admin -> News list: counts and a CSV of the people who said yes (with each one's stop link).
# The texts below are the ones the form shows (sent to the browser by get_booking_form / get_reservation), so
# what is stored is exactly what the guest saw.
import csv
import io

import anvil.server
import anvil.tables as tables
from anvil.tables import app_tables

from . import Booking as B
from . import common as C

TEXT = {
    "en": {
        "consent": "By booking, you accept {r}'s privacy notice and PlanPlate's Privacy Policy. PlanPlate, the booking service {r} uses, keeps a record of your booking and emails you about it.",
        "news": "Yes, email me PlanPlate news and offers now and then. They may include discounts on future bookings (not this one). Optional, and I can stop any time.",
        "manage": "Email me PlanPlate news and offers, which may include discounts on future bookings (I can stop any time).",
        "policy": "PlanPlate's Privacy Policy",
        "notice": "{r}'s privacy notice",
        "need": "Please accept the privacy notices to book.",
        "saved": "Saved",
        "stop_title": "Stop PlanPlate news",
        "stop_q": "Stop PlanPlate's news and offers emails to {e}?",
        "stop_btn": "Stop the emails",
        "stopped": "Done. PlanPlate won't send news or offers to {e} any more. Emails about your reservations still arrive.",
        "unknown": "This link doesn't work any more. If you still get PlanPlate news, reply to the email and we'll stop it.",
        "email_line": "You chose to get PlanPlate news and offers. Stop them any time: {u}",
    },
    "fr": {
        "consent": "En réservant, vous acceptez la politique de confidentialité de {r} et celle de PlanPlate. PlanPlate, le service de réservation utilisé par {r}, conserve une trace de votre réservation et vous écrit à son sujet.",
        "news": "Oui, envoyez-moi de temps en temps les nouvelles et les offres de PlanPlate. Elles peuvent inclure des réductions sur de futures réservations (pas sur celle-ci). Facultatif : je peux arrêter à tout moment.",
        "manage": "M'envoyer les nouvelles et les offres de PlanPlate, qui peuvent inclure des réductions sur de futures réservations (je peux arrêter à tout moment).",
        "policy": "Politique de confidentialité de PlanPlate",
        "notice": "Politique de confidentialité de {r}",
        "need": "Veuillez accepter les politiques de confidentialité pour réserver.",
        "saved": "Enregistré",
        "stop_title": "Arrêter les nouvelles de PlanPlate",
        "stop_q": "Arrêter les e-mails de nouvelles et d'offres de PlanPlate envoyés à {e} ?",
        "stop_btn": "Arrêter les e-mails",
        "stopped": "C'est fait. PlanPlate n'enverra plus de nouvelles ni d'offres à {e}. Les e-mails sur vos réservations continuent d'arriver.",
        "unknown": "Ce lien ne fonctionne plus. Si vous recevez encore des nouvelles de PlanPlate, répondez à l'e-mail et nous les arrêterons.",
        "email_line": "Vous avez choisi de recevoir les nouvelles et les offres de PlanPlate. Pour les arrêter à tout moment : {u}",
    },
    "lv": {
        "consent": "Rezervējot jūs piekrītat {r} privātuma paziņojumam un PlanPlate privātuma politikai. PlanPlate – rezervāciju serviss, ko izmanto {r}, – saglabā jūsu rezervācijas datus un sūta jums e-pastus par to.",
        "news": "Jā, laiku pa laikam sūtiet man PlanPlate jaunumus un piedāvājumus. Tie var ietvert atlaides nākamajām rezervācijām (ne šai). Nav obligāti, un varu atteikties jebkurā laikā.",
        "manage": "Sūtīt man PlanPlate jaunumus un piedāvājumus, kas var ietvert atlaides nākamajām rezervācijām (varu atteikties jebkurā laikā).",
        "policy": "PlanPlate privātuma politika",
        "notice": "{r} privātuma paziņojums",
        "need": "Lūdzu, piekrītiet privātuma paziņojumiem, lai rezervētu.",
        "saved": "Saglabāts",
        "stop_title": "Atteikties no PlanPlate jaunumiem",
        "stop_q": "Pārtraukt PlanPlate jaunumu un piedāvājumu e-pastus uz {e}?",
        "stop_btn": "Pārtraukt e-pastus",
        "stopped": "Gatavs. PlanPlate vairs nesūtīs jaunumus un piedāvājumus uz {e}. E-pasti par jūsu rezervācijām pienāks kā līdz šim.",
        "unknown": "Šī saite vairs nedarbojas. Ja joprojām saņemat PlanPlate jaunumus, atbildiet uz e-pastu, un mēs tos pārtrauksim.",
        "email_line": "Jūs izvēlējāties saņemt PlanPlate jaunumus un piedāvājumus. Atteikties var jebkurā laikā: {u}",
    },
    "ru": {
        "consent": "Бронируя столик, вы принимаете уведомление о конфиденциальности ресторана {r} и Политику конфиденциальности PlanPlate. PlanPlate – сервис бронирования, которым пользуется {r}, – хранит запись о вашей брони и пишет вам о ней по электронной почте.",
        "news": "Да, присылайте мне иногда по электронной почте новости и предложения PlanPlate. В них могут быть скидки на будущие брони (не на эту). Это необязательно, и я могу отказаться в любое время.",
        "manage": "Присылать мне по электронной почте новости и предложения PlanPlate, в которых могут быть скидки на будущие брони (я могу отказаться в любое время).",
        "policy": "Политика конфиденциальности PlanPlate",
        "notice": "Уведомление о конфиденциальности ресторана {r}",
        "need": "Чтобы забронировать столик, пожалуйста, примите уведомления о конфиденциальности.",
        "saved": "Сохранено",
        "stop_title": "Отписаться от новостей PlanPlate",
        "stop_q": "Больше не присылать новости и предложения PlanPlate на {e}?",
        "stop_btn": "Отписаться",
        "stopped": "Готово. PlanPlate больше не будет присылать новости и предложения на {e}. Письма о ваших бронях будут приходить как раньше.",
        "unknown": "Эта ссылка больше не работает. Если вы всё ещё получаете новости PlanPlate, ответьте на письмо, и мы перестанем их присылать.",
        "email_line": "Вы согласились получать новости и предложения PlanPlate. Отписаться можно в любое время: {u}",
    },
}
FORM_KEYS = ("consent", "news", "manage", "policy", "notice", "need", "saved")


def consent_text(lang, restaurant_name):
    """The line above the Book button, exactly as the guest saw it (stored with the booking)."""
    return t(lang)["consent"].replace("{r}", restaurant_name or "")


def t(lang):
    return TEXT.get(lang) or TEXT["en"]


def texts():
    """The form's texts in every language, for the browser."""
    return {lang: {k: v[k] for k in FORM_KEYS} for lang, v in TEXT.items()}


def _key(email):
    return str(email or "").strip().lower()


def contact(email):
    key = _key(email)
    return app_tables.pp_contacts.get(email=key) if key else None


def subscribed(email):
    row = contact(email)
    return bool(row is not None and row["subscribed"])


def stop_url(row):
    try:
        base = anvil.server.get_api_origin()
    except Exception:
        base = ""
    return base + "/news/stop/" + row["token"]


@tables.in_transaction
def set_news(email, name, lang, restaurant_name, on, consent_text):
    """Say yes (on) or stop (not on) for one email address. Returns the pp_contacts row (or None if there was none to stop)."""
    key, now = _key(email), C.now()
    row = app_tables.pp_contacts.get(email=key)
    if not on:
        if row is not None and row["subscribed"]:
            row.update(subscribed=False, stopped_at=now, updated=now)
        return row
    name, place = str(name or "")[:100], str(restaurant_name or "")[:200]
    if row is None:
        row = app_tables.pp_contacts.add_row(email=key, token=B.new_token(), name=name, language=lang, restaurant_name=place,
                                             subscribed=True, consent_text=consent_text, consent_at=now, stopped_at=None, updated=now)
    else:
        row.update(name=name, language=lang, restaurant_name=place, subscribed=True, consent_text=consent_text, consent_at=now,
                   stopped_at=None, updated=now)
    return row


def on_booking(res, news):
    """After an online booking: add the guest to PlanPlate's news list if they ticked the optional box."""
    if news:
        lang = res["language"] or "en"
        set_news(res["email"], res["name"], lang, res["restaurant"]["name"], True, t(lang)["news"])


def email_line(res):
    """The stop line for a guest email, or "" when this address isn't on the news list."""
    row = contact(res["email"])
    if row is None or not row["subscribed"]:
        return ""
    return t(res["language"] or "en")["email_line"].format(u=stop_url(row))


# ---------------------------------------------------------------- the guest switches it on or off
@anvil.server.callable
def set_guest_news(token, on, lang=None):
    """From the guest's reservation page (#r/<token>): the token is the key, as for every guest action."""
    from . import Public
    res = Public._by_token(token)
    if res is None:
        return {"ok": False, "error": "Reservation not found."}
    lang = lang if lang in TEXT else (res["language"] or "en")
    on = bool(on)
    if not _key(res["email"]):  # a phone booking without an address: there is nobody to email
        return {"ok": False, "error": "This reservation has no email address."}
    set_news(res["email"], res["name"], lang, res["restaurant"]["name"], on, t(lang)["manage"])
    res["pp_news"] = on
    B.add_history(res, "guest", "PlanPlate news: %s." % ("yes" if on else "stopped"))
    return {"ok": True, "on": on}


# ---------------------------------------------------------------- the stop link in emails
def _html(title, body, lang):
    return ('<!doctype html><html lang="%s"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="robots" content="noindex"><title>%s</title></head>'
            '<body style="margin:0;background:#f6f3ee;font:16px/1.6 Georgia,serif;color:#1d1b18">'
            '<div style="max-width:520px;margin:40px auto;padding:32px 28px;background:#fffdf9;border:1px solid #e4ded4;border-radius:12px">'
            '<h1 style="margin:0 0 16px;font-weight:normal;font-size:26px">%s</h1>%s'
            '<p style="margin:24px 0 0;font:12px Arial,sans-serif;color:#70695e">PlanPlate</p></div></body></html>') % (
        lang, _esc(title), _esc(title), body)


def _esc(s):
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _page(html):
    return anvil.server.HttpResponse(200, html, headers={"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"})


@anvil.server.http_endpoint("/news/stop/:code", methods=["GET", "POST"])
def news_stop(code, **kw):
    """GET shows a Stop button (so mail scanners that open links don't unsubscribe anyone); POST stops the emails."""
    code = str(code or "")
    row = app_tables.pp_contacts.get(token=code) if len(code) == 32 else None
    if row is None:
        tx = t("en")
        return _page(_html(tx["stop_title"], "<p>%s</p>" % _esc(tx["unknown"]), "en"))
    lang = row["language"] or "en"
    tx = t(lang)
    method = "GET"
    try:
        method = anvil.server.request.method or "GET"
    except Exception:
        pass
    if method.upper() == "POST" or not row["subscribed"]:
        set_news(row["email"], row["name"], lang, row["restaurant_name"], False, "")
        return _page(_html(tx["stop_title"], "<p>%s</p>" % _esc(tx["stopped"].format(e=row["email"])), lang))
    form = ('<p>%s</p><form method="post"><button type="submit" style="font:15px Arial,sans-serif;padding:13px 24px;border-radius:999px;'
            'border:0;background:#1d1b18;color:#faf8f4;cursor:pointer">%s</button></form>') % (
        _esc(tx["stop_q"].format(e=row["email"])), _esc(tx["stop_btn"]))
    return _page(_html(tx["stop_title"], form, lang))


# ---------------------------------------------------------------- Admin -> News list
def _row(c):
    return {"email": c["email"], "name": c["name"] or "", "language": c["language"] or "", "restaurant": c["restaurant_name"] or "",
            "since": C.iso(c["consent_at"]), "stopped": C.iso(c["stopped_at"]), "subscribed": bool(c["subscribed"])}


@anvil.server.callable(require_user=True)
def admin_news():
    C.require_admin()
    rows = list(app_tables.pp_contacts.search())
    yes = sorted((c for c in rows if c["subscribed"]), key=lambda c: c["consent_at"] or c["updated"], reverse=True)
    return {"subscribed": len(yes), "stopped": len(rows) - len(yes), "recent": [_row(c) for c in yes[:50]]}


@anvil.server.callable(require_user=True)
def admin_news_csv():
    """Everyone who said yes, as a CSV (with what they agreed to, when, and their own stop link for each email you send)."""
    C.require_admin()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["email", "name", "language", "booked at", "agreed on (UTC)", "what they agreed to", "stop link"])

    def cell(v):  # guests type the name and the email: a cell that starts like a formula must stay text in Excel
        v = str(v or "")
        return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v

    for c in app_tables.pp_contacts.search(subscribed=True):
        w.writerow([cell(c["email"]), cell(c["name"]), cell(c["language"]), cell(c["restaurant_name"]),
                    C.iso(c["consent_at"]) or "", cell(c["consent_text"]), stop_url(c)])
    data = ("﻿" + out.getvalue()).encode("utf-8")  # the BOM makes Excel read accents right
    return anvil.BlobMedia("text/csv", data, name="planplate-news-list-%s.csv" % C.now().date().isoformat())
