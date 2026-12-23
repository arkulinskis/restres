# Waitlist — Server Module. A full day is no longer a dead end (2026-11-20).
#   Guests: when no time fits, the booking form offers the nearest days with room (Public._alt_days) and "Join the
#     waitlist" (join_waitlist): date, party, Lunch / Dinner / Any time, name, email, phone. Nothing is booked and no
#     email goes out: the restaurant calls or messages them when a table frees up.
#   Staff: Reservations shows "Waitlist · 3" for the day shown (Portal.get_day -> day_view), each entry with "Table free
#     at 19:30" once a cancellation or a no-show opens one (`fits`), and Book (the booking editor, pre-filled; saving
#     marks the entry booked: Portal.save_reservation -> mark_booked), Call, Message (a pre-written WhatsApp / SMS in
#     the guest's language, Remind.links) and Remove.
#   By itself (2026-12-23, rule `wait_auto`): when a booking is cancelled, declined, moved or a no-show, and once an hour,
#     offer_day looks for a table for the first MAX_AT_ONCE people in line and sends each a link (#offer/<token>) by
#     email, and by text where the restaurant texts. The first to press "Take this table" gets it: nothing is held.
#     Nobody is written to at night, twice for the same free time, or more than MAX_OFFERS times.
#   The table is new: until the owner accepts Anvil's schema change, _table() is None, the form never offers the
#   waitlist (get_booking_form sends waitlist False) and the live app behaves exactly as before.
import re
from datetime import timedelta

import anvil.server
import anvil.tables as tables
from anvil.tables import app_tables

from . import Booking as B
from . import GuestNews
from . import common as C

MAX_AT_ONCE = 5       # people told about free tables on one day in one go, first in line first
MAX_OFFERS = 3        # offers one person gets for their day
OFFER_FROM, OFFER_TO = 8, 22  # on the restaurant's clock
OFFERS = "wait_offers"  # app_settings: {entry id: [day, time offered, when, how many]}

WINDOWS = {"lunch": (11 * 60, 16 * 60), "dinner": (16 * 60, 24 * 60), "any": (0, 24 * 60)}
WINDOW_NAMES = {"lunch": "Lunch", "dinner": "Dinner", "any": "Any time"}
MAX_PER_DAY = 200     # waiting entries per restaurant and day (a bot can't fill the list for ever)
KEEP_DAYS = 30        # entries for days longer ago than this are deleted (they're only useful until the day)
TEXT = {
    "en": {"msg": "Hello {n}, good news from {r}: a table for {p} is free {when} at {t}. Reply to this message{call} to take it.",
           "call": " or call {phone}"},
    "fr": {"msg": "Bonjour {n}, bonne nouvelle de {r} : une table pour {p} s'est libérée {when} à {t}. Répondez à ce message{call} "
                  "pour la réserver.",
           "call": " ou appelez le {phone}"},
    "lv": {"msg": "Labdien, {n}! Labas ziņas no {r}: {when} plkst. {t} ir atbrīvojies galdiņš ({p}). Atbildiet uz šo ziņu{call}, "
                  "lai to rezervētu.",
           "call": " vai zvaniet {phone}"},
    "ru": {"msg": "Здравствуйте, {n}! Хорошие новости от ресторана {r}: {when} в {t} освободился столик ({p}). Чтобы его забронировать, "
                  "ответьте на это сообщение{call}.",
           "call": " или позвоните: {phone}"},
}


def _table():
    """The waitlist table, or None while the live database doesn't have it yet (until the owner accepts Anvil's
    schema change). Everything here asks this first, so the app keeps working unchanged until then."""
    try:
        return getattr(app_tables, "waitlist", None)
    except Exception:
        return None


def available():
    return _table() is not None


def window_name(a, b):
    for k, (x, y) in WINDOWS.items():
        if (x, y) == (int(a or 0), int(b if b is not None else 1440)):
            return k
    return "any"


def _row(r, wid):
    T = _table()
    try:
        w = T.get_by_id(wid) if T is not None and wid else None
    except Exception:
        w = None
    if w is None or w["restaurant"] != r:
        raise anvil.server.PermissionDenied("That waitlist entry doesn't belong to this restaurant.")
    return w


