# Portal — Server Module. Everything a signed-in restaurant manager can do.
# Every table is "No access" for client code; these callables check that the signed-in user
# owns the restaurant before reading or writing anything (see _rest).
import re
from datetime import date, datetime, time, timedelta

import anvil.server
import anvil.users
import anvil.tables as tables
import anvil.tables.query as q
from anvil.tables import app_tables

from . import Booking as B

MAX_RESTAURANTS = 50
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------------------------------------------------------- access
def _user():
    from . import common as C
    u = C.signed_in()  # None too for an account switched off on the Admin page
    if u is None:
        raise anvil.users.AuthenticationFailed("Please sign in.")
    return u


ROLES = {"staff": 1, "manager": 2, "owner": 3}
ROLE_NAMES = {"owner": "Owner", "manager": "Manager", "staff": "Staff"}


def _proven_email(u):
    """The account's address in lower case, or "" when nobody has proven it is theirs."""
    from . import AdminAccess
    return (u["email"] or "").strip().lower() if AdminAccess.verified(u) else ""


def _role(r, u):
    """The user's role at restaurant r: owner, manager, staff, or None. An invite by email is
    claimed the first time that user turns up, if the account's address is proven (Google sign-in or a
    confirmed email: sign-up does not confirm addresses). Everyone else uses the link in the invitation
    email (Accounts.claim_invite)."""
    if r is None or u is None:
        return None
    if r["owner"] == u:
        return "owner"
    email = _proven_email(u)
    for m in app_tables.members.search(restaurant=r):
        if m["user"] == u or (m["user"] is None and email and (m["email"] or "") == email):
            if m["user"] is None:
                m["user"] = u
            return m["role"] if m["role"] in ROLES else "staff"
    return None


def _rest(rid, need="staff"):
    """The restaurant with this id, if the signed-in user's role there is at least `need`."""
    u = _user()
    try:
        r = app_tables.restaurants.get_by_id(rid) if rid and isinstance(rid, str) else None
    except Exception:  # a mistyped or cut-off id in the address
        r = None
    role = _role(r, u)
    if role is None or ROLES[role] < ROLES[need]:
        raise anvil.server.PermissionDenied("You don't have access to this." if role else "You don't have access to this restaurant.")
    return r


def _mine():
    """Every restaurant the user owns or is a member of (own ones first)."""
    u = _user()
    seen, out = set(), []
    email = _proven_email(u)
    members = list(app_tables.members.search(user=u)) + (list(app_tables.members.search(email=email)) if email else [])
    for r in list(app_tables.restaurants.search(owner=u)) + [m["restaurant"] for m in members]:
        if r is not None and r.get_id() not in seen and _role(r, u):
            seen.add(r.get_id())
            out.append(r)
    return sorted(out, key=lambda r: (r["owner"] != u, r["position"] or 0, B._created_key(r)))


def _child(table, rid_row, item_id):
    row = table.get_by_id(item_id) if item_id else None
    if row is None or row["restaurant"] != rid_row:
        raise anvil.server.PermissionDenied("That item doesn't belong to this restaurant.")
    return row


def _pending(r):
    today = B.local_now(r).date()
    return [x for x in app_tables.reservations.search(restaurant=r, status="pending") if x["date"] >= today]


def _cancel_requests(r):
    """Upcoming bookings whose guest asked to cancel and staff haven't processed yet (Booking.cancel_needs_staff)."""
    today = B.local_now(r).date()
    rows = app_tables.reservations.search(restaurant=r, date=q.greater_than_or_equal_to(today), status=q.any_of(*B.ACTIVE))
    return [x for x in rows if B.history_flags(x)["cancel_request"]]


def _draft(r):
    """Changes saved as you type but not published yet: {"settings": {...}, "site": {...}} ({} while the column is missing)."""
    d = B.col(r, "draft")
    return dict(d) if isinstance(d, dict) else {}


def _nav(r):
    from . import Special
    role = _role(r, _user())
    return {"restaurant": {"id": r.get_id(), "name": r["name"], "slug": r["slug"], "pending": len(_pending(r)) + len(_cancel_requests(r)),
                           "role": role, "draft": bool(_draft(r)) and ROLES.get(role, 0) >= ROLES["manager"],
                           "special": Special.next_special(r)},
            "restaurants": [{"id": x.get_id(), "name": x["name"]} for x in _mine()]}


def _int(v, lo, hi, default=None):
    try:
        v = int(v)
    except (TypeError, ValueError):
        if default is None:
            raise ValueError("Expected a number.")
        return default
    return max(lo, min(hi, v))


def _today_line(ctx, d):
    iv, src = B.day_hours(ctx, d)
    if not iv:
        return "Closed today" + (" · " + src["label"] if src["kind"] == "special" else "")
    return "Open today " + ", ".join("%s–%s" % (a, b) for a, b in B.intervals_text(iv))


# ---------------------------------------------------------------- the manager
@anvil.server.callable
def get_me():
    """Who is signed in (None for visitors), with the approvals waiting across their restaurants (the header bell)."""
    from . import Accounts
    me = Accounts.current_me()
    if me is None:
        return None
    u = _user()
    me["display_name"] = u["display_name"] or (u["email"] or "").split("@")[0].title()
    me["alerts"] = get_alerts()
    return me


@anvil.server.callable(require_user=True)
def update_me(display_name):
    u = _user()
    u["display_name"] = str(display_name or "").strip()[:80] or None
    return get_me()


@anvil.server.callable(require_user=True)
def get_alerts():
    """Pending requests across all of the manager's restaurants (the bell in the header)."""
    items = []
    for r in _mine():
        for x in _pending(r):
            items.append({"restaurant_id": r.get_id(), "restaurant": r["name"], "id": x.get_id(), "name": x["name"],
                          "date": B.iso(x["date"]), "time": B.hm(x["start_min"]), "party": int(x["party"] or 0),
                          "created": B.iso(x["created"])})
        for x in _cancel_requests(r):
            items.append({"restaurant_id": r.get_id(), "restaurant": r["name"], "id": x.get_id(), "name": x["name"],
                          "date": B.iso(x["date"]), "time": B.hm(x["start_min"]), "party": int(x["party"] or 0),
                          "created": B.iso(x["updated"]), "kind": "cancel"})
    items.sort(key=lambda i: (i["date"], i["time"]))
    return {"pending": len(items), "items": items[:20]}


# ---------------------------------------------------------------- restaurants
@anvil.server.callable(require_user=True)
def get_dashboard():
    from . import DemoData
    DemoData.ensure_loaded()
    out = []
    for r in _mine():
        ctx = B.Ctx(r)
        today = B.local_now(r).date()
        res = ctx.reservations(today)
        done = list(app_tables.reservations.search(restaurant=r, date=today, status="done"))  # finished tables still count
        out.append({"id": r.get_id(), "name": r["name"], "slug": r["slug"], "address": r["address"] or "",
                    "today": _today_line(ctx, today), "bookings": len(res) + len(done),
                    "covers": sum(int(x["party"] or 0) for x in res + done),
                    "pending": len(_pending(r)), "tables": len(ctx.tables), "seats": ctx.total_seats,
                    "accepting": r["accepting"] is not False, "role": _role(r, _user())})
    from . import Billing
    return {"restaurants": out, "me": get_me(), "plan": Billing.get_plan()}


SAMPLE_WEEK = {"0": [], "1": [["12:00", "15:00"], ["18:00", "22:00"]], "2": [["12:00", "15:00"], ["18:00", "22:00"]],
               "3": [["12:00", "15:00"], ["18:00", "22:00"]], "4": [["12:00", "15:00"], ["18:00", "23:00"]],
               "5": [["12:00", "15:00"], ["18:00", "23:00"]], "6": [["12:00", "16:00"]]}
SAMPLE_TABLES = [("T1", 2, "round", 12, 18), ("T2", 2, "round", 27, 18), ("T3", 2, "round", 42, 18),
                 ("T4", 4, "square", 12, 50), ("T5", 4, "square", 27, 50), ("T6", 4, "square", 42, 50),
                 ("T7", 4, "square", 64, 30), ("T8", 4, "square", 79, 30), ("T9", 6, "long", 70, 72)]


def _sample_setup(r):
    now = B.now_utc()
    app_tables.periods.add_row(restaurant=r, name="Regular hours", start=None, end=None, week=SAMPLE_WEEK, created=now)
    ids = {}
    for i, (name, seats, shape, x, y) in enumerate(SAMPLE_TABLES):
        t = app_tables.dining_tables.add_row(restaurant=r, name=name, seats=seats, min_party=1, shape=shape, area="Main room",
                                             x=x, y=y, position=i, active=True)
        ids[name] = t.get_id()
    # T7 and T8 are pushed together into one table of 8 for dinner on Fridays and Saturdays.
    app_tables.table_joins.add_row(restaurant=r, tables=[ids["T7"], ids["T8"]], seats=8, label="",
                                   hours=list(range(18, 24)), days=[4, 5], created=now)


