# Special — Server Module. The "Special days & periods" page (#special/<rid>, 2026-12-09): one place for everything that
# differs from the regular week. A special PERIOD (Summer terrace, Christmas weeks) or a special DAY (Christmas Eve,
# Valentine's Day) can change any of three things, each one independently:
#   hours  -> periods.week / special_days.hours+closed   (None = keep the hours that would apply anyway)
#   menu   -> periods.menu / special_days.menu           (a set menu: title, description, price, optional times)
#   room   -> periods.setup / special_days.setup         ({layout, groups, removed}: the table plan for those dates)
# What is true on a date: the regular settings, overridden by a special period, overridden by a special day; an event
# with its own menu or room overrides all of them during its hours (Booking.day_hours, special_menus, setup_at).
# The room is edited on the floor plan (Components/RoomEditor); the waiters get the list of changes (Booking.room_changes)
# on Today, the host stand and Tables & layout.
#   managers: get_special, save_special_day, save_special_period, delete_special_day, delete_special_period, save_special_room
from datetime import date, timedelta

import anvil.server
from anvil.tables import app_tables

from . import Booking as B
from .Portal import _child, _int, _nav, _rest, booked_at, setup_view


# ---------------------------------------------------------------- shared cleaning (also used by Board for events)
def clean_menu(data):
    """(menu dict or None, error) from the browser: {on, title, description, price, start, end}."""
    m = dict(data or {})
    if not m or not m.get("on", True):
        return None, None
    title = str(m.get("title") or "").strip()[:100]
    if not title:
        return None, "Give the set menu a name, e.g. Christmas Eve tasting menu."
    start, end = str(m.get("start") or "").strip(), str(m.get("end") or "").strip()
    if start or end:
        try:
            a, b = B.parse_hm(start), B.parse_hm(end, closing=True)
        except ValueError:
            return None, "Give the menu both times (from and until), or leave both empty for the whole day."
        if b <= a:
            return None, "The menu's end time must be after its start time."
        start, end = B.hm(a), B.hm(b % 1440)
    return {"title": title, "description": str(m.get("description") or "").strip()[:1500],
            "price": str(m.get("price") or "").strip()[:80], "start": start, "end": end}, None


def clean_setup(r, data):
    """(setup dict, error): table positions, tables pushed together, tables taken out. Only this restaurant's tables.
    Only the tables really moved keep a position (the browser sends one for every table): the others follow the standard
    floor plan, so moving a table there later doesn't turn up as a change for the waiters on every special day."""
    data = dict(data or {})
    ids = {t.get_id(): t for t in app_tables.dining_tables.search(restaurant=r)}
    layout = {}
    for tid, pos in (data.get("layout") or {}).items():
        if tid in ids:
            try:
                x, y = round(max(0.0, min(100.0, float(pos[0]))), 1), round(max(0.0, min(100.0, float(pos[1]))), 1)
            except (TypeError, ValueError, IndexError):
                continue
            t = ids[tid]  # "moved" as Booking.room_changes counts it: more than 2 away from its standard place
            if abs(x - float(t["x"] if t["x"] is not None else 10)) > 2 or abs(y - float(t["y"] if t["y"] is not None else 10)) > 2:
                layout[tid] = [x, y]
    removed = [i for i in dict.fromkeys(data.get("removed") or []) if i in ids]
    used, groups = set(removed), []
    for g in data.get("groups") or []:
        g = dict(g or {})
        tids = [i for i in dict.fromkeys(g.get("tables") or []) if i in ids]
        if len(tids) < 2:
            continue
        if used & set(tids):
            return None, "A table can be in only one group, and not in a group if it's taken out."
        used |= set(tids)
        groups.append({"tables": tids, "seats": _int(g.get("seats"), 1, 500, 2), "label": str(g.get("label") or "").strip()[:30]})
    return {"layout": layout, "groups": groups, "removed": removed}, None