def _fits(ctx, d, a, b, party, now):
    """(first time in the guest's window when a table fits, needs tables pushed together?) or (None, False)."""
    dur = B.duration_for(ctx.r, party)
    joined = None
    for t in B.start_times(ctx, d):
        if not (a <= t < b):
            continue
        if d == now.date() and t < now.hour * 60 + now.minute:
            continue
        unit, plan = B.seat_party(ctx, d, t, party, dur)
        if unit is not None:
            return B.hm(t), False
        if plan is not None and joined is None:
            joined = B.hm(t)
    return (joined, True) if joined else (None, False)


def view(r, ctx, w, now):
    from . import Remind
    d, a = w["date"], int(w["from_min"] or 0)
    b = int(w["to_min"] if w["to_min"] is not None else 1440)
    party, lang = int(w["party"] or 2), Remind.lang_of(w["language"])
    fits, join = _fits(ctx, d, a, b, party, now) if w["status"] == "waiting" else (None, False)
    v = {"id": w.get_id(), "date": B.iso(d), "party": party, "name": w["name"] or "", "email": w["email"] or "",
         "phone": w["phone"] or "", "notes": w["notes"] or "", "language": lang, "window": window_name(a, b),
         "window_label": WINDOW_NAMES[window_name(a, b)], "status": w["status"] or "waiting",
         "created": B.iso(w["created"]), "fits": fits, "join": join}
    text = ""
    if fits:
        t = TEXT[lang]
        call = Remind.fill(t["call"], phone=r["phone"]) if r["phone"] else ""
        text = Remind.fill(t["msg"], n=(w["name"] or "").split(" ")[0], r=r["name"] or "", p=Remind.party_text(party, lang),
                           when=Remind.when_text(d, now.date(), lang), t=Remind.time_text(B.parse_hm(fits), lang), call=call)
    v["message"] = text
    v.update(Remind.links(r, w["phone"], "", text, ""))
    if not fits:
        v["wa"] = v["sms"] = ""  # nothing to offer yet: Call still works
    return v


# ---------------------------------------------------------------- offering a freed table by itself
OFFER = {
    "en": {"s": "A table is free at {r}", "b": "Good news: a table for {p} is free {when} at {t}.",
           "first": "You're on the waitlist, and so are others. The first to take it gets it.", "go": "Take this table",
           "sms": "{r}: a table for {p} is free {when} at {t}. First come, first served: {l}"},
    "fr": {"s": "Une table s'est libérée chez {r}", "b": "Bonne nouvelle : une table pour {p} est libre {when} à {t}.",
           "first": "Vous n'êtes pas seul sur la liste d'attente : la première personne qui la prend l'obtient.", "go": "Prendre cette table",
           "sms": "{r} : une table pour {p} est libre {when} à {t}. Premier arrivé, premier servi : {l}"},
    "lv": {"s": "Atbrīvojies galdiņš restorānā {r}", "b": "Labas ziņas: {when} plkst. {t} ir brīvs galdiņš ({p}).",
           "first": "Gaidīšanas sarakstā esat ne tikai jūs: galdiņu iegūst tas, kurš to rezervē pirmais.", "go": "Rezervēt šo galdiņu",
           "sms": "{r}: {when} plkst. {t} brīvs galdiņš ({p}). Kas pirmais, tam galdiņš: {l}"},
    "ru": {"s": "Освободился столик в {r}", "b": "Хорошие новости: {when} в {t} свободен столик ({p}).",
           "first": "В листе ожидания есть и другие гости: столик достанется тому, кто забронирует первым.", "go": "Забронировать этот столик",
           "sms": "{r}: {when} в {t} свободен столик ({p}). {l}"},
}


def _open_time(ctx, w, now):
    """The first time in the guest's window they could book online right now, or None. The booking form's own rules
    (notice, pacing, how full), so the link never offers what the form would refuse."""
    a, b = int(w["from_min"] or 0), int(w["to_min"] if w["to_min"] is not None else 1440)
    if w["date"] is None or w["date"] < now.date():
        return None
    for s in B.guest_slots(ctx, w["date"], int(w["party"] or 2)):
        if s["state"] == "open" and a <= B.parse_hm(s["time"]) < b:
            return s["time"]
    return None


