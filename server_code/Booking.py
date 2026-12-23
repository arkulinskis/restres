# Booking — Server Module. The rules engine shared by Portal (managers) and Public (guests):
#   opening hours  → which times a restaurant is open on a date
#   table layout   → which tables are joined into one bookable unit at a given hour
#   availability   → which unit a party gets, and how full the restaurant is
#   decision       → confirmed straight away, or pending until a manager approves
#
# Times are local to the restaurant: a reservation stores its date plus start_min (minutes after midnight)
# and duration (minutes). Nothing here deals in UTC except "now", which is converted with the restaurant's timezone.
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone

import anvil.server
import anvil.tables as tables
from anvil.tables import app_tables

ACTIVE = ("pending", "confirmed", "seated")          # statuses that hold a table
STATUSES = ("pending", "confirmed", "declined", "cancelled", "seated", "done", "no_show")
VISITED = ("seated", "done")                          # the guest came (plus confirmed bookings in the past)
SOURCES = ("online", "phone", "walk_in", "staff")
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
SHAPES = ("square", "round", "long")

# Restaurant settings with their defaults and allowed ranges.
SETTINGS = {
    "duration_min": (120, 15, 600),      # how long a reservation blocks its table
    "slot_min": (15, 5, 120),            # spacing of the times offered on the form
    "last_booking_min": (60, 0, 600),    # last start time is this long before closing
    "lead_min": (60, 0, 10080),          # minimum notice for online bookings
    "window_days": (60, 1, 730),         # how far ahead guests can book
    "max_party": (8, 1, 100),            # largest party the online form offers
    "auto_threshold": (80, 0, 100),      # auto-confirm while the restaurant is less full than this (%)
    "max_auto_party": (8, 1, 100),       # bigger parties always need approval
}
OVER_CAPACITY = ("review", "walk_in")    # past the threshold: ask the manager, or stop online booking
LANGS = ("en", "fr", "lv", "ru")        # languages of the guest pages and emails

DEFAULT_PRIVACY = (
    "We use your name, email address and phone number only to manage this reservation: to confirm it, "
    "to contact you about it, and to hold your table. We do not sell your details or use them for marketing. "
    "We keep them for up to 12 months after your visit and then delete them. You can ask us to see, change "
    "or delete your details at any time."
)
DEFAULT_PRIVACY_BY_LANG = {
    "en": DEFAULT_PRIVACY,
    "fr": ("Nous utilisons votre nom, votre adresse e-mail et votre numéro de téléphone uniquement pour gérer cette réservation : "
           "la confirmer, vous contacter à son sujet et vous garder votre table. Nous ne vendons pas vos données et ne les utilisons pas "
           "à des fins commerciales. Nous les conservons au maximum 12 mois après votre visite, puis nous les supprimons. Vous pouvez à "
           "tout moment nous demander de consulter, modifier ou supprimer vos données."),
    "lv": ("Jūsu vārdu, e-pasta adresi un tālruņa numuru mēs izmantojam tikai šīs rezervācijas pārvaldībai: lai to apstiprinātu, "
           "sazinātos ar jums par to un paturētu jums galdiņu. Mēs nepārdodam jūsu datus un neizmantojam tos mārketingam. Mēs tos "
           "glabājam ne ilgāk kā 12 mēnešus pēc jūsu apmeklējuma un pēc tam dzēšam. Jūs jebkurā laikā varat lūgt mums parādīt, "
           "labot vai dzēst jūsu datus."),
    "ru": ("Ваше имя, адрес электронной почты и номер телефона мы используем только для управления этой бронью: чтобы подтвердить её, "
           "связаться с вами по её поводу и сохранить за вами столик. Мы не продаём ваши данные и не используем их в маркетинговых целях. "
           "Мы храним их не более 12 месяцев после вашего визита, а затем удаляем. Вы можете в любое время попросить нас показать, "
           "изменить или удалить ваши данные."),
}


# ---------------------------------------------------------------- small helpers
def iso(value):
    return value.isoformat() if value else None


def now_utc():
    return datetime.now(timezone.utc)


def hm(minutes):
    """640 → "10:40". 1440 → "24:00"."""
    minutes = int(minutes)
    return "%02d:%02d" % (minutes // 60, minutes % 60)


def parse_hm(text, closing=False):
    """ "18:30" → 1110. As a closing time, "00:00" means midnight at the end of the day (1440)."""
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", str(text or ""))
    if not m:
        raise ValueError("Not a time: %r" % (text,))
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 24 or mi > 59 or (h == 24 and mi):
        raise ValueError("Not a time: %r" % (text,))
    value = h * 60 + mi
    return 1440 if closing and value == 0 else value


def parse_date(value):
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        raise ValueError("Not a date: %r" % (value,))


def clean_intervals(raw):
    """[["12:00","15:00"], ["18:00","22:00"]] → sorted, validated, non-overlapping minute pairs."""
    out = []
    for pair in raw or []:
        try:
            o, c = parse_hm(pair[0]), parse_hm(pair[1], closing=True)
        except (ValueError, IndexError, TypeError):
            continue
        if c > o:
            out.append([o, c])
    out.sort()
    merged = []
    for o, c in out:
        if merged and o <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], c)
        else:
            merged.append([o, c])
    return merged


def intervals_text(intervals):
    """[[720, 900], [1080, 1320]] → [["12:00","15:00"], ["18:00","22:00"]] (JSON-friendly, for storage and the UI)."""
    return [[hm(o), hm(c)] for o, c in intervals]


def setting(r, name):
    v = r[name]
    return SETTINGS[name][0] if v is None else int(v)