@anvil.server.callable(require_user=True)
def create_restaurant(name, timezone_name="UTC", sample=True):
    u = _user()
    name = str(name or "").strip()[:80]
    if not name:
        return {"ok": False, "error": "Give the restaurant a name."}
    if len(_mine()) >= MAX_RESTAURANTS:
        return {"ok": False, "error": "You've reached the limit of %d restaurants." % MAX_RESTAURANTS}
    from . import Billing
    need = Billing.blocked(u)
    if need:
        return {"ok": False, "error": need, "needs_plan": True}
    tz = timezone_name if B.valid_timezone(timezone_name) else "UTC"
    defaults: dict = {k: v[0] for k, v in B.SETTINGS.items()}
    r = app_tables.restaurants.add_row(owner=u, name=name, slug=B.unique_slug(name), timezone=tz, created=B.now_utc(),
                                       position=len(_mine()), accepting=True, over_capacity="review", **defaults)
    try:  # new restaurants start with the reminder email and the booking alerts on (older ones choose it in Settings)
        r["rules"] = {"remind_h": 24, "alert_all": 1, "wait_auto": 1}
    except Exception as e:  # the live database doesn't have the rules column yet
        print("starting rules not saved:", e)
    if sample:
        _sample_setup(r)
    return {"ok": True, "id": r.get_id()}


@anvil.server.callable(require_user=True)
def duplicate_restaurant(rid, name=None):
    """A new restaurant with the same set-up: settings (texts, languages, booking rules, guest messages), opening
    hours, special days and periods with their set menus and rooms, tables and joins, and the menu. Not copied:
    reservations, guests, the team, events, the website, photos, gift cards. The copy belongs to whoever makes it."""
    src = _rest(rid, "manager")
    if len(_mine()) >= MAX_RESTAURANTS:
        return {"ok": False, "error": "You've reached the limit of %d restaurants." % MAX_RESTAURANTS}
    from . import Billing
    need = Billing.blocked(_user())
    if need:
        return {"ok": False, "error": need, "needs_plan": True}
    name = str(name or "").strip()[:80] or (src["name"] + " (copy)")
    copy_cols = ["description", "address", "phone", "email", "website", "timezone", "form_note", "form_notes", "privacy_text",
                 "accepting", "over_capacity", "language", "languages", "emails_on", "notify_email", "msg_confirmed",
                 "msg_pending", "msg_declined"] + list(B.SETTINGS)
    now = B.now_utc()
    r = app_tables.restaurants.add_row(owner=_user(), name=name, slug=B.unique_slug(name), created=now,
                                       position=len(_mine()), **{c: src[c] for c in copy_cols})

    def also(row, **cols):  # newer columns: skipped while the live database lacks them
        try:
            for k, v in cols.items():
                if v is not None:
                    row[k] = v
        except Exception as e:
            print("duplicate_restaurant:", e)

    also(r, review_notes=B.flag(src, "review_notes") or None, review_no_shows=B.flag(src, "review_no_shows") or None,
         rules=B.rules(src) or None)
    ids = {}
    for t in app_tables.dining_tables.search(restaurant=src):
        cols: dict = {c: t[c] for c in ("name", "seats", "min_party", "shape", "area", "x", "y", "position", "active")}
        n = app_tables.dining_tables.add_row(restaurant=r, **cols)
        also(n, joinable=B.col(t, "joinable"))
        ids[t.get_id()] = n.get_id()

    def room(row):  # a special day's or period's own room, with the copy's table ids
        s = B.setup_of(row)
        if s is None:
            return None
        groups = [dict(g, tables=[ids[i] for i in (g.get("tables") or []) if i in ids]) for g in s.get("groups") or []]
        return {"layout": {ids[i]: list(pos) for i, pos in (s.get("layout") or {}).items() if i in ids},
                "groups": [g for g in groups if len(g["tables"]) >= 2], "removed": [ids[i] for i in s.get("removed") or [] if i in ids]}

    for p in app_tables.periods.search(restaurant=src):
        n = app_tables.periods.add_row(restaurant=r, name=p["name"], start=p["start"], end=p["end"], week=p["week"], created=p["created"] or now)
        also(n, menu=B.menu_of(p), setup=room(p))
    for s in app_tables.special_days.search(restaurant=src):
        n = app_tables.special_days.add_row(restaurant=r, date=s["date"], label=s["label"], closed=s["closed"], hours=s["hours"],
                                            no_online=s["no_online"])
        also(n, menu=B.menu_of(s), setup=room(s))
    for j in app_tables.table_joins.search(restaurant=src):
        app_tables.table_joins.add_row(restaurant=r, tables=[ids[i] for i in (j["tables"] or []) if i in ids], seats=j["seats"],
                                       label=j["label"], hours=j["hours"], days=j["days"], created=j["created"] or now)
    for sec in app_tables.menu_sections.search(restaurant=src):
        ns = app_tables.menu_sections.add_row(restaurant=r, title=sec["title"], description=sec["description"], position=sec["position"])
        for it in app_tables.menu_items.search(section=sec):
            cols2: dict = {c: it[c] for c in ("name", "description", "price", "tags", "position", "available")}
            app_tables.menu_items.add_row(restaurant=r, section=ns, **cols2)
    return {"ok": True, "id": r.get_id()}


@anvil.server.callable(require_user=True)
def delete_restaurant(rid, confirm_name):
    r = _rest(rid, "owner")
    if str(confirm_name or "").strip() != r["name"]:
        return {"ok": False, "error": "Type the restaurant's name exactly to confirm."}
    from . import GiftCards
    why = GiftCards.delete_blocker(r)  # gift cards with money on them, Stripe tickets not refunded, someone paying right now
    if why:
        return {"ok": False, "error": why}
    for table in (app_tables.reservations, app_tables.periods, app_tables.special_days, app_tables.dining_tables, app_tables.table_joins,
                  app_tables.members, app_tables.menu_items, app_tables.menu_sections, app_tables.specials, app_tables.posts,
                  app_tables.events, app_tables.sites, app_tables.photos, app_tables.guests, app_tables.menu_files):
        for row in list(table.search(restaurant=r)):
            row.delete()
    # newer tables: skipped while the live database lacks them. Gift cards go too (only used-up and cancelled ones are
    # left by now: delete_blocker), or their pages would point at a restaurant that no longer exists.
    for name in ("menu_backgrounds", "event_tickets", "gift_orders", "gift_ledger", "gift_cards"):
        try:
            for row in list(getattr(app_tables, name).search(restaurant=r)):
                row.delete()
        except Exception as e:
            print("delete_restaurant:", name, e)
    from . import Waitlist
    Waitlist.delete_for(r)
    r.delete()
    return {"ok": True}


@anvil.server.callable(require_user=True)
def reorder_restaurants(ids):
    mine = {r.get_id(): r for r in _mine() if r["owner"] == _user()}
    for i, rid in enumerate(ids or []):
        if rid in mine:
            mine[rid]["position"] = i
    return {"ok": True}


# ---------------------------------------------------------------- settings
TEXT_FIELDS = {"name": 80, "description": 400, "address": 200, "phone": 40, "email": 200, "website": 200,
               "form_note": 600, "privacy_text": 4000, "notify_email": 200, "msg_confirmed": 1000, "msg_pending": 1000,
               "msg_declined": 1000}


def _settings_view(r, draft=True):
    v = {k: r[k] or "" for k in TEXT_FIELDS}
    v.update({k: B.setting(r, k) for k in B.SETTINGS})
    ctx = B.Ctx(r)
    usual = B.usual_seats(ctx)
    level = B.rule(r, "auto_seats")
    v.update({"usual_seats": usual, "total_seats": ctx.total_seats, "tables": len(ctx.tables),
              "auto_seats": level if level is not None else int(round(usual * B.setting(r, "auto_threshold") / 100.0))})
    v.update({k: B.rule(r, k) for k in B.RULES if k != "auto_seats"})
    from . import Auto
    from . import Sms
    v["sms_ready"] = Sms.ready()  # texting is only offered once the app owner has set it up
    v["erasing"] = Auto.erasing_on()  # the "keep guests' details" setting is only shown while the clean-up really runs
    v.update({"id": r.get_id(), "slug": r["slug"], "timezone": r["timezone"] or "UTC", "accepting": r["accepting"] is not False,
              "over_capacity": r["over_capacity"] or "review", "review_notes": B.flag(r, "review_notes"),
              "review_no_shows": B.flag(r, "review_no_shows"),
              "default_privacy": B.DEFAULT_PRIVACY,
              "emails_on": r["emails_on"] is not False, "language": B.language(r), "languages": B.languages(r),
              "owner_email": r["owner"]["email"] if r["owner"] else "", "legacy_id": r["legacy_id"] or "",
              "form_notes": {k: str(v) for k, v in dict(r["form_notes"] or {}).items() if k in B.LANGS}})
    if draft:  # what the manager typed since the last "Publish changes"
        for k, x in (_draft(r).get("settings") or {}).items():
            if k in v:
                v[k] = x
    return v


