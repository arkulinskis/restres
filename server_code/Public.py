# Public — Server Module. Everything a guest can do without an account:
#   the booking form (#book/<slug>) and the reservation page (#r/<token>), plus the website embed script.
# None of these callables need a signed-in user. The token is the only key to a reservation.
import json
import re
from datetime import datetime, time, timedelta

import anvil.server
import anvil.tables as tables
import anvil.tables.query as q
from anvil.tables import app_tables

from . import Booking as B
from . import GuestNews

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _find(slug):
    """The restaurant with this booking-link slug, or None."""
    slug = str(slug or "").strip().lower()
    return app_tables.restaurants.get(slug=slug) if slug else None


def _days(ctx):
    """Every date guests can pick, each marked open or closed."""
    earliest, last = B.booking_window(ctx)
    d, out = earliest.date(), []
    soon = earliest.hour * 60 + earliest.minute
    sm = B.special_menus(ctx.r, ctx)
    while d <= last:
        iv, src = B.day_hours(ctx, d)
        is_open = bool(iv)
        if is_open and d == earliest.date():  # the first day counts only while a start time is still bookable
            is_open = any(t >= soon for t in B.start_times(ctx, d))
        day = {"date": d.isoformat(), "open": is_open}
        if sm and B.specials_on(sm, d):
            day["special"] = True  # a dot on the guest's calendar
        out.append(day)
        d += timedelta(days=1)
    return out


# What can go wrong for a guest, by code: the browser shows i18n's "err_<code>" in the guest's language, and this
# English text when it has no translation (an older page still open).
ERR = {
    "name": "Please enter your name.",
    "email": "Please enter a valid email address.",
    "phone": "Please enter a phone number we can reach you on.",
    "consent": "Please confirm that you have read how we use your details.",
    "pick": "Pick a date and a time.",
    "party": "Pick the number of guests.",
    "taken": "Sorry, that time was just taken. Please pick another time.",
    "walkin": "We're nearly full at that time, but walk-ins are welcome.",
    "closed": "Online booking is closed right now. Please call us.",
    "busy": "Too many bookings from this device. Please try again later, or call us.",
    "many": "This email address already has several bookings here. Please call us to add another.",
    "nochange": "This reservation can no longer be changed online. Please call the restaurant.",
    "nocancel": "This reservation can't be cancelled online any more.",
    "notfound": "Reservation not found.",
}


def fail(code):
    return {"ok": False, "error": ERR[code], "code": code}


def _clean_guest(data, r, need_consent=True):
    """Validate the guest's details. Returns (fields, error code)."""
    name = str(data.get("name") or "").strip()[:100]
    email = str(data.get("email") or "").strip()[:200]
    phone = str(data.get("phone") or "").strip()[:40]
    notes = str(data.get("notes") or "").strip()[:1000]
    if not name:
        return None, "name"
    if not EMAIL_RE.match(email):
        return None, "email"
    if len(re.sub(r"\D", "", phone)) < 6:
        return None, "phone"
    if need_consent and not data.get("consent"):
        return None, "consent"
    return {"name": name, "email": email, "phone": phone, "notes": notes}, None


def _party(data, r):
    try:
        p = int(data.get("party"))
    except (TypeError, ValueError):
        return None
    return p if 1 <= p <= B.setting(r, "max_party") else None


MAX_UPCOMING = 5  # bookings still to come that one email address can hold at one restaurant (staff can add more)


def _upcoming_of(r, email):
    """How many bookings still to come this email address holds here. The hourly limit is per browser session, which a
    script renews at will; this one stops a single address from filling the room (or being flooded with emails)."""
    email = email.strip().lower()
    rows = app_tables.reservations.search(q.fetch_only("email", "status"), restaurant=r,
                                          date=q.greater_than_or_equal_to(B.local_now(r).date()), status=q.any_of(*B.ACTIVE))
    return len([x for x in rows if (x["email"] or "").strip().lower() == email])


def _slot_state(ctx, d, t, party, exclude=None, dur=None):
    for s in B.guest_slots(ctx, d, party, exclude, dur):
        if s["time"] == B.hm(t):
            return s["state"]
    return None