def _set(row, **cols):
    """Write new columns one by one; False when the live database doesn't have them yet."""
    try:
        for k, v in cols.items():
            row[k] = v
        return True
    except Exception as e:
        print("special columns missing:", e)
        return False


SCHEMA = "Set menus and room changes need a database update: open the app in the Anvil editor and accept the schema change."


# ---------------------------------------------------------------- views
def _menu_view(m):
    return dict(m) if m else None


def _day_view(ctx, s):
    closed, hours = bool(s["closed"]), s["hours"]
    mode = "closed" if closed else ("same" if hours is None else "hours")
    setup = B.setup_of(s)
    return {"id": s.get_id(), "date": B.iso(s["date"]), "label": s["label"] or "", "mode": mode,
            "hours": B.intervals_text(B.clean_intervals(hours)) if mode == "hours" else [],
            "no_online": bool(s["no_online"]) and not closed, "menu": _menu_view(B.menu_of(s)),
            "room": setup_view(setup), "changes": B.room_changes(ctx, setup)}


def _period_view(ctx, p, today):
    setup = B.setup_of(p)
    return {"id": p.get_id(), "name": p["name"] or "", "start": B.iso(p["start"]), "end": B.iso(p["end"]),
            "mode": "same" if p["week"] is None else "hours",
            "week": {str(i): B.intervals_text(B.clean_intervals((p["week"] or {}).get(str(i), []))) for i in range(7)},
            "menu": _menu_view(B.menu_of(p)), "room": setup_view(setup), "changes": B.room_changes(ctx, setup),
            "past": bool(p["end"] and p["end"] < today), "now": bool((p["start"] or date.min) <= today <= (p["end"] or date.max))}


def _calendar(ctx, first, menus):
    out, d = [], first
    days = ctx.specials
    while d.month == first.month:
        iv, src = B.day_hours(ctx, d)
        sp = days.get(d)
        per = B.period_for([p for p in ctx.periods if p["start"] is not None or p["end"] is not None], d)
        on = B.specials_on(menus, d)
        out.append({"date": d.isoformat(), "hours": B.intervals_text(iv), "closed": not iv, "label": src["label"],
                    "day": sp.get_id() if sp is not None else None, "day_label": (sp["label"] or "Special day") if sp is not None else "",
                    "period": per.get_id() if per is not None else None, "period_name": (per["name"] or "") if per is not None else "",
                    "events": [e["title"] or "Event" for e in B.events_on(ctx, d)], "menu": on[0]["title"] if on else "",
                    "room": B.day_setup(ctx, d) is not None or any(e["layout"] is not None for e in B.events_on(ctx, d))})
        d += timedelta(days=1)
    return out


def _reply(r, month=None):
    ctx = B.Ctx(r)
    today = B.local_now(r).date()
    try:
        first = B.parse_date((month or "")[:7] + "-01")
    except ValueError:
        first = today.replace(day=1)
    days = sorted(ctx.specials.values(), key=lambda s: s["date"])
    periods = sorted([p for p in ctx.periods if p["start"] is not None or p["end"] is not None],
                     key=lambda p: (p["start"] or date.min, B._created_key(p)))
    menus = B.special_menus(r, ctx)
    return {"ok": True, "nav": _nav(r), "today": today.isoformat(), "month": first.isoformat()[:7],
            "days": [_day_view(ctx, s) for s in days if s["date"] >= today - timedelta(days=1)],
            "past_days": len([s for s in days if s["date"] < today - timedelta(days=1)]),
            "periods": [_period_view(ctx, p, today) for p in periods if not (p["end"] and p["end"] < today - timedelta(days=60))],
            "calendar": _calendar(ctx, first, menus),
            "events": [{"id": e.get_id(), "title": e["title"] or "", "date": B.iso(e["date"]), "start": B.hm(int(e["start_min"] or 0)),
                        "end": B.hm(int(e["end_min"] or 0)), "menu": (B.menu_of(e) or {}).get("title") or "", "room": e["layout"] is not None}
                       for e in ctx.events if e["date"] >= today][:12],
            "tables": [B.table_view(t) for t in ctx.tables], "joins": [B.join_view(j) for j in ctx.joins],
            "seats": ctx.total_seats, "usual_seats": B.usual_seats(ctx), "regular": _regular_week(ctx)}