@anvil.server.callable(require_user=True)
def get_settings(rid):
    r = _rest(rid, "manager")
    return {"nav": _nav(r), "settings": _settings_view(r), "origin": anvil.server.get_app_origin(), "team": _team(r),
            "role": _role(r, _user())}


@anvil.server.callable(require_user=True)
def get_share(rid):
    """The Share & QR page and the Elements page: links, QR codes and the codes to paste into a website."""
    r = _rest(rid, "manager")
    site = app_tables.sites.get(restaurant=r)
    origin = anvil.server.get_app_origin()
    url = "%s/_/api/site/%s" % (origin, site["path"]) if site is not None and site["published"] and site["path"] else ""
    files = len([f for f in app_tables.menu_files.search(restaurant=r) if f["file"] is not None])
    dishes = len([i for i in app_tables.menu_items.search(restaurant=r) if i["available"] is not False])
    photos = len([p for p in app_tables.photos.search(restaurant=r) if p["in_gallery"] and (p["kind"] or "image") == "image"])
    from . import GiftCards
    # draft=False: links, QR codes and codes to paste are built from the LIVE booking link and name, never from a draft
    return {"nav": _nav(r), "settings": _settings_view(r, draft=False), "origin": origin, "site_url": url, "languages": B.languages(r),
            "counts": {"files": files, "dishes": dishes, "photos": photos}, "gift_selling": GiftCards.selling(r)}


RULE_LABELS = {"auto_seats": "Auto-confirm until", "cancel_notice_h": "Cancellation notice",
               "cancel_review_h": "Cancellations staff process", "cancel_review_party": "Large-group cancellations",
               "dur_small": "Table time for couples", "dur_large": "Table time for large parties", "pace_guests": "Kitchen pacing",
               "remind_h": "Reminders", "sms": "Text messages", "wait_auto": "Offer freed tables to the waitlist", "alert_all": "Emails about every booking", "keep_months": "Keep guests' details"}


@anvil.server.callable(require_user=True)
def save_settings_draft(rid, data):
    """Settings saved as the manager types (Settings page). They wait in restaurants.draft until "Publish changes"
    (publish_changes), so guests never see half-typed texts. Checked now, so mistakes show at once."""
    r = _rest(rid, "manager")
    data = dict(data or {})
    err = _settings_changes(r, data)[3]
    if err:
        return {"ok": False, "error": err}
    d = _draft(r)
    s = dict(d.get("settings") or {})
    s.update(data)
    live = _settings_view(r, draft=False)
    # only what differs from the live settings is a draft: a field that was only clicked in, or typed back to what it
    # was, leaves nothing to publish (and a stale browser tab can't put old values back over newer ones)
    s = {k: v for k, v in s.items() if k not in live or not _same_setting(v, live[k])}
    if s:
        d["settings"] = s
    else:
        d.pop("settings", None)
    try:
        r["draft"] = d or None
    except Exception:  # before the owner accepts the new draft column: save straight away, as before
        out = save_settings(rid, data)
        return dict(out, live=True)
    live.update({k: v for k, v in s.items() if k in live})
    return {"ok": True, "settings": live, "nav": _nav(r)}


def _same_setting(typed, stored):
    """Is a value from the Settings page the same as the stored one? (" 12 " and 12, "" and None, notes left empty)"""
    if isinstance(typed, dict) or isinstance(stored, dict):
        def clean(x):
            return {k: str(v).strip() for k, v in dict(x or {}).items() if str(v or "").strip()}
        return clean(typed) == clean(stored)
    if isinstance(typed, (list, tuple)) or isinstance(stored, (list, tuple)):
        return sorted(str(x) for x in (typed or [])) == sorted(str(x) for x in (stored or []))
    if isinstance(typed, bool) or isinstance(stored, bool):
        return bool(typed) == bool(stored)
    return str("" if typed is None else typed).strip() == str("" if stored is None else stored).strip()


@anvil.server.callable(require_user=True)
def publish_changes(rid):
    """The "Publish changes" button (restaurant menu): settings and the website draft go live."""
    r = _rest(rid, "manager")
    d = _draft(r)
    shared = ("name", "address", "phone", "email")  # these are on both the Settings page and the website form
    before = {k: r[k] or "" for k in shared}
    if d.get("settings"):
        out = save_settings(rid, d["settings"])
        if not out.get("ok"):
            return out
    if d.get("site"):
        from . import Site
        site = dict(d["site"])
        if isinstance(site.get("restaurant"), dict):
            # the website draft carries these four as they were when its form was opened: only the ones really changed
            # there go live, or they would undo what Settings has just published
            site["restaurant"] = {k: v for k, v in site["restaurant"].items()
                                  if k not in shared or str(v or "").strip() != before[k]}
        out = Site.save_site(rid, site)
        if isinstance(out, dict) and out.get("ok") is False:
            return out
    try:
        r["draft"] = None
    except Exception:
        pass
    return {"ok": True, "nav": _nav(r), "published": sorted(k for k in d if d[k])}


@anvil.server.callable(require_user=True)
def discard_changes(rid):
    r = _rest(rid, "manager")
    try:
        r["draft"] = None
    except Exception:
        pass
    return {"ok": True, "nav": _nav(r)}