# ---------------------------------------------------------------- the booking form
def _demo(slug):
    """The demo restaurant (DemoData) appears the first time someone opens its booking form or menu."""
    if slug == "maison-lumiere":
        from . import DemoData
        DemoData.ensure_loaded()


@anvil.server.callable
def get_booking_form(slug, lang=None):
    _demo(slug)
    r = _find(slug)
    if r is None:
        return {"ok": False, "error": "We couldn't find this restaurant. Check the link and try again."}
    ctx = B.Ctx(r)
    lang = B.pick_language(r, lang)
    from . import Waitlist
    return {"ok": True, "restaurant": B.public_restaurant(r, lang), "days": _days(ctx), "today": B.local_now(r).date().isoformat(),
            "lang": lang, "privacy": {x: B.public_restaurant(r, x)["privacy_text"] for x in B.languages(r)},
            "notes": {x: B.public_restaurant(r, x)["form_note"] for x in B.languages(r)},
            "pp": GuestNews.texts(), "waitlist": Waitlist.available()}


@anvil.server.callable
def get_slots(slug, day, party, token=None):
    r = _find(slug)
    if r is None:
        return {"ok": False, "error": "Restaurant not found."}
    try:
        d = B.parse_date(day)
    except ValueError:
        return {"ok": False, "error": "Pick a date."}
    party = _party({"party": party}, r)
    if party is None:
        return {"ok": False, "error": "Pick the number of guests."}
    ctx = B.Ctx(r)
    exclude = None
    if token:
        exclude = app_tables.reservations.get(token=str(token))
        if exclude is not None and exclude["restaurant"] != r:
            exclude = None
    iv, src = B.day_hours(ctx, d)
    slots = B.guest_slots(ctx, d, party, exclude)
    out = {"ok": True, "date": d.isoformat(), "party": party, "slots": slots,
           "hours": B.intervals_text(iv), "closed": not iv, "label": src.get("label") if src.get("kind") == "special" else "",
           "specials": [B.special_view(s) for s in B.specials_on(B.special_menus(r), d)]}
    if iv and not token and not any(s["state"] == "open" for s in slots):
        out["alt_days"] = _alt_days(ctx, d, party)  # a full day is no dead end: the nearest days with room
    return out


def _alt_days(ctx, d, party, want=3, reach=7):
    """Up to `want` days within `reach` days of d (nearest first, either side) where a table for the party is free."""
    earliest, last = B.booking_window(ctx)
    found = []
    for k in range(1, reach + 1):
        for dd in (d + timedelta(days=k), d - timedelta(days=k)):
            if len(found) >= want or dd < earliest.date() or dd > last:
                continue
            free = [s for s in B.guest_slots(ctx, dd, party) if s["state"] == "open"]
            if free:
                found.append({"date": dd.isoformat(), "times": len(free), "first": free[0]["time"]})
        if len(found) >= want:
            break
    return sorted(found, key=lambda x: x["date"])


@tables.in_transaction
def _book(r, d, t, party, guest, consent_text, lang="en", pp=None, nonce=None):
    ctx = B.Ctx(r)
    state = _slot_state(ctx, d, t, party)
    if state != "open":
        return None, "walkin" if state == "walk_in" else "taken"
    dur = B.duration_for(r, party)
    unit, plan = B.seat_party(ctx, d, t, party, dur)
    if unit is None and plan is None:
        return None, "taken"
    status, reason, pct = B.check_rules(ctx, d, t, party, dur, notes=guest["notes"])
    if B.flag(r, "review_no_shows"):  # Settings -> Approvals: "Guests who missed a booking before wait for me"
        from . import Guests
        missed, last = Guests.no_shows_of(r, guest["email"], guest["phone"], guest["name"])
        if missed:
            status, reason = "pending", (Guests.no_show_reason(missed, last) + " " + reason).strip()
    if plan is not None:  # tables have to be pushed together (maybe after moving another booking): a manager decides
        status, reason = "pending", ("No single table fits. " + plan["text"] + " " + reason).strip()
    now = B.now_utc()
    res = app_tables.reservations.add_row(
        restaurant=r, token=B.new_token(), date=d, start_min=t, duration=dur, party=party,
        name=guest["name"], email=guest["email"], phone=guest["phone"], notes=guest["notes"],
        status=status, source="online", tables=unit["ids"] if unit else plan["ids"], review_reason=reason, capacity_pct=pct,
        consent=True, consent_text=consent_text, consent_at=now, created=now, updated=now, history=[], language=lang,
        **(pp or {}))
    if plan is not None:
        B.save_plan(res, plan)
    B.add_history(res, "guest", "Booked online for %d on %s at %s%s." % (
        party, d.isoformat(), B.hm(t), "" if status == "confirmed" else " (awaiting approval)"),
        **({"nonce": str(nonce)[:40]} if nonce else {}))
    return res, None