def flag(r, name):
    """A yes/no setting kept in its own column. False while the column doesn't exist yet (new columns reach the live
    database only when the owner accepts Anvil's schema change, and bookings must keep working until then)."""
    try:
        return bool(r[name])
    except Exception:
        return False


def col(row, name):
    """A column that may not exist yet in the live database: None until the owner accepts Anvil's schema change."""
    try:
        return row[name]
    except Exception:
        return None


# Settings kept together in restaurants.rules (one simpleObject column, 2026-12-09): (default, lowest, highest).
RULES = {
    "auto_seats": (None, 0, 2000),        # auto-confirm until this many seats are taken at a time (None: old auto_threshold %)
    "cancel_notice_h": (24, 0, 336),      # guests are asked to cancel at least this many hours ahead (0 = no notice)
    "cancel_review_h": (48, 0, 336),      # a guest's cancellation this close to the visit waits for staff to process it
    "cancel_review_party": (8, 0, 100),   # cancellations of parties this big always wait for staff (0 = off)
    "dur_small": (0, 0, 600),             # table time for parties of 1-2 (0 = the usual duration_min), 2026-12-23
    "dur_large": (0, 0, 600),             # table time for parties of 6 or more (0 = the usual duration_min)
    "pace_guests": (0, 0, 500),           # kitchen pacing: most guests booked online to arrive in one time slot (0 = off)
    "remind_h": (0, 0, 168),              # email guests a reminder this many hours before the visit (0 = off; Auto.py)
    "sms": (0, 0, 2),                     # text guests: 0 = no, 1 = only those we can't email, 2 = everyone (Sms.py)
    "wait_auto": (0, 0, 1),               # a freed table is offered to the waitlist by itself (Waitlist.offer_day)
    "alert_all": (0, 0, 1),               # email the restaurant about every online booking, change and cancellation
    "keep_months": (12, 1, 120),          # guests' details are erased this long after their last visit (Auto.py)
}


def rules(r):
    v = col(r, "rules")
    return dict(v) if isinstance(v, dict) else {}


def rule(r, name):
    default, lo, hi = RULES[name]
    v = rules(r).get(name)
    if v is None or v == "":
        return default
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


def duration_for(r, party):
    """How long a new booking for this party holds its table: couples and big tables can have their own time."""
    party = int(party or 0)
    own = rule(r, "dur_small") if party <= 2 else rule(r, "dur_large") if party >= 6 else 0
    return max(15, own) if own else setting(r, "duration_min")


def local_now(r):
    """The restaurant's wall-clock time, as a naive datetime."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(r["timezone"] or "UTC")).replace(tzinfo=None)
    except Exception:
        return now_utc().replace(tzinfo=None)


def valid_timezone(name):
    """A real time zone name? An invented one would quietly run the restaurant on UTC (local_now's fallback)."""
    shaped = bool(re.match(r"^[A-Za-z_]+(/[A-Za-z0-9_+\-]+)*$", name or ""))
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo("Europe/Riga")
    except Exception:
        return shaped  # this machine has no zone list at all: the name's shape is all there is to check
    try:
        ZoneInfo(name)
        return shaped
    except Exception:
        return False


def new_token():
    return uuid.uuid4().hex


def slugify(text):
    """ "Maison Lumière" → "maison-lumiere" (accents folded, so Latvian and French names read well)."""
    import unicodedata
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:40].strip("-") or "restaurant"


RESERVED_SLUGS = ("maison-lumiere",)  # the demo restaurant's address (DemoData.SLUG): the landing page links to it


def slug_reserved(slug, r=None):
    """True when this booking address (or website path) is kept for the demo restaurant and r is not the demo."""
    if slug not in RESERVED_SLUGS:
        return False
    owner = r["owner"] if r is not None else None
    return not (owner is not None and owner["is_demo"])


def unique_slug(base, exclude=None):
    base = slugify(base)
    slug, n = base, 2
    while True:
        hit = app_tables.restaurants.get(slug=slug)
        if (hit is None or hit == exclude) and not slug_reserved(slug, exclude):
            return slug
        slug = "%s-%d" % (base, n)
        n += 1


def add_history(res, by, what, kind=None, **extra):
    """One line in the booking's history. `kind` marks the lines other features read back (history_flags):
    "remind" (a reminder went out, + channel), "confirm" (the guest said they're coming), "moved" (new date or time)."""
    h = list(res["history"] or [])
    entry = {"at": iso(now_utc()), "by": by, "what": what}
    if kind:
        entry["kind"] = kind
    entry.update(extra)
    h.append(entry)
    res["history"] = h[-50:]


def history_flags(res):
    """The no-show shield, read from the history (no extra column): the last reminder {at, channel} and when the guest
    tapped "Yes, we're coming" (None when they haven't). Both start again when the booking moves to another time."""
    reminded, coming, asked, failed = None, None, None, False
    for h in res["history"] or []:
        kind = h.get("kind") if isinstance(h, dict) else None
        if kind == "remind":
            reminded = {"at": h.get("at") or "", "channel": h.get("channel") or ""}
        elif kind == "confirm":
            coming = h.get("at") or ""
        elif kind == "moved":
            reminded, coming, failed = None, None, False
        elif kind == "remind_failed":
            failed = True
        elif kind == "cancel_request":
            asked = {"at": h.get("at") or "", "why": h.get("why") or ""}
        elif kind == "cancel_kept":
            asked = None
    return {"reminded": reminded, "coming": coming, "cancel_request": asked, "remind_failed": failed}


def _created_key(row):
    c = row["created"]
    return c.timestamp() if c else 0


