# Auto — Server Module. What PlanPlate does by itself, once an hour (scheduled task planplate_hourly in anvil.yaml):
#   1. Reminders: a confirmed guest gets one email (and a text, when the restaurant texts its guests: Sms.py) some hours before the visit (Settings -> Emails, rule
#      `remind_h`; 0 = off) with "Yes, we're coming" and the cancel link. It leaves between 9:00 and 20:00 on the
#      restaurant's clock, once per booking (history line kind "remind", channel "auto"; moving the booking resets it).
#      A failed email is written on the booking (kind "remind_failed") and not tried again.
#   2. Erasing old guest details: the standard privacy notice promises guests that their details go 12 months after
#      the visit. Every guest whose LAST booking is older than the restaurant's `keep_months` loses name, email, phone
#      and notes; the booking stays as a number (date, party, status), so Insights still adds up.
#      It cannot be undone, so an admin switches it on once (Admin -> Emails & storage), after seeing the counts.
import datetime as dt

import anvil.server
import anvil.tables as tables
import anvil.tables.query as q
from anvil.tables import app_tables

from . import Booking as B
from . import common as C

SEND_FROM, SEND_TO = 9, 20   # reminders leave between these hours, on the restaurant's clock
MIN_NOTICE_H = 2             # nobody gets a reminder for a table in the next two hours
ERASE_BATCH = 400            # bookings erased in one hourly run (the rest follow in the next ones)
ERASED = "Erased guest"      # the name an erased booking shows (Guests.index leaves these out)
KEY = "erasing"              # app_settings: {"on": bool, "last": iso, "rows": n}


# ---------------------------------------------------------------- reminder emails
def _due(r, now):
    """Confirmed bookings of r whose reminder should go out now (now = the restaurant's clock)."""
    hours = B.rule(r, "remind_h")
    if not hours or not (SEND_FROM <= now.hour < SEND_TO):
        return []
    until = now + dt.timedelta(hours=hours)
    offset = now - B.now_utc().replace(tzinfo=None)  # `created` is stored in UTC
    out = []
    from . import Notify, Sms
    for x in app_tables.reservations.search(restaurant=r, status="confirmed",
                                            date=q.between(now.date(), until.date(), max_inclusive=True)):
        start = dt.datetime.combine(x["date"], dt.time()) + dt.timedelta(minutes=int(x["start_min"] or 0))
        if not (Notify.can_email(x) or Sms.wants(x)) or not (now + dt.timedelta(hours=MIN_NOTICE_H) <= start <= until):
            continue
        made = x["created"]
        if made is not None and (now - (made.replace(tzinfo=None) + offset)) < dt.timedelta(hours=6):
            continue  # booked a moment ago: the confirmation is reminder enough
        flags = B.history_flags(x)
        if flags["reminded"] or flags["coming"] or flags["cancel_request"] or flags["remind_failed"]:
            continue
        out.append(x)
    return out


def send_reminders():
    from . import Notify, Sms
    sent = failed = 0
    for r in app_tables.restaurants.search():
        if r["owner"] is not None and r["owner"]["is_demo"]:
            continue  # the demo's guests are made up
        for x in _due(r, B.local_now(r)):
            ways = ["text message"] if Sms.text_guest(x, "reminder") else []
            if Notify.can_email(x):
                try:
                    Notify.reminder(x)
                    ways.insert(0, "email")
                except Exception as e:
                    print("reminder failed:", e)
                    if ways:
                        B.add_history(x, "PlanPlate", "The reminder email could not be sent.")
            if not ways:
                failed += 1
                B.add_history(x, "PlanPlate", "The reminder could not be sent.", kind="remind_failed")
                continue
            sent += 1
            B.add_history(x, "PlanPlate", "Reminder sent by %s." % " and ".join(ways), kind="remind", channel="auto")
    return sent, failed


# ---------------------------------------------------------------- erasing guests' details
def _state():
    v = C.get_setting(KEY)
    return dict(v) if isinstance(v, dict) else {}


def erasing_on():
    return bool(_state().get("on"))


@tables.in_transaction
def erase(rows):
    """Take the person out of these bookings. The private link stops working too (a new token)."""
    for x in rows:
        x.update(name=ERASED, email="", phone="", notes="", staff_note="", review_reason="", token=B.new_token(),
                 history=[{"at": B.iso(B.now_utc()), "by": "PlanPlate", "what": "The guest's details were erased."}],
                 updated=B.now_utc())


def old_guests(r):
    """{guest key: their bookings} for the guests whose last booking is older than r keeps details."""
    from . import Guests
    today = B.local_now(r).date()
    cutoff = today - dt.timedelta(days=int(round(B.rule(r, "keep_months") * 30.44)))
    by: dict = {}
    for x in app_tables.reservations.search(restaurant=r):
        if x["name"] == ERASED or x["date"] is None:
            continue
        key = Guests.key_of(x["email"], x["phone"], x["name"])
        if key and key != "n:walk-in":
            by.setdefault(key, []).append(x)
    return {k: rows for k, rows in by.items() if max(x["date"] for x in rows) < cutoff}


def erase_guest_rows(r, key, rows):
    erase(rows)
    for g in app_tables.guests.search(restaurant=r, key=key):
        g.delete()


def erase_old(limit=ERASE_BATCH):
    done = 0
    for r in app_tables.restaurants.search():
        if r["owner"] is not None and r["owner"]["is_demo"]:
            continue
        for key, rows in old_guests(r).items():
            if done >= limit:
                return done
            erase_guest_rows(r, key, rows)
            done += len(rows)
    return done


@anvil.server.callable(require_user=True)
def admin_erasing(on=None):
    """Admin: what erasing old guest details would do (bookings per restaurant), and its switch (on = True/False)."""
    C.require_admin()
    st = _state()
    if on is not None:
        st["on"] = bool(on)
        C.set_setting(KEY, st)
    due = []
    for r in app_tables.restaurants.search():
        if r["owner"] is not None and r["owner"]["is_demo"]:
            continue
        old = old_guests(r)
        if old:
            due.append({"restaurant": r["name"] or "", "guests": len(old), "bookings": sum(len(v) for v in old.values()),
                        "months": B.rule(r, "keep_months")})
    return {"ok": True, "on": bool(st.get("on")), "due": due, "last": st.get("last") or "", "rows": int(st.get("rows") or 0)}


# ---------------------------------------------------------------- every hour
@anvil.server.background_task
def planplate_hourly():
    sent, failed = send_reminders()
    if sent or failed:
        print("reminders: %d sent, %d failed" % (sent, failed))
    from . import Waitlist
    try:
        Waitlist.offer_all()  # a table that freed up at night, or because the opening hours changed
    except Exception as e:  # must not stop the clean-up below
        print("waitlist offers failed:", repr(e))
    if erasing_on():
        n = erase_old()
        st = _state()
        st.update(last=B.iso(B.now_utc()), rows=int(st.get("rows") or 0) + n)
        C.set_setting(KEY, st)
