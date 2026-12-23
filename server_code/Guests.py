# Guests — Server Module. A restaurant's guest book: everyone who has booked, matched across visits by email (or phone,
# or name when neither is given), with visits, no-shows, cancellations, the last and next visit, and the team's own
# notes and tags (the guests table). Built from reservations on the fly, so it is right from day one.
# Staff can read it (they greet regulars by name); managers and owners can also edit notes and tags.
import csv
import io
import re

import anvil
import anvil.server
import anvil.tables.query as q
from anvil.tables import app_tables

from . import Booking as B
from . import Portal as P

TAGS = ("Regular", "VIP", "Allergy", "Birthday", "Press", "Family", "Business", "Difficult")


def key_of(email, phone, name):
    """The same person across bookings: their email, else their phone digits, else their name."""
    e = str(email or "").strip().lower()
    if e:
        return "e:" + e
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) >= 6:
        return "p:" + digits[-9:]
    n = re.sub(r"\s+", " ", str(name or "").strip().lower())
    return "n:" + n if n else ""


def _row_key(x):
    return key_of(x["email"], x["phone"], x["name"])


def index(r, today=None):
    """{key: stats} for every guest of restaurant r."""
    today = today or B.local_now(r).date()
    out: dict = {}
    cols = q.fetch_only("email", "phone", "name", "status", "date", "party")  # not the history: this reads every booking
    for x in app_tables.reservations.search(cols, restaurant=r):
        if not x["email"] and not x["phone"] and (x["name"] or "").strip().lower() == "walk-in":
            continue  # anonymous walk-ins are not one "guest" (they would all become a Regular with hundreds of visits)
        k = _row_key(x)
        if not k or x["name"] == "Erased guest":  # Auto.ERASED: no longer a person, only a number in Insights
            continue
        g: dict = out.get(k) or {}
        if not g:
            g = out[k] = {"key": k, "name": x["name"] or "", "email": x["email"] or "", "phone": x["phone"] or "", "visits": 0,
                          "no_shows": 0, "cancelled": 0, "bookings": 0, "covers": 0, "last": None, "next": None, "first": None}
        st, d = x["status"], x["date"]
        g["bookings"] += 1
        if x["name"]:
            g["name"] = x["name"]  # the newest spelling wins (rows aren't ordered, close enough)
        g["email"] = g["email"] or (x["email"] or "")
        g["phone"] = g["phone"] or (x["phone"] or "")
        came = st in B.VISITED or (st == "confirmed" and d is not None and d < today)
        if came:
            g["visits"] += 1
            g["covers"] += int(x["party"] or 0)
            if g["last"] is None or d > g["last"]:
                g["last"] = d
            if g["first"] is None or d < g["first"]:
                g["first"] = d
        elif st == "no_show":
            g["no_shows"] += 1
        elif st in ("cancelled", "declined"):
            g["cancelled"] += 1
        if st in ("pending", "confirmed") and d is not None and d >= today and (g["next"] is None or d < g["next"]):
            g["next"] = d
    for row in app_tables.guests.search(restaurant=r):
        found = out.get(row["key"])
        if found is not None:
            g = found
            g.update(note=row["note"] or "", tags=list(row["tags"] or []), vip=bool(row["vip"]))
    for g in out.values():
        g.setdefault("note", "")
        g.setdefault("tags", [])
        g.setdefault("vip", False)
        g["regular"] = g["visits"] >= 3
        for f in ("last", "next", "first"):
            g[f] = B.iso(g[f]) if g[f] else None
    return out


MONTHS3 = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def no_shows_of(r, email, phone, name):
    """(how many times, last date) this guest didn't come to an earlier booking at restaurant r. Only rows marked
    no_show are read; the guest is the same person as in the guest book (key_of), or has the same phone number."""
    key = key_of(email, phone, name)
    digits = re.sub(r"\D", "", str(phone or ""))
    if not key:
        return 0, None
    hits = []
    for x in app_tables.reservations.search(restaurant=r, status="no_show"):
        theirs = re.sub(r"\D", "", str(x["phone"] or ""))
        if _row_key(x) == key or (len(digits) >= 6 and len(theirs) >= 6 and theirs[-9:] == digits[-9:]):
            hits.append(x["date"])
    dates = [d for d in hits if d is not None]
    return len(hits), (max(dates) if dates else None)


def no_show_reason(n, last):
    """Why an online booking waits (Settings -> Approvals -> "Guests who missed a booking before wait for me")."""
    when = (" (last %d %s)" % (last.day, MONTHS3[last.month - 1])) if last else ""
    return "Didn't come to %s%s." % ("an earlier booking" if n == 1 else "%d earlier bookings" % n, when)


def badge(g):
    """The small view the day timeline and the booking editor show next to a name."""
    if not g:
        return None
    return {"key": g["key"], "visits": g["visits"], "no_shows": g["no_shows"], "vip": g["vip"], "regular": g["regular"],
            "tags": g["tags"], "note": g["note"]}


@anvil.server.callable(require_user=True)
def get_guests(rid, query=None, sort="recent"):
    r = P._rest(rid)
    q = str(query or "").strip().lower()
    rows = list(index(r).values())
    if q:
        rows = [g for g in rows if q in (g["name"] + " " + g["email"] + " " + g["phone"] + " " + " ".join(g["tags"]) + " " + g["note"]).lower()]
    if sort == "visits":
        rows.sort(key=lambda g: (-g["visits"], g["name"].lower()))
    elif sort == "name":
        rows.sort(key=lambda g: g["name"].lower())
    else:
        rows.sort(key=lambda g: (g["next"] or g["last"] or ""), reverse=True)
    total = len(rows)
    return {"nav": P._nav(r), "guests": rows[:300], "total": total, "tags": list(TAGS),
            "can_edit": P._role(r, P._user()) != "staff",
            "stats": {"regulars": len([g for g in rows if g["regular"]]), "no_show_guests": len([g for g in rows if g["no_shows"]])}}