# ---------------------------------------------------------------- the per-restaurant context
class Ctx(object):
    """Everything the rules need for one restaurant, loaded once per request."""

    def __init__(self, r):
        self.r = r
        self.periods = list(app_tables.periods.search(restaurant=r))
        self.specials = {s["date"]: s for s in app_tables.special_days.search(restaurant=r)}
        self.all_tables = list(app_tables.dining_tables.search(tables.order_by("position"), restaurant=r))
        self.tables = [t for t in self.all_tables if t["active"] is not False]
        self.by_id = {t.get_id(): t for t in self.tables}
        self.joins = sorted(app_tables.table_joins.search(restaurant=r), key=_created_key)
        self.total_seats = sum(int(t["seats"] or 0) for t in self.tables)
        self.events = sorted(app_tables.events.search(restaurant=r), key=lambda e: (e["date"], int(e["start_min"] or 0)))
        self._res = {}
        self._sm = None  # special menus, loaded when first needed (reservation_view)

    def reservations(self, d):
        """Reservations on date d that hold a table (pending or confirmed)."""
        if d not in self._res:
            self._res[d] = [x for x in app_tables.reservations.search(restaurant=self.r, date=d) if x["status"] in ACTIVE]
        return self._res[d]

    def forget(self, d):
        self._res.pop(d, None)


# ---------------------------------------------------------------- opening hours
def period_for(periods, d):
    """The period that sets the regular hours on date d. When periods overlap, the shorter one wins
    (so "Summer 2026" beats "Regular hours"); on a tie, the newer one wins."""
    hits = [p for p in periods if (p["start"] is None or p["start"] <= d) and (p["end"] is None or d <= p["end"])]
    if not hits:
        return None

    def key(p):
        span = ((p["end"] or date.max) - (p["start"] or date.min)).days
        return (span, -_created_key(p))
    return sorted(hits, key=key)[0]


def hour_periods(ctx):
    """The periods that set opening hours (a special period can keep the regular hours: week None)."""
    return [p for p in ctx.periods if p["week"] is not None]


def day_hours(ctx, d):
    """(intervals in minutes, source) for date d. A special day beats a special period, which beats the regular hours.
    A special day or period that only changes the menu or the room keeps the hours (hours/week None)."""
    sp = ctx.specials.get(d)
    if sp is not None and (sp["closed"] or sp["hours"] is not None):
        label = sp["label"] or "Special day"
        if sp["closed"]:
            return [], {"kind": "special", "label": label, "closed": True}
        return clean_intervals(sp["hours"]), {"kind": "special", "label": label, "closed": False}
    p = period_for(hour_periods(ctx), d)
    if p is None:
        return [], {"kind": "none", "label": "No opening hours set", "closed": True}
    iv = clean_intervals((p["week"] or {}).get(str(d.weekday()), []))
    return iv, {"kind": "period", "label": p["name"] or "Opening hours", "id": p.get_id(), "closed": not iv}


def is_open_at(ctx, d, t):
    return any(o <= t < c for o, c in day_hours(ctx, d)[0])


# ---------------------------------------------------------------- special menus
# (2026-12-09) A set menu belongs to a special day, a special period or an event (Special days & periods page, Events).
# Guests booking a table then see it and must tick "I understand" (Public.book, Public.change_reservation).
# Most specific first: an event's menu during its hours, then a special day's (for the whole day), then a period's.
def menu_of(row):
    """A row's set menu {title, description, price, start, end}, or None (also while the column is missing)."""
    m = col(row, "menu")
    return m if isinstance(m, dict) and str(m.get("title") or "").strip() else None


def _mins(m, key):
    v = m.get(key)
    if v in (None, ""):
        return None
    try:
        return parse_hm(v, closing=key == "end") if isinstance(v, str) else int(v)
    except (ValueError, TypeError):
        return None


def _menu_entry(kind, key, m, a, b, label="", start=None, end=None):
    return {"id": "%s:%s" % (kind, key), "kind": kind, "title": str(m.get("title") or "")[:100],
            "description": str(m.get("description") or "")[:1500], "price": str(m.get("price") or "")[:80],
            "date_from": a, "date_to": b, "start_min": start, "end_min": end, "label": label}


def special_menus(r, ctx=None):
    """Every special menu as a dict, most specific first (special_at takes the first that matches)."""
    out = []
    try:
        evs = ctx.events if ctx is not None else list(app_tables.events.search(restaurant=r))
        days = list(ctx.specials.values()) if ctx is not None else list(app_tables.special_days.search(restaurant=r))
        periods = ctx.periods if ctx is not None else list(app_tables.periods.search(restaurant=r))
    except Exception:
        return []
    for e in sorted(evs, key=lambda e: (e["date"], int(e["start_min"] or 0))):
        m = menu_of(e)
        if m and e["date"]:
            out.append(_menu_entry("event", e.get_id(), m, e["date"], e["date"], e["title"] or "",
                                   int(e["start_min"] or 0), int(e["end_min"] or 0)))
    own = set()
    for s in sorted(days, key=lambda s: s["date"]):
        m = menu_of(s)
        if m:
            own.add(s["date"])
            out.append(_menu_entry("day", s["date"].isoformat(), m, s["date"], s["date"], s["label"] or "",
                                   _mins(m, "start"), _mins(m, "end")))
    dated = [p for p in periods if p["start"] is not None and p["end"] is not None and menu_of(p)]
    dated.sort(key=lambda p: ((p["end"] - p["start"]).days, -_created_key(p)))  # the shorter period wins
    for p in dated:
        m, a, d = menu_of(p), None, p["start"]
        while d <= p["end"] + timedelta(days=1):  # pieces between the special days that have their own menu
            inside = d <= p["end"] and d not in own
            if inside and a is None:
                a = d
            elif not inside and a is not None:
                out.append(_menu_entry("period", p.get_id(), m, a, d - timedelta(days=1), p["name"] or "",
                                       _mins(m, "start"), _mins(m, "end")))
                a = None
            d += timedelta(days=1)
    return out


