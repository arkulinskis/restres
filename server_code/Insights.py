# Insights — Server Module. #insights/<rid> (managers): is the room filling, and is PlanPlate earning its price?
# Everything is counted from the reservations on the fly, in one read; no extra table. A visit counts when the guest was
# seated or their confirmed date has passed (the same rule as the guest book).
from datetime import timedelta

import anvil.server
import anvil.tables.query as q
from anvil.tables import app_tables

from . import Booking as B
from . import Portal as P

RANGES = (30, 91, 365)  # 91 = 13 whole weeks, so the weekly columns add up to the total
SOURCE = {"online": "Online", "phone": "Phone", "walk_in": "Walk-in", "staff": "Added by staff"}
LEAD = (("Same day", 0, 0), ("1 to 2 days ahead", 1, 2), ("3 to 7 days ahead", 3, 7), ("More than a week ahead", 8, 100000))


def _pct(part, whole):
    return int(round(100.0 * part / whole)) if whole else None


def _local(r, stamp):
    """A stored UTC time on the restaurant's clock."""
    from zoneinfo import ZoneInfo
    try:
        return stamp.astimezone(ZoneInfo(r["timezone"] or "UTC"))
    except Exception:
        return stamp


def _avg(x):
    """12, but 1.4: a small restaurant's "0 guests on average" was really a half."""
    return ("%.1f" % x).replace(".0", "") if x < 10 else "%d" % round(x)


def _bars(pairs):
    """[(label, number, text)] -> rows for Items/BarRow: the longest bar is 100%."""
    top = max([n for label, n, text in pairs] or [0]) or 1
    return [{"label": label, "value": text, "pct": round(100.0 * n / top, 1)} for label, n, text in pairs]


def _columns(days, guests):
    """Guests per day, week or month, so the chart always has 13 to 31 columns."""
    out: list = []
    if len(days) <= 31:
        return [{"label": "%s %d %s" % (B.DAY_NAMES[d.weekday()][:3], d.day, _month(d)), "short": "%d %s" % (d.day, _month(d)),
                 "n": guests.get(d, 0)} for d in days]
    if len(days) <= 91:
        for i in range(len(days) % 7, len(days), 7):  # whole weeks, ending today
            week = days[i:i + 7]
            out.append({"label": "Week of %d %s" % (week[0].day, _month(week[0])), "short": "%d %s" % (week[0].day, _month(week[0])),
                        "n": sum(guests.get(d, 0) for d in week)})
        return out
    for d in days:
        name = "%s %d" % (_month(d), d.year)
        if not out or out[-1]["label"] != name:
            out.append({"label": name, "short": _month(d), "n": 0})
        out[-1]["n"] += guests.get(d, 0)
    return out


def _month(d):
    from .Guests import MONTHS3
    return MONTHS3[d.month - 1]


@anvil.server.callable(require_user=True)
def get_insights(rid, days=30):
    r = P._rest(rid, "manager")
    span = days if days in RANGES else RANGES[0]
    ctx = B.Ctx(r)
    today = B.local_now(r).date()
    start = today - timedelta(days=span - 1)
    before = start - timedelta(days=span)
    from . import Guests
    cols = q.fetch_only("email", "phone", "name", "status", "date", "party", "source", "start_min", "created")
    came, missed, cancelled, asked, prev, first, known = [], 0, 0, [], 0, {}, []
    for x in app_tables.reservations.search(cols, restaurant=r):
        d, st = x["date"], x["status"]
        if d is None or d > today:
            continue
        visit = st in B.VISITED or (st == "confirmed" and d < today)
        key = "" if (x["name"] or "").strip().lower() == "walk-in" and not x["email"] and not x["phone"] else \
            Guests.key_of(x["email"], x["phone"], x["name"])
        if x["name"] == "Erased guest":
            key = ""
        if visit and key and (key not in first or d < first[key]):
            first[key] = d
        if before <= d < start:
            prev += int(x["party"] or 0) if visit else 0
        if d < start:
            continue
        asked.append(x)
        if visit:
            came.append(x)
            if key:
                known.append((key, d))
        elif st == "no_show":
            missed += 1
        elif st == "cancelled":
            cancelled += 1
    dates = [start + timedelta(days=i) for i in range(span)]
    guests: dict = {}
    for x in came:
        guests[x["date"]] = guests.get(x["date"], 0) + int(x["party"] or 0)
    total = sum(guests.values())
    open_days = [0] * 7
    for d in dates:
        if d < today and B.day_hours(ctx, d)[0]:
            open_days[d.weekday()] += 1
    by_day = [sum(n for d, n in guests.items() if d.weekday() == i and d < today) for i in range(7)]
    weekday = [(B.DAY_NAMES[i], by_day[i] / float(open_days[i]), _avg(by_day[i] / float(open_days[i])))
               for i in range(7) if open_days[i]]
    hours: dict = {}
    for x in came:
        h = int(x["start_min"] or 0) // 60 % 24
        hours[h] = hours.get(h, 0) + int(x["party"] or 0)
    booked = [x for x in asked if x["source"] != "walk_in"]
    online = [x for x in booked if (x["source"] or "online") == "online"]
    sources: dict = {}
    for x in came:
        s = x["source"] or "online"
        sources[s] = sources.get(s, 0) + int(x["party"] or 0)
    closed = 0
    lead = [0] * len(LEAD)
    for x in online:
        if x["created"] is None:
            continue
        made = _local(r, x["created"])
        if not B.is_open_at(ctx, made.date(), made.hour * 60 + made.minute):
            closed += 1
        ahead = max(0, (x["date"] - made.date()).days)
        for i, (label, a, b) in enumerate(LEAD):
            if a <= ahead <= b:
                lead[i] += 1
    back = len([1 for key, d in known if first[key] < d])
    return {
        "ok": True, "nav": P._nav(r), "days": span, "ranges": list(RANGES), "start": start.isoformat(), "today": today.isoformat(),
        "guests": total, "previous": prev, "change": _pct(total - prev, prev) if prev else None, "visits": len(came),
        "party": round(total / float(len(came)), 1) if came else None,
        "no_show_pct": _pct(missed, len(came) + missed), "no_shows": missed, "cancelled": cancelled,
        "cancelled_pct": _pct(cancelled, len(booked)),
        "online": len(online), "online_guests": sum(int(x["party"] or 0) for x in online if x["status"] in B.VISITED or
                                                    (x["status"] == "confirmed" and x["date"] < today)),
        "while_closed": closed, "returning_pct": _pct(back, len(known)),
        "columns": _columns(dates, guests), "weekday": _bars(weekday),
        "hours": _bars([("%02d:00" % h, n, str(n)) for h, n in sorted(hours.items())]),
        "sources": _bars([(SOURCE.get(s, s), n, "%d (%d%%)" % (n, _pct(n, total) or 0))
                          for s, n in sorted(sources.items(), key=lambda p: -p[1])]),
        "lead": _bars([(LEAD[i][0], n, str(n)) for i, n in enumerate(lead)]) if online else [],
    }