def _regular_week(ctx):
    p = next((x for x in ctx.periods if x["start"] is None and x["end"] is None and x["week"] is not None), None)
    return {str(i): B.intervals_text(B.clean_intervals(((p["week"] if p else None) or {}).get(str(i), []))) for i in range(7)}


def next_special(r):
    """For the bar above the restaurant tabs: the special period running now, or the next special day/period
    ({"label", "when", "count"}), or None."""
    try:
        today = B.local_now(r).date()
        found = []
        for s in app_tables.special_days.search(restaurant=r):
            if s["date"] and today <= s["date"] <= today + timedelta(days=60):
                found.append((s["date"], s["label"] or "Special day", s["date"].isoformat()))
        for p in app_tables.periods.search(restaurant=r):
            if p["start"] is None and p["end"] is None:
                continue
            if (p["end"] or date.max) >= today and (p["start"] or date.min) <= today + timedelta(days=60):
                found.append((max(p["start"] or today, today), p["name"] or "Special period",
                              "%s – %s" % (B.iso(p["start"]) or "", B.iso(p["end"]) or "")))
        if not found:
            return None
        found.sort()
        return {"label": found[0][1], "date": found[0][0].isoformat(), "when": found[0][2], "count": len(found)}
    except Exception as e:
        print("next_special:", e)
        return None


# ---------------------------------------------------------------- callables
@anvil.server.callable(require_user=True)
def get_special(rid, month=None):
    return _reply(_rest(rid, "manager"), month)


def _hours_of(data):
    """(closed, hours or None, error) for a special day from the dialog: mode same | closed | hours."""
    mode = data.get("mode")
    if mode == "closed":
        return True, [], None
    if mode == "hours":
        hours = B.intervals_text(B.clean_intervals(data.get("hours")))
        if not hours:
            return False, None, "Add the opening hours, or pick Closed or Usual hours."
        return False, hours, None
    return False, None, None


@anvil.server.callable(require_user=True)
def save_special_day(rid, data, month=None):
    """One special day, or the same settings for every date from `date` to `to` (at most 62 days: longer is a period)."""
    r = _rest(rid, "manager")
    data = dict(data or {})
    try:
        d = B.parse_date(data.get("date"))
        to = B.parse_date(data["to"]) if data.get("to") else d
    except ValueError:
        return {"ok": False, "error": "Pick a date."}
    if to < d or (to - d).days > 61:
        return {"ok": False, "error": "A run of special days can be up to 62 days long. For longer, add a special period."}
    closed, hours, err = _hours_of(data)
    if err:
        return {"ok": False, "error": err}
    menu, err = clean_menu(data.get("menu"))
    if err:
        return {"ok": False, "error": err}
    if not closed and hours is None and menu is None and not data.get("id") and not data.get("room") and not data.get("no_online"):
        return {"ok": False, "error": "Change something for this day: its hours, a set menu, the room, or no online booking."}
    fields: dict = {"label": str(data.get("label") or "").strip()[:60], "closed": closed, "hours": hours,
              "no_online": bool(data.get("no_online")) and not closed}
    rows = []
    if data.get("id") and to == d:
        row = _child(app_tables.special_days, r, data["id"])
        clash = app_tables.special_days.get(restaurant=r, date=d)
        if clash is not None and clash != row:  # never deleted quietly: it may carry its own hours, menu and room
            return {"ok": False, "error": "Another special day is already on that date. Edit or remove it first."}
        row.update(date=d, **fields)
        rows.append(row)
    else:
        day = d
        while day <= to:
            row = app_tables.special_days.get(restaurant=r, date=day)
            if row is None:
                row = app_tables.special_days.add_row(restaurant=r, date=day, **fields)
            else:
                row.update(**fields)
            rows.append(row)
            day += timedelta(days=1)
    for row in rows:
        if (menu is not None or B.col(row, "menu") is not None) and not _set(row, menu=menu):
            return dict(_reply(r, month), ok=False, error=SCHEMA)
    out = _reply(r, month)
    out["saved"] = rows[0].get_id() if len(rows) == 1 else None
    return out