def special_view(s, today=None):
    sm, em = s["start_min"], s["end_min"]
    return {"id": s["id"], "kind": s.get("kind") or "", "label": s.get("label") or "", "title": s["title"] or "",
            "description": s["description"] or "", "price": s["price"] or "",
            "from": iso(s["date_from"]), "to": iso(s["date_to"] or s["date_from"]),
            "start": hm(int(sm)) if sm is not None else "", "end": hm(int(em)) if em is not None else "",
            "past": bool(today and (s["date_to"] or s["date_from"]) < today)}


def specials_on(rows, d):
    return [s for s in rows if s["date_from"] <= d <= (s["date_to"] or s["date_from"])]


def special_at(rows, d, t):
    """The special menu served at minute t of date d, or None. A menu without times covers the whole day."""
    for s in specials_on(rows, d):
        sm, em = s["start_min"], s["end_min"]
        if sm is None or em is None or int(sm) <= int(t) < int(em):
            return s
    return None


def special_line(s):
    """One line for staff: "Special menu: Valentine's tasting menu (65 per person)"."""
    return "Special menu: %s%s" % (s["title"] or "", (" (%s)" % s["price"]) if s["price"] else "")


# ---------------------------------------------------------------- events
def events_on(ctx, d):
    return [e for e in ctx.events if e["date"] == d]


def setup_of(row):
    """A special day's or period's own room {layout, groups, removed}, or None (the standard layout)."""
    s = col(row, "setup")
    return s if isinstance(s, dict) else None


def day_setup(ctx, d):
    """The room for date d from a special day, else from a special period (dict + label, kind), or None."""
    sp = ctx.specials.get(d)
    s = setup_of(sp) if sp is not None else None
    if s is not None:
        return dict(s, label=sp["label"] or "Special day", kind="day", key=d.isoformat())
    p = period_for([x for x in ctx.periods if x["start"] is not None and setup_of(x) is not None], d)
    if p is not None:
        return dict(setup_of(p), label=p["name"] or "Special period", kind="period", key=p.get_id())
    return None


def setup_at(ctx, d, t):
    """The room set-up at minute t of date d, or None (the standard layout applies). Most specific first: an event with
    its own room (during its hours), then a special day, then a special period."""
    for e in events_on(ctx, d):
        if e["layout"] is not None and int(e["start_min"] or 0) <= t < int(e["end_min"] or 0):
            return e
    return day_setup(ctx, d)


def _part(s, k):
    try:
        return s[k]
    except Exception:
        return None


def room_changes(ctx, setup):
    """What staff change in the room for a set-up, compared with the standard layout (plain sentences)."""
    if not setup:
        return []
    by = {t.get_id(): t for t in ctx.all_tables}
    removed = [i for i in (_part(setup, "removed") or []) if i in by]
    out = ["Take %s out of the room." % by[i]["name"] for i in removed]
    for g in _part(setup, "groups") or []:
        ids = [i for i in (g.get("tables") or []) if i in by and i not in removed]
        if len(ids) >= 2:
            out.append("Push %s together (%d seats)%s." % (" + ".join(by[i]["name"] for i in ids), int(g.get("seats") or 0),
                                                           (", “%s”" % g["label"]) if g.get("label") else ""))
    for tid, pos in (_part(setup, "layout") or {}).items():
        t = by.get(tid)
        if t is None or tid in removed or not pos:
            continue
        if abs(float(pos[0]) - float(t["x"] or 0)) > 2 or abs(float(pos[1]) - float(t["y"] or 0)) > 2:
            out.append("Move %s to its new place on the plan." % t["name"])
    return out


def blocked(ctx, d, t, dur):
    """True if a private event closes online booking for any part of [t, t+dur) on date d."""
    return any(e["blocks"] and int(e["start_min"] or 0) < t + dur and t < int(e["end_min"] or 0) for e in events_on(ctx, d))


def _event_units(ctx, ev, standard=None):
    removed = set(_part(ev, "removed") or [])
    used, units = set(), []
    for g in _part(ev, "groups") or []:
        ids = [i for i in (g.get("tables") or []) if i in ctx.by_id and i not in removed and i not in used]
        if len(ids) < 2:
            continue
        used |= set(ids)
        rows = [ctx.by_id[i] for i in ids]
        units.append({"ids": ids, "join_id": None, "seats": int(g.get("seats") or sum(int(x["seats"] or 0) for x in rows)),
                      "min": max(1, min(int(x["min_party"] or 1) for x in rows)),
                      "label": g.get("label") or " + ".join(x["name"] for x in rows)})
    for u in standard or []:  # the standard joins of that hour that this set-up leaves alone stay joined
        if u["join_id"] and not (set(u["ids"]) & (removed | used)):
            used |= set(u["ids"])
            units.append(u)
    for tb in ctx.tables:
        if tb.get_id() not in used and tb.get_id() not in removed:
            units.append({"ids": [tb.get_id()], "join_id": None, "seats": int(tb["seats"] or 0),
                          "min": int(tb["min_party"] or 1), "label": tb["name"]})
    return units