def _sent_twice(r, guest, d, nonce):
    """The booking this same form already made (the same form sent twice: a double tap, or a retry on a slow
    connection). The form sends one random `nonce` per filled-in form; it is kept on the booking's first history line.
    A guest who really books a second table fills the form in again and gets a new nonce."""
    nonce = str(nonce or "")[:40]
    if not nonce:
        return None
    for x in app_tables.reservations.search(restaurant=r, date=d, email=guest["email"]):
        first = (x["history"] or [{}])[0]
        if isinstance(first, dict) and first.get("nonce") == nonce:
            return x
    return None


@anvil.server.callable
def book(slug, data):
    data = dict(data or {})
    r = _find(slug)
    if r is None:
        return {"ok": False, "error": "Restaurant not found."}
    if r["accepting"] is False:
        return fail("closed")
    if data.get("website"):  # the hidden honeypot field: only bots fill it in
        return {"ok": False, "error": "Something went wrong. Please try again."}
    try:
        d, t = B.parse_date(data.get("date")), B.parse_hm(data.get("time"))
    except ValueError:
        return fail("pick")
    party = _party(data, r)
    if party is None:
        return fail("party")
    guest, err = _clean_guest(data, r)
    if err or guest is None:
        return fail(err or "name")
    lang = B.pick_language(r, data.get("language"))
    if not data.get("pp_consent"):  # the guest booked under the "By booking you accept..." line (GuestNews)
        return {"ok": False, "error": GuestNews.t(lang)["need"]}
    consent_text = B.public_restaurant(r, lang)["privacy_text"]
    special = B.special_at(B.special_menus(r), d, t)
    if special is not None and not data.get("special_ok"):  # the form asks first; this is the server's own check
        return {"ok": False, "error": "special_menu", "special": B.special_view(special)}
    news = bool(data.get("pp_news"))
    pp = {"pp_consent": True, "pp_consent_text": GuestNews.consent_text(lang, r["name"]), "pp_consent_at": B.now_utc(), "pp_news": news}
    twin = _sent_twice(r, guest, d, data.get("nonce"))
    if twin is not None:  # answer with the booking that exists: no second table, no second email
        return {"ok": True, "token": twin["token"], "status": twin["status"], "reservation": B.reservation_view(twin),
                "restaurant": B.public_restaurant(r), "special": B.special_view(special) if special is not None else None}
    from . import common as C
    if C.rate_limited("book", 10, 3600):  # per browser session, like every other guest write: stops a simple loop
        return fail("busy")
    if _upcoming_of(r, guest["email"]) >= MAX_UPCOMING:
        return fail("many")
    res, err = _book(r, d, t, party, guest, consent_text, lang, pp, data.get("nonce"))
    if err or res is None:
        return fail(err or "taken")
    if special is not None:
        B.add_history(res, "guest", "Agreed to the special menu: %s." % (special["title"] or ""))
    try:
        GuestNews.on_booking(res, news)
    except Exception as e:  # the news list must never break a booking
        print("news list failed:", e)
    _notify_new(res)
    return {"ok": True, "token": res["token"], "status": res["status"], "reservation": B.reservation_view(res),
            "restaurant": B.public_restaurant(r), "special": B.special_view(special) if special is not None else None}