def freed(r, d):
    """A booking on day d went away or moved: tell the waitlist in the background. Never raises, never waits."""
    try:
        if d is None or not B.rule(r, "wait_auto") or not count(r, d):
            return
        anvil.server.launch_background_task("waitlist_offers", r.get_id(), d.isoformat())
    except Exception as e:
        print("waitlist offers not started:", repr(e))


@anvil.server.background_task
def waitlist_offers(rid, day):
    r = app_tables.restaurants.get_by_id(rid)
    if r is not None:
        offer_day(r, B.parse_date(day))


def _offers():
    v = C.get_setting(OFFERS)
    return dict(v) if isinstance(v, dict) else {}


@tables.in_transaction
def _claim_offer(wid, day, at, today):
    """Note that this entry is being told about `at`. False when it was already (another cancellation just now)."""
    v = {k: x for k, x in _offers().items() if x[0] >= today}
    old = v.get(wid)
    if old and (old[1] == at or old[3] >= MAX_OFFERS):
        return False
    v[wid] = [day, at, B.iso(B.now_utc()), (old[3] if old else 0) + 1]
    C.set_setting(OFFERS, v)
    return True


def offer_day(r, d):
    """Offer the tables free on day d to the first people in line. Returns how many were told."""
    T, now = _table(), B.local_now(r)
    if T is None or not B.rule(r, "wait_auto") or r["accepting"] is False or d < now.date() or not (OFFER_FROM <= now.hour < OFFER_TO):
        return 0
    if r["owner"] is not None and r["owner"]["is_demo"]:
        return 0  # the demo's guests are made up
    ctx, told = B.Ctx(r), 0
    for w in sorted([w for w in T.search(restaurant=r, date=d) if w["status"] == "waiting"], key=B._created_key):
        if told >= MAX_AT_ONCE:
            break
        at = _open_time(ctx, w, now)
        if at is None or not _claim_offer(w.get_id(), d.isoformat(), at, now.date().isoformat()):
            continue
        if _tell(r, w, at, now):
            told += 1
    return told


def offer_all():
    T, n = _table(), 0
    if T is None:
        return 0
    for r in app_tables.restaurants.search():
        if B.rule(r, "wait_auto"):
            for d in sorted({w["date"] for w in T.search(restaurant=r, status="waiting") if w["date"] is not None}):
                n += offer_day(r, d)
    return n


def _tell(r, w, at, now):
    from . import Notify, Remind, Sms
    lang = Remind.lang_of(w["language"])
    t = OFFER[lang]
    v = {"r": r["name"] or "", "p": Remind.party_text(int(w["party"] or 2), lang), "when": Remind.when_text(w["date"], now.date(), lang),
         "t": Remind.time_text(B.parse_hm(at), lang), "l": "%s/#offer/%s" % (Notify.origin(), w["token"])}
    done = False
    if Notify.can_email(w):
        try:
            body = Remind.fill(t["b"], **v)
            Notify._send(w["email"], Remind.fill(t["s"], **v), "%s\n\n%s\n\n%s:\n%s" % (body, t["first"], t["go"], v["l"]),
                         Notify._page(r["name"], [Notify._esc(body), Notify._esc(t["first"])], None, (t["go"], v["l"])), r)
            done = True
        except Exception as e:
            print("waitlist offer email failed:", repr(e))
    if Sms.wants(w):
        try:
            text = Remind.fill(t["sms"], **v)
            Sms.send_to(w, text if lang == "ru" else Sms.plain(text))
            done = True
        except Exception as e:
            print("waitlist offer text failed:", repr(e))
    return done


def _by_token(token):
    T = _table()
    return T.get(token=str(token)) if T is not None and re.match(r"^[0-9a-f]{32}$", str(token or "")) else None