# ---------------------------------------------------------------- table layout
def units_at(ctx, d, t):
    """The bookable units at minute t of date d: each active join, then every table not in one.
    A join is active when its hours include the hour of t and its days include d's weekday
    (no days = every day). A table can only be in one active join; the older join wins.
    During an event with its own room set-up, that set-up's groups and removed tables apply instead.
    A special day's or period's room changes the standard layout only where it says so: the joins of that hour whose
    tables it neither removes nor puts in a group of its own stay (or one moved table would un-join the whole room)."""
    ev = setup_at(ctx, d, int(t))
    standard = standard_units(ctx, d.weekday(), min(int(t) // 60, 23))
    if ev is None:
        return standard
    return _event_units(ctx, ev, standard if isinstance(ev, dict) else None)


def standard_units(ctx, wd, hour):
    """The bookable units of the standard layout on weekday wd at that hour (tables, and joins active then)."""
    used, units = set(), []
    for j in ctx.joins:
        ids = [i for i in (j["tables"] or []) if i in ctx.by_id]
        if len(ids) < 2 or hour not in (j["hours"] or []):
            continue
        days = j["days"] or []
        if days and wd not in days:
            continue
        if used & set(ids):
            continue
        used |= set(ids)
        rows = [ctx.by_id[i] for i in ids]
        units.append({
            "ids": ids, "join_id": j.get_id(),
            "seats": int(j["seats"] or sum(int(x["seats"] or 0) for x in rows)),
            "min": max(1, min(int(x["min_party"] or 1) for x in rows)),
            "label": j["label"] or " + ".join(x["name"] for x in rows),
        })
    for tb in ctx.tables:
        if tb.get_id() not in used:
            units.append({"ids": [tb.get_id()], "join_id": None, "seats": int(tb["seats"] or 0),
                          "min": int(tb["min_party"] or 1), "label": tb["name"]})
    return units


def busy_ids(ctx, d, t, dur, exclude=None, also=None):
    """Table ids held by reservations that overlap [t, t+dur) on date d (leaving out `exclude` and the rows in `also`)."""
    out = set()
    skip = [x for x in ([exclude] + list(also or [])) if x is not None]
    now = local_now(ctx.r)
    clock = now.hour * 60 + now.minute + 1 if d == now.date() else None
    for x in ctx.reservations(d):
        if any(x == y for y in skip):
            continue
        s = int(x["start_min"] or 0)
        e = s + int(x["duration"] or 0)
        if clock is not None and x["status"] == "seated":
            e = max(e, clock)  # still at the table past the booked time (nobody tapped Finish): it isn't free right now
        if s < t + dur and t < e:
            out |= set(x["tables"] or [])
    return out


def taken_seats(ctx, d, t, dur, exclude=None):
    """Seats at occupied tables at the busiest moment in [t, t+dur)."""
    step = max(5, setting(ctx.r, "slot_min"))
    peak = 0
    for m in range(int(t), int(t + dur), step):
        ids = busy_ids(ctx, d, m, 1, exclude)
        seats = sum(int(ctx.by_id[i]["seats"] or 0) for i in ids if i in ctx.by_id)
        peak = max(peak, seats)
    return peak


def occupancy(ctx, d, t, dur, exclude=None):
    """How full the restaurant is at its busiest moment in [t, t+dur), in % of seats at occupied tables."""
    if not ctx.total_seats:
        return 100
    return int(round(100.0 * taken_seats(ctx, d, t, dur, exclude) / ctx.total_seats))


def usual_seats(ctx):
    """The seats guests can usually book at one time: the standard layout (no special days or events) at the opening
    hours of the regular week, the most common count (tables joined at an hour count as one table)."""
    if getattr(ctx, "_usual", None) is not None:
        return ctx._usual
    counts = {}
    regular = [p for p in hour_periods(ctx) if p["start"] is None and p["end"] is None] or hour_periods(ctx)
    for p in regular[:1]:
        for wd in range(7):
            hours = set()
            for o, c in clean_intervals((p["week"] or {}).get(str(wd), [])):
                hours |= set(range(o // 60, (c + 59) // 60))
            for h in hours:
                n = sum(u["seats"] for u in standard_units(ctx, wd, min(h, 23)))
                counts[n] = counts.get(n, 0) + 1
    ctx._usual = max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0] if counts else ctx.total_seats
    return ctx._usual


def seats_at(ctx, d, t):
    """The seats guests can book at minute t of date d (the room that day: special day, period or event)."""
    return sum(u["seats"] for u in units_at(ctx, d, t))


def auto_level(ctx, d=None, t=None):
    """(level, usual): new bookings confirm by themselves while fewer than `level` seats are taken at their time.
    level None = the restaurant still uses the old percentage (auto_threshold). On a day with a different room the
    level grows or shrinks with its seats."""
    usual = usual_seats(ctx)
    n = rule(ctx.r, "auto_seats")
    if n is None:
        return None, usual
    if d is not None and t is not None and usual:
        here = seats_at(ctx, d, t)
        if here != usual:
            n = int(round(n * here / float(usual)))
    return n, usual


def over_limit(ctx, d, t, dur, exclude=None):
    """Is the restaurant past its auto-confirm level at this time? (bool, why)"""
    level, usual = auto_level(ctx, d, t)
    if level is None:
        pct, thr = occupancy(ctx, d, t, dur, exclude), setting(ctx.r, "auto_threshold")
        return pct >= thr, "The restaurant is %d%% booked at this time (auto-approval stops at %d%%)." % (pct, thr)
    taken = taken_seats(ctx, d, t, dur, exclude)
    return taken >= level, "%d seats are already taken at this time (auto-approval stops at %d)." % (taken, level)


def cancel_needs_staff(res):
    """Does a guest's cancellation wait for staff to process it? "big" (a large party, always), "soon" (inside the
    restaurant's cancel_review_h before the visit) or None (cancelled straight away)."""
    r = res["restaurant"]
    big = rule(r, "cancel_review_party")
    if big and int(res["party"] or 0) >= big:
        return "big"
    h = rule(r, "cancel_review_h")
    if h and res["date"] is not None:
        start = datetime.combine(res["date"], time()) + timedelta(minutes=int(res["start_min"] or 0))
        if start - local_now(r) < timedelta(hours=h):
            return "soon"
    return None


def late_cancel(res):
    """Inside the cancellation notice the restaurant asks for (cancel_notice_h)?"""
    r = res["restaurant"]
    h = rule(r, "cancel_notice_h")
    if not h or res["date"] is None:
        return False
    start = datetime.combine(res["date"], time()) + timedelta(minutes=int(res["start_min"] or 0))
    return start - local_now(r) < timedelta(hours=h)


def free_units(ctx, d, t, party, dur, exclude=None):
    """Units that fit the party and are free for the whole stay, best fit first."""
    busy = busy_ids(ctx, d, t, dur, exclude)
    fits = [u for u in units_at(ctx, d, t)
            if u["seats"] >= party and u["min"] <= party and not (set(u["ids"]) & busy)]
    fits.sort(key=lambda u: (u["seats"], len(u["ids"])))
    return fits


def find_unit(ctx, d, t, party, dur, exclude=None):
    fits = free_units(ctx, d, t, party, dur, exclude)
    return fits[0] if fits else None


# ---------------------------------------------------------------- big parties: pushing tables together
# When no table (or fixed join) fits a party, PlanPlate looks for joinable tables that stand near each other on the
# floor plan (same area) and are free for the whole stay, and pushes them together. If none are free, it tries once
# more after moving ONE other booking (not seated yet, at a single table) to another free table. Online bookings that
# need this always wait for a manager's approval (the plan is in the reason and in reservations.table_plan); staff
# bookings apply it straight away. Approving applies the move.
MAX_JOIN = 4     # at most this many tables pushed together
NEAR = 34.0      # tables further apart than this (in % of the floor plan) are not "next to each other"


def joinable(t):
    """Can staff move this table and push it against another one? (A booth or a fixed table can't.) Tables saved
    before the tick existed (or while the column is missing in the live database) count as joinable."""
    try:
        v = t["joinable"]
    except Exception:
        v = None
    return True if v is None else bool(v)


def _gap(a, b):
    return ((float(a["x"] or 0) - float(b["x"] or 0)) ** 2 + (float(a["y"] or 0) - float(b["y"] or 0)) ** 2) ** 0.5


def _area(t):
    return (t["area"] or "").strip().lower()


def combos(ctx, d, t, party, busy):
    """Free joinable tables near each other that seat the party together, best first (fewest spare seats, then
    fewest tables, then closest): [{ids, seats, label, spread}]. busy = table ids that are taken."""
    singles = [ctx.by_id[u["ids"][0]] for u in units_at(ctx, d, t) if len(u["ids"]) == 1 and u["ids"][0] in ctx.by_id]
    free = [x for x in singles if x.get_id() not in busy and joinable(x) and int(x["seats"] or 0) > 0]
    found = {}
    for seed in free:
        group, seats = [seed], int(seed["seats"] or 0)
        while seats < party and len(group) < MAX_JOIN:
            near = [x for x in free if x not in group and _area(x) == _area(seed)]
            if not near:
                break
            nxt = min(near, key=lambda x: min(_gap(x, g) for g in group))
            if min(_gap(nxt, g) for g in group) > NEAR:
                break
            group.append(nxt)
            seats += int(nxt["seats"] or 0)
        if seats >= party and len(group) >= 2:
            key = tuple(sorted(x.get_id() for x in group))
            if key not in found:
                spread = sum(min(_gap(a, b) for b in group if b is not a) for a in group)
                order = sorted(group, key=lambda x: int(x["position"] or 0))
                found[key] = {"ids": [x.get_id() for x in order], "seats": seats, "spread": spread,
                              "label": " + ".join(x["name"] for x in order)}
    return sorted(found.values(), key=lambda c: (c["seats"] - party, len(c["ids"]), c["spread"]))


def _names(ctx, ids):
    return " + ".join(ctx.by_id[i]["name"] for i in ids if i in ctx.by_id) or "no table"


def plan_for(ctx, d, t, party, dur, exclude=None):
    """How to seat a party that no free table fits, or None:
    {"ids": tables for the party, "seats", "join": label, "moves": [{"res", "name", "party", "time", "from", "to",
    "from_label", "to_label"}], "text": what staff do}."""
    busy = busy_ids(ctx, d, t, dur, exclude)
    found = combos(ctx, d, t, party, busy)
    if found:
        return _plan(found[0], [])
    best = None
    overlapping = [x for x in ctx.reservations(d) if (exclude is None or x != exclude) and x["status"] != "seated"
                   and int(x["start_min"] or 0) < t + dur and t < int(x["start_min"] or 0) + int(x["duration"] or 0)
                   and len(x["tables"] or []) == 1]
    for x in overlapping[:15]:
        held = set(x["tables"] or [])
        for c in combos(ctx, d, t, party, busy_ids(ctx, d, t, dur, exclude, also=[x]))[:4]:
            if not held & set(c["ids"]):
                continue
            xs, xd, xp = int(x["start_min"] or 0), int(x["duration"] or 0), int(x["party"] or 0)
            taken = busy_ids(ctx, d, xs, xd, exclude, also=[x]) | set(c["ids"])
            dest = [u for u in units_at(ctx, d, xs) if u["seats"] >= xp and u["min"] <= xp and not set(u["ids"]) & taken]
            if not dest:
                continue
            dest.sort(key=lambda u: (u["seats"], len(u["ids"])))
            score = (c["seats"] - party, len(c["ids"]), c["spread"])
            if best is None or score < best[0]:
                move = {"res": x.get_id(), "name": x["name"] or "", "party": xp, "time": hm(xs), "from": sorted(held),
                        "to": dest[0]["ids"], "from_label": _names(ctx, held), "to_label": dest[0]["label"]}
                best = (score, c, move)
        if best is not None and best[0][0] == 0:
            break
    return _plan(best[1], [best[2]]) if best else None


def _plan(combo, moves):
    text = "Push %s together (%d seats)." % (combo["label"], combo["seats"])
    if moves:
        m = moves[0]
        text = "Move %s (%d at %s) from %s to %s, then push %s together (%d seats)." % (
            m["name"] or "the other booking", m["party"], m["time"], m["from_label"], m["to_label"], combo["label"], combo["seats"])
    return {"ids": combo["ids"], "seats": combo["seats"], "join": combo["label"], "moves": moves, "text": text}


def seat_party(ctx, d, t, party, dur, exclude=None):
    """(unit or None, plan or None): a free table or join that fits, else a plan to push tables together."""
    unit = find_unit(ctx, d, t, party, dur, exclude)
    if unit is not None:
        return unit, None
    return None, plan_for(ctx, d, t, party, dur, exclude)


def apply_moves(ctx, plan, who="staff"):
    """Carry out a plan's moves (the other bookings change table). Returns an error text, or None when done.
    A move whose destination got taken meanwhile looks for another free table for that booking."""
    for m in (plan or {}).get("moves") or []:  # first: a guest who sat down since the plan was made is never moved
        try:
            x = app_tables.reservations.get_by_id(m["res"])
        except Exception:
            x = None
        if x is not None and x["restaurant"] == ctx.r and x["status"] == "seated" and set(x["tables"] or []) == set(m["from"]):
            return "%s is already seated at %s. Change the bookings by hand." % (x["name"] or "A guest", _names(ctx, m["from"]))
    for m in (plan or {}).get("moves") or []:
        try:
            x = app_tables.reservations.get_by_id(m["res"])
        except Exception:
            x = None
        if x is None or x["restaurant"] != ctx.r or x["status"] not in ACTIVE:
            continue
        if set(x["tables"] or []) != set(m["from"]):
            continue  # someone already moved it
        xs, xd, xp = int(x["start_min"] or 0), int(x["duration"] or 0), int(x["party"] or 0)
        taken = busy_ids(ctx, x["date"], xs, xd, x) | set(plan.get("ids") or [])
        to = m["to"] if not set(m["to"]) & taken else None
        if to is None:
            dest = [u for u in units_at(ctx, x["date"], xs) if u["seats"] >= xp and u["min"] <= xp and not set(u["ids"]) & taken]
            if not dest:
                return "%s can't be moved any more: no other table fits them. Change the bookings by hand." % (x["name"] or "A booking")
            to = sorted(dest, key=lambda u: (u["seats"], len(u["ids"])))[0]["ids"]
        x.update(tables=list(to), updated=now_utc())
        add_history(x, who, "Moved from %s to %s to make room for a bigger party." % (_names(ctx, m["from"]), _names(ctx, to)))
        ctx.forget(x["date"])
    return None


def plan_of(res):
    """The saved table plan of a reservation (None while the column doesn't exist yet)."""
    try:
        return res["table_plan"]
    except Exception:
        return None


def save_plan(res, plan):
    """Keep the plan on the reservation (skipped while the live database lacks the column)."""
    try:
        res["table_plan"] = plan
    except Exception as e:
        print("table_plan not saved:", e)


# ---------------------------------------------------------------- what guests can book
def booking_window(ctx):
    """(earliest datetime a guest can book, last bookable date)."""
    now = local_now(ctx.r)
    return now + timedelta(minutes=setting(ctx.r, "lead_min")), now.date() + timedelta(days=setting(ctx.r, "window_days"))


def start_times(ctx, d, dur=None):
    """Every start time (minutes) the form offers on date d, ignoring tables. Times that would overlap a
    private event (one that closes online booking) are left out."""
    r = ctx.r
    step, last, dur = setting(r, "slot_min"), setting(r, "last_booking_min"), dur or setting(r, "duration_min")
    out = []
    for o, c in day_hours(ctx, d)[0]:
        t = o
        while t <= c - last and t < c:  # never a table AT closing time (last booking 0), never "24:00"
            if not blocked(ctx, d, t, dur):
                out.append(t)
            t += step
    return out


def check_rules(ctx, d, t, party, dur, exclude=None, notes=""):
    """(status, reason, occupancy%) for a booking that has a free table: confirmed, or pending with the reason.
    notes = what the guest wrote under "requests" (only matters when the restaurant reads requests before confirming)."""
    r = ctx.r
    pct = occupancy(ctx, d, t, dur, exclude)
    max_auto = setting(r, "max_auto_party")
    reasons = []
    over, why = over_limit(ctx, d, t, dur, exclude)
    if over:
        reasons.append(why)
    if party > max_auto:
        reasons.append("A party of %d is above the auto-approval limit of %d." % (party, max_auto))
    if str(notes or "").strip() and flag(r, "review_notes"):
        reasons.append("The guest wrote a request. You asked to read requests before a booking is confirmed.")
    return ("pending" if reasons else "confirmed"), " ".join(reasons), pct


def paced_out(ctx, d, t, party, exclude=None):
    """Kitchen pacing (Settings -> Booking rules): would this party bring more guests in one time slot than the kitchen
    wants? Counts every booking that starts within the slot, whoever made it; only online booking is held back. A party
    bigger than the limit can still have a slot to itself."""
    limit = rule(ctx.r, "pace_guests")
    if not limit:
        return False
    step = setting(ctx.r, "slot_min")
    arriving = sum(int(x["party"] or 0) for x in ctx.reservations(d)
                   if (exclude is None or x != exclude) and t <= int(x["start_min"] or 0) < t + step)
    return arriving > 0 and arriving + int(party) > limit


def guest_slots(ctx, d, party, exclude=None, dur=None):
    """The times shown on the booking form for date d, each with a state:
       open      → a table is free; `review` says the booking will wait for approval
       walk_in   → past the threshold and the restaurant takes walk-ins instead of online bookings
       full      → no table fits, or the kitchen has enough guests arriving then (paced_out)"""
    r = ctx.r
    earliest, last_day = booking_window(ctx)
    if d < earliest.date() or d > last_day:
        return []
    dur = dur or duration_for(r, party)
    walk_in_mode = (r["over_capacity"] or "review") == "walk_in"
    sp = ctx.specials.get(d)
    no_online = sp is not None and not sp["closed"] and bool(sp["no_online"])  # open, but no online bookings that day
    out = []
    for t in start_times(ctx, d, dur):
        if datetime.combine(d, time()) + timedelta(minutes=t) < earliest:
            continue
        if no_online:
            out.append({"time": hm(t), "state": "walk_in"})
            continue
        unit, plan = seat_party(ctx, d, t, party, dur, exclude)
        if (unit is None and plan is None) or paced_out(ctx, d, t, party, exclude):
            out.append({"time": hm(t), "state": "full"})
            continue
        status, reason, pct = check_rules(ctx, d, t, party, dur, exclude)
        if walk_in_mode and over_limit(ctx, d, t, dur, exclude)[0]:
            out.append({"time": hm(t), "state": "walk_in"})
        else:  # tables pushed together always wait for a manager
            out.append({"time": hm(t), "state": "open", "review": status == "pending" or plan is not None})
    return out


# ---------------------------------------------------------------- views (JSON-friendly)
def reservation_view(res, ctx=None, staff=False):
    t = int(res["start_min"] or 0)
    v = {
        "id": res.get_id(), "token": res["token"], "date": iso(res["date"]), "time": hm(t),
        "end": hm(t + int(res["duration"] or 0)), "start_min": t, "duration": int(res["duration"] or 0),
        "party": int(res["party"] or 0), "name": res["name"] or "", "status": res["status"],
        "source": res["source"] or "online", "notes": res["notes"] or "", "language": res["language"] or "en",
    }
    flags = history_flags(res)
    v["coming"] = flags["coming"]
    v["cancel_request"] = flags["cancel_request"] if res["status"] in ACTIVE else None
    if staff:
        v["reminded"] = flags["reminded"]
        names = []
        if ctx is not None:
            names = [ctx.by_id[i]["name"] for i in (res["tables"] or []) if i in ctx.by_id]
        v.update({
            "email": res["email"] or "", "phone": res["phone"] or "", "staff_note": res["staff_note"] or "",
            "tables": list(res["tables"] or []), "table_names": names,
            "review_reason": res["review_reason"] or "", "capacity_pct": res["capacity_pct"],
            "created": iso(res["created"]), "updated": iso(res["updated"]), "history": list(res["history"] or []),
            "consent": bool(res["consent"]), "consent_at": iso(res["consent_at"]),
            "plan": (plan_of(res) or {}).get("text") or "",
        })
        if ctx is not None and res["date"] is not None:  # a special menu that day/time (Menu tab), for the staff view
            if getattr(ctx, "_sm", None) is None:
                ctx._sm = special_menus(ctx.r, ctx)
            sp = special_at(ctx._sm, res["date"], t)
            v["special"] = special_line(sp) if sp is not None else ""
    return v


def table_view(t):
    return {"id": t.get_id(), "name": t["name"], "seats": int(t["seats"] or 0), "min_party": int(t["min_party"] or 1),
            "area": t["area"] or "", "shape": t["shape"] or "square", "x": t["x"] if t["x"] is not None else 10,
            "y": t["y"] if t["y"] is not None else 10, "active": t["active"] is not False, "joinable": joinable(t)}


def join_view(j):
    return {"id": j.get_id(), "tables": list(j["tables"] or []), "seats": int(j["seats"] or 0), "label": j["label"] or "",
            "hours": sorted(j["hours"] or []), "days": sorted(j["days"] or [])}


def public_restaurant(r, lang=None):
    lang = pick_language(r, lang)
    return {"name": r["name"], "slug": r["slug"], "description": r["description"] or "", "address": r["address"] or "",
            "phone": r["phone"] or "", "email": r["email"] or "", "website": r["website"] or "",
            "form_note": dict(r["form_notes"] or {}).get(lang) or r["form_note"] or "", "privacy_text": r["privacy_text"] or DEFAULT_PRIVACY_BY_LANG.get(lang, DEFAULT_PRIVACY),
            "max_party": setting(r, "max_party"), "accepting": r["accepting"] is not False,
            "duration_min": setting(r, "duration_min"), "language": language(r), "languages": languages(r),
            "cancel_notice_h": rule(r, "cancel_notice_h"), "sms": _texts(r), "wait_auto": bool(rule(r, "wait_auto"))}


def _texts(r):
    if not rule(r, "sms"):
        return False
    from . import Sms
    return Sms.offered(r)


def language(r):
    return r["language"] if r["language"] in LANGS else "en"


def languages(r):
    """The languages guests can choose on the form, the restaurant's own first."""
    offered = [x for x in (r["languages"] or []) if x in LANGS]
    main = language(r)
    return [main] + [x for x in offered if x != main]


def pick_language(r, wanted):
    return wanted if wanted in languages(r) else language(r)