def _notify_new(res):
    """Hook for emails (confirmation to the guest, approval alert to staff). See the planplate skill."""
    try:
        from . import Notify
        Notify.reservation_event(res, "created", by_guest=True)
    except Exception as e:  # emails must never break a booking
        print("notify failed:", e)


# ---------------------------------------------------------------- the guest's reservation page
def _by_token(token):
    if not token or not re.match(r"^[0-9a-f]{32}$", str(token)):
        return None
    return app_tables.reservations.get(token=str(token))


def _can(res):
    """(can_change, can_cancel) for the guest: only before the visit, and only while it holds a table."""
    r = res["restaurant"]
    start = datetime.combine(res["date"], time()) + timedelta(minutes=int(res["start_min"] or 0))
    now = B.local_now(r)
    live = res["status"] in ("pending", "confirmed")  # once seated, the guest is at the table: nothing to change online
    return (live and start - now >= timedelta(minutes=B.setting(r, "lead_min")) and r["accepting"] is not False,
            live and start > now)


def _can_confirm(res):
    """May the guest tap "Yes, we're coming"? A confirmed booking that hasn't started, from 48 hours before (or as soon
    as the restaurant sent a reminder: a closed Sunday and Monday can mean reminding on Saturday for Tuesday)."""
    if res["status"] != "confirmed" or res["date"] is None:
        return False
    start = datetime.combine(res["date"], time()) + timedelta(minutes=int(res["start_min"] or 0))
    now = B.local_now(res["restaurant"])
    return start > now and (start - now <= timedelta(hours=48) or bool(B.history_flags(res)["reminded"]))


def _guest_reply(res):
    r = res["restaurant"]
    can_change, can_cancel = _can(res)
    out = {"ok": True, "reservation": B.reservation_view(res), "restaurant": B.public_restaurant(r, res["language"]),
           "can_change": can_change, "can_cancel": can_cancel, "can_confirm": _can_confirm(res),
           "guest": {"email": res["email"] or "", "phone": res["phone"] or ""},
           "news": GuestNews.subscribed(res["email"]), "pp": GuestNews.texts()}
    special = B.special_at(B.special_menus(r), res["date"], int(res["start_min"] or 0)) if res["date"] else None
    out["special"] = B.special_view(special) if special is not None else None
    if can_cancel:  # how cancelling works for this booking (Settings -> Cancellations)
        out["cancel_mode"] = "request" if B.cancel_needs_staff(res) else "cancel"
        out["late"] = B.late_cancel(res)
    if can_change:
        ctx = B.Ctx(r)
        out["days"] = _days(ctx)
    return out


@anvil.server.callable
def get_reservation(token):
    res = _by_token(token)
    if res is None:
        return {"ok": False, "error": "We couldn't find this reservation. Check that you used the full link."}
    return _guest_reply(res)


@tables.in_transaction
def _change(res, d, t, party, guest):
    r = res["restaurant"]
    ctx = B.Ctx(r)
    same_slot = res["date"] == d and int(res["start_min"]) == t and int(res["party"]) == party
    new_time = res["date"] != d or int(res["start_min"]) != t  # a reminder or a "we're coming" was for the old time
    changes = []
    for k in ("name", "phone", "notes", "email"):
        if guest[k] != (res[k] or ""):
            changes.append(k)
    if same_slot:
        if not changes:
            return None, False
        res.update(**guest)
    else:
        # the table time staff gave this booking stays, unless the party's size changes it
        dur = int(res["duration"] or 0) if int(res["party"] or 0) == party else 0
        dur = dur or B.duration_for(r, party)
        if _slot_state(ctx, d, t, party, exclude=res, dur=dur) != "open":
            return "taken", False
        # the same seating as a new booking (the time list offered it): one table, or tables pushed together
        unit, plan = B.seat_party(ctx, d, t, party, dur, exclude=res)
        if unit is None and plan is None:
            return "taken", False
        status, reason, pct = B.check_rules(ctx, d, t, party, dur, exclude=res, notes=guest["notes"])
        had_plan = B.plan_of(res) is not None
        if plan is not None:  # pushed-together tables always wait for a manager, as in _book
            status, reason = "pending", ("No single table fits. " + plan["text"] + " " + reason).strip()
        elif res["status"] == "pending":
            status = "pending"  # a change never skips an approval that is still waiting
            reason = reason or ("" if had_plan else res["review_reason"]) or "Changed by the guest while waiting for approval."
        res.update(date=d, start_min=t, duration=dur, party=party, tables=unit["ids"] if unit else plan["ids"], status=status,
                   review_reason=reason if status == "pending" else "", capacity_pct=pct, **guest)
        if plan is not None or had_plan:
            B.save_plan(res, plan)  # None clears the plan made for the old time: approving must not move anyone for it
        changes.insert(0, "moved to %s %s for %d" % (d.isoformat(), B.hm(t), party))
    res["updated"] = B.now_utc()
    B.add_history(res, "guest", "Changed: " + ", ".join(changes) + ".", kind="moved" if new_time else None)
    return None, True


