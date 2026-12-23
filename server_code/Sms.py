# Sms — Server Module. Text messages to guests: the same moments as the guest emails (Notify.py), through Twilio.
#   Off everywhere until the app owner adds three App Secrets, and then per restaurant (Settings -> Text messages, rule
#   `sms`: 0 = off, 1 = only guests we can't email, 2 = every guest with a mobile number).
#     twilio_account_sid, twilio_auth_token
#     twilio_from   who texts come from. One number ("+18335550100"), a Messaging Service ("MG..."), or one sender per
#                   country code with "*" for the rest: "1:+18335550100, 371:PlanPlate". Canada and the US refuse a name
#                   as sender; Latvia takes one.
#   Texts cost PlanPlate money each time, and anyone can type any number into a public booking form. So: only countries
#   in COUNTRIES, never the premium-priced +1 islands, at most PER_NUMBER a day to one number, and a monthly limit per
#   restaurant (Admin -> Photos & email). Past a limit the email still goes.
#   A failed text never breaks a booking and never stops the email.
import hashlib
import re

import anvil.server
import anvil.tables as tables

from . import Booking as B
from . import Remind
from . import common as C

OFF, NO_EMAIL, ALL = 0, 1, 2
PER_NUMBER = 8        # texts to one phone number in a day, over all restaurants
MONTH_CAP = 300       # texts per restaurant and month, until an admin sets another limit
KEY, CAP_KEY = "sms_usage", "sms_month_cap"
COUNTRIES = Remind.KNOWN_CC - {"52", "90", "971", "380"}  # the countries restaurants' guests come from; the rest get the email
# +1 is also these islands, where a text can cost ten times more (the usual target of text-message fraud)
ISLANDS = {"242", "246", "264", "268", "284", "340", "345", "441", "473", "649", "658", "664", "670", "671", "684", "721", "758", "767",
           "784", "787", "809", "829", "849", "868", "869", "876", "939"}
TEXT = {
    "en": {"confirmed": "{r}: your table is confirmed. {w}, {p}. Change or cancel: {l}",
           "pending": "{r}: we got your request. {w}, {p}. We'll text you when it's confirmed. {l}",
           "declined": "{r}: sorry, we can't take your booking on {w}. Try another time: {b}",
           "cancelled": "{r}: your booking on {w} is cancelled. Book again: {b}",
           "changed": "{r}: your booking has changed. {w}, {p}. Details: {l}",
           "cancel_request": "{r}: we got your request to cancel. Your table stays booked until we confirm. {l}",
           "cancel_kept": "{r}: we couldn't cancel online. Your table on {w} is still booked: please call us. {l}",
           "reminder": "{r}: see you {w}, {p}. Coming? Confirm or cancel: {l}"},
    "fr": {"confirmed": "{r} : votre table est confirmée. {w}, {p}. Modifier ou annuler : {l}",
           "pending": "{r} : demande bien reçue. {w}, {p}. Vous aurez un texto dès qu'elle est confirmée. {l}",
           "declined": "{r} : désolé, nous ne pouvons pas prendre votre réservation du {w}. Autre horaire : {b}",
           "cancelled": "{r} : votre réservation du {w} est annulée. Réserver : {b}",
           "changed": "{r} : votre réservation a changé. {w}, {p}. Détails : {l}",
           "cancel_request": "{r} : demande d'annulation reçue. Votre table reste réservée jusqu'à notre confirmation. {l}",
           "cancel_kept": "{r} : annulation impossible en ligne. Votre table du {w} est toujours réservée : appelez-nous. {l}",
           "reminder": "{r} : rappel, {w}, {p}. Confirmer ou annuler : {l}"},
    "lv": {"confirmed": "{r}: galdiņš apstiprināts. {w}, {p}. Mainīt vai atcelt: {l}",
           "pending": "{r}: pieprasījums saņemts. {w}, {p}. Atsūtīsim īsziņu, kad tas būs apstiprināts. {l}",
           "declined": "{r}: diemžēl nevaram pieņemt rezervāciju {w}. Cits laiks: {b}",
           "cancelled": "{r}: jūsu rezervācija {w} ir atcelta. Rezervēt: {b}",
           "changed": "{r}: jūsu rezervācija ir mainīta. {w}, {p}. Sīkāk: {l}",
           "cancel_request": "{r}: atcelšanas pieprasījums saņemts. Galdiņš paliek rezervēts, līdz to apstiprināsim. {l}",
           "cancel_kept": "{r}: tiešsaistē atcelt neizdevās. Galdiņš {w} joprojām ir rezervēts: lūdzu, piezvaniet. {l}",
           "reminder": "{r}: gaidīsim jūs {w}, {p}. Nāksiet? Apstiprināt vai atcelt: {l}"},
    # Cyrillic holds 70 characters in a text, so the Russian ones are short
    "ru": {"confirmed": "{r}: столик подтверждён. {w}, {p}. {l}",
           "pending": "{r}: запрос получен. {w}, {p}. Сообщим, когда подтвердим. {l}",
           "declined": "{r}: к сожалению, не можем принять бронь {w}. Другое время: {b}",
           "cancelled": "{r}: бронь {w} отменена. {b}",
           "changed": "{r}: бронь изменена. {w}, {p}. {l}",
           "cancel_request": "{r}: запрос на отмену получен. Столик за вами, пока мы не подтвердим. {l}",
           "cancel_kept": "{r}: онлайн отменить нельзя. Столик {w} за вами, позвоните нам. {l}",
           "reminder": "{r}: ждём вас {w}, {p}. Придёте? {l}"},
}
GSM = set("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà")