def _offer_view(w):
    r, now = w["restaurant"], B.local_now(w["restaurant"])
    out = {"ok": True, "restaurant": B.public_restaurant(r, w["language"]), "language": w["language"] or "en", "date": B.iso(w["date"]),
           "party": int(w["party"] or 2), "status": w["status"], "time": None, "special": None, "booking": None}
    if w["status"] == "booked" and w["reservation"] is not None:
        out["booking"] = w["reservation"]["token"]
    elif w["status"] == "waiting" and r["accepting"] is not False:
        out["time"] = _open_time(B.Ctx(r), w, now)
        if out["time"]:
            sp = B.special_at(B.special_menus(r), w["date"], B.parse_hm(out["time"]))
            out["special"] = B.special_view(sp) if sp is not None else None
    return out


@anvil.server.callable
def get_offer(token):
    """The page behind an offer's link: which table is free now, if any. The token is the only key."""
    w = _by_token(token)
    from . import Public as P
    return P.fail("notfound") if w is None else _offer_view(w)


@anvil.server.callable
def take_offer(token, at):
    """ "Take this table": book it for the person on the list, if it is still free at the time they saw."""
    from . import Public as P
    w = _by_token(token)
    if w is None:
        return P.fail("notfound")
    r = w["restaurant"]
    if C.rate_limited("offer", 20, 3600):
        return P.fail("busy")
    if w["status"] == "booked" and w["reservation"] is not None:  # a second tap
        return {"ok": True, "token": w["reservation"]["token"]}
    if w["status"] != "waiting":
        return P.fail("notfound")
    if r["accepting"] is False:
        return P.fail("closed")
    try:
        t = B.parse_hm(at)
    except ValueError:
        return P.fail("pick")
    if not int(w["from_min"] or 0) <= t < int(w["to_min"] if w["to_min"] is not None else 1440):
        return P.fail("pick")
    now = B.now_utc()
    pp = {"pp_consent": True, "pp_consent_text": w["pp_consent_text"], "pp_consent_at": w["created"] or now, "pp_news": False}
    res, err = P._book(r, w["date"], t, int(w["party"] or 2), {"name": w["name"], "email": w["email"] or "", "phone": w["phone"] or "", "notes": w["notes"] or ""},
                       w["consent_text"] or "", w["language"] or "en", pp)
    if err or res is None:
        return P.fail(err or "taken")
    B.add_history(res, "guest", "Took a free table from the waitlist.")
    special = B.special_at(B.special_menus(r), w["date"], t)
    if special is not None:  # the page shows the menu next to the button
        B.add_history(res, "guest", "Agreed to the special menu: %s." % (special["title"] or ""))
    mark_booked(r, w.get_id(), res.get_id())
    P._notify_new(res)
    return {"ok": True, "token": res["token"]}


@anvil.server.callable
def leave_waitlist(token):
    """ "No thanks, take me off the list"."""
    w = _by_token(token)
    if w is not None and w["status"] == "waiting":
        w.update(status="removed", updated=B.now_utc())
    return {"ok": True}


def day_view(r, ctx, d, now=None):
    """The waiting entries for date d (first come, first served), or None while the table doesn't exist."""
    T = _table()
    if T is None:
        return None
    now = now or B.local_now(r)
    rows = sorted([w for w in T.search(restaurant=r, date=d) if w["status"] == "waiting"], key=B._created_key)
    told = _offers() if rows and B.rule(r, "wait_auto") else {}
    return [dict(view(r, ctx, w, now), offered=(told.get(w.get_id()) or [None, ""])[1]) for w in rows]


def count(r, d):
    T = _table()
    if T is None:
        return 0
    return len([w for w in T.search(restaurant=r, date=d) if w["status"] == "waiting"])


def _tidy(T, r, today):
    """Forget entries for days long gone (they hold guests' details and help nobody any more)."""
    for w in T.search(restaurant=r):
        if w["date"] is not None and w["date"] < today - timedelta(days=KEEP_DAYS):
            w.delete()


def mark_booked(r, wid, res_id):
    """The booking editor saved a booking for this entry: it leaves the list. Never breaks the booking."""
    try:
        w = _row(r, wid)
        res = app_tables.reservations.get_by_id(res_id)
        w.update(status="booked", reservation=res if res is not None and res["restaurant"] == r else None, updated=B.now_utc())
        return True
    except Exception as e:
        print("waitlist entry not marked booked:", e)
        return False