@anvil.server.callable
def change_reservation(token, data):
    data = dict(data or {})
    res = _by_token(token)
    if res is None:
        return fail("notfound")
    if not _can(res)[0]:
        return fail("nochange")
    r = res["restaurant"]
    try:
        d, t = B.parse_date(data.get("date")), B.parse_hm(data.get("time"))
    except ValueError:
        return fail("pick")
    party = _party(data, r)
    if party is None:
        return fail("party")
    guest, err = _clean_guest(data, r, need_consent=False)
    if err or guest is None:
        return fail(err or "name")
    sm = B.special_menus(r)
    special = B.special_at(sm, d, t)
    old = B.special_at(sm, res["date"], int(res["start_min"] or 0)) if res["date"] else None
    moved = special is not None and (old is None or old["id"] != special["id"])
    if moved and not data.get("special_ok"):
        return {"ok": False, "error": "special_menu", "special": B.special_view(special)}
    before, day_before = res["status"], res["date"]
    err, changed = _change(res, d, t, party, guest)
    if err:
        return fail(err)
    if not changed:  # Save with nothing changed (or a second tap): no email, no history line
        return _guest_reply(res)
    if moved:
        B.add_history(res, "guest", "Agreed to the special menu: %s." % (special["title"] or ""))
    try:
        from . import Notify
        Notify.reservation_event(res, "changed", before=before, by_guest=True)
    except Exception as e:
        print("notify failed:", e)
    from . import Waitlist
    Waitlist.freed(r, day_before)
    return _guest_reply(res)


@anvil.server.callable
def cancel_reservation(token):
    res = _by_token(token)
    if res is None:
        return fail("notfound")
    if not _can(res)[1]:
        return fail("nocancel")
    late = B.late_cancel(res)
    why = B.cancel_needs_staff(res)
    if why:  # close to the visit, or a large group: the table stays booked until staff process it
        if not B.history_flags(res)["cancel_request"]:
            res["updated"] = B.now_utc()
            B.add_history(res, "guest", "Asked to cancel%s. Waiting for staff." % (" (late: inside the cancellation notice)" if late else ""),
                          kind="cancel_request", why=why)
            event = "cancel_request"
        else:
            event = None
    else:
        res.update(status="cancelled", updated=B.now_utc())
        B.add_history(res, "guest", "Cancelled by the guest%s." % (" (late: inside the cancellation notice)" if late else ""))
        event = "cancelled"
    if event:
        try:
            from . import Notify
            Notify.reservation_event(res, event, by_guest=True)
        except Exception as e:
            print("notify failed:", e)
    if event == "cancelled":
        from . import Waitlist
        Waitlist.freed(res["restaurant"], res["date"])
    return _guest_reply(res)