class NotSent(Exception):
    """Why a text didn't leave, in words for the booking's history."""


# ---------------------------------------------------------------- set-up
def _secret(name):
    from . import Billing
    return Billing._secret(name)


def senders():
    """{country code or "*": sender} from the secret twilio_from."""
    out = {}
    for part in _secret("twilio_from").split(","):
        cc, colon, who = part.strip().rpartition(":")
        if who.strip():
            out[cc.strip().lstrip("+") if colon else "*"] = who.strip()
    return out


def ready():
    return bool(_secret("twilio_account_sid") and _secret("twilio_auth_token") and senders())


def country(number):
    """The country code of +37120000000 -> "371", or "" when we don't text there."""
    digits = number.lstrip("+")
    for n in (1, 2, 3):
        if digits[:n] in Remind.KNOWN_CC:
            cc = digits[:n]
            return "" if cc not in COUNTRIES or (cc == "1" and digits[1:4] in ISLANDS) else cc
    return ""


def number(phone, r):
    """The guest's number as +371..., or "" when it can't get a text from us."""
    digits = Remind.wa_number(phone, r)
    if not 8 <= len(digits) <= 15:
        return ""
    cc = country("+" + digits)
    if not cc or (cc == "1" and len(digits) != 11):
        return ""
    return "+" + digits if cc in senders() or "*" in senders() else ""


def offered(r):
    """Does this restaurant text its guests? (the line under the phone field on the booking form)"""
    return bool(B.rule(r, "sms")) and ready()


def wants(res):
    """Should this guest get texts?"""
    r = res["restaurant"]
    mode = B.rule(r, "sms")
    if mode == OFF or not res["phone"] or (mode == NO_EMAIL and res["email"] and r["emails_on"] is not False):
        return False
    return ready() and bool(number(res["phone"], r))


# ---------------------------------------------------------------- the message
def plain(s):
    """Only letters of the basic text-message alphabet: one letter outside it (š, ê) and a text holds 70 characters
    instead of 160, so it costs double. Latvian texts are commonly written without the marks."""
    import unicodedata
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("–", "-").replace("—", "-").replace("\u00a0", " ").replace("œ", "oe")
    out = ""
    for ch in s:
        if ch not in GSM:
            ch = "".join(c for c in unicodedata.normalize("NFKD", ch) if c in GSM)
        out += ch
    return re.sub(r" {2,}", " ", out).strip()


def message(res, event):
    """The text for this moment, or None when there is nothing to say. The same moments as Notify.guest_email."""
    from . import Notify
    r = res["restaurant"]
    key = res["status"] if event == "created" or (event == "changed" and res["status"] == "pending") else event
    lang = res["language"] or B.language(r)
    lang = lang if lang in TEXT else "en"
    if key not in TEXT[lang]:
        return None
    t, d = Notify.TEXT[lang], res["date"]
    when = "%s %s %s" % (["пн", "вт", "ср", "чт", "пт", "сб", "вс"][d.weekday()] if lang == "ru" else t["days"][d.weekday()][:3], "%d." % d.day if lang == "lv" else d.day, t["months"][d.month - 1][:4 if lang == "fr" and d.month in (6, 7) else 3])  # juin, juil
    name = str(r["name"] or "")
    out = (Remind.fill(TEXT[lang][key], w="%s %s" % (when, B.hm(res["start_min"])), p=Remind.party_text(int(res["party"] or 0), lang),
                             l=Remind.guest_link(res), b="%s/#book/%s" % (Notify.origin(), r["slug"]), r=name if len(name) <= 28 else name[:27].rstrip() + "."))
    return out if lang == "ru" else plain(out)


# ---------------------------------------------------------------- limits
def month_cap():
    v = C.get_setting(CAP_KEY)
    return MONTH_CAP if v is None else int(v)


def _usage(now):
    """This month's counts per restaurant, and today's per number (a hash: the numbers themselves are not kept here)."""
    v = C.get_setting(KEY)
    v = dict(v) if isinstance(v, dict) else {}
    month, day = now.strftime("%Y-%m"), now.strftime("%Y-%m-%d")
    return {"month": month, "by": dict(v.get("by") or {}) if v.get("month") == month else {},
            "day": day, "to": dict(v.get("to") or {}) if v.get("day") == day else {}}