def delete_for(r):
    """When a restaurant (or the demo) is deleted."""
    T = _table()
    if T is not None:
        for w in list(T.search(restaurant=r)):
            w.delete()


# ---------------------------------------------------------------- callables
@anvil.server.callable
def join_waitlist(slug, data):
    """The guest's waitlist request from the booking form (no account, no email sent)."""
    from . import Public as P
    data = dict(data or {})
    r = P._find(slug)
    if r is None:
        return {"ok": False, "error": "Restaurant not found."}
    T = _table()
    if T is None:
        return {"ok": False, "error": "The waitlist isn't open yet. Please call the restaurant."}
    if r["accepting"] is False:
        return P.fail("closed")
    if data.get("website"):  # the honeypot
        return {"ok": False, "error": "Something went wrong. Please try again."}
    if C.rate_limited("waitlist", 6, 3600):
        return P.fail("busy")
    try:
        d = B.parse_date(data.get("date"))
    except ValueError:
        return P.fail("pick")
    party = P._party(data, r)
    if party is None:
        return P.fail("party")
    ctx = B.Ctx(r)
    earliest, last = B.booking_window(ctx)
    if d < earliest.date() or d > last:
        return P.fail("pick")
    if not B.day_hours(ctx, d)[0]:
        return {"ok": False, "error": "The restaurant is closed on that day.", "code": "closedday"}
    win = str(data.get("window") or "any")
    win = win if win in WINDOWS else "any"
    a, b = WINDOWS[win]
    if not [t for t in B.start_times(ctx, d) if a <= t < b]:
        return {"ok": False, "code": {"lunch": "nolunch", "dinner": "nodinner"}.get(win, "closedday"),
                "error": {"lunch": "There's no lunch service that day.",
                          "dinner": "There's no dinner service that day."}.get(win, "The restaurant is closed on that day.")}
    guest, err = P._clean_guest(data, r, need_consent=False)
    if err or guest is None:
        return P.fail(err or "name")
    lang = B.pick_language(r, data.get("language"))
    if not data.get("pp_consent"):  # the same "By booking, you accept..." line as the booking form (GuestNews)
        return {"ok": False, "error": GuestNews.t(lang)["need"]}
    now = B.now_utc()
    fields = {"party": party, "from_min": a, "to_min": b, "name": guest["name"], "email": guest["email"], "phone": guest["phone"],
              "notes": guest["notes"], "language": lang, "consent_text": B.public_restaurant(r, lang)["privacy_text"],
              "pp_consent_text": GuestNews.consent_text(lang, r["name"]), "updated": now}
    rows = list(T.search(restaurant=r, date=d))
    waiting = [w for w in rows if w["status"] == "waiting"]
    same = [w for w in waiting if (w["email"] or "").lower() == guest["email"].lower()]
    if same:  # one entry per email and day: joining again updates it
        same[0].update(**fields)
    else:
        if len(waiting) >= MAX_PER_DAY:
            return {"ok": False, "error": "The waitlist for that day is full. Please call us."}
        T.add_row(restaurant=r, token=B.new_token(), date=d, status="waiting", reservation=None, created=now, **fields)
    try:
        _tidy(T, r, B.local_now(r).date())
    except Exception as e:
        print("waitlist tidy failed:", e)
    return {"ok": True, "again": bool(same), "date": d.isoformat(), "party": party, "window": win}


@anvil.server.callable(require_user=True)
def get_waitlist(rid, day=None):
    from .Portal import _rest
    r = _rest(rid)
    now = B.local_now(r)
    try:
        d = B.parse_date(day) if day else now.date()
    except ValueError:
        d = now.date()
    entries = day_view(r, B.Ctx(r), d, now)
    return {"ok": True, "date": d.isoformat(), "on": entries is not None, "entries": entries or []}


@anvil.server.callable(require_user=True)
def remove_waitlist(rid, wid):
    """Take someone off the list (they found another evening, or said no). Returns the day's new data."""
    from .Portal import _rest, get_day
    r = _rest(rid)
    w = _row(r, wid)
    w.update(status="removed", updated=B.now_utc())
    return {"ok": True, "day": get_day(rid, B.iso(w["date"]))}