@anvil.server.callable
def confirm_coming(token):
    """The guest taps "Yes, we're coming" on their reservation page (usually from the restaurant's reminder). The host
    stand then shows "Coming" next to the booking (it reads the history: Booking.history_flags)."""
    from . import common as C
    if C.rate_limited("confirm_coming", 20, 3600):
        return {"ok": False, "error": "Too many tries. Please try again in a while."}
    res = _by_token(token)
    if res is None:
        return {"ok": False, "error": "Reservation not found."}
    if not _can_confirm(res):
        return {"ok": False, "error": "This reservation can't be confirmed online any more."}
    if not B.history_flags(res)["coming"]:
        res["updated"] = B.now_utc()
        B.add_history(res, "guest", "The guest confirmed they are coming.", kind="confirm")
    return _guest_reply(res)


# ---------------------------------------------------------------- website embed
# /_/api/embed.js?r=<slug> draws PlanPlate's "Reserve a table" button where the script tag stands (like a "Sign in with
# Google" button: the restaurant can't restyle it by accident, but can pick a style), and opens the booking form in a
# window over the page. Options in the address: style=ink|brass|light|outline, shape=pill|rounded, size=sm|md|lg,
# lang=en|fr|lv|ru, label=<own words>, button=none (no button: only elements with data-planplate-open open the form).
# Elements with data-planplate-open always open it too. kind=gift: the same button for gift cards ("Buy a gift card",
# opens #giftcard/<slug>; own elements use data-planplate-gift). Loading the script twice never binds an element twice.
EMBED_LABELS = {"en": "Reserve a table", "fr": "Réserver une table", "lv": "Rezervēt galdiņu", "ru": "Забронировать столик"}
GIFT_LABELS = {"en": "Buy a gift card", "fr": "Offrir une carte-cadeau", "lv": "Dāvanu karte", "ru": "Подарочная карта"}  # kind=gift: the gift card button
EMBED_CLOSE = {"en": "Close", "fr": "Fermer", "lv": "Aizvērt", "ru": "Закрыть"}
EMBED_JS = r"""(function(){
  var ORIGIN=__ORIGIN__, SLUG=__SLUG__, LABEL=__LABEL__, OPT=__OPT__, CLOSE=__CLOSE__;
  var me=document.currentScript;
  var GIFT=OPT.kind==='gift', PAGE=GIFT?'giftcard':'book', HOOK=GIFT?'[data-planplate-gift]':'[data-planplate-open]';
  var GMARK='<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="8" width="18" height="4" rx="1"/><path d="M5 12v8h14v-8M12 8v12M12 8S10.5 3.5 8 4.2C6 4.8 7 8 12 8zM12 8s1.5-4.5 4-3.8C18 4.8 17 8 12 8z"/></svg>';
  var MARK=GIFT?GMARK:'<svg viewBox="0 0 32 32" width="20" height="20" fill="none" stroke="currentColor" aria-hidden="true"><circle cx="16" cy="16" r="13" stroke-width="1.6"/><circle cx="16" cy="16" r="8.2" stroke-width="1.2"/><path d="M16 10.8v10.4" stroke-width="1.7" stroke-linecap="round"/></svg>';
  function css(){
    if(document.getElementById('pp-embed-css'))return;
    var s=document.createElement('style');s.id='pp-embed-css';
    s.textContent=[
      '.pp-reserve{box-sizing:border-box;display:inline-flex;align-items:center;gap:10px;height:48px;margin:0;padding:0 22px 0 8px;border:1px solid transparent;border-radius:999px;font:600 15px/1 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,Helvetica,Arial,sans-serif;letter-spacing:.01em;text-decoration:none;cursor:pointer;-webkit-tap-highlight-color:transparent;box-shadow:0 1px 2px rgba(20,18,15,.14),0 6px 18px -6px rgba(20,18,15,.28);transition:transform .16s cubic-bezier(.2,.8,.2,1),box-shadow .16s cubic-bezier(.2,.8,.2,1),background-color .16s,filter .16s;white-space:nowrap}',
      '.pp-reserve .pp-reserve-mark{display:inline-grid;place-items:center;flex:none;width:32px;height:32px;border-radius:999px}',
      '.pp-reserve:hover{transform:translateY(-1px);box-shadow:0 2px 4px rgba(20,18,15,.14),0 12px 26px -8px rgba(20,18,15,.34)}',
      '.pp-reserve:active{transform:translateY(0) scale(.98);box-shadow:0 1px 2px rgba(20,18,15,.18)}',
      '.pp-reserve:focus-visible{outline:3px solid #c9a56a;outline-offset:3px}',
      '.pp-reserve.pp-ink{background:#1d1b18;color:#faf8f4}.pp-reserve.pp-ink .pp-reserve-mark{background:#faf8f4;color:#826638}',
      '.pp-reserve.pp-brass{background:#826638;color:#fff}.pp-reserve.pp-brass .pp-reserve-mark{background:rgba(255,255,255,.16);color:#fff}',
      '.pp-reserve.pp-light{background:#fff;color:#1d1b18;border-color:#dcd5c9}.pp-reserve.pp-light .pp-reserve-mark{background:#f3eee6;color:#826638}',
      '.pp-reserve.pp-outline{background:transparent;color:inherit;border:1.5px solid currentColor;box-shadow:none}.pp-reserve.pp-outline .pp-reserve-mark{border:1.2px solid currentColor}',
      '.pp-reserve.pp-outline:hover{box-shadow:none;filter:brightness(1.08)}',
      '.pp-reserve.pp-rounded{border-radius:12px}.pp-reserve.pp-rounded .pp-reserve-mark{border-radius:8px}',
      '.pp-reserve.pp-sm{height:40px;font-size:14px;padding-right:18px;padding-left:6px}.pp-reserve.pp-sm .pp-reserve-mark{width:28px;height:28px}',
      '.pp-reserve.pp-lg{height:56px;font-size:16.5px;padding-right:26px;padding-left:10px;gap:12px}.pp-reserve.pp-lg .pp-reserve-mark{width:38px;height:38px}',
      '.pp-modal{position:fixed;inset:0;z-index:2147483000;display:flex;align-items:center;justify-content:center;padding:16px;background:rgba(20,18,15,.55);-webkit-backdrop-filter:blur(3px);backdrop-filter:blur(3px);animation:pp-fade .2s cubic-bezier(.2,.8,.2,1)}',
      '.pp-modal-box{position:relative;width:min(560px,100%);height:min(860px,100%);background:#faf8f4;border-radius:18px;overflow:hidden;box-shadow:0 30px 80px -20px rgba(0,0,0,.5);animation:pp-rise .26s cubic-bezier(.2,.8,.2,1)}',
      '.pp-modal iframe{position:absolute;inset:0;width:100%;height:100%;border:0;background:transparent}',
      '.pp-modal-x{position:absolute;top:12px;right:12px;z-index:2;display:grid;place-items:center;width:36px;height:36px;margin:0;padding:0;border:1px solid rgba(29,27,24,.12);border-radius:999px;background:rgba(250,248,244,.92);color:#1d1b18;cursor:pointer;transition:background-color .16s,transform .16s}',
      '.pp-modal-x:hover{background:#fff;transform:scale(1.05)}.pp-modal-x:focus-visible{outline:3px solid #c9a56a;outline-offset:2px}',
      '.pp-modal-wait{position:absolute;inset:0;display:grid;place-items:center;color:#826638}.pp-modal-wait svg{width:38px;height:38px;animation:pp-spin 1.1s linear infinite}',
      '@keyframes pp-fade{from{opacity:0}}@keyframes pp-rise{from{opacity:0;transform:translateY(14px) scale(.985)}}@keyframes pp-spin{to{transform:rotate(360deg)}}',
      '@media (max-width:560px){.pp-modal{padding:0}.pp-modal-box{width:100%;height:100%;border-radius:0}}',
      '@media (prefers-reduced-motion:reduce){.pp-reserve,.pp-modal,.pp-modal-box,.pp-modal-x{animation:none;transition:none}.pp-modal-wait svg{animation-duration:3s}}'
    ].join('');
    (document.head||document.documentElement).appendChild(s);
  }
  function open(ev){
    css();
    var opener=document.activeElement;
    var o=document.createElement('div');o.className='pp-modal';
    o.setAttribute('role','dialog');o.setAttribute('aria-modal','true');o.setAttribute('aria-label',LABEL);
    var box=document.createElement('div');box.className='pp-modal-box';
    var wait=document.createElement('div');wait.className='pp-modal-wait';wait.innerHTML=MARK;
    var x=document.createElement('button');x.type='button';x.className='pp-modal-x';x.setAttribute('aria-label',CLOSE);
    x.innerHTML='<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 3.5l9 9M12.5 3.5l-9 9" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>';
    var f=document.createElement('iframe');
    f.src=ORIGIN+'/#'+PAGE+'/'+encodeURIComponent(SLUG)+(OPT.lang?'/'+OPT.lang:'');f.title=LABEL;f.setAttribute('allow','clipboard-write');
    f.addEventListener('load',function(){wait.style.display='none';});
    var lock=document.documentElement.style.overflow;
    function close(){o.remove();document.removeEventListener('keydown',esc);window.removeEventListener('message',msg);document.documentElement.style.overflow=lock;if(opener&&opener.focus)opener.focus();}
    function esc(e){if(e.key==='Escape')close();}
    function msg(e){if(e.origin===ORIGIN&&e.source===f.contentWindow&&(e.data==='close_div'||(e.data&&e.data.planplate==='close')))close();}
    x.onclick=close;o.onclick=function(e){if(e.target===o)close();};
    document.addEventListener('keydown',esc);window.addEventListener('message',msg);
    box.appendChild(wait);box.appendChild(f);box.appendChild(x);o.appendChild(box);document.body.appendChild(o);
    document.documentElement.style.overflow='hidden';
    x.focus();
  }
  function bind(root){
    (root||document).querySelectorAll(HOOK).forEach(function(h){
      if(h.__ppBound)return;h.__ppBound=true;
      h.addEventListener('click',function(e){e.preventDefault();open();});
    });
  }
  var hooks=document.querySelectorAll(HOOK).length;
  var wantButton=OPT.button==='none'?false:(OPT.button==='show'||!hooks);
  if(wantButton&&me&&me.parentNode){
    css();
    var b=document.createElement('button');b.type='button';
    b.className='pp-reserve pp-'+(OPT.style||'ink')+(OPT.shape==='rounded'?' pp-rounded':'')+(OPT.size&&OPT.size!=='md'?' pp-'+OPT.size:'');
    b.innerHTML='<span class="pp-reserve-mark">'+MARK+'</span><span class="pp-reserve-text"></span>';
    b.lastChild.textContent=LABEL;
    b.onclick=open;me.parentNode.insertBefore(b,me);
  }
  bind();
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',function(){bind();});
  window.PlanPlate=window.PlanPlate||{};window.PlanPlate[GIFT?'gift':'open']=open;
})();
"""