@anvil.server.callable(require_user=True)
def save_special_period(rid, data, month=None):
    r = _rest(rid, "manager")
    data = dict(data or {})
    name = str(data.get("name") or "").strip()[:60]
    if not name:
        return {"ok": False, "error": "Give the period a name, e.g. Summer terrace or Christmas weeks."}
    try:
        start, end = B.parse_date(data.get("start")), B.parse_date(data.get("end"))
    except ValueError:
        return {"ok": False, "error": "Pick the first and the last day of the period."}
    if end < start:
        return {"ok": False, "error": "The last day is before the first day."}
    if (end - start).days > 400:
        return {"ok": False, "error": "A special period can be a year long at most."}
    week = None
    if data.get("mode") == "hours":
        week = {}
        for i in range(7):
            week[str(i)] = B.intervals_text(B.clean_intervals((data.get("week") or {}).get(str(i)) or []))
    menu, err = clean_menu(data.get("menu"))
    if err:
        return {"ok": False, "error": err}
    fields = {"name": name, "start": start, "end": end, "week": week}
    if data.get("id"):
        row = _child(app_tables.periods, r, data["id"])
        if row["start"] is None and row["end"] is None:
            return {"ok": False, "error": "That's your regular hours: change them on the Opening hours tab."}
        row.update(**fields)
    else:
        row = app_tables.periods.add_row(restaurant=r, created=B.now_utc(), **fields)
    if (menu is not None or B.col(row, "menu") is not None) and not _set(row, menu=menu):
        return dict(_reply(r, month), ok=False, error=SCHEMA)
    out = _reply(r, month)
    out["saved"] = row.get_id()
    return out


@anvil.server.callable(require_user=True)
def delete_special_day(rid, sid, month=None):
    r = _rest(rid, "manager")
    _child(app_tables.special_days, r, sid).delete()
    return _reply(r, month)


@anvil.server.callable(require_user=True)
def delete_special_period(rid, pid, month=None):
    r = _rest(rid, "manager")
    row = _child(app_tables.periods, r, pid)
    if row["start"] is None and row["end"] is None:
        return {"ok": False, "error": "That's your regular hours."}
    row.delete()
    return _reply(r, month)


@anvil.server.callable(require_user=True)
def save_special_room(rid, kind, row_id, setup, month=None):
    """The room for a special day or period, saved as it is changed (no Save button). setup None = the standard layout."""
    r = _rest(rid, "manager")
    table = app_tables.special_days if kind == "day" else app_tables.periods
    row = _child(table, r, row_id)
    clean = None
    if setup is not None:
        clean, err = clean_setup(r, setup)
        if err:
            return {"ok": False, "error": err}
    if not _set(row, setup=clean):
        return {"ok": False, "error": SCHEMA}
    ctx = B.Ctx(r)
    # bookings already made for those dates at a table this room takes out (they keep the table: staff move them)
    first, last = (row["date"], row["date"]) if kind == "day" else (row["start"], row["end"])
    booked = booked_at(r, (clean or {}).get("removed"), first, last)
    return {"ok": True, "changes": B.room_changes(ctx, clean), "booked": booked, "seats": sum(
        (g["seats"] for g in (clean or {}).get("groups") or []), 0)}