@tables.in_transaction
def _count(rid, to):
    """Count this text before it goes, or say which limit stops it."""
    u = _usage(B.now_utc())
    who = hashlib.sha256(to.encode()).hexdigest()[:12]
    if u["to"].get(who, 0) >= PER_NUMBER:
        return "this number already got %d texts today" % PER_NUMBER
    if u["by"].get(rid, 0) >= month_cap():
        return "this month's limit of %d texts is reached" % month_cap()
    u["to"][who] = u["to"].get(who, 0) + 1
    u["by"][rid] = u["by"].get(rid, 0) + 1
    C.set_setting(KEY, u)
    return None


# ---------------------------------------------------------------- sending
def _post(data):
    """Twilio's "create a message" (replaced in tests). Accepted here means on its way, not yet on the phone."""
    import anvil.http
    sid = _secret("twilio_account_sid")
    return anvil.http.request("https://api.twilio.com/2010-04-01/Accounts/%s/Messages.json" % sid, method="POST", data=data, json=False,
                              username=sid, password=_secret("twilio_auth_token"), timeout=10)


def _send(rid, to, body):
    why = _count(rid, to)
    if why:
        raise NotSent(why)
    who = senders()
    sender = who.get(country(to)) or who.get("*")
    try:
        _post({"To": to, "Body": body, "MessagingServiceSid" if str(sender).startswith("MG") else "From": sender})
    except Exception as e:
        content = getattr(e, "content", "")
        content = content.get_bytes().decode("utf-8", "replace") if hasattr(content, "get_bytes") else str(content)
        found = re.search(r"['\"]code['\"]:\s*(\d+)", content)
        code = found.group(1) if found else ""
        print("text message refused:", getattr(e, "status", type(e).__name__), code)
        raise NotSent({"21610": "the guest replied STOP", "21614": "that isn't a mobile number", "21211": "that isn't a valid number"}.get(
            code, "the text service said no%s" % (" (Twilio error %s)" % code if code else "")))


def send_to(row, body):
    """Text the person of a booking or a waitlist entry (ask wants(row) first). Raises NotSent."""
    _send(row["restaurant"].get_id(), number(row["phone"], row["restaurant"]), body)


def text_guest(res, event):
    """Text the guest about `event` when their restaurant wants it. True when it left. Never raises: a text must never
    break a booking or hold back the email; what went wrong stands in the booking's history."""
    try:
        if not wants(res):
            return False
        body = message(res, event)
        if not body:
            return False
        send_to(res, body)
        return True
    except NotSent as e:
        B.add_history(res, "PlanPlate", "The text message was not sent: %s." % e)
    except Exception as e:
        print("text message failed:", repr(e))
        B.add_history(res, "PlanPlate", "The text message could not be sent.")
    return False


# ---------------------------------------------------------------- Admin -> Photos & email
@anvil.server.callable(require_user=True)
def admin_sms(cap=None):
    """Is texting set up, what each restaurant sent this month, and the monthly limit (cap = set a new one)."""
    from anvil.tables import app_tables
    C.require_admin()
    if cap is not None:
        try:
            cap = int(str(cap).strip())
        except ValueError:
            return C.fail("Type the limit as a number.")
        if not 0 <= cap <= 100000:
            return C.fail("The limit can be 0 to 100000 texts a month.")
        C.set_setting(CAP_KEY, cap)
    by = _usage(B.now_utc())["by"]
    rows = []
    for rid, n in sorted(by.items(), key=lambda x: -x[1]):
        r = C.row_by_id(app_tables.restaurants, rid)
        rows.append({"restaurant": r["name"] if r is not None else "Test texts" if rid == "admin" else "Deleted restaurant", "n": n})
    return {"ok": True, "ready": ready(), "missing": [n for n in ("twilio_account_sid", "twilio_auth_token", "twilio_from") if not _secret(n)],
            "senders": [("everywhere else" if k == "*" and len(senders()) > 1 else "everywhere" if k == "*" else "+" + k) + ": " +
                        ("Messaging Service" if v.startswith("MG") else v) for k, v in senders().items()],
            "on": len([1 for r in app_tables.restaurants.search() if B.rule(r, "sms")]), "cap": month_cap(), "rows": rows}


@anvil.server.callable(require_user=True)
def admin_test_sms(to):
    """One test text to a full international number."""
    C.require_admin()
    to = "+" + re.sub(r"\D", "", str(to or "")) if str(to or "").strip().startswith("+") else ""
    if not ready():
        return C.fail("Add the three Twilio secrets first.")
    if not 9 <= len(to) <= 16 or not country(to):
        return C.fail("Type a mobile number with its country code, like +1 514 555 0100. PlanPlate only texts Canada, the US and most of Europe.")
    if not (senders().get(country(to)) or senders().get("*")):
        return C.fail("twilio_from has no sender for +%s." % country(to))
    try:
        _send("admin", to, "PlanPlate: this is a test text. Booking confirmations and reminders go out the same way.")
    except NotSent as e:
        return C.fail("Not sent: %s." % e)
    return C.ok()