@anvil.server.http_endpoint("/embed.js")
def embed_js(r=None, label=None, style=None, shape=None, size=None, lang=None, button=None, kind=None, **kw):
    slug = str(r or "").strip().lower()
    lang = lang if lang in B.LANGS else ""
    rest = _find(slug)
    if not lang and rest is not None:
        lang = B.language(rest)
    opt = {"style": style if style in ("ink", "brass", "light", "outline") else "ink",
           "shape": "rounded" if shape == "rounded" else "pill", "size": size if size in ("sm", "md", "lg") else "md",
           "lang": lang if lang and (rest is None or lang in B.languages(rest)) else "",
           "button": button if button in ("none", "show") else "", "kind": "gift" if kind == "gift" else "book"}
    labels = GIFT_LABELS if kind == "gift" else EMBED_LABELS
    text = str(label or "").strip()[:40] or labels.get(lang or "en", labels["en"])
    body = (EMBED_JS.replace("__ORIGIN__", json.dumps(anvil.server.get_app_origin())).replace("__SLUG__", json.dumps(slug))
            .replace("__LABEL__", json.dumps(text)).replace("__OPT__", json.dumps(opt))
            .replace("__CLOSE__", json.dumps(EMBED_CLOSE.get(lang or "en", "Close"))))
    return anvil.server.HttpResponse(200, body, headers={"Content-Type": "application/javascript; charset=utf-8",
                                                         "Cache-Control": "max-age=300"})