def _settings_changes(r, data):
    """(column updates, yes/no columns, rules, error) for the settings in data. Writes nothing."""
    upd: dict = {}
    for k, n in TEXT_FIELDS.items():
        if k in data:
            upd[k] = str(data[k] or "").strip()[:n]
    if "name" in upd and not upd["name"]:
        return {}, {}, {}, "The restaurant needs a name."
    for k, (default, lo, hi) in B.SETTINGS.items():
        if k in data:
            upd[k] = _int(data[k], lo, hi, default)
    if "slug" in data:
        slug = B.slugify(data["slug"])
        other = app_tables.restaurants.get(slug=slug)
        if (other is not None and other != r) or (slug != r["slug"] and B.slug_reserved(slug, r)):
            return {}, {}, {}, "The booking link “%s” is taken. Try another." % slug
        upd["slug"] = slug
    if "timezone" in data:
        if not B.valid_timezone(data["timezone"]):
            return {}, {}, {}, "Unknown time zone: %s" % data["timezone"]
        upd["timezone"] = data["timezone"]
    if "accepting" in data:
        upd["accepting"] = bool(data["accepting"])
    if "emails_on" in data:
        upd["emails_on"] = bool(data["emails_on"])
    if "language" in data:
        upd["language"] = data["language"] if data["language"] in B.LANGS else "en"
    if "languages" in data:
        upd["languages"] = [x for x in B.LANGS if x in (data["languages"] or [])]
    if upd.get("notify_email") and not EMAIL_RE.match(str(upd["notify_email"])):
        return {}, {}, {}, "The alert email address doesn't look right."
    if "legacy_id" in data:
        old = str(data["legacy_id"] or "").strip().lower()
        if old != (r["legacy_id"] or "") and not _user()["is_admin"]:
            # the old ID decides which restaurant the old website code and the import write to: an admin sets it
            return {}, {}, {}, "The old PlanPlate ID is set by PlanPlate when a restaurant is moved over. Write to us to change it."
        if old and not re.match(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", old):
            return {}, {}, {}, "The old PlanPlate ID looks like a022c1f9-7cc3-44ce-9523-0952a8b6f8be (from your old website code)."
        other = app_tables.restaurants.get(legacy_id=old) if old else None
        if other is not None and other != r:
            return {}, {}, {}, "Another restaurant already uses that old PlanPlate ID."
        upd["legacy_id"] = old or None
    if "form_notes" in data:  # the guest note in other languages; empty = the main note is shown
        upd["form_notes"] = {k: str(v).strip()[:600] for k, v in dict(data["form_notes"] or {}).items() if k in B.LANGS and str(v or "").strip()}
    if "over_capacity" in data:
        upd["over_capacity"] = data["over_capacity"] if data["over_capacity"] in B.OVER_CAPACITY else "review"
    flags = {c: bool(data[c]) for c in ("review_notes", "review_no_shows") if c in data}
    rules = {}
    for k, (default, lo, hi) in B.RULES.items():
        if k in data:
            if default is None and (data[k] is None or str(data[k]).strip() == ""):
                rules[k] = None  # left empty = back to the standard level (not 0, which would send every request to staff)
            else:
                rules[k] = _int(data[k], lo, hi, default if default is not None else 0)
    return upd, flags, rules, None


@anvil.server.callable(require_user=True)
def save_settings(rid, data):
    r = _rest(rid, "manager")
    data = dict(data or {})
    upd, flags, rules, err = _settings_changes(r, data)
    if err:
        return {"ok": False, "error": err}
    r.update(**upd)
    for col, label in (("review_notes", "Read requests first"), ("review_no_shows", "Guests who missed a booking before")):
        if col in flags and flags[col] != B.flag(r, col):
            try:  # its own write: the column is new, and the other settings must save even before the database has it
                r[col] = flags[col]
            except Exception:
                return {"ok": False, "error": "Your other settings are saved. “%s” needs a database update: open the app in "
                                              "the Anvil editor and accept the schema change, then try again." % label}
    if rules and any(B.rules(r).get(k) != v for k, v in rules.items()):
        try:
            r["rules"] = dict(B.rules(r), **rules)
        except Exception:
            return {"ok": False, "error": "Your other settings are saved. “%s” needs a database update: open the app in the "
                                          "Anvil editor and accept the schema change, then try again." % RULE_LABELS[sorted(rules)[0]]}
    d = _draft(r)
    if d.get("settings"):  # saved for real: nothing of this is a draft any more
        rest = {k: v for k, v in d["settings"].items() if k not in data}
        try:
            r["draft"] = dict(d, settings=rest) if (rest or d.get("site")) else None
        except Exception:
            pass
    return {"ok": True, "settings": _settings_view(r), "nav": _nav(r)}


# ---------------------------------------------------------------- opening hours
def _period_view(p):
    return {"id": p.get_id(), "name": p["name"] or "", "start": B.iso(p["start"]), "end": B.iso(p["end"]),
            "keeps_hours": p["week"] is None,
            "week": {str(i): B.intervals_text(B.clean_intervals((p["week"] or {}).get(str(i), []))) for i in range(7)}}


def _special_view(s):
    return {"id": s.get_id(), "date": B.iso(s["date"]), "label": s["label"] or "", "closed": bool(s["closed"]),
            "hours": B.intervals_text(B.clean_intervals(s["hours"])), "no_online": bool(s["no_online"]) and not s["closed"]}


def _calendar(ctx, first):
    """Every day of the month that starts at `first`, with its hours and where they come from."""
    out, d = [], first
    while d.month == first.month:
        iv, src = B.day_hours(ctx, d)
        out.append({"date": d.isoformat(), "hours": B.intervals_text(iv), "kind": src["kind"], "label": src["label"],
                    "period_id": src.get("id")})
        d += timedelta(days=1)
    return out


@anvil.server.callable(require_user=True)
def get_hours(rid, month=None):
    r = _rest(rid, "manager")
    ctx = B.Ctx(r)
    today = B.local_now(r).date()
    try:
        first = B.parse_date((month or "")[:7] + "-01")
    except ValueError:
        first = today.replace(day=1)
    periods = sorted([p for p in ctx.periods if p["start"] is None and p["end"] is None and p["week"] is not None], key=B._created_key)
    specials = sorted(ctx.specials.values(), key=lambda s: s["date"])
    return {"nav": _nav(r), "today": today.isoformat(), "month": first.isoformat()[:7],
            "periods": [_period_view(p) for p in periods],
            "special_periods": len([p for p in ctx.periods if p["start"] is not None or p["end"] is not None]),
            "specials": [_special_view(s) for s in specials if s["date"] >= today - timedelta(days=30)],
            "past_specials": len([s for s in specials if s["date"] < today - timedelta(days=30)]),
            "calendar": _calendar(ctx, first)}


def _clean_week(week):
    out = {}
    for i in range(7):
        iv = B.clean_intervals((week or {}).get(str(i)) or [])
        out[str(i)] = B.intervals_text(iv)
    return out


@anvil.server.callable(require_user=True)
def save_period(rid, data, month=None):
    r = _rest(rid, "manager")
    data = dict(data or {})
    name = str(data.get("name") or "").strip()[:60] or "Opening hours"
    try:
        start = B.parse_date(data["start"]) if data.get("start") else None
        end = B.parse_date(data["end"]) if data.get("end") else None
    except ValueError:
        return {"ok": False, "error": "Check the dates."}
    if start and end and end < start:
        return {"ok": False, "error": "The end date is before the start date."}
    fields = {"name": name, "start": start, "end": end, "week": _clean_week(data.get("week"))}
    if data.get("id"):
        _child(app_tables.periods, r, data["id"]).update(**fields)
    else:
        app_tables.periods.add_row(restaurant=r, created=B.now_utc(), **fields)
    return dict(get_hours(rid, month), ok=True)


@anvil.server.callable(require_user=True)
def delete_period(rid, pid, month=None):
    r = _rest(rid, "manager")
    _child(app_tables.periods, r, pid).delete()
    return dict(get_hours(rid, month), ok=True)


@anvil.server.callable(require_user=True)
def save_special(rid, data, month=None):
    """One special day, or the same hours for every date from `date` to `to` (at most 62 days)."""
    r = _rest(rid, "manager")
    data = dict(data or {})
    try:
        d = B.parse_date(data.get("date"))
        to = B.parse_date(data["to"]) if data.get("to") else d
    except ValueError:
        return {"ok": False, "error": "Pick a date."}
    if to < d or (to - d).days > 61:
        return {"ok": False, "error": "A range of special days can be up to 62 days long."}
    closed = bool(data.get("closed"))
    hours = B.intervals_text(B.clean_intervals(data.get("hours")))
    if not closed and not hours:
        return {"ok": False, "error": "Add opening hours, or mark the day as closed."}
    fields: dict = {"label": str(data.get("label") or "").strip()[:60], "closed": closed, "hours": [] if closed else hours,
                    "no_online": bool(data.get("no_online")) and not closed}
    if data.get("id") and to == d:
        row = _child(app_tables.special_days, r, data["id"])
        clash = app_tables.special_days.get(restaurant=r, date=d)
        if clash is not None and clash != row:  # never deleted quietly: it may carry its own menu and room
            return {"ok": False, "error": "Another special day is already on that date. Edit or remove it first."}
        row.update(date=d, **fields)
    else:
        day = d
        while day <= to:
            row = app_tables.special_days.get(restaurant=r, date=day)
            if row is None:
                app_tables.special_days.add_row(restaurant=r, date=day, **fields)
            else:
                row.update(**fields)
            day += timedelta(days=1)
    return dict(get_hours(rid, month), ok=True)


@anvil.server.callable(require_user=True)
def delete_special(rid, sid, month=None):
    r = _rest(rid, "manager")
    _child(app_tables.special_days, r, sid).delete()
    return dict(get_hours(rid, month), ok=True)


# ---------------------------------------------------------------- tables and layout
def _open_hours(ctx):
    """The hours of the day the restaurant is ever open (for the layout hour strip)."""
    hours = set()
    weeks = [p["week"] or {} for p in ctx.periods] + [{"x": s["hours"]} for s in ctx.specials.values() if not s["closed"]]
    for w in weeks:
        for iv in w.values():
            for o, c in B.clean_intervals(iv):
                hours |= set(range(o // 60, (c + 59) // 60))
    return sorted(h for h in hours if 0 <= h <= 23) or list(range(11, 23))


def _upcoming(r, first=None, last=None):
    """Bookings that hold a table, from today on (or between two dates, never before today)."""
    today = B.local_now(r).date()
    first = max(first or today, today)
    when = q.between(first, last, max_inclusive=True) if last is not None else q.greater_than_or_equal_to(first)
    return [x for x in app_tables.reservations.search(restaurant=r, date=when) if x["status"] in B.ACTIVE]


def booked_at(r, tids, first=None, last=None, minutes=None):
    """How many upcoming bookings sit at any of these tables (on those dates; minutes = (from, until) of the day)."""
    tids = set(tids or [])
    if not tids or (last is not None and last < B.local_now(r).date()):
        return 0
    n = 0
    for x in _upcoming(r, first, last):
        s = int(x["start_min"] or 0)
        if minutes is not None and not (s < int(minutes[1]) and int(minutes[0]) < s + int(x["duration"] or 0)):
            continue
        if tids & set(x["tables"] or []):
            n += 1
    return n


def _unseat(r, t, why):
    """Table t is gone (deleted, or switched off): the bookings from today on that sat there lose it and get a history
    line, so they show under "No table" for staff to seat again. Returns how many bookings that is."""
    tid, n = t.get_id(), 0
    today = B.local_now(r).date()
    for x in app_tables.reservations.search(restaurant=r, date=q.greater_than_or_equal_to(today)):
        if tid not in (x["tables"] or []):
            continue
        x["tables"] = [i for i in x["tables"] if i != tid]
        if x["status"] in B.ACTIVE:  # a cancelled or finished one just forgets the table (it may be brought back later)
            B.add_history(x, "staff", "Table %s %s: this booking needs a new table" % (t["name"], why))
            n += 1
    return n


def _tables_reply(r):
    ctx = B.Ctx(r)
    held = {}  # table id -> how many upcoming bookings sit there (asked before a table is deleted or switched off)
    for x in _upcoming(r):
        for i in x["tables"] or []:
            held[i] = held.get(i, 0) + 1
    return {"ok": True, "nav": _nav(r), "tables": [dict(B.table_view(t), upcoming=held.get(t.get_id(), 0)) for t in ctx.all_tables],
            "joins": [B.join_view(j) for j in ctx.joins], "open_hours": _open_hours(ctx),
            "seats": ctx.total_seats, "usual_seats": B.usual_seats(ctx), "today_weekday": B.local_now(r).date().weekday(),
            "now_hour": B.local_now(r).hour, "today": B.local_now(r).date().isoformat(),
            "duration_min": B.setting(r, "duration_min")}


def setup_view(s):
    """A room set-up for the browser: {layout, groups, removed, label, kind}, or None for the standard layout."""
    if s is None:
        return None
    if isinstance(s, dict):
        return {"layout": s.get("layout") or {}, "groups": s.get("groups") or [], "removed": s.get("removed") or [],
                "label": s.get("label") or "", "kind": s.get("kind") or ""}
    return {"layout": s["layout"] or {}, "groups": s["groups"] or [], "removed": s["removed"] or [],
            "label": s["title"] or "Event", "kind": "event"}


def room_notes(ctx, d):
    """Every room change on date d for the waiters: [{label, kind, when, changes}] (special day or period all day,
    events during their hours)."""
    out = []
    s = B.day_setup(ctx, d)
    if s is not None:
        ch = B.room_changes(ctx, s)
        out.append({"label": s.get("label") or "", "kind": s.get("kind"), "when": "All day", "changes": ch})
    for e in B.events_on(ctx, d):
        if e["layout"] is not None:
            out.append({"label": e["title"] or "Event", "kind": "event",
                        "when": "%s–%s" % (B.hm(int(e["start_min"] or 0)), B.hm(int(e["end_min"] or 0))),
                        "changes": B.room_changes(ctx, e)})
    return out


@anvil.server.callable(require_user=True)
def get_room_on(rid, day, time_text="19:00"):
    """Tables & layout -> "Show the room on a date": the room at that time, where it comes from, and the list of changes
    the waiters make (compared with the standard layout)."""
    r = _rest(rid)
    ctx = B.Ctx(r)
    try:
        d, t = B.parse_date(day), B.parse_hm(time_text or "19:00")
    except ValueError:
        return {"ok": False, "error": "Pick a date and a time."}
    s = B.setup_at(ctx, d, t)
    iv, src = B.day_hours(ctx, d)
    # the standard joins in force then (a special day's or period's room keeps the ones it doesn't touch)
    joins = [{"tables": u["ids"], "seats": u["seats"]} for u in B.units_at(ctx, d, t) if u["join_id"]]
    return {"ok": True, "date": d.isoformat(), "time": B.hm(t), "setup": setup_view(s), "changes": B.room_changes(ctx, s), "joins": joins,
            "seats": B.seats_at(ctx, d, t), "usual_seats": B.usual_seats(ctx), "open": B.is_open_at(ctx, d, t),
            "hours": B.intervals_text(iv), "hours_label": src["label"], "notes": room_notes(ctx, d),
            "busy": sorted(B.busy_ids(ctx, d, t, B.setting(r, "duration_min")))}


@anvil.server.callable(require_user=True)
def get_tables(rid):
    return _tables_reply(_rest(rid, "manager"))


def _free_spot(existing):
    """Where a new table goes on the floor plan (x, y in %, the table's centre): the first spot on a roomy grid
    that no table is near, so new tables don't land on top of each other (or on one the manager moved there)."""
    taken = [(float(t["x"] or 0), float(t["y"] or 0)) for t in existing]
    for y in (14, 38, 62, 86):
        for x in (12, 30, 48, 66, 84):
            if all(abs(x - tx) >= 14 or abs(y - ty) >= 18 for tx, ty in taken):
                return float(x), float(y)
    n = len(existing)  # the room is full: stagger near the middle so the new table is easy to spot and drag
    return float(40 + (n * 3) % 20), float(40 + (n * 5) % 20)


@anvil.server.callable(require_user=True)
def save_table(rid, data):
    r = _rest(rid, "manager")
    data = dict(data or {})
    existing = list(app_tables.dining_tables.search(restaurant=r))
    fields = {}
    if "name" in data or not data.get("id"):
        name = str(data.get("name") or "").strip()[:20]
        if not name:  # the first free T<n> (counting tables would repeat a name after a delete)
            names = set(t["name"].lower() for t in existing)
            name = next("T%d" % n for n in range(1, len(existing) + 2) if ("t%d" % n) not in names)
        if any(t["name"].lower() == name.lower() and t.get_id() != data.get("id") for t in existing):
            return {"ok": False, "error": "There is already a table called %s." % name}
        fields["name"] = name
    if "seats" in data or not data.get("id"):
        fields["seats"] = _int(data.get("seats"), 1, 60, 4)
    if "min_party" in data:
        fields["min_party"] = _int(data.get("min_party"), 1, 60, 1)
    if "shape" in data:
        fields["shape"] = data["shape"] if data["shape"] in B.SHAPES else "square"
    if "area" in data:
        fields["area"] = str(data.get("area") or "").strip()[:40]
    if "active" in data:
        fields["active"] = bool(data["active"])
    if "joinable" in data:
        fields["joinable"] = bool(data["joinable"])
    for k in ("x", "y"):
        if k in data:
            fields[k] = float(max(0, min(100, float(data[k] or 0))))
    if fields.get("min_party") and fields.get("seats") and fields["min_party"] > fields["seats"]:
        fields["min_party"] = fields["seats"]
    if data.get("id"):
        row = _child(app_tables.dining_tables, r, data["id"])
        off = fields.get("active") is False and row["active"] is not False
        row.update(**fields)
        if off:  # switched off: no booking can sit there any more
            n = _unseat(r, row, "was switched off")
            return dict(_tables_reply(r), unseated=n)
    else:
        fields.setdefault("shape", "square")
        fields.setdefault("min_party", 1)
        if "x" not in fields or "y" not in fields:
            fields["x"], fields["y"] = _free_spot(existing)
        last = max([int(t["position"] or 0) for t in existing] or [-1])  # after a delete, len() would repeat a position
        row = app_tables.dining_tables.add_row(restaurant=r, position=last + 1, active=True, area=fields.pop("area", ""), **fields)
        return dict(_tables_reply(r), new_id=row.get_id())
    return _tables_reply(r)


@anvil.server.callable(require_user=True)
def delete_table(rid, tid):
    r = _rest(rid, "manager")
    t = _child(app_tables.dining_tables, r, tid)
    for j in list(app_tables.table_joins.search(restaurant=r)):
        if tid in (j["tables"] or []):
            rest = [i for i in j["tables"] if i != tid]
            if len(rest) < 2:
                j.delete()
            else:
                j["tables"] = rest
    n = _unseat(r, t, "was removed")
    t.delete()
    return dict(_tables_reply(r), unseated=n)


@anvil.server.callable(require_user=True)
def save_positions(rid, positions):
    r = _rest(rid, "manager")
    mine = {t.get_id(): t for t in app_tables.dining_tables.search(restaurant=r)}
    for p in positions or []:
        t = mine.get(p.get("id"))
        if t is not None:
            t.update(x=float(max(0, min(100, float(p.get("x") or 0)))), y=float(max(0, min(100, float(p.get("y") or 0)))))
    return {"ok": True}


@anvil.server.callable(require_user=True)
def save_join(rid, data):
    """Join two or more tables into one bookable table for some hours of the day, on some weekdays."""
    return _save_join(_rest(rid, "manager"), dict(data or {}))


@tables.in_transaction
def _save_join(r, data):
    # in a transaction, so two quick saves can't both pass the overlap check below
    ctx = B.Ctx(r)
    ids = [i for i in dict.fromkeys(data.get("tables") or []) if i in {t.get_id() for t in ctx.all_tables}]
    if len(ids) < 2:
        return {"ok": False, "error": "Pick at least two tables to join."}
    hours = sorted({_int(h, 0, 23) for h in (data.get("hours") or [])})
    days = sorted({_int(d, 0, 6) for d in (data.get("days") or [])})
    if len(days) == 7:
        days = []
    if not hours:
        if data.get("id"):  # no hours left: the join is gone (the tables are split all day)
            _child(app_tables.table_joins, r, data["id"]).delete()
            return _tables_reply(r)
        return {"ok": False, "error": "Pick the hours when these tables are joined."}
    names = {t.get_id(): t["name"] for t in ctx.all_tables}
    for j in ctx.joins:
        if j.get_id() == data.get("id"):
            continue
        shared = set(ids) & set(j["tables"] or [])
        both_hours = set(hours) & set(j["hours"] or [])
        jd = set(j["days"] or range(7))
        both_days = (set(days) or set(range(7))) & jd
        if shared and both_hours and both_days:
            h, d = min(both_hours), min(both_days)
            return {"ok": False, "error": "%s is already joined with other tables at %02d:00 on %s. Change that join first." % (
                names[sorted(shared)[0]], h, B.DAY_NAMES[d])}
    default_seats = sum(int(ctx.by_id[i]["seats"] or 0) if i in ctx.by_id else 0 for i in ids)
    fields = {"tables": ids, "hours": hours, "days": days, "seats": _int(data.get("seats"), 1, 200, default_seats or 2),
              "label": str(data.get("label") or "").strip()[:30]}
    if data.get("id"):
        _child(app_tables.table_joins, r, data["id"]).update(**fields)
    else:
        app_tables.table_joins.add_row(restaurant=r, created=B.now_utc(), **fields)
    return _tables_reply(r)


@anvil.server.callable(require_user=True)
def delete_join(rid, jid):
    r = _rest(rid, "manager")
    _child(app_tables.table_joins, r, jid).delete()
    return _tables_reply(r)


@anvil.server.callable(require_user=True)
def test_party(rid, day, time_text, party):
    """Tables & layout -> "Try a big party": what PlanPlate would do with a party of N on that day and time, with the
    bookings already made. {kind: "table" | "join" | "move" | "none" | "closed", text, ids, moves}."""
    r = _rest(rid, "manager")
    ctx = B.Ctx(r)
    try:
        d, t = B.parse_date(day), B.parse_hm(time_text)
    except ValueError:
        return {"ok": False, "error": "Pick a date and a time."}
    party = _int(party, 1, 200, 8)
    dur = B.duration_for(r, party)
    unit, plan = B.seat_party(ctx, d, t, party, dur)
    closed = not B.is_open_at(ctx, d, t)
    if unit is not None:
        out = {"kind": "table", "ids": unit["ids"], "moves": [],
               "text": "%s fits %d guests (%d seats). The booking confirms itself unless your approval rules say otherwise." % (unit["label"], party, unit["seats"])}
    elif plan is not None:
        out = {"kind": "move" if plan["moves"] else "join", "ids": plan["ids"], "moves": plan["moves"],
               "text": plan["text"] + " Online, this booking waits for your approval; approving it does the move for you." if plan["moves"]
               else plan["text"] + " Online, this booking waits for your approval."}
    else:
        out = {"kind": "none", "ids": [], "moves": [],
               "text": "No room for %d at %s: no free table fits, and no free joinable tables stand next to each other. "
                       "Tick more tables as joinable, move them closer on the plan, or take this party by phone." % (party, B.hm(t))}
    out.update(ok=True, closed=closed, busy=sorted(B.busy_ids(ctx, d, t, dur)), bookings=len([x for x in ctx.reservations(d)
               if int(x["start_min"] or 0) < t + dur and t < int(x["start_min"] or 0) + int(x["duration"] or 0)]))
    if closed:
        out["text"] = "Closed at that time. " + out["text"]
    return out


# ---------------------------------------------------------------- reservations
def _analysis(ctx, x):
    """What a manager needs to decide on a pending request."""
    d, t, dur, party = x["date"], int(x["start_min"]), int(x["duration"] or 0), int(x["party"] or 0)
    pct_without = B.occupancy(ctx, d, t, dur, exclude=x)
    alts = B.free_units(ctx, d, t, party, dur, exclude=x)
    level, usual = B.auto_level(ctx, d, t)
    return {"pct_without": pct_without, "pct_with": B.occupancy(ctx, d, t, dur), "free_units": len(alts),
            "threshold": B.setting(ctx.r, "auto_threshold"), "max_auto_party": B.setting(ctx.r, "max_auto_party"),
            "level": level, "taken_without": B.taken_seats(ctx, d, t, dur, exclude=x), "seats_then": B.seats_at(ctx, d, t),
            "plan": (B.plan_of(x) or {}).get("text") or ""}


def _with_guests(r, views, idx=None):
    """Add each guest's visits, no-shows, tags and note (the guest book) to reservation views. idx = the guest index
    when the caller already built it (it reads every booking of the restaurant: once per request is plenty)."""
    from . import Guests
    idx = Guests.index(r) if idx is None else idx
    for v in views:
        v["guest"] = Guests.badge(idx.get(Guests.key_of(v.get("email"), v.get("phone"), v.get("name"))))
    return views


@anvil.server.callable(require_user=True)
def get_day(rid, day=None):
    r = _rest(rid)
    ctx = B.Ctx(r)
    now = B.local_now(r)
    try:
        d = B.parse_date(day) if day else now.date()
    except ValueError:
        d = now.date()
    iv, src = B.day_hours(ctx, d)
    rows = sorted(app_tables.reservations.search(restaurant=r, date=d), key=lambda x: (int(x["start_min"] or 0), B._created_key(x)))
    live = [x for x in rows if x["status"] in B.ACTIVE or x["status"] == "done"]
    step = B.setting(r, "slot_min")
    curve: list = []
    peak: dict = {"pct": 0, "time": None}
    lo = min([o for o, c in iv] + [int(x["start_min"]) for x in live]) if (iv or live) else None
    hi = max([c for o, c in iv] + [int(x["start_min"]) + int(x["duration"] or 0) for x in live]) if (iv or live) else None
    if lo is not None:
        t = lo
        while t < hi:
            ids = B.busy_ids(ctx, d, t, 1)
            seats = sum(int(ctx.by_id[i]["seats"] or 0) for i in ids if i in ctx.by_id)
            pct = int(round(100.0 * seats / ctx.total_seats)) if ctx.total_seats else 0
            curve.append({"time": B.hm(t), "pct": pct, "guests": sum(int(x["party"] or 0) for x in live
                                                                     if int(x["start_min"]) <= t < int(x["start_min"]) + int(x["duration"] or 0))})
            if pct > peak["pct"]:
                peak = {"pct": pct, "time": B.hm(t)}
            t += step
    pending = []
    for x in sorted(_pending(r), key=lambda x: (x["date"], int(x["start_min"] or 0))):
        v = B.reservation_view(x, ctx, staff=True)
        v["analysis"] = _analysis(ctx, x)  # ctx loads each date's reservations on first use
        pending.append(v)
    from . import Guests
    idx = Guests.index(r)
    pending = _with_guests(r, pending, idx)
    cancels, cancel_rows = [], sorted(_cancel_requests(r), key=lambda x: (x["date"], int(x["start_min"] or 0)))
    for x in cancel_rows:
        v = B.reservation_view(x, ctx, staff=True)
        why = (v.get("cancel_request") or {}).get("why")
        v["cancel_why"] = ("A party of %d: large groups are cancelled by staff." % v["party"]) if why == "big" else \
            "Less than %d hours before the visit." % B.rule(r, "cancel_review_h")
        v["late_cancel"] = B.late_cancel(x)
        cancels.append(v)
    from . import Waitlist
    waitlist = Waitlist.day_view(r, ctx, d, now)  # None while the live database has no waitlist table yet
    return {
        "nav": _nav(r), "date": d.isoformat(), "today": now.date().isoformat(),
        "now_min": now.hour * 60 + now.minute if d == now.date() else None,
        "clock": now.hour * 60 + now.minute,  # the restaurant's time right now, whichever day is shown (walk-ins)
        "weekday": B.DAY_NAMES[d.weekday()], "hours": B.intervals_text(iv), "hours_label": src["label"], "hours_kind": src["kind"],
        "tables": [B.table_view(t) for t in ctx.tables], "seats": ctx.total_seats,
        "reservations": _with_guests(r, [B.reservation_view(x, ctx, staff=True) for x in rows], idx),
        "summary": {"bookings": len(live), "covers": sum(int(x["party"] or 0) for x in live), "peak": peak,
                    "pending_today": len([x for x in live if x["status"] == "pending"])},
        "curve": curve, "pending": pending, "cancels": cancels, "rooms": room_notes(ctx, d),
        "stamp": _stamp(rows, _pending(r) + cancel_rows, len(waitlist or []), now.date()),
        "waitlist": waitlist, "waitlist_on": waitlist is not None, "can_remind": d >= now.date(),
        "events": [{"id": e.get_id(), "title": e["title"] or "", "start": B.hm(int(e["start_min"] or 0)), "end": B.hm(int(e["end_min"] or 0)),
                    "kind": e["kind"] or "public", "blocks": bool(e["blocks"]), "guests": int(e["guests"] or 0),
                    "setup": e["layout"] is not None} for e in B.events_on(ctx, d)],
        "settings": {"duration_min": B.setting(r, "duration_min"), "dur_small": B.duration_for(r, 2),
                     "dur_large": B.duration_for(r, 6), "slot_min": step, "auto_threshold": B.setting(r, "auto_threshold")},
    }


def _stamp(rows, pending, waiting=0, today=None):
    """A fingerprint of a day's bookings plus everything waiting for approval and the day's waitlist. The Reservations
    page (the screen at the host stand) asks for it once a minute and reloads, with a chime, only when it changed.
    `newest` = when the latest booking or request was made (a new one chimes even when another left the list in the same
    minute); `today` = the restaurant's date, so a screen left on overnight moves on to the new day."""
    both = list(rows) + list(pending)
    stamps = [B.iso(x["updated"] or x["created"]) or "" for x in both]
    made = [B.iso(x["created"]) or "" for x in both]
    return {"bookings": len([x for x in rows if x["status"] in B.ACTIVE or x["status"] == "done"]),
            "pending": len(pending), "rows": len(rows), "last": max(stamps) if stamps else "", "waitlist": int(waiting),
            "newest": max(made) if made else "", "today": B.iso(today) if today else ""}


@anvil.server.callable(require_user=True)
def get_day_stamp(rid, day=None):
    r = _rest(rid)
    try:
        d = B.parse_date(day) if day else B.local_now(r).date()
    except ValueError:
        d = B.local_now(r).date()
    from . import Waitlist
    return _stamp(list(app_tables.reservations.search(restaurant=r, date=d)), _pending(r) + _cancel_requests(r), Waitlist.count(r, d),
                  B.local_now(r).date())


@anvil.server.callable(require_user=True)
def get_upcoming(rid, days=30):
    """Every booking still to come (today onwards) that holds a table, soonest first: the Reservations page's
    "Upcoming" list."""
    r = _rest(rid)
    ctx = B.Ctx(r)
    today = B.local_now(r).date()
    last = today + timedelta(days=_int(days, 1, 120, 30))
    rows = [x for x in app_tables.reservations.search(restaurant=r, date=q.between(today, last, max_inclusive=True))
            if x["status"] in B.ACTIVE]
    rows.sort(key=lambda x: (x["date"], int(x["start_min"] or 0), B._created_key(x)))
    more = len(rows) > 300
    return {"today": today.isoformat(), "days": (last - today).days, "more": more,
            "reservations": _with_guests(r, [B.reservation_view(x, ctx, staff=True) for x in rows[:300]])}


@anvil.server.callable(require_user=True)
def quick_walk_in(rid, party):
    """One tap at the host stand: a party that just walked in is seated now, at the best free table, or at free tables
    pushed together (the reply's `plan` says which), or without a table when none fits (the editor can fix that later).
    It never moves another guest's booking: nobody is there to agree to that in one tap. Staff can do this."""
    r = _rest(rid)
    now = B.local_now(r)
    step = max(5, B.setting(r, "slot_min"))
    party = _int(party, 1, 200, 2)
    data = {"date": now.date().isoformat(), "time": B.hm((now.hour * 60 + now.minute) // step * step), "party": party,
            "name": "Walk-in", "source": "walk_in", "status": "seated", "tables": "auto", "force": True, "no_moves": True}
    out = _save_reservation(r, data)
    if out.get("ok"):
        res = app_tables.reservations.get_by_id(out["id"])
        ids = set((res["tables"] if res is not None else None) or [])
        out["tables"] = [t["name"] for t in app_tables.dining_tables.search(restaurant=r) if t.get_id() in ids]
        out["day"] = get_day(rid, data["date"])
    return out


@anvil.server.callable(require_user=True)
def get_options(rid, day, time_text, party, duration, res_id=None):
    """Free tables for a time, for the booking editor's table picker."""
    r = _rest(rid)
    ctx = B.Ctx(r)
    try:
        d, t = B.parse_date(day), B.parse_hm(time_text)
    except ValueError:
        return {"ok": False, "error": "Pick a date and time."}
    party = _int(party, 1, 200, 2)
    dur = _int(duration, 15, 720, B.duration_for(r, party))
    exclude = _child(app_tables.reservations, r, res_id) if res_id else None
    units = B.free_units(ctx, d, t, party, dur, exclude)
    plan = None if units else B.plan_for(ctx, d, t, party, dur, exclude)
    return {"ok": True, "open": B.is_open_at(ctx, d, t), "pct": B.occupancy(ctx, d, t, dur, exclude),
            "units": [{"ids": u["ids"], "label": u["label"], "seats": u["seats"]} for u in units],
            "best": units[0]["ids"] if units else None, "plan": plan["text"] if plan else "",
            "past": _is_past(r, d, t), "times": _free_times(ctx, d, party, dur, exclude)}


def _is_past(r, d, t):
    """True when date d at minute t is already over (a slot's worth of grace, for the party walking in right now)."""
    now = B.local_now(r)
    start = datetime.combine(d, datetime.min.time()) + timedelta(minutes=int(t))
    return start < now - timedelta(minutes=max(15, B.setting(r, "slot_min")))


def _free_times(ctx, d, party, dur, exclude=None):
    """The day's start times for the booking editor, each "free" (a table fits), "join" (tables pushed together) or
    "full"; times already over are left out."""
    now = B.local_now(ctx.r)
    if d < now.date():
        return []
    out = []
    for t in B.start_times(ctx, d):
        if d == now.date() and t < now.hour * 60 + now.minute - 15:
            continue
        unit, plan = B.seat_party(ctx, d, t, party, dur, exclude)
        out.append({"time": B.hm(t), "state": "free" if unit else ("join" if plan else "full")})
    return out


@tables.in_transaction
def _save_reservation(r, data):
    ctx = B.Ctx(r)
    res = _child(app_tables.reservations, r, data["id"]) if data.get("id") else None
    try:
        d, t = B.parse_date(data.get("date")), B.parse_hm(data.get("time"))
    except ValueError:
        return {"ok": False, "error": "Pick a date and a time."}
    party = _int(data.get("party"), 1, 200, 2)
    dur = _int(data.get("duration"), 15, 720, B.duration_for(r, party))
    name = str(data.get("name") or "").strip()[:100]
    if not name:
        return {"ok": False, "error": "Enter the guest's name."}
    force = bool(data.get("force"))
    warnings = []
    status_in = data.get("status") if data.get("status") in B.STATUSES else None
    moved = res is None or res["date"] != d or int(res["start_min"] or 0) != t
    after_visit = (status_in or (res["status"] if res is not None else "")) in ("seated", "done", "no_show")
    if moved and not after_visit and data.get("source") != "walk_in" and _is_past(r, d, t):
        return {"ok": False, "error": "%s at %s has already passed. Pick a time that is still to come." % (d.isoformat(), B.hm(t))}
    if not B.is_open_at(ctx, d, t):
        warnings.append("The restaurant is closed at %s on %s." % (B.hm(t), d.isoformat()))
    chosen = data.get("tables")
    plan = None
    if chosen in (None, "auto", []):
        unit, plan = B.seat_party(ctx, d, t, party, dur, exclude=res)
        if plan is not None and plan.get("moves") and data.get("no_moves"):
            plan = None  # the one-tap walk-in: pushing free tables together is fine, moving someone else is not
        if unit is None and plan is None:
            if not force:
                return {"ok": False, "conflict": True, "error": "No free table fits %d guests at %s, and no free tables can be pushed together." % (party, B.hm(t))}
            ids = []
        elif unit is not None:
            ids = unit["ids"]
        else:
            ids = plan["ids"] if plan is not None else []
    else:
        valid = {x.get_id() for x in ctx.tables}
        ids = [i for i in chosen if i in valid]
        clash = set(ids) & B.busy_ids(ctx, d, t, dur, exclude=res)
        if clash:
            warnings.append("%s is already booked at that time." % ", ".join(ctx.by_id[i]["name"] for i in clash))
        seats = sum(int(ctx.by_id[i]["seats"] or 0) for i in ids)
        if seats and seats < party:
            warnings.append("The table seats %d, fewer than the %d guests." % (seats, party))
    if warnings and not force:
        return {"ok": False, "conflict": True, "error": " ".join(warnings) + " Save anyway?"}
    status = data.get("status") if data.get("status") in B.STATUSES else ("confirmed" if res is None else res["status"])
    source = data.get("source") if data.get("source") in B.SOURCES else ("phone" if res is None else res["source"])
    fields: dict = {"date": d, "start_min": t, "duration": dur, "party": party, "name": name, "tables": ids,
              "email": str(data.get("email") or "").strip()[:200], "phone": str(data.get("phone") or "").strip()[:40],
              "notes": str(data.get("notes") or "").strip()[:1000], "staff_note": str(data.get("staff_note") or "").strip()[:1000],
              "status": status, "source": source, "updated": B.now_utc()}
    if status != "pending":
        fields["review_reason"] = ""
    if plan is not None:
        err = B.apply_moves(ctx, plan)  # staff decide on the spot: the other booking moves now
        if err:
            return {"ok": False, "error": err}
    if plan is not None and plan["text"] not in fields["staff_note"]:
        fields["staff_note"] = (plan["text"] + " " + fields["staff_note"]).strip()[:1000]
    old_plan = B.plan_of(res) if res is not None else None
    same_seat = res is not None and not moved and int(res["party"] or 0) == party and set(res["tables"] or []) == set(ids)
    if res is None:
        if data.get("language") in B.LANGS:  # e.g. booked from the waitlist: the confirmation goes out in the guest's language
            fields["language"] = data["language"]
        res = app_tables.reservations.add_row(restaurant=r, token=B.new_token(), created=B.now_utc(), history=[],
                                              consent=False, capacity_pct=B.occupancy(ctx, d, t, dur), **fields)
        B.add_history(res, "staff", "Added by staff (%s)." % source.replace("_", "-"))
    else:
        before, day_before = res["status"], res["date"]
        res.update(**fields)
        B.add_history(res, "staff", "Edited by staff." + (" Status: %s → %s." % (before, status) if before != status else "") +
                      (" Moved to %s %s." % (d.isoformat(), B.hm(t)) if moved else ""), kind="moved" if moved else None)
        if moved or before != status:
            from . import Waitlist
            Waitlist.freed(r, day_before)
    if plan is not None:
        B.save_plan(res, plan)
    elif old_plan is not None and not same_seat:
        B.save_plan(res, None)  # staff gave it another time, size or table: the old plan's move must not run on approval
    return {"ok": True, "id": res.get_id(), "warnings": warnings, "plan": plan["text"] if plan else ""}


@anvil.server.callable(require_user=True)
def save_reservation(rid, data):
    r = _rest(rid)
    data = dict(data or {})
    prior = _child(app_tables.reservations, r, data["id"])["status"] if data.get("id") else None
    out = _save_reservation(r, data)
    if out.get("ok"):
        if data.get("waitlist_id"):  # booked from Reservations -> Waitlist: the entry leaves the list
            from . import Waitlist
            out["waitlist_booked"] = Waitlist.mark_booked(r, data["waitlist_id"], out["id"])
        if data.get("notify"):  # "Email the guest" ticked in the booking editor
            try:
                from . import Notify
                out["emailed"] = Notify.reservation_event(app_tables.reservations.get_by_id(out["id"]),
                                                          "changed" if data.get("id") else "created", before=prior)
            except Exception as e:
                print("notify failed:", e)
        # the day the page is showing (a booking for another day must not switch the host stand's screen)
        out["day"] = get_day(rid, data.get("view_day") or data.get("date"))
        out["date"] = data.get("date")
    return out


@anvil.server.callable(require_user=True)
def set_status(rid, res_id, status, day=None, expect=None):
    """Approve (confirmed), decline, cancel, seat, finish or reopen a reservation. expect = the status the screen showed:
    when someone else (the guest, another tablet) changed the booking meanwhile nothing is done and the reply says
    `stale`. day=False leaves the day's data out of the reply (Today loads its own)."""
    r = _rest(rid)
    if status not in B.STATUSES:
        return {"ok": False, "error": "Unknown status."}
    res = _child(app_tables.reservations, r, res_id)
    before = res["status"]

    def reply(**more):
        return dict({"ok": True, "day": None if day is False else get_day(rid, day or B.iso(res["date"])), "alerts": get_alerts()}, **more)

    if before == status or (expect and before != expect):
        return reply(stale=before != status, status=before)  # no second history line, no second email
    plan = B.plan_of(res)
    if before == "pending" and status == "confirmed" and plan and plan.get("moves"):
        err = B.apply_moves(B.Ctx(r), plan)  # approving does the move the plan needs
        if err:
            return {"ok": False, "error": err}
    if before == "pending" and status == "confirmed" and plan and plan.get("text") and plan["text"] not in (res["staff_note"] or ""):
        res["staff_note"] = (plan["text"] + " " + (res["staff_note"] or "")).strip()[:1000]  # the host stand sees it
    if status in B.ACTIVE and before not in B.ACTIVE:
        ctx = B.Ctx(r)
        clash = set(res["tables"] or []) & B.busy_ids(ctx, res["date"], int(res["start_min"]), int(res["duration"] or 0), exclude=res)
        if clash:
            unit = B.find_unit(ctx, res["date"], int(res["start_min"]), int(res["party"]), int(res["duration"] or 0), exclude=res)
            if unit is None:
                return {"ok": False, "error": "Its table has been given to someone else, and no other table fits. Edit the booking to pick a time or table."}
            res["tables"] = unit["ids"]
    res.update(status=status, updated=B.now_utc(), review_reason="" if status != "pending" else res["review_reason"])
    words = {"confirmed": "Approved" if before == "pending" else "Confirmed", "declined": "Declined", "cancelled": "Cancelled",
             "pending": "Marked as pending", "seated": "Seated", "done": "Marked as finished", "no_show": "Marked as a no-show"}
    reopened = status in B.ACTIVE and before not in B.ACTIVE  # restored: a cancellation request it had is settled
    B.add_history(res, "staff", "%s by staff." % words[status], kind="cancel_kept" if reopened else None)
    # undoing Finish or No-show (a wrong tap): the guest is at the table, no "your table is confirmed" email
    quiet = status == "confirmed" and before in ("seated", "done", "no_show")
    if not quiet:
        try:
            from . import Notify
            Notify.reservation_event(res, status, before=before)
        except Exception as e:
            print("notify failed:", e)
    if before in B.ACTIVE and status not in B.ACTIVE:
        from . import Waitlist
        Waitlist.freed(r, res["date"])
    return reply()


@anvil.server.callable(require_user=True)
def process_cancel(rid, res_id, keep=False, day=None):
    """A guest asked to cancel close to the visit (or for a large group): staff cancel it for real, or keep it (the
    guest is told either way)."""
    r = _rest(rid)
    res = _child(app_tables.reservations, r, res_id)
    if res["status"] not in B.ACTIVE or not B.history_flags(res)["cancel_request"]:
        return {"ok": False, "error": "This booking has no cancellation request any more."}
    before = res["status"]
    if keep:
        res["updated"] = B.now_utc()
        B.add_history(res, "staff", "Cancellation request turned down: the booking stays.", kind="cancel_kept")
        event = "cancel_kept"
    else:
        res.update(status="cancelled", updated=B.now_utc())
        B.add_history(res, "staff", "Cancelled by staff, as the guest asked.")
        event = "cancelled"
    try:
        from . import Notify
        Notify.reservation_event(res, event, before=before)
    except Exception as e:
        print("notify failed:", e)
    if event == "cancelled":
        from . import Waitlist
        Waitlist.freed(r, res["date"])
    return {"ok": True, "day": get_day(rid, day or B.iso(res["date"])), "alerts": get_alerts()}


# ---------------------------------------------------------------- team (owners, managers, staff)
def _team(r):
    owner, me = r["owner"], anvil.users.get_user()
    rows = [{"id": None, "email": owner["email"] if owner else "", "name": (owner["display_name"] or "") if owner else "",
             "role": "owner", "joined": True, "me": owner is not None and owner == me}]
    for m in sorted(app_tables.members.search(restaurant=r), key=B._created_key):
        rows.append({"id": m.get_id(), "email": m["email"] or "", "name": (m["user"]["display_name"] or "") if m["user"] else "",
                     "role": m["role"], "joined": m["user"] is not None, "me": m["user"] is not None and m["user"] == me})
    return rows


def _other_member(r, mid):
    """A team row a manager or owner may change: anyone's but their own (nobody locks themselves out)."""
    m = _child(app_tables.members, r, mid)
    if m["user"] is not None and m["user"] == _user():
        raise anvil.server.PermissionDenied("You can't change your own access. Ask the owner or another manager.")
    return m


@anvil.server.callable(require_user=True)
def get_team(rid):
    return {"ok": True, "team": _team(_rest(rid, "manager"))}


@anvil.server.callable(require_user=True)
def invite_member(rid, email, role="staff"):
    """Give someone access by email. They join with the link in the invitation email (#join/..., Accounts.claim_invite);
    a Google or confirmed account with that address sees the restaurant straight away. Inviting an address that
    hasn't joined yet sends the invitation again. Owners and managers can invite; staff (waiters, hosts) get the floor only: Today, Reservations, Guests."""
    r = _rest(rid, "manager")
    email = str(email or "").strip().lower()
    if not EMAIL_RE.match(email):
        return {"ok": False, "error": "Enter a valid email address."}
    if role not in ("manager", "staff"):
        return {"ok": False, "error": "Pick a role."}
    if r["owner"] and (r["owner"]["email"] or "").lower() == email:
        return {"ok": False, "error": "That's the owner's address."}
    from . import AdminAccess, common as C
    team = list(app_tables.members.search(restaurant=r))
    m = next((x for x in team if (x["email"] or "") == email), None)
    if m is not None and m["user"] is not None:
        return {"ok": False, "error": "%s already has access." % email}
    resent = m is not None  # still waiting for them: the same invitation goes out again (its link stays the same)
    if m is None:
        if len(team) >= 100:
            return {"ok": False, "error": "A restaurant can have up to 100 team members."}
        user = app_tables.users.get(email=email)
        if not AdminAccess.verified(user):  # nobody has proven that account's address: they join with the emailed link
            user = None
        m = app_tables.members.add_row(restaurant=r, email=email, user=user, role=role, invited_by=_user(), created=B.now_utc())
    elif m["role"] != role:
        m["role"] = role
    try:
        from . import Notify
        Notify.invite(r, email, role, _user(), C.invite_link(m))
    except Exception as e:
        print("invite email failed:", e)
    return {"ok": True, "team": _team(r), "resent": resent}


@anvil.server.callable(require_user=True)
def set_member_role(rid, mid, role):
    r = _rest(rid, "manager")
    if role not in ("manager", "staff"):
        return {"ok": False, "error": "Pick a role."}
    _other_member(r, mid)["role"] = role
    return {"ok": True, "team": _team(r)}


@anvil.server.callable(require_user=True)
def remove_member(rid, mid):
    r = _rest(rid, "manager")
    _other_member(r, mid).delete()
    return {"ok": True, "team": _team(r)}