@anvil.server.callable(require_user=True)
def get_guest(rid, key):
    r = P._rest(rid)
    g = index(r).get(str(key or ""))
    if g is None:
        return {"ok": False, "error": "That guest isn't in the guest book."}
    ctx = B.Ctx(r)
    visits = [x for x in app_tables.reservations.search(restaurant=r) if _row_key(x) == g["key"]]
    visits.sort(key=lambda x: (x["date"], int(x["start_min"] or 0)), reverse=True)
    return {"ok": True, "guest": g, "tags": list(TAGS), "can_edit": P._role(r, P._user()) != "staff",
            "history": [B.reservation_view(x, ctx, staff=True) for x in visits[:60]]}


@anvil.server.callable(require_user=True)
def save_guest(rid, key, data):
    r = P._rest(rid, "manager")
    key = str(key or "")
    if not key or key not in index(r):
        return {"ok": False, "error": "That guest isn't in the guest book."}
    data = dict(data or {})
    note = str(data.get("note") or "").strip()[:2000]
    tags = [t for t in (data.get("tags") or []) if t in TAGS]
    vip = bool(data.get("vip")) or "VIP" in tags
    row = app_tables.guests.get(restaurant=r, key=key)
    if row is None:
        app_tables.guests.add_row(restaurant=r, key=key, note=note, tags=tags, vip=vip, updated=B.now_utc())
    else:
        row.update(note=note, tags=tags, vip=vip, updated=B.now_utc())
    return get_guest(rid, key)


@anvil.server.callable(require_user=True)
def erase_guest(rid, key):
    """A guest asked to be forgotten (GDPR art. 17, Quebec's Law 25): their name, contact details and notes go from every
    booking, from the guest book and from the waitlist. The bookings stay as numbers. Not while a visit is still to come."""
    r = P._rest(rid, "manager")
    from . import Auto
    key = str(key or "")
    rows = [x for x in app_tables.reservations.search(restaurant=r) if key and x["name"] != Auto.ERASED and _row_key(x) == key]
    if not rows:
        return {"ok": False, "error": "That guest isn't in the guest book."}
    today = B.local_now(r).date()
    if any(x["status"] in B.ACTIVE and x["date"] is not None and x["date"] >= today for x in rows):
        return {"ok": False, "error": "This guest has a booking still to come. Cancel it first, then erase their details."}
    email = key[2:] if key.startswith("e:") else ""
    from . import Waitlist
    waiting = Waitlist._table()
    if waiting is not None and email:
        for w in waiting.search(restaurant=r):
            if (w["email"] or "").strip().lower() == email:
                w.delete()
    Auto.erase_guest_rows(r, key, rows)
    return {"ok": True, "bookings": len(rows)}


def _cell(v):
    """Guests type these: a cell that starts like a formula must stay text in Excel. Phone numbers keep their +."""
    v = str(v if v is not None else "")
    if v[:1] in ("=", "+", "-", "@", "\t", "\r") and not re.match(r"^\+?[\d\s().\-]+$", v):
        return "'" + v
    return v


@anvil.server.callable(require_user=True)
def export_data(rid, what):
    """The restaurant's own data as a CSV file: "guests" (the guest book) or "bookings" (every reservation)."""
    r = P._rest(rid, "manager")
    out = io.StringIO()
    w = csv.writer(out)
    if what == "guests":
        w.writerow(["Name", "Email", "Phone", "Visits", "Guests brought", "No-shows", "Cancelled", "First visit", "Last visit", "Next visit",
                    "VIP", "Tags", "Team notes"])
        for g in sorted(index(r).values(), key=lambda g: g["name"].lower()):
            w.writerow([_cell(x) for x in (g["name"], g["email"], g["phone"], g["visits"], g["covers"], g["no_shows"], g["cancelled"],
                                           g["first"] or "", g["last"] or "", g["next"] or "", "yes" if g["vip"] else "",
                                           ", ".join(g["tags"]), g["note"])])
    elif what == "bookings":
        names = {t.get_id(): t["name"] for t in app_tables.dining_tables.search(restaurant=r)}
        w.writerow(["Date", "Time", "Minutes", "Guests", "Name", "Email", "Phone", "Status", "Source", "Tables", "Guest's request", "Staff note", "Booked on (UTC)"])
        rows = [x for x in app_tables.reservations.search(restaurant=r) if x["date"] is not None]
        for x in sorted(rows, key=lambda x: (x["date"], int(x["start_min"] or 0))):
            w.writerow([_cell(v) for v in (x["date"].isoformat(), B.hm(int(x["start_min"] or 0)), int(x["duration"] or 0), int(x["party"] or 0),
                                           x["name"], x["email"], x["phone"], x["status"], x["source"] or "online",
                                           " + ".join(names[i] for i in (x["tables"] or []) if i in names), x["notes"], x["staff_note"],
                                           B.iso(x["created"]) or "")])
    else:
        raise ValueError("Unknown export: %r" % (what,))
    data = ("\ufeff" + out.getvalue()).encode("utf-8")  # the BOM makes Excel read accents right
    return anvil.BlobMedia("text/csv", data, name="%s-%s-%s.csv" % (r["slug"] or "restaurant", what, B.local_now(r).date().isoformat()))
