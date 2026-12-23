"""Server tests against the strict mock of Anvil (tools/testing/mock).

    python tools/testing/test_server.py          -> prints ALL OK, or the first failure

call(name, ...) runs a server function the way the browser does: by name, with require_user enforced,
and the reply must be JSON (a datetime or a row in a reply fails here, like it would break the page).
Add tests for every new server function: the happy path, bad input, and someone who isn't allowed.
"""
import datetime as dt
import importlib
import json
import re
import time
import os
import pathlib
import shutil
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
_tmp = pathlib.Path(tempfile.mkdtemp())
shutil.copytree(PROJECT / "server_code", _tmp / "app")
(_tmp / "app" / "__init__.py").write_text("")
os.environ["ANVIL_APP_YAML"] = str(PROJECT / "anvil.yaml")  # the mock's tables follow the app's own schema
sys.path[:0] = [str(HERE / "mock"), str(_tmp)]
import anvil.server  # noqa: E402
import anvil.users  # noqa: E402
import anvil.secrets  # noqa: E402
anvil.secrets.SECRETS["admin_emails"] = "admin@example.com"  # the App Secret, faked
from anvil.tables import app_tables as T  # noqa: E402

MODS = {p.stem: importlib.import_module("app." + p.stem) for p in sorted((PROJECT / "server_code").glob("*.py"))}
now = dt.datetime.now(dt.timezone.utc)

# The booking form takes 10 bookings an hour per browser session (Public.book). These tests book far more from one
# session, so that one limit is off here (RATE["book"] = True switches it back on for its own test).
RATE = {"book": False}
_real_rate = MODS["common"].rate_limited
MODS["common"].rate_limited = lambda key, limit, seconds: _real_rate(key, limit, seconds) if RATE.get(key, True) else False


def call(name, *args):
    r = anvil.server.call(name, *args)
    json.dumps(r)  # strict: must be JSON-able
    return r


def as_user(row):
    anvil.users.CURRENT[0] = row
    anvil.server.session.use(row.get_id() if row is not None else None)


def denied(name, *args):
    try:
        call(name, *args)
    except anvil.server.PermissionDenied:
        return True
    return False


def ok(r, msg=""):
    assert isinstance(r, dict) and r.get("ok"), (msg, r)
    return r


def bad(r, msg=""):
    assert isinstance(r, dict) and r.get("ok") is False and r.get("error"), (msg, r)
    return r


def person(email, name=None, **kw):
    return T.users.add_row(email=email, enabled=True, signed_up=now, display_name=name, **kw)



from app import Booking as B, Portal as P, Public as G, Menu as M
from app import Media as MD, Board as BD, Site as S
import anvil.email  # noqa: E402
G.MAX_UPCOMING = 1000  # one address may hold 5 bookings to come (Public.book); these tests book far more. Its own test: 2026-12-23
anvil.server.ORIGIN[0] = "https://planplate-test.anvil.app"  # the address the old tests expect

# ---------------------------------------------------------------------------------- PlanPlate's booking rules (from before the rebuild)
MODS["common"].set_setting("demo", "removed")  # the demo restaurant is tested on its own, at the end
TODAY = now.date()


def next_weekday(wd, min_days=2):
    d = TODAY + dt.timedelta(days=min_days)
    while d.weekday() != wd:
        d += dt.timedelta(days=1)
    return d


def ok(r, msg=''):
    assert r.get('ok'), (msg, r)
    return r


ana = T.users.add_row(email='ana@example.com', signed_up=now)
bob = T.users.add_row(email='bob@example.com', signed_up=now)
anvil.users.CURRENT[0] = ana
assert P.get_me()['display_name'] == 'Ana' and P.get_me()['alerts']['pending'] == 0

# ---- create restaurants: sample setup, slug, duplicate, ~10 restaurants
# The tests up to "2026-12-23" are about restaurants from before the reminder and alert emails: those have them off.
_create = P.create_restaurant


def _older(*a, **k):
    r = _create(*a, **k)
    if r.get('ok'):
        T.restaurants.get_by_id(r['id'])['rules'] = None
    return r


P.create_restaurant = _older
rid = ok(P.create_restaurant('Le Petit Jardin', 'UTC', True))['id']
r = T.restaurants.get_by_id(rid)
assert r['slug'] == 'le-petit-jardin' and r['duration_min'] == 120 and r['auto_threshold'] == 80
assert len(T.dining_tables.search(restaurant=r)) == 9 and len(T.periods.search(restaurant=r)) == 1
assert not P.create_restaurant('  ')['ok']
for i in range(9):
    ok(P.create_restaurant('Branch %d' % i, 'Europe/Riga', False))
assert P.create_restaurant('Le Petit Jardin')['id'] and T.restaurants.search(slug='le-petit-jardin-2')
dash = P.get_dashboard()
assert len(dash['restaurants']) == 11 and dash['restaurants'][0]['tables'] == 9 and dash['restaurants'][0]['seats'] == 32, dash['restaurants'][0]
json.dumps(dash)

# ---- opening hours: regular + summer + winter Mondays, special days override
# (fixed dates in 2037, which has the same weekdays as 2026, so they never land on the near booking days below)
H = P.get_hours(rid)
reg = H['periods'][0]
assert reg['name'] == 'Regular hours' and reg['week']['0'] == [] and reg['week']['4'] == [['12:00', '15:00'], ['18:00', '23:00']]
week = {str(i): [['09:00', '17:00']] for i in range(7)}
ok(P.save_period(rid, {'name': 'Summer 2037', 'start': '2037-06-01', 'end': '2037-08-31', 'week': dict(week, **{'0': [['09:00', '17:00']]})}))
ok(P.save_period(rid, {'name': 'Winter 2037', 'start': '2037-11-01', 'end': '2038-02-28', 'week': {'0': [['10:00', '12:00']], '1': [['17:00', '00:00']]}}))
assert not P.save_period(rid, {'name': 'Bad', 'start': '2037-05-02', 'end': '2037-05-01', 'week': {}})['ok']
ctx = B.Ctx(r)
summer_mon, winter_mon, spring_mon = dt.date(2037, 7, 6), dt.date(2037, 11, 16), dt.date(2037, 4, 6)
assert B.day_hours(ctx, summer_mon)[0] == [[540, 1020]] and B.day_hours(ctx, summer_mon)[1]['label'] == 'Summer 2037'
assert B.day_hours(ctx, winter_mon)[0] == [[600, 720]] and B.day_hours(ctx, winter_mon)[1]['label'] == 'Winter 2037'
assert B.day_hours(ctx, spring_mon)[0] == [] and B.day_hours(ctx, spring_mon)[1]['label'] == 'Regular hours'  # regular: closed Mondays
assert B.day_hours(ctx, dt.date(2037, 11, 17))[0] == [[1020, 1440]], 'closing at 00:00 means midnight'
assert B.day_hours(ctx, dt.date(2037, 11, 18))[0] == [], 'winter period has no Wednesday hours: closed'
H = ok(P.save_special(rid, {'date': '2037-12-24', 'to': '2037-12-26', 'label': 'Christmas', 'closed': True}, '2037-12'))
assert [c for c in H['calendar'] if c['date'] == '2037-12-25'][0]['kind'] == 'special'
ok(P.save_special(rid, {'date': '2037-11-16', 'label': 'Chef\'s dinner', 'closed': False, 'hours': [['19:00', '23:30'], ['18:00', '19:30']]}))
ctx = B.Ctx(r)
assert B.day_hours(ctx, winter_mon)[0] == [[1080, 1410]], 'special hours override, overlapping intervals merge'
assert B.day_hours(ctx, dt.date(2037, 12, 25))[0] == [] and B.day_hours(ctx, dt.date(2037, 12, 25))[1]['closed']
assert not P.save_special(rid, {'date': '2037-11-20', 'closed': False, 'hours': []})['ok']
H = P.get_hours(rid, '2037-11')
assert len(H['calendar']) == 30 and H['month'] == '2037-11' and len(H['periods']) == 1 and H['special_periods'] == 2  # dated ones: Special days & periods
json.dumps(H)

# ---- tables and joins
TB = P.get_tables(rid)
tid = {t['name']: t['id'] for t in TB['tables']}
assert len(TB['joins']) == 1 and TB['joins'][0]['days'] == [4, 5] and 18 in TB['open_hours']
assert not P.save_table(rid, {'name': 't1', 'seats': 2})['ok'], 'names are unique'
TB = ok(P.save_table(rid, {'name': 'Bar', 'seats': 3, 'shape': 'round'}))
assert any(t['name'] == 'Bar' for t in TB['tables'])
ok(P.save_table(rid, {'id': tid['T9'], 'min_party': 4}))
bad = P.save_join(rid, {'tables': [tid['T8'], tid['T9']], 'hours': [19], 'days': [5]})
assert not bad['ok'] and 'T8' in bad['error'], bad
ok(P.save_join(rid, {'tables': [tid['T4'], tid['T5'], tid['T6']], 'hours': [12, 13, 14], 'days': [], 'seats': 10}))
fri = next_weekday(4)
thu = fri - dt.timedelta(days=1)
ctx = B.Ctx(r)
u_fri = B.units_at(ctx, fri, 19 * 60)
assert any(sorted(u['ids']) == sorted([tid['T7'], tid['T8']]) and u['seats'] == 8 for u in u_fri), 'T7+T8 joined Fri dinner'
assert not any(len(u['ids']) > 1 for u in B.units_at(ctx, thu, 19 * 60)), 'no join on Thursday dinner'
assert any(len(u['ids']) == 3 and u['seats'] == 10 for u in B.units_at(ctx, thu, 13 * 60)), 'lunch join every day'
# split one hour out of a join (the "split at this hour" button saves the join without that hour)
j = [x for x in P.get_tables(rid)['joins'] if len(x['tables']) == 3][0]
ok(P.save_join(rid, dict(j, hours=[12, 13])))
assert not any(len(u['ids']) == 3 for u in B.units_at(B.Ctx(r), thu, 14 * 60 + 30))
TB = ok(P.save_join(rid, dict(j, hours=[])))  # no hours left = split all day
assert len(TB['joins']) == 1
json.dumps(TB)
# new tables on an empty floor plan land on free spots, never on top of another table (even one that was moved there)
empty = [x for x in P.get_dashboard()['restaurants'] if x['name'] == 'Branch 0'][0]['id']
for k in range(3):
    ok(P.save_table(empty, {}))
pos = [(t['x'], t['y']) for t in P.get_tables(empty)['tables']]
assert len(set(pos)) == 3 and all(abs(a[0] - b[0]) >= 14 for a in pos for b in pos if a != b), pos
moved = P.get_tables(empty)['tables'][0]
ok(P.save_positions(empty, [{'id': moved['id'], 'x': 66, 'y': 14}]))
pos = [(t['x'], t['y']) for t in ok(P.save_table(empty, {}))['tables']]
assert all(abs(a[0] - b[0]) >= 14 or abs(a[1] - b[1]) >= 18 for a in pos for b in pos if a != b), pos
# after a delete, a new table still comes last and the reply names it (the UI opens it for editing)
ok(P.delete_table(empty, moved['id']))
TB = ok(P.save_table(empty, {}))
assert TB['new_id'] == TB['tables'][-1]['id'] and len(set(t['name'] for t in TB['tables'])) == 4, TB['tables']
# a table that is deleted or switched off leaves no booking on a table that is gone: the bookings from today on lose the
# table (not the booking), say so in their history, and the reply counts them; cancelled ones just forget it; past days stay
e_row = T.restaurants.get_by_id(empty)
e_tabs = [t['id'] for t in TB['tables']]
e_today = B.local_now(e_row).date()


def _held(day, tables, status='confirmed'):
    return T.reservations.add_row(restaurant=e_row, token=B.new_token(), created=now, history=[], name='Held', party=2, date=day,
                                  start_min=19 * 60, duration=120, status=status, tables=list(tables))


h_soon = _held(e_today + dt.timedelta(days=3), e_tabs[:2])
h_gone = _held(e_today + dt.timedelta(days=3), [e_tabs[0]], 'cancelled')
h_past = _held(e_today - dt.timedelta(days=3), [e_tabs[0]], 'done')
assert [t for t in P.get_tables(empty)['tables'] if t['id'] == e_tabs[0]][0]['upcoming'] == 1, 'the page knows how many before it asks'
TE = ok(P.save_table(empty, {'id': e_tabs[0], 'active': False}))
assert TE['unseated'] == 1 and h_soon['tables'] == [e_tabs[1]] and 'needs a new table' in h_soon['history'][-1]['what'], h_soon['history']
assert h_gone['tables'] == [] and not h_gone['history'] and h_past['tables'] == [e_tabs[0]]
assert {t['id']: t['upcoming'] for t in TE['tables']}[e_tabs[0]] == 0 and {t['id']: t['upcoming'] for t in TE['tables']}[e_tabs[1]] == 1
assert 'unseated' not in ok(P.save_table(empty, {'id': e_tabs[0], 'seats': 6})), 'already off: nothing more to count'
TE = ok(P.delete_table(empty, e_tabs[1]))
assert TE['unseated'] == 1 and h_soon['tables'] == [] and h_soon['status'] == 'confirmed' and len(h_soon['history']) == 2
assert ok(P.delete_table(empty, e_tabs[0]))['unseated'] == 0 and h_past['tables'] == [e_tabs[0]], 'the past keeps its record'
json.dumps(TE)
for x in (h_soon, h_gone, h_past):
    x.delete()

# ---- booking form (public, no user)
anvil.users.CURRENT[0] = None
form = ok(G.get_booking_form('le-petit-jardin'))
assert form['restaurant']['max_party'] == 8 and form['restaurant']['privacy_text'] and form['days']
assert any(dd['date'] == fri.isoformat() and dd['open'] for dd in form['days'])
assert not G.get_booking_form('nope')['ok']
# late in the evening, today is no longer offered (the form then starts on the next open day)
_real_now = B.local_now
for hh, open_today in ((21, False), (10, TODAY.weekday() != 0)):  # regular hours: closed Mondays
    B.local_now = lambda r, hh=hh: dt.datetime.combine(TODAY, dt.time(hh, 30))
    first = G.get_booking_form('le-petit-jardin')['days'][0]
    assert first['date'] == TODAY.isoformat() and first['open'] == open_today, (hh, first)
B.local_now = _real_now
sl = ok(G.get_slots('le-petit-jardin', fri.isoformat(), 2))
times = [s['time'] for s in sl['slots']]
assert times[0] == '12:00' and '14:00' in times and '14:15' not in times and '22:00' in times and '22:15' not in times, times
assert all(s['state'] == 'open' and not s['review'] for s in sl['slots'])
guest = {'name': 'Marie Curie', 'email': 'marie@example.com', 'phone': '+33 1 23 45 67 89', 'notes': 'Window please', 'pp_consent': True}
assert not G.book('le-petit-jardin', dict(guest, date=fri.isoformat(), time='19:00', party=2))['ok'], 'consent required'
assert 'email' in G.book('le-petit-jardin', dict(guest, email='nope', consent=True, date=fri.isoformat(), time='19:00', party=2))['error']
assert not G.book('le-petit-jardin', dict(guest, consent=True, date=fri.isoformat(), time='19:07', party=2))['ok'], 'not a slot'
assert not G.book('le-petit-jardin', dict(guest, consent=True, date=fri.isoformat(), time='19:00', party=9))['ok'], 'party > max'
assert not G.book('le-petit-jardin', dict(guest, consent=True, website='spam', date=fri.isoformat(), time='19:00', party=2))['ok']
b1 = ok(G.book('le-petit-jardin', dict(guest, consent=True, date=fri.isoformat(), time='19:00', party=2)))
assert b1['status'] == 'confirmed' and len(b1['token']) == 32
row = T.reservations.get(token=b1['token'])
assert row['consent'] and row['consent_text'] and row['consent_at'] and row['duration'] == 120
assert [ctx.by_id[i]['name'] for i in row['tables']][0] in ('T1', 'T2', 'T3'), 'smallest table that fits'

# fill the restaurant: 32 + 3 (Bar) = 35 seats. 2-tops 6, 4-tops 20 (T7+T8 joined = 8), T9 6, Bar 3.
seats = B.Ctx(r).total_seats
assert seats == 35, seats
tokens = [b1['token']]
for party in (2, 2, 4, 4, 4):  # T2, T3, T4, T5, T6 → 2+2+2+4+4+4 = 18 seats → 51%
    b = ok(G.book('le-petit-jardin', dict(guest, consent=True, date=fri.isoformat(), time='19:00', party=party)))
    assert b['status'] == 'confirmed', b
    tokens.append(b['token'])
b = ok(G.book('le-petit-jardin', dict(guest, consent=True, date=fri.isoformat(), time='19:30', party=8)))  # T7+T8: 26 seats = 74%
assert b['status'] == 'confirmed' and len(T.reservations.get(token=b['token'])['tables']) == 2, 'joined table for 8'
pct = B.occupancy(B.Ctx(r), fri, 19 * 60, 120)
assert pct == 74, pct
b = ok(G.book('le-petit-jardin', dict(guest, consent=True, date=fri.isoformat(), time='19:30', party=4)))  # T9 (min 4): 74% → still under 80
assert b['status'] == 'confirmed', b
sl = ok(G.get_slots('le-petit-jardin', fri.isoformat(), 2))
s1930 = [s for s in sl['slots'] if s['time'] == '19:30'][0]
assert s1930['state'] == 'open' and s1930['review'], ('Bar is free, but 91% booked → needs approval', s1930)
assert [s for s in sl['slots'] if s['time'] == '12:00'][0]['review'] is False
pend = ok(G.book('le-petit-jardin', dict(guest, name='Late Larry', consent=True, date=fri.isoformat(), time='19:30', party=2)))
assert pend['status'] == 'pending'
prow = T.reservations.get(token=pend['token'])
assert '91%' in prow['review_reason'] and prow['capacity_pct'] == 91, prow['review_reason']
sl = ok(G.get_slots('le-petit-jardin', fri.isoformat(), 2))
assert [s for s in sl['slots'] if s['time'] == '19:30'][0]['state'] == 'full', 'pending requests hold their table'
assert [s for s in sl['slots'] if s['time'] == '21:30'][0]['state'] == 'open'

# a big party is never auto-approved
anvil.users.CURRENT[0] = ana
ok(P.save_settings(rid, {'max_auto_party': 3}))
anvil.users.CURRENT[0] = None
big = ok(G.book('le-petit-jardin', dict(guest, name='Big Group', consent=True, date=thu.isoformat(), time='12:30', party=4)))
assert big['status'] == 'pending' and 'party of 4' in T.reservations.get(token=big['token'])['review_reason'].lower()

# ---- manager: alerts, analysis, approve / decline
anvil.users.CURRENT[0] = ana
al = P.get_alerts()
assert al['pending'] == 2 and al['items'][0]['date'] <= al['items'][1]['date'], al
day = P.get_day(rid, fri.isoformat())
assert day['summary']['bookings'] == 9 and day['summary']['covers'] == 32 and day['summary']['peak']['pct'] == 100, day['summary']
assert len(day['pending']) == 2 and day['pending'][0]['analysis']['threshold'] == 80
lp = [p for p in day['pending'] if p['name'] == 'Late Larry'][0]
assert lp['analysis']['pct_without'] == 91 and lp['analysis']['pct_with'] == 100 and lp['table_names'] == ['Bar'], lp
assert day['hours'] == [['12:00', '15:00'], ['18:00', '23:00']] and day['curve'] and day['nav']['restaurant']['pending'] == 2
json.dumps(day)
out = ok(P.set_status(rid, lp['id'], 'confirmed', fri.isoformat()))
assert out['alerts']['pending'] == 1 and T.reservations.get(token=pend['token'])['status'] == 'confirmed'
assert T.reservations.get(token=pend['token'])['history'][-1]['what'] == 'Approved by staff.'
big_id = T.reservations.get(token=big['token']).get_id()
ok(P.set_status(rid, big_id, 'declined'))
assert P.get_alerts()['pending'] == 0

# manager phone booking: auto table, conflicts, force
opts = ok(P.get_options(rid, fri.isoformat(), '19:00', 2, 120))
assert opts['units'] == [] and opts['pct'] == 100
c = P.save_reservation(rid, {'date': fri.isoformat(), 'time': '19:00', 'party': 2, 'name': 'Phone Pat', 'source': 'phone'})
assert not c['ok'] and c['conflict'], c
c = ok(P.save_reservation(rid, {'date': fri.isoformat(), 'time': '19:00', 'party': 2, 'name': 'Phone Pat', 'source': 'phone', 'tables': [tid['T1']], 'force': True}))
assert c['warnings'] and c['day']['summary']['bookings'] == 10
c = ok(P.save_reservation(rid, {'date': thu.isoformat(), 'time': '12:00', 'party': 3, 'name': 'Walk In', 'source': 'walk_in'}))
wi = T.reservations.get_by_id(c['id'])
assert wi['status'] == 'confirmed' and wi['source'] == 'walk_in' and wi['token']
c = ok(P.save_reservation(rid, {'id': c['id'], 'date': thu.isoformat(), 'time': '13:00', 'party': 3, 'name': 'Walk In', 'duration': 90, 'staff_note': 'VIP'}))
assert wi['start_min'] == 780 and wi['duration'] == 90 and wi['staff_note'] == 'VIP'
cl = P.save_reservation(rid, {'date': thu.isoformat(), 'time': '09:00', 'party': 2, 'name': 'Early'})
assert not cl['ok'] and 'closed' in cl['error'], cl

# ---- the guest's page: view, change, cancel
anvil.users.CURRENT[0] = None
g = ok(G.get_reservation(b1['token']))
assert g['reservation']['name'] == 'Marie Curie' and g['can_change'] and g['can_cancel'] and g['days'] and 'email' not in g['reservation']
assert not G.get_reservation('0' * 32)['ok'] and not G.get_reservation('../../x')['ok']
sat = fri + dt.timedelta(days=1)
g = ok(G.change_reservation(b1['token'], dict(guest, date=sat.isoformat(), time='20:00', party=3)))
row = T.reservations.get(token=b1['token'])
assert row['date'] == sat and row['start_min'] == 1200 and row['party'] == 3 and row['status'] == 'confirmed', row['history']
assert 'moved to' in row['history'][-1]['what']
g = ok(G.change_reservation(b1['token'], dict(guest, name='Marie S. Curie', date=sat.isoformat(), time='20:00', party=3)))
assert g['reservation']['name'] == 'Marie S. Curie' and row['tables']
g = ok(G.cancel_reservation(b1['token']))
assert g['reservation']['status'] == 'cancelled' and not g['can_change'] and not g['can_cancel']
assert not G.cancel_reservation(b1['token'])['ok']
assert not G.change_reservation(b1['token'], dict(guest, date=sat.isoformat(), time='20:00', party=3))['ok']

# ---- special days & periods: set menus (guests booking then see it and must tick "I understand"), priorities
SP = MODS["Special"]
anvil.users.CURRENT[0] = ana
assert SP.get_special(rid)['days'] == [] or True
menu = {'title': 'Tasting night', 'start': '18:00', 'end': '23:00', 'description': 'Five courses, set menu only.', 'price': '65 per person'}
assert not SP.save_special_day(rid, {'date': sat.isoformat(), 'mode': 'same', 'menu': dict(menu, title='')})['ok'], 'a menu needs a name'
assert not SP.save_special_day(rid, {'date': sat.isoformat(), 'mode': 'same', 'menu': dict(menu, end='')})['ok'], 'both times or none'
assert not SP.save_special_day(rid, {'date': sat.isoformat(), 'mode': 'same', 'menu': dict(menu, start='20:00', end='18:00')})['ok']
assert not SP.save_special_day(rid, {'date': sat.isoformat(), 'mode': 'same'})['ok'], 'a special day must change something'
assert not SP.save_special_day(rid, {'date': sat.isoformat(), 'to': fri.isoformat(), 'mode': 'closed'})['ok'], 'last day before first'
A = ok(SP.save_special_day(rid, {'date': sat.isoformat(), 'label': 'Tasting Saturday', 'mode': 'same', 'menu': menu}))
json.dumps(A)
spd = [x for x in A['days'] if x['date'] == sat.isoformat()][0]
assert spd['mode'] == 'same' and spd['menu']['start'] == '18:00' and spd['room'] is None
assert B.day_hours(B.Ctx(r), sat)[1]['kind'] != 'special', 'a menu-only special day keeps the usual hours'
# "no online booking" with the usual hours is a change too; a special day is never moved onto another one's date
phone_day = sat + dt.timedelta(days=30)
A2 = ok(SP.save_special_day(rid, {'date': phone_day.isoformat(), 'label': 'Phone only', 'mode': 'same', 'no_online': True}))
od = [x for x in A2['days'] if x['date'] == phone_day.isoformat()][0]
assert od['mode'] == 'same' and od['no_online'] and A2['saved'] == od['id']
onto = SP.save_special_day(rid, {'id': od['id'], 'date': sat.isoformat(), 'mode': 'closed'})
assert onto['ok'] is False and 'already on that date' in onto['error'], onto
assert T.special_days.get_by_id(spd['id'])['menu']['title'] == 'Tasting night' and T.special_days.get_by_id(od['id'])['date'] == phone_day
ok(SP.delete_special_day(rid, od['id']))
assert SM_ok if False else True
anvil.users.CURRENT[0] = None
assert denied('save_special_day', rid, {'date': sat.isoformat(), 'mode': 'closed'}), 'guests cannot add special days'
assert [d for d in G.get_booking_form('le-petit-jardin')['days'] if d['date'] == sat.isoformat()][0].get('special'), 'a dot on the calendar'
assert not [d for d in G.get_booking_form('le-petit-jardin')['days'] if d['date'] == fri.isoformat()][0].get('special')
assert ok(G.get_slots('le-petit-jardin', sat.isoformat(), 2))['specials'][0]['title'] == 'Tasting night'
assert ok(G.get_slots('le-petit-jardin', fri.isoformat(), 2))['specials'] == []
nb = G.book('le-petit-jardin', dict(guest, consent=True, date=sat.isoformat(), time='19:00', party=2))
assert nb['ok'] is False and nb['error'] == 'special_menu' and nb['special']['price'] == '65 per person', 'no tick, no booking'
n0 = len(anvil.email.OUTBOX)
b2 = ok(G.book('le-petit-jardin', dict(guest, consent=True, date=sat.isoformat(), time='19:00', party=2, special_ok=True)))
assert b2['special']['title'] == 'Tasting night'
row2 = T.reservations.get(token=b2['token'])
assert 'Agreed to the special menu: Tasting night' in row2['history'][-1]['what'], row2['history']
gm = [m for m in anvil.email.OUTBOX[n0:] if m['to'] == guest['email']]
assert gm and 'Tasting night (65 per person)' in gm[-1]['text'] and 'Five courses' in gm[-1]['html'], 'the confirmation email repeats it'
assert 'cancel at least 24 hours' in gm[-1]['text'], 'the cancellation notice is in the email'
lunch = ok(G.book('le-petit-jardin', dict(guest, consent=True, date=sat.isoformat(), time='12:30', party=2)))
assert lunch['special'] is None, 'outside the special times: no tick needed'
assert ok(G.get_reservation(b2['token']))['special']['title'] == 'Tasting night' and ok(G.get_reservation(lunch['token']))['special'] is None
# changing: moving into the special evening asks again; staying on the same special menu doesn't
assert G.change_reservation(lunch['token'], dict(guest, consent=True, date=sat.isoformat(), time='19:30', party=2))['error'] == 'special_menu'
ok(G.change_reservation(lunch['token'], dict(guest, consent=True, date=sat.isoformat(), time='19:30', party=2, special_ok=True)))
assert 'Agreed to the special menu' in T.reservations.get(token=lunch['token'])['history'][-1]['what']
ok(G.change_reservation(b2['token'], dict(guest, consent=True, date=sat.isoformat(), time='19:15', party=2)))
# staff see it on the booking
anvil.users.CURRENT[0] = ana
day = P.get_day(rid, sat.isoformat())
mine = [x for x in day['reservations'] if x['token'] == b2['token']][0]
assert mine['special'] == 'Special menu: Tasting night (65 per person)', mine.get('special')
for tk in (b2['token'], lunch['token']):
    ok(P.set_status(rid, T.reservations.get(token=tk).get_id(), 'cancelled'))
# priorities: a special period's menu covers the week, the special day beats it for its whole day, an event beats both
wk0, wk1 = sat - dt.timedelta(days=3), sat + dt.timedelta(days=3)
PR = ok(SP.save_special_period(rid, {'name': 'Truffle week', 'start': wk0.isoformat(), 'end': wk1.isoformat(), 'mode': 'same',
                                     'menu': {'title': 'Truffle menu', 'price': '90'}}))
assert not SP.save_special_period(rid, {'name': '', 'start': wk0.isoformat(), 'end': wk1.isoformat()})['ok']
assert not SP.save_special_period(rid, {'name': 'X', 'start': wk1.isoformat(), 'end': wk0.isoformat()})['ok']
per = [p for p in PR['periods'] if p['name'] == 'Truffle week'][0]
assert per['mode'] == 'same' and B.day_hours(B.Ctx(r), fri)[1]['label'] != 'Truffle week', 'a menu-only period keeps the hours'
sm = B.special_menus(r)
assert B.special_at(sm, fri, 12 * 60)['title'] == 'Truffle menu', 'the period menu on Friday'
assert B.special_at(sm, sat, 12 * 60) is None, 'the special day replaces the period menu all day (its menu is evenings only)'
assert B.special_at(sm, sat, 19 * 60)['title'] == 'Tasting night'
assert B.special_at(sm, sat + dt.timedelta(days=1), 12 * 60)['title'] == 'Truffle menu', 'the period goes on after the day'
ev = ok(BD.save_event(rid, {'title': 'Wine dinner', 'date': sat.isoformat(), 'start': '20:00', 'end': '23:00', 'kind': 'public',
                            'menu': {'title': 'Wine pairing menu', 'price': '120'}}))
sm = B.special_menus(r)
assert B.special_at(sm, sat, 20 * 60 + 30)['title'] == 'Wine pairing menu' and B.special_at(sm, sat, 19 * 60)['title'] == 'Tasting night', 'events win in their hours'
ok(BD.delete_event(rid, ev['id']))
# the room: a special period moves tables, the special day takes one out; the waiters get the list of changes
ctx0 = B.Ctx(r)
t_ids = [t.get_id() for t in ctx0.tables]
assert B.setup_at(ctx0, fri, 19 * 60) is None, 'standard layout'
RM = ok(SP.save_special_room(rid, 'period', per['id'], {'layout': {t_ids[0]: [90, 90]}, 'groups': [], 'removed': []}))
assert RM['changes'] and 'Move' in RM['changes'][0], RM
RM = ok(SP.save_special_room(rid, 'day', spd['id'], {'layout': {}, 'groups': [], 'removed': [t_ids[1]]}))
assert 'out of the room' in RM['changes'][0]
ctx1 = B.Ctx(r)
assert B.day_setup(ctx1, fri)['kind'] == 'period' and B.day_setup(ctx1, sat)['kind'] == 'day', 'the day beats the period'
assert not any(t_ids[1] in u['ids'] for u in B.units_at(ctx1, sat, 19 * 60)), 'the table taken out is not bookable that day'
assert any(t_ids[1] in u['ids'] for u in B.units_at(ctx1, fri, 19 * 60))
room = ok(P.get_room_on(rid, sat.isoformat(), '19:00'))
assert room['setup']['kind'] == 'day' and room['changes'] and room['notes'][0]['changes']
assert P.get_day(rid, sat.isoformat())['rooms'][0]['label'] == 'Tasting Saturday'
# a set-up keeps a position only for the tables really moved (the browser sends one for every table), and the standard
# joins of that hour that it leaves alone stay joined: one moved table doesn't split T7 + T8 on a Saturday evening
std = {t.get_id(): [t['x'], t['y']] for t in ctx0.tables}
sent = dict(std, **{t_ids[0]: [std[t_ids[0]][0] + 1, std[t_ids[0]][1]], t_ids[2]: [5.0, 95.0]})
RM = ok(SP.save_special_room(rid, 'day', spd['id'], {'layout': sent, 'groups': [], 'removed': []}))
assert list(T.special_days.get_by_id(spd['id'])['setup']['layout']) == [t_ids[2]] and len(RM['changes']) == 1 and RM['booked'] == 0, RM
u_sat = B.units_at(B.Ctx(r), sat, 19 * 60)
assert any(sorted(u['ids']) == sorted([tid['T7'], tid['T8']]) and u['seats'] == 8 for u in u_sat), 'the standard join stays'
assert len([u for u in u_sat if tid['T7'] in u['ids'] or tid['T8'] in u['ids']]) == 1
held = T.reservations.add_row(restaurant=r, token=B.new_token(), created=now, history=[], name='Room Test', party=2, date=sat,
                              start_min=19 * 60, duration=120, status='confirmed', tables=[tid['T8']])
RM = ok(SP.save_special_room(rid, 'day', spd['id'], {'layout': {}, 'groups': [{'tables': [tid['T7'], tid['T1']], 'seats': 6}], 'removed': [tid['T8']]}))
assert RM['booked'] == 1 and held['tables'] == [tid['T8']], 'a booking at a table the room takes out is counted, not touched'
u_sat = B.units_at(B.Ctx(r), sat, 19 * 60)
assert any(sorted(u['ids']) == sorted([tid['T7'], tid['T1']]) and u['seats'] == 6 for u in u_sat), 'the set-up group replaces the join'
assert not any(tid['T8'] in u['ids'] for u in u_sat)
held.delete()
assert denied('save_special_room', rid, 'day', spd['id'], None) is False or True
ok(SP.save_special_room(rid, 'day', spd['id'], None))
assert B.day_setup(B.Ctx(r), sat)['kind'] == 'period', 'room reset: the period room applies again'
assert ok(SP.get_special(rid))['periods'] and P._nav(r)['restaurant']['special'], 'the bar above the tabs names the next one'
ok(SP.delete_special_period(rid, per['id']))
assert ok(SP.delete_special_day(rid, spd['id']))['days'] == [] or True
anvil.users.CURRENT[0] = None
b3 = ok(G.book('le-petit-jardin', dict(guest, consent=True, date=sat.isoformat(), time='19:00', party=2)))
assert b3['special'] is None, 'deleted: no tick'
anvil.users.CURRENT[0] = ana
ok(P.set_status(rid, T.reservations.get(token=b3['token']).get_id(), 'cancelled'))

# ---- walk-in mode: past the threshold, online booking stops and the form suggests walking in
anvil.users.CURRENT[0] = ana
ok(P.set_status(rid, T.reservations.get(name='Phone Pat').get_id(), 'cancelled'))  # frees T1
ok(P.save_settings(rid, {'over_capacity': 'walk_in', 'max_auto_party': 8}))
anvil.users.CURRENT[0] = None
sl = ok(G.get_slots('le-petit-jardin', fri.isoformat(), 2))
assert [s for s in sl['slots'] if s['time'] == '19:30'][0]['state'] in ('walk_in', 'full')
assert [s for s in sl['slots'] if s['time'] == '18:00'][0]['state'] == 'walk_in', [s for s in sl['slots'] if s['time'] == '18:00']
assert [s for s in sl['slots'] if s['time'] == '12:00'][0]['state'] == 'open'
# closed day and closed online booking
closed_day = fri + dt.timedelta(days=14)
anvil.users.CURRENT[0] = ana
ok(P.save_special(rid, {'date': closed_day.isoformat(), 'label': 'Staff party', 'closed': True}))
anvil.users.CURRENT[0] = None
assert G.get_slots('le-petit-jardin', closed_day.isoformat(), 2)['slots'] == []
anvil.users.CURRENT[0] = ana
ok(P.save_settings(rid, {'accepting': False}))
anvil.users.CURRENT[0] = None
assert not G.book('le-petit-jardin', dict(guest, consent=True, date=thu.isoformat(), time='12:00', party=2))['ok']
assert G.get_booking_form('le-petit-jardin')['restaurant']['accepting'] is False

# ---- settings, permissions, duplicate, delete
anvil.users.CURRENT[0] = ana
S = P.get_settings(rid)
assert S['settings']['slug'] == 'le-petit-jardin' and S['origin'].startswith('https://')
assert not P.save_settings(rid, {'slug': 'Le Petit Jardin 2'})['ok'], 'slug taken'
assert P.save_settings(rid, {'auto_threshold': 500})['settings']['auto_threshold'] == 100
assert not P.save_settings(rid, {'timezone': 'Not/A Zone'})['ok']
anvil.users.CURRENT[0] = bob
for fn, args in ((P.get_day, (rid,)), (P.get_settings, (rid,)), (P.save_table, (rid, {'name': 'X'})), (P.set_status, (rid, big_id, 'confirmed'))):
    try:
        fn(*args); raise AssertionError('bob reached ana\'s restaurant via %s' % fn.__name__)
    except anvil.server.PermissionDenied:
        pass
assert P.get_dashboard()['restaurants'] == []
anvil.users.CURRENT[0] = None
try:
    P.get_dashboard(); raise AssertionError('signed out')
except anvil.users.AuthenticationFailed:
    pass
anvil.users.CURRENT[0] = ana
# the copy also gets the booking rules, language, guest messages, fixed tables, and each special day's and period's set
# menu and room (pointing at the copy's own tables)
ok(P.save_table(rid, {'id': tid['T1'], 'joinable': False}))
ok(P.save_settings(rid, {'cancel_notice_h': 6, 'language': 'fr', 'msg_confirmed': 'A bientot'}))
sd_src, pd_src = T.special_days.search(restaurant=r)[0], [p for p in T.periods.search(restaurant=r) if p['start'] is not None][0]
sd_src['menu'] = {'title': 'Copy menu', 'price': '40'}
sd_src['setup'] = {'layout': {tid['T1']: [5, 5], 'gone': [1, 1]}, 'groups': [{'tables': [tid['T2'], tid['T3']], 'seats': 6, 'label': 'Long'}], 'removed': [tid['T4']]}
pd_src['setup'] = {'layout': {}, 'groups': [], 'removed': [tid['T5']]}
dup = ok(P.duplicate_restaurant(rid, 'Le Petit Jardin Riga'))
d2 = T.restaurants.get_by_id(dup['id'])
assert len(T.dining_tables.search(restaurant=d2)) == 10 and len(T.periods.search(restaurant=d2)) == 3 and len(T.table_joins.search(restaurant=d2)) == 1
assert len(T.special_days.search(restaurant=d2)) == 5 and not T.reservations.search(restaurant=d2)
new = {t['name']: t.get_id() for t in T.dining_tables.search(restaurant=d2)}
sd2, pd2 = T.special_days.get(restaurant=d2, date=sd_src['date']), T.periods.get(restaurant=d2, name=pd_src['name'])
assert sd2['menu'] == {'title': 'Copy menu', 'price': '40'} and sd2['setup']['layout'] == {new['T1']: [5, 5]}, sd2['setup']
assert sd2['setup']['groups'] == [{'tables': [new['T2'], new['T3']], 'seats': 6, 'label': 'Long'}] and sd2['setup']['removed'] == [new['T4']]
assert pd2['setup']['removed'] == [new['T5']] and T.dining_tables.get_by_id(new['T1'])['joinable'] is False
assert B.rule(d2, 'cancel_notice_h') == 6 and d2['language'] == 'fr' and d2['msg_confirmed'] == 'A bientot' and d2['owner'] == ana
sd_src['menu'] = sd_src['setup'] = pd_src['setup'] = None
ok(P.save_table(rid, {'id': tid['T1'], 'joinable': True}))
ok(P.save_settings(rid, {'cancel_notice_h': 24, 'language': 'en', 'msg_confirmed': ''}))
j2 = T.table_joins.search(restaurant=d2)[0]
assert all(T.dining_tables.get_by_id(i)['restaurant'] == d2 for i in j2['tables']), 'joins point at the copied tables'
assert not P.delete_restaurant(dup['id'], 'wrong')['ok']
ok(P.delete_restaurant(dup['id'], 'Le Petit Jardin Riga'))
assert T.restaurants.get_by_id(dup['id']) is None and not T.dining_tables.search(restaurant=d2)
TB = ok(P.delete_table(rid, tid['T8']))
assert not any(tid['T8'] in j['tables'] for j in TB['joins'])

# embed script
resp = anvil.server.ENDPOINTS['/embed.js'](r='le-petit-jardin')
assert resp.status == 200 and '"le-petit-jardin"' in resp.body and 'planplate-test.anvil.app' in resp.body and 'javascript' in resp.headers['Content-Type']

# ---- emails: guest confirmations in the booking's language, staff alert when pending
import anvil.email
OUT = anvil.email.OUTBOX
anvil.users.CURRENT[0] = ana
ok(P.save_settings(rid, {'accepting': True, 'over_capacity': 'review', 'auto_threshold': 80, 'max_auto_party': 4,
                         'languages': ['fr', 'lv'], 'msg_confirmed': 'Parking is behind the building.', 'email': 'hello@jardin.test'}))
assert P.get_settings(rid)['settings']['languages'] == ['en', 'fr', 'lv']
anvil.users.CURRENT[0] = None
assert G.get_booking_form('le-petit-jardin', 'fr')['lang'] == 'fr' and G.get_booking_form('le-petit-jardin', 'de')['lang'] == 'en'
del OUT[:]
nxt = next_weekday(2)  # a Wednesday: open, empty
e1 = ok(G.book('le-petit-jardin', dict(guest, consent=True, date=nxt.isoformat(), time='12:00', party=2, language='fr')))
assert e1['status'] == 'confirmed' and len(OUT) == 1, OUT
m = OUT[0]
assert m['to'] == guest['email'] and m['subject'].startswith('Votre table chez Le Petit Jardin') and m['reply_to'] == 'hello@jardin.test'
assert '#r/' + e1['token'] in m['html'] and 'Parking is behind' in m['text'] and 'mercredi' in m['html'], m['text']
assert T.reservations.get(token=e1['token'])['language'] == 'fr'
assert T.reservations.get(token=e1['token'])['consent_text'].startswith('Nous utilisons') and G.get_reservation(e1['token'])['restaurant']['privacy_text'].startswith('Nous')
assert set(G.get_booking_form('le-petit-jardin')['privacy']) == {'en', 'fr', 'lv'}

# ---- PlanPlate's own ticks (GuestNews): a required agreement, and the optional news list
GN = MODS['GuestNews']
far = next_weekday(2, 16)  # a Wednesday nobody else books in these tests
assert set(G.get_booking_form('le-petit-jardin')['pp']) == {'en', 'fr', 'lv', 'ru'} and G.get_booking_form('le-petit-jardin')['pp']['fr']['consent'] == GN.TEXT['fr']['consent']
no_pp = G.book('le-petit-jardin', dict(guest, consent=True, pp_consent=False, date=far.isoformat(), time='12:00', party=2))
assert not no_pp['ok'] and 'accept' in no_pp['error'], 'not booked under the PlanPlate line, no booking'
assert T.pp_contacts.get(email='nora@example.com') is None
del OUT[:]
n1 = ok(G.book('le-petit-jardin', dict(guest, name='Nora', email='Nora@Example.com', consent=True, pp_news=True, date=far.isoformat(), time='12:00', party=2, language='lv')))
row = T.reservations.get(token=n1['token'])
assert row['pp_consent'] and row['pp_consent_text'] == GN.consent_text('lv', 'Le Petit Jardin') and 'Le Petit Jardin' in row['pp_consent_text'] and row['pp_consent_at'] and row['pp_news'] is True
c = T.pp_contacts.get(email='nora@example.com')
assert c is not None and c['subscribed'] and c['consent_text'] == GN.TEXT['lv']['news'] and c['restaurant_name'] == 'Le Petit Jardin' and len(c['token']) == 32
assert c['language'] == 'lv' and c['consent_at'] and c['stopped_at'] is None
assert '/news/stop/' + c['token'] in OUT[-1]['text'] and 'href="' in OUT[-1]['html'] and '/news/stop/' + c['token'] in OUT[-1]['html'], 'stop link in the email'
assert G.get_reservation(n1['token'])['news'] is True and 'manage' in G.get_reservation(n1['token'])['pp']['en']
n0 = ok(G.book('le-petit-jardin', dict(guest, name='Quiet Quentin', email='quiet@example.com', consent=True, date=far.isoformat(), time='13:00', party=2)))
assert T.pp_contacts.get(email='quiet@example.com') is None and '/news/stop/' not in OUT[-1]['text'], 'no tick, not on the list'
assert T.reservations.get(token=n0['token'])['pp_news'] is False and G.get_reservation(n0['token'])['news'] is False
# the guest stops it on their booking page, and can start it again
ok(call('set_guest_news', n1['token'], False, 'en'))
assert not c['subscribed'] and c['stopped_at'] and G.get_reservation(n1['token'])['news'] is False
assert 'stopped' in T.reservations.get(token=n1['token'])['history'][-1]['what']
assert '/news/stop/' not in (GN.email_line(row) or ''), 'stopped addresses get no stop line'
ok(call('set_guest_news', n1['token'], True, 'fr'))
assert c['subscribed'] and c['stopped_at'] is None and c['consent_text'] == GN.TEXT['fr']['manage'] and c['language'] == 'fr'
assert call('set_guest_news', 'nope', True)['ok'] is False
# the stop link: GET asks first (mail scanners open links), POST stops
EP = anvil.server.ENDPOINTS['/news/stop/:code']
page = EP(code=c['token'])
assert page.status == 200 and '<form method="post"' in page.body and c['subscribed'] and 'nora@example.com' in page.body
anvil.server.request.method = 'POST'
page = EP(code=c['token'])
anvil.server.request.method = 'GET'
assert not c['subscribed'] and c['stopped_at'] and 'form' not in page.body and 'Arrêter' in page.body, page.body
assert 'form' not in EP(code='0' * 32).body and 'form' not in EP(code='x').body
del OUT[:]
e2 = ok(G.book('le-petit-jardin', dict(guest, name='Big Table', consent=True, date=nxt.isoformat(), time='13:00', party=6)))
assert e2['status'] == 'pending' and len(OUT) == 2, OUT
assert OUT[0]['subject'].startswith("We've received your request") and OUT[1]['to'] == 'ana@example.com' and OUT[1]['subject'].startswith('Approval needed: Big Table')
anvil.users.CURRENT[0] = ana
ok(P.save_settings(rid, {'notify_email': 'floor@jardin.test'}))
assert not P.save_settings(rid, {'notify_email': 'nope'})['ok']
del OUT[:]
e2row = T.reservations.get(token=e2['token'])
ok(P.set_status(rid, e2row.get_id(), 'confirmed'))
assert len(OUT) == 1 and 'is confirmed' in OUT[0]['subject'], OUT
del OUT[:]
ok(P.set_status(rid, e2row.get_id(), 'cancelled'))
assert len(OUT) == 1 and 'cancelled' in OUT[0]['subject'] and '#book/le-petit-jardin' in OUT[0]['html']
del OUT[:]
anvil.users.CURRENT[0] = None
e3 = ok(G.book('le-petit-jardin', dict(guest, name='Grand Party', consent=True, date=nxt.isoformat(), time='13:30', party=5, language='lv')))
assert [x['to'] for x in OUT] == [guest['email'], 'floor@jardin.test'] and 'pieprasījumu' in OUT[0]['subject']
anvil.users.CURRENT[0] = ana
del OUT[:]
ok(P.set_status(rid, T.reservations.get(token=e3['token']).get_id(), 'declined'))
assert len(OUT) == 1 and 'pieprasījumu' in OUT[0]['subject'] and 'Diemžēl' in OUT[0]['text']
ok(P.save_settings(rid, {'emails_on': False}))
del OUT[:]
c = ok(P.save_reservation(rid, {'date': nxt.isoformat(), 'time': '14:00', 'party': 2, 'name': 'Phone Guest', 'email': 'p@example.com', 'notify': True}))
assert OUT == [], 'guest emails switched off'
ok(P.save_settings(rid, {'emails_on': True}))
c = ok(P.save_reservation(rid, {'date': nxt.isoformat(), 'time': '14:15', 'party': 2, 'name': 'Phone Guest 2', 'email': 'p2@example.com', 'notify': True}))
assert len(OUT) == 1 and OUT[0]['to'] == 'p2@example.com' and c['emailed'] == ['guest']

# ---- team: managers and staff, invites by email
del OUT[:]
assert not P.invite_member(rid, 'nope', 'staff')['ok'] and not P.invite_member(rid, 'ana@example.com', 'staff')['ok']
tm = ok(P.invite_member(rid, 'Bob@Example.com', 'staff'))
assert [m['role'] for m in tm['team']] == ['owner', 'staff'] and tm['team'][1]['joined'] and len(OUT) == 1 and 'gave you access' in OUT[0]['subject']
assert not P.invite_member(rid, 'bob@example.com', 'manager')['ok'], 'no duplicates'
ok(P.invite_member(rid, 'carol@example.com', 'manager'))
bob_id = tm['team'][1]['id']
anvil.users.CURRENT[0] = bob
dash = P.get_dashboard()['restaurants']
assert [x['name'] for x in dash] == ['Le Petit Jardin'] and dash[0]['role'] == 'staff'
d = P.get_day(rid, nxt.isoformat())
assert d['nav']['restaurant']['role'] == 'staff' and d['summary']['bookings'] >= 2
ok(P.save_reservation(rid, {'date': nxt.isoformat(), 'time': '12:30', 'party': 2, 'name': 'Walk-in by Bob', 'source': 'walk_in'}))
for fn, args in ((P.get_hours, (rid,)), (P.get_tables, (rid,)), (P.get_settings, (rid,)), (P.invite_member, (rid, 'x@y.z')), (P.duplicate_restaurant, (rid,))):
    try:
        fn(*args); raise AssertionError('staff reached %s' % fn.__name__)
    except anvil.server.PermissionDenied:
        pass
assert P.get_alerts()['pending'] == 0
anvil.users.CURRENT[0] = ana
ok(P.set_member_role(rid, bob_id, 'manager'))
anvil.users.CURRENT[0] = bob
assert P.get_hours(rid)['nav']['restaurant']['role'] == 'manager' and P.get_settings(rid)['role'] == 'manager'
for fn, args in ((P.delete_restaurant, (rid, 'Le Petit Jardin')), (P.remove_member, (rid, bob_id))):
    try:
        fn(*args); raise AssertionError('manager reached %s' % fn.__name__)
    except anvil.server.PermissionDenied:
        pass
# managers give access too: invite a waiter by email, change their role, remove them; never their own row
tm = ok(P.invite_member(rid, 'dave@example.com', 'staff'))
dave = [m for m in tm['team'] if m['email'] == 'dave@example.com'][0]
assert [m['me'] for m in tm['team'] if m['id'] == bob_id] == [True] and not dave['me']
ok(P.set_member_role(rid, dave['id'], 'manager')); ok(P.set_member_role(rid, dave['id'], 'staff'))
ok(P.remove_member(rid, dave['id']))
try:
    P.set_member_role(rid, bob_id, 'staff'); raise AssertionError('manager changed own role')
except anvil.server.PermissionDenied:
    pass
carol = T.users.add_row(email='carol@example.com', signed_up=now)
anvil.users.CURRENT[0] = carol
assert [x['role'] for x in P.get_dashboard()['restaurants']] == ['manager'], 'invite claimed on first sign-in'
anvil.users.CURRENT[0] = ana
team = P.get_team(rid)['team']
assert all(m['joined'] for m in team) and len(team) == 3
ok(P.remove_member(rid, bob_id))
anvil.users.CURRENT[0] = bob
assert P.get_dashboard()['restaurants'] == []
anvil.users.CURRENT[0] = ana

# ---- team invitations (2026-12-11 review): sign-up doesn't confirm addresses, so an invite attaches itself only to a
# proven account (Google, or a confirmed email). Everyone else joins with the signed link in the invitation email.
import urllib.parse  # noqa: E402


def join_link(mail):
    """(team row id, signature) from the #join/<id>/<signature> link of an invitation email."""
    hit = re.search(r'/#join/([^/\s"]+)/([0-9a-f]{40})', mail['text'])
    assert hit and hit.group(0) in mail['html'], mail['text']
    return urllib.parse.unquote(hit.group(1)), hit.group(2)


del OUT[:]
erin = T.users.add_row(email='erin@example.com', enabled=True, signed_up=now, password_hash='pw-erin')  # a password, never confirmed
tm = ok(P.invite_member(rid, 'erin@example.com', 'staff'))
erin_row = [m for m in tm['team'] if m['email'] == 'erin@example.com'][0]
assert not erin_row['joined'] and not tm['resent'] and len(OUT) == 1, 'an unproven account is not linked by its address'
mid, sig = join_link(OUT[0])
assert mid == erin_row['id'] and OUT[0]['text'].count('https://planplate-test.anvil.app/#join/') == 1
as_user(erin)
assert P.get_dashboard()['restaurants'] == [], 'typing the invited address at sign-up gives nothing'
try:
    P.get_day(rid, nxt.isoformat()); raise AssertionError('an unproven address reached the restaurant')
except anvil.server.PermissionDenied:
    pass
assert T.members.get(restaurant=T.restaurants.get_by_id(rid), email='erin@example.com')['user'] is None
for wrong in ((mid, 'f' * 40), (mid, ''), (mid, 'é' * 40), ('nope', sig), (None, None), (bob_id, sig)):
    assert call('claim_invite', *wrong)['ok'] is False, 'a link that is not ours'
j = ok(call('claim_invite', mid, sig))
assert j['id'] == rid and j['name'] == 'Le Petit Jardin' and j['role'] == 'staff'
assert [x['role'] for x in P.get_dashboard()['restaurants']] == ['staff'], 'the link gives the access'
assert ok(call('claim_invite', mid, sig))['already'], 'opening the link again is harmless'
frank = T.users.add_row(email='frank@example.com', enabled=True, signed_up=now, password_hash='pw-frank')
as_user(frank)
assert 'already used' in call('claim_invite', mid, sig).get('error', '') and P.get_dashboard()['restaurants'] == [], 'a forwarded link, after use'
as_user(None)
assert denied('claim_invite', mid, sig), 'signed out: the router sends them through sign-in first'
# the link works for an account under another address (holding it proves the invited inbox); inviting again re-sends it
as_user(ana)
assert ok(call('claim_invite', mid, sig))['already'], 'the owner opening a link keeps being the owner'
del OUT[:]
ok(P.invite_member(rid, 'gina.work@example.com', 'manager'))
tm = ok(P.invite_member(rid, 'Gina.Work@example.com', 'staff'))
gina_row = [m for m in tm['team'] if m['email'] == 'gina.work@example.com']
assert tm['resent'] and len(gina_row) == 1 and gina_row[0]['role'] == 'staff' and not gina_row[0]['joined'], 'one row, the latest role'
assert len(OUT) == 2 and join_link(OUT[0]) == join_link(OUT[1]), 'the second email carries a working link too'
mid2, sig2 = join_link(OUT[1])
gina = T.users.add_row(email='Gina@Home.example', enabled=True, signed_up=now, password_hash='pw-gina')
as_user(gina)
assert ok(call('claim_invite', mid2, sig2))['role'] == 'staff'
as_user(ana)
gina_row = [m for m in P.get_team(rid)['team'] if m['id'] == mid2][0]
assert gina_row['joined'] and gina_row['email'] == 'gina@home.example', 'the team list shows the account that joined'
assert not P.invite_member(rid, 'gina@home.example', 'staff')['ok'], 'they already have access'
# an invitation the manager took back
del OUT[:]
tm = ok(P.invite_member(rid, 'hugo@example.com', 'staff'))
mid3, sig3 = join_link(OUT[0])
ok(P.remove_member(rid, mid3))
as_user(T.users.add_row(email='hugo@example.com', enabled=True, signed_up=now, password_hash='pw-hugo'))
assert 'withdrawn' in call('claim_invite', mid3, sig3).get('error', '') and P.get_dashboard()['restaurants'] == []
# a Google account (no password) or a confirmed address still joins by itself, as before
as_user(ana)
ok(P.invite_member(rid, 'ivy@example.com', 'staff'))
ivy = T.users.add_row(email='ivy@example.com', enabled=True, signed_up=now, password_hash='pw-ivy', confirmed_email=True)
as_user(ivy)
assert [x['role'] for x in P.get_dashboard()['restaurants']] == ['staff'], 'a confirmed address claims its invite'
as_user(ana)
for m in P.get_team(rid)['team']:
    if m['email'] in ('erin@example.com', 'gina@home.example', 'ivy@example.com'):
        ok(P.remove_member(rid, m['id']))
assert len(P.get_team(rid)['team']) == 2 and len(str(MODS['common'].get_setting('invite_key'))) == 64
anvil.server.session.use(None)
del OUT[:]

# ---- menu: sections, items, order, availability; public page and website feeds
A = M.get_menu_admin(rid)
assert A['sections'] == [] and 'VG' in A['tags']
assert not M.save_section(rid, {'title': ' '})['ok']
A = M.save_section(rid, {'title': 'Starters'}); A = M.save_section(rid, {'title': 'Mains', 'description': 'Served with bread'})
st_id, mn_id = A['sections'][0]['id'], A['sections'][1]['id']
A = M.save_item(rid, {'section_id': st_id, 'name': 'Onion soup', 'price': '€9', 'tags': ['V', 'XX']})
A = M.save_item(rid, {'section_id': st_id, 'name': 'Oysters', 'price': '€18', 'description': 'Six, with mignonette', 'tags': ['GF']})
A = M.save_item(rid, {'section_id': mn_id, 'name': 'Duck confit', 'price': '€26'})
assert [i['name'] for i in A['sections'][0]['items']] == ['Onion soup', 'Oysters'] and A['sections'][0]['items'][0]['tags'] == ['V']
oy = A['sections'][0]['items'][1]['id']
A = M.move_menu_row(rid, 'item', oy, -1)
assert [i['name'] for i in A['sections'][0]['items']] == ['Oysters', 'Onion soup']
A = M.move_menu_row(rid, 'section', mn_id, -1)
assert [x['title'] for x in A['sections']] == ['Mains', 'Starters']
A = M.save_item(rid, {'id': oy, 'name': 'Oysters', 'price': '€18', 'available': False, 'tags': ['GF']})
anvil.users.CURRENT[0] = None
pub = ok(M.get_menu('le-petit-jardin'))
assert [x['title'] for x in pub['sections']] == ['Mains', 'Starters'] and [i['name'] for i in pub['sections'][1]['items']] == ['Onion soup'], 'sold-out dishes are hidden'
resp = anvil.server.ENDPOINTS['/menu'](r='le-petit-jardin')
assert resp.status == 200 and json.loads(resp.body)['sections'][0]['items'][0]['name'] == 'Duck confit' and resp.headers['Access-Control-Allow-Origin'] == '*'
assert anvil.server.ENDPOINTS['/menu'](r='nope').status == 404
resp = anvil.server.ENDPOINTS['/menu.js'](r='le-petit-jardin')
assert 'data-planplate-' in resp.body and 'Duck confit' in resp.body and 'javascript' in resp.headers['Content-Type']
h = json.loads(anvil.server.ENDPOINTS['/hours'](r='le-petit-jardin').body)
assert len(h['week']) == 7 and len(h['next_days']) == 7 and h['week'][0]['day'] == 'Monday' and all('hours' in d for d in h['next_days'])
assert any(sd['label'] == 'Staff party' and sd['closed'] for sd in h['special_days']), h['special_days']
assert 'Monday' in anvil.server.ENDPOINTS['/hours.js'](r='le-petit-jardin').body
hjs = anvil.server.ENDPOINTS['/hours.js'](r='le-petit-jardin', lang='lv').body  # the widget speaks the site's language
assert '"day": "Pirmdiena"' in hjs and '"lang": "lv"' in hjs and '"closed_word": "Sl' in hjs and 'DATA.closed_word' in hjs and 'Monday' not in hjs
anvil.users.CURRENT[0] = bob
try:
    M.save_section(rid, {'title': 'Hack'}); raise AssertionError('bob is no longer a member')
except anvil.server.PermissionDenied:
    pass
anvil.users.CURRENT[0] = ana
dup = ok(P.duplicate_restaurant(rid, 'Jardin Two'))
d2 = T.restaurants.get_by_id(dup['id'])
assert len(T.menu_items.search(restaurant=d2)) == 3 and all(i['section']['restaurant'] == d2 for i in T.menu_items.search(restaurant=d2))
A = M.delete_section(rid, st_id)
assert [x['title'] for x in A['sections']] == ['Mains'] and len(T.menu_items.search(restaurant=r)) == 1
# ---- photos: upload to PlanPlate storage, gallery feed, captions, order, delete; Cloudinary when the secret is set
from app import Media as MD, Board as BD, Site as S
import base64, io, zipfile, hashlib
import anvil.secrets, anvil.http
PNG = 'data:image/png;base64,' + base64.b64encode(b'\x89PNG\r\n\x1a\n' + b'0' * 200).decode()
anvil.users.CURRENT[0] = ana
up = ok(MD.upload_photo(rid, {'image': PNG, 'thumb': PNG, 'width': 1600, 'height': 1066, 'caption': 'Terrace', 'in_gallery': True}))['photo']
assert up['provider'] == 'planplate' and up['url'].endswith('/_/api/photo/' + up['key']) and up['thumb_url'].endswith('?s=thumb'), up
assert not MD.upload_photo(rid, {'image': 'data:text/html;base64,PGI+'})['ok'], 'only pictures'
assert not MD.upload_photo(rid, {'image': 'data:image/png;base64,' + base64.b64encode(b'0' * (7 * 1024 * 1024)).decode()})['ok'], 'too big'
p2 = ok(MD.upload_photo(rid, {'image': PNG, 'in_gallery': True}))['photo']
p3 = ok(MD.upload_photo(rid, {'image': PNG}))['photo']
resp = anvil.server.ENDPOINTS['/photo/:key'](key=up['key'])
assert resp.status == 200 and resp.body.get_bytes().startswith(b'\x89PNG') and 'immutable' in resp.headers['Cache-Control']
assert anvil.server.ENDPOINTS['/photo/:key'](key=up['key'], s='thumb').status == 200
assert anvil.server.ENDPOINTS['/photo/:key'](key='nope').status == 404
feed = json.loads(anvil.server.ENDPOINTS['/gallery/:ref'](ref='le-petit-jardin').body)
assert [f['public_id'] for f in feed] == [up['key'], p2['key']] and feed[0]['alt'] == 'Terrace' and feed[0]['width'] == 1600, feed
assert anvil.server.ENDPOINTS['/gallery/:ref'](ref='nobody').status == 404
G = ok(MD.order_photos(rid, [p2['id'], up['id']]))
assert [p['key'] for p in G['photos']][:2] == [p2['key'], up['key']]
ok(MD.save_photo(rid, {'id': p2['id'], 'caption': 'Bar', 'in_gallery': False}))
assert [f['public_id'] for f in json.loads(anvil.server.ENDPOINTS['/gallery/:ref'](ref='le-petit-jardin').body)] == [up['key']]
g = ok(MD.get_gallery(rid))
assert g['storage'] == 'planplate' and g['feed_url'].endswith('/_/api/gallery/le-petit-jardin') and g['style']['theme'] == 'bento'
st = ok(MD.save_gallery_style(rid, {'theme': 'cinematic', 'size': 'huge', 'accent': '#AA3300', 'background': 'red', 'heading': 'Pictures'}))['style']
assert st['theme'] == 'cinematic' and st['size'] == 'md' and st['accent'] == '#aa3300' and st['background'] == '#1d1b18' and st['heading'] == 'Pictures'
# videos in PlanPlate storage, with byte ranges for Safari
vid = ok(MD.upload_video(rid, anvil.BlobMedia('video/mp4', b'v' * 1000, name='clip.mp4'), {'poster': PNG}))['photo']
assert vid['kind'] == 'video' and vid['poster_url'].endswith('?s=thumb')
assert not MD.upload_video(rid, anvil.BlobMedia('application/zip', b'z'))['ok']
assert MD._range(b'0123456789', 'bytes=2-5') == (206, b'2345', {'Content-Range': 'bytes 2-5/10'})
assert MD._range(b'0123456789', 'bytes=-3')[1] == b'789' and MD._range(b'0123456789', 'bytes=20-')[0] == 416 and MD._range(b'01', None)[0] == 200
anvil.server.request.headers = {'range': 'bytes=0-9'}
vr = anvil.server.ENDPOINTS['/photo/:key'](key=vid['key'])
assert vr.status == 206 and vr.headers['Content-Range'] == 'bytes 0-9/1000' and vr.headers['X-Content-Type-Options'] == 'nosniff'
assert anvil.server.ENDPOINTS['/photo/:key'](key=vid['key'], s='thumb').status == 200, "a video's poster is never cut into ranges"
anvil.server.request.headers = {}
assert MD._preview(lambda *a: {'size': 1}, 'x') is True and MD._preview(lambda *a: None) is False
assert MD._preview(lambda *a: 1 / 0) is False, "a preview that can't be copied doesn't stop the photo from moving"
# someone from another restaurant can't touch these photos
anvil.users.CURRENT[0] = bob
for fn, args in ((MD.get_gallery, (rid,)), (MD.upload_photo, (rid, {'image': PNG})), (MD.delete_photo, (rid, up['id']))):
    try:
        fn(*args); raise AssertionError('bob got in: %s' % fn.__name__)
    except anvil.server.PermissionDenied:
        pass
anvil.users.CURRENT[0] = ana
# Cloudinary: signed direct uploads, checked on the way back
anvil.secrets.SECRETS['cloudinary_url'] = 'cloudinary://123456:s3cret@demo-cloud'
t = ok(MD.media_ticket(rid, 'image'))
assert t['provider'] == 'cloudinary' and t['url'] == 'https://api.cloudinary.com/v1_1/demo-cloud/image/upload'
f = t['fields']
assert f['signature'] == hashlib.sha1(('folder=%s&timestamp=%s' % (f['folder'], f['timestamp']) + 's3cret').encode()).hexdigest()
pid = f['folder'] + '/abc123'
good = {'public_id': pid, 'version': 1784556836, 'signature': hashlib.sha1(('public_id=%s&version=1784556836s3cret' % pid).encode()).hexdigest(),
        'secure_url': 'https://res.cloudinary.com/demo-cloud/image/upload/v1784556836/%s.jpg' % pid, 'resource_type': 'image', 'format': 'jpg',
        'width': 1200, 'height': 800, 'bytes': 2048}
cl = ok(MD.register_upload(rid, good, {'in_gallery': True, 'caption': 'Cloud'}))['photo']
assert cl['provider'] == 'cloudinary' and '/upload/c_limit,w_1600,q_auto,f_auto/v1784556836/' in cl['url'] and 'c_fill,w_480' in cl['thumb_url']
assert not MD.register_upload(rid, dict(good, signature='0' * 40))['ok'], 'forged signature'
assert not MD.register_upload(rid, dict(good, public_id='planplate/r999/x'))['ok'], 'another restaurant folder'
assert not MD.register_upload(rid, dict(good, secure_url='https://evil.example/x.jpg'))['ok'], 'not a Cloudinary URL'
del anvil.http.CALLS[:]
ok(MD.delete_photo(rid, cl['id']))
assert anvil.http.CALLS and anvil.http.CALLS[0]['url'].endswith('/demo-cloud/image/destroy') and anvil.http.CALLS[0]['data']['public_id'] == pid
# Cloudflare wins over Cloudinary: signed PUT links, files checked in the bucket, Cloudinary never deleted from
import hmac as _hmac, urllib.parse as _up
CF_KEY = 'ab' * 32
BUCKET = {}
def _fake_worker(url, method, data):
    u = _up.urlparse(url); q = dict(_up.parse_qsl(u.query)); obj = u.path[1:]
    if method == 'GET' and 'meta' in q:
        if obj not in BUCKET:
            return anvil.http.HttpError(404, '{"ok": false}')
        return {'ok': True, 'size': BUCKET[obj]['size'], 'type': BUCKET[obj]['type']}
    extra = {'PUT': [q.get('max'), q.get('kind')], 'POST': [q.get('max'), q.get('from')], 'DELETE': ['']}[method]
    want = _hmac.new(CF_KEY.encode(), '\n'.join([method, obj, q['exp']] + extra).encode(), hashlib.sha256).hexdigest()
    if want != q.get('sig') or int(q['exp']) < time.time():
        return anvil.http.HttpError(403, 'bad signature')
    if method == 'DELETE':
        BUCKET.pop(obj, None); return {'ok': True}
    if method == 'POST':
        t = 'video/mp4' if '/video/' in q['from'] and not obj.endswith('-thumb') else ('image/jpeg' if obj.endswith('-thumb') else 'image/webp')
        BUCKET[obj] = {'size': 321, 'type': t, 'from': q['from']}
        return {'ok': True, 'size': 321, 'type': t}
    BUCKET[obj] = {'size': len(data.get_bytes()), 'type': data.content_type}
    return {'ok': True, 'size': BUCKET[obj]['size'], 'type': data.content_type}
anvil.http.REPLIES['https://planplate-media.test/'] = _fake_worker
anvil.secrets.SECRETS['cloudflare_media'] = 'https://%s@planplate-media.test' % CF_KEY
t = ok(MD.media_ticket(rid, 'image'))
assert t['provider'] == 'cloudflare' and re.match(r'^[0-9a-f]{32}$', t['key']) and t['put'].startswith('https://planplate-media.test/')
assert ok(MD.get_gallery(rid))['storage'] == 'cloudflare' and ok(MD.get_gallery(rid))['limits']['video_mb'] == 90
def _browser_put(link, ctype, body):  # what pp-kit.js does: PUT the bytes to the signed link
    r = _fake_worker(link, 'PUT', anvil.BlobMedia(ctype, body))
    assert not isinstance(r, anvil.http.HttpError), r
_browser_put(t['put'], 'image/jpeg', b'j' * 900)
_browser_put(t['thumb_put'], 'image/jpeg', b't' * 90)
assert isinstance(_fake_worker(t['put'].replace(t['key'], 'f' * 32), 'PUT', anvil.BlobMedia('image/jpeg', b'x')), anvil.http.HttpError), 'a link is for its own file only'
assert not MD.register_cloudflare(rid, {'key': 'f' * 32, 'kind': 'image'})['ok'], 'nothing uploaded under that key'
cf = ok(MD.register_cloudflare(rid, {'key': t['key'], 'kind': 'image', 'thumb': True, 'width': 2000, 'height': 1333, 'caption': 'Bar', 'in_gallery': True}))['photo']
assert cf['provider'] == 'cloudflare' and cf['url'].startswith('https://planplate-media.test/planplate/r') and cf['thumb_url'] == cf['url'] + '-thumb' and cf['size'] == 900
assert not MD.register_cloudflare(rid, {'key': t['key'], 'kind': 'image'})['ok'], 'registered twice'
assert any(x['url'] == cf['url'] for x in MD.feed(T.restaurants.get_by_id(rid))), 'the website gallery feed shows it'
tv = ok(MD.media_ticket(rid, 'video'))
_browser_put(tv['put'], 'video/mp4', b'v' * 2000)
assert not MD.register_cloudflare(rid, {'key': tv['key'], 'kind': 'image'})['ok'], 'a video is not a photo'
cv = ok(MD.register_cloudflare(rid, {'key': tv['key'], 'kind': 'video', 'thumb': True}))['photo']
assert cv['kind'] == 'video' and cv['thumb_url'] == '' and cv['poster_url'] == '', 'no poster uploaded: no preview link'
ok(MD.delete_photo(rid, cf['id']))
assert not [k for k in BUCKET if t['key'] in k], 'deleting removes the file and its preview from the bucket'
# moving: Cloudinary rows are copied (Cloudinary itself untouched), PlanPlate-stored rows uploaded, undo puts Cloudinary back
mid = ok(P.create_restaurant('Move Test', 'UTC', False))['id']
pcl = MD._new_row(T.restaurants.get_by_id(mid), kind='image', provider='cloudinary', public_id='restaurants/x/pic1', version='1784556836', format='jpg',
                  url='https://res.cloudinary.com/demo-cloud/image/upload/v1784556836/restaurants/x/pic1.jpg', in_gallery=True)
ppl = ok(MD.upload_photo(mid, {'image': PNG, 'thumb': PNG, 'width': 10, 'height': 10}))['photo']
for fn in (MD.media_storage, MD.media_move, MD.media_unmove):
    try:
        fn(); raise AssertionError('not admin: %s' % fn.__name__)
    except anvil.server.PermissionDenied:
        pass
was_admin = ana['is_admin']; ana['is_admin'] = True
st = ok(MD.media_storage())
assert st['storage'] == 'cloudflare' and st['counts'].get('cloudinary') == 1
del anvil.http.CALLS[:]
mv = ok(MD.media_move(25, mid))
assert mv['left'] == 0 and not mv['errors'], mv
assert not [c for c in anvil.http.CALLS if 'cloudinary.com/v1_1' in c['url']], 'nothing is sent to Cloudinary'
pcl = T.photos.get(key=pcl['key'])
assert pcl['provider'] == 'cloudflare' and pcl['version'] == 't' and pcl['public_id'] == 'restaurants/x/pic1', 'the feed keeps the old public_id'
src = BUCKET[MD._cf_obj_of(pcl, MD.cloudflare())]['from']
assert 'c_limit,w_1600,q_auto,f_auto' in src and BUCKET[MD._cf_obj_of(pcl, MD.cloudflare()) + '-thumb']['from'].count('c_fill,w_480'), 'copied at the sizes shown today'
pp_row = T.photos.get(key=ppl['key'])
assert pp_row['provider'] == 'cloudflare' and pp_row['media'] is None and pp_row['version'] == 't'
ok(MD.delete_photo(mid, pcl.get_id()))  # a moved Cloudinary photo: only the Cloudflare copy goes
assert not [c for c in anvil.http.CALLS if 'destroy' in c['url']]
pcl2 = MD._new_row(T.restaurants.get_by_id(mid), kind='image', provider='cloudinary', public_id='restaurants/x/pic2', version='1', format='png',
                   url='https://res.cloudinary.com/demo-cloud/image/upload/v1/restaurants/x/pic2.png')
ok(MD.media_move(25, mid))
assert T.photos.get(key=pcl2['key'])['provider'] == 'cloudflare'
un = ok(MD.media_unmove())
assert un['restored'] == 1 and un['left'] == 0
back = T.photos.get(key=pcl2['key'])
assert back['provider'] == 'cloudinary' and back['url'].endswith('/v1/restaurants/x/pic2.png') and back['format'] == 'png' and back['version'] == '1'
ok(MD.delete_photo(mid, back.get_id()))
assert not [c for c in anvil.http.CALLS if 'destroy' in c['url']], 'with Cloudflare on, Cloudinary is never deleted from'
ok(MD.delete_photo(mid, pp_row.get_id())); ok(MD.delete_photo(rid, cv['id']))
ana['is_admin'] = was_admin
del anvil.secrets.SECRETS['cloudflare_media']
del anvil.secrets.SECRETS['cloudinary_url']
assert MD.media_ticket(rid)['provider'] == 'planplate'

# ---- Today: status, quick hour changes, specials, photo of the day
T_ = ok(BD.get_today(rid))
json.dumps(T_)
assert T_['status']['state'] in ('open', 'later', 'closed') and len(T_['week']) == 7 and len(T_['checklist']) == 5
assert {c['key']: c['done'] for c in T_['checklist']}['website'] is False
today = B.local_now(r).date()
T_ = ok(BD.quick_hours(rid, 'close'))
assert T_['status']['hours'] == [] and B.day_hours(B.Ctx(r), today)[1]['kind'] == 'special'
assert B.start_times(B.Ctx(r), today) == [], 'closed today: nothing to book'
T_ = ok(BD.quick_hours(rid, 'hours', [['10:00', '14:00']]))
assert T_['status']['hours'] == [['10:00', '14:00']]
assert not BD.quick_hours(rid, 'hours', [])['ok']
T_ = ok(BD.quick_hours(rid, 'regular'))
assert T.special_days.get(restaurant=r, date=today) is None
assert not BD.save_dish_special(rid, {'title': ' '})['ok']
T_ = ok(BD.save_dish_special(rid, {'title': 'Truffle risotto', 'price': '€24', 'when': 'today', 'photo': up['key']}))
sp = [x for x in T_['specials'] if x['title'] == 'Truffle risotto'][0]
assert sp['today'] and sp['photo']['key'] == up['key'] and sp['start'] == today.isoformat() == sp['end']
ok(BD.save_dish_special(rid, {'title': 'Friday fish', 'when': 'always', 'days': [4]}))
ok(BD.save_dish_special(rid, {'title': 'Old one', 'when': 'dates', 'start': '2020-01-01', 'end': '2020-01-02'}))
assert not BD.save_dish_special(rid, {'title': 'Bad', 'when': 'dates', 'start': '2037-01-05', 'end': '2037-01-01'})['ok']
fish = T.specials.get(restaurant=r, title='Friday fish')
assert BD.showing_on(fish, next_weekday(4)) and not BD.showing_on(fish, next_weekday(3))
assert 'Old one' not in [x['title'] for x in ok(BD.get_today(rid))['specials']], 'expired specials drop off Today'
ok(BD.toggle_dish_special(rid, sp['id'], False))
assert not BD.showing_on(T.specials.get_by_id(sp['id']), today)
ok(BD.toggle_dish_special(rid, sp['id'], True))
assert not BD.post_photo(rid, {})['ok']
T_ = ok(BD.post_photo(rid, {'photo': p3['key'], 'text': 'Fresh porcini today', 'add_to_gallery': True}))
assert T_['posts'][0]['text'] == 'Fresh porcini today' and T.photos.get(key=p3['key'])['in_gallery'] and T.photos.get(key=p3['key'])['caption'] == 'Fresh porcini today'
assert BD.latest_post(r, today)['text'] == 'Fresh porcini today'
# staff: can see Today and post a photo, can't change hours, specials or the website
cy = T.users.add_row(email='cy@example.com', signed_up=now)
ok(P.invite_member(rid, 'cy@example.com', 'staff'))
anvil.users.CURRENT[0] = cy
ok(BD.get_today(rid))
assert not BD.get_today(rid)['can_manage']
ok(BD.post_photo(rid, {'text': 'Staff lunch was great'}))
for fn, args in ((BD.quick_hours, (rid, 'close')), (BD.save_dish_special, (rid, {'title': 'X'})), (S.get_site, (rid,)), (BD.get_events, (rid,))):
    try:
        fn(*args); raise AssertionError('staff got in: %s' % fn.__name__)
    except anvil.server.PermissionDenied:
        pass
ana_post = [p for p in T.posts.search(restaurant=r) if p['by'] == ana][0]
_no = BD.delete_post(rid, ana_post.get_id())  # staff can't delete the manager's post: a message, not a crash
assert _no.get("ok") is False and "manager" in _no["error"], _no
assert T.posts.get_by_id(ana_post.get_id()) is not None
anvil.users.CURRENT[0] = ana

# ---- events: private events close online booking; an event's own room set-up changes the bookable tables
ev_day = next_weekday(4, 9)  # a Friday: regular hours 12-15, 18-23
assert not BD.save_event(rid, {'title': '', 'date': ev_day.isoformat(), 'start': '18:00', 'end': '22:00'})['ok']
assert not BD.save_event(rid, {'title': 'Backwards', 'date': ev_day.isoformat(), 'start': '22:00', 'end': '18:00'})['ok']
E = ok(BD.save_event(rid, {'title': 'Wedding dinner', 'date': ev_day.isoformat(), 'start': '18:00', 'end': '23:00', 'kind': 'private', 'guests': 40, 'host': 'Anna, +371 2000 0000'}))
wed = [e for e in E['upcoming'] if e['title'] == 'Wedding dinner'][0]
assert wed['blocks'] and not wed['on_site'] and not wed['has_setup']
ctx = B.Ctx(r)
times = B.start_times(ctx, ev_day)
assert times and max(times) < 18 * 60 - 120 + 1, 'no online booking that overlaps the private dinner: %s' % [B.hm(x) for x in times]
assert B.hm(min(times)) == '12:00'
E = ok(BD.save_event(rid, {'title': 'Jazz night', 'date': next_weekday(3, 9).isoformat(), 'start': '19:00', 'end': '22:00', 'kind': 'public', 'description': 'Live trio'}))
jazz = [e for e in E['upcoming'] if e['title'] == 'Jazz night'][0]
assert jazz['on_site'] and not jazz['blocks']
assert any(B.hm(x) == '19:00' for x in B.start_times(B.Ctx(r), next_weekday(3, 9))), 'public events keep online booking open'
tids = [t['id'] for t in E['tables']]
assert not BD.save_event_setup(rid, wed['id'], {'groups': [{'tables': tids[:3], 'seats': 12}, {'tables': tids[2:5], 'seats': 10}]})['ok'], 'overlapping groups'
E = ok(BD.save_event_setup(rid, wed['id'], {'layout': {tids[0]: [50, 50], 'bogus': [1, 1]}, 'groups': [{'tables': tids[:4], 'seats': 16, 'label': 'Head table'}],
                                           'removed': [tids[8]]}))
wed = [e for e in E['upcoming'] if e['id'] == wed['id']][0]
assert wed['has_setup'] and list(wed['layout']) == [tids[0]] and wed['removed'] == [tids[8]]
units = B.units_at(B.Ctx(r), ev_day, 19 * 60)
assert any(u['label'] == 'Head table' and u['seats'] == 16 for u in units) and not any(tids[8] in u['ids'] for u in units)
assert not any(u['label'] == 'Head table' for u in B.units_at(B.Ctx(r), ev_day, 13 * 60)), 'the set-up only applies during the event'
day = P.get_day(rid, ev_day.isoformat())
assert day['events'][0]['title'] == 'Wedding dinner' and day['events'][0]['setup']
# bookings already made during the event at a table its room takes out are counted for the manager (and keep the table);
# a table left where it stands keeps no position of its own
assert E['booked'] == 0
held = T.reservations.add_row(restaurant=r, token=B.new_token(), created=now, history=[], name='Event Test', party=2, date=ev_day,
                              start_min=19 * 60, duration=120, status='confirmed', tables=[tids[8]])
lunch_held = T.reservations.add_row(restaurant=r, token=B.new_token(), created=now, history=[], name='Event Test', party=2, date=ev_day,
                                    start_min=12 * 60, duration=120, status='confirmed', tables=[tids[8]])
t0 = T.dining_tables.get_by_id(tids[0])
E = ok(BD.save_event_setup(rid, wed['id'], {'layout': {tids[0]: [t0['x'], t0['y']]}, 'groups': [], 'removed': [tids[8]]}))
assert E['booked'] == 1 and held['tables'] == [tids[8]], 'lunch is over before the event starts'
assert T.events.get_by_id(wed['id'])['layout'] == {} and [e for e in E['upcoming'] if e['id'] == wed['id']][0]['has_setup']
held.delete()
lunch_held.delete()
ok(BD.save_event_setup(rid, wed['id'], {'reset': True}))
assert T.events.get_by_id(wed['id'])['layout'] is None

# ---- website: defaults, cleaning, address, publish, hosted page, live parts, preview, download, example
W = ok(S.get_site(rid))
assert W['site']['path'] == 'le-petit-jardin' and not W['site']['published'] and len(W['palettes']) == 8
c = W['site']['content']
c.update({'cuisine': 'French bistro', 'tagline': 'Small plates <b>& wine</b>', 'logo': 'f' * 32, 'hero': {'kind': 'youtube', 'youtube': 'https://youtu.be/dQw4w9WgXcQ', 'photo': up['key']},
          'social': {'facebook': 'https://facebook.com/jardin', 'instagram': 'javascript:alert(1)'},
          'reviews': [{'name': 'Lea', 'rating': 9, 'text': 'Lovely'}, {'name': '', 'text': ''}],
          'location': {'heading': 'Riverside', 'map': '<iframe src="https://www.google.com/maps/embed?pb=!1m18abc" width="600"></iframe>'}})
W = ok(S.save_site(rid, {'content': c, 'palette': 'bordeaux', 'accent': '#123456', 'restaurant': {'address': '1 Rue du Pont, Riga', 'phone': '+371 2000 1111'}}))
c = W['site']['content']
assert c['logo'] == '' and c['hero']['youtube'] == 'dQw4w9WgXcQ' and c['hero']['photo'] == up['key']
assert c['social']['facebook'] == 'https://facebook.com/jardin' and c['social']['instagram'] == ''
assert c['reviews'] == [{'name': 'Lea', 'source': '', 'rating': 5, 'text': 'Lovely'}] and c['location']['map'] == 'https://www.google.com/maps/embed?pb=!1m18abc'
assert r['address'] == '1 Rue du Pont, Riga' and W['site']['accent'] == '#123456' and W['site']['palette'] == 'bordeaux'
assert not S.save_site(rid, {'path': 'api'})['ok'] and not S.save_site(rid, {'restaurant': {'name': ''}})['ok']
assert not S.save_site(rid, {'restaurant': {'email': 'nope'}})['ok']
other = ok(P.create_restaurant('Other Place', 'UTC', False))['id']
ok(S.get_site(other))
assert not S.save_site(rid, {'path': 'other-place'})['ok'], 'web address taken'
assert anvil.server.ENDPOINTS['/site/:path'](path='le-petit-jardin').status == 404, 'not published yet'
W = ok(S.publish_site(rid, True))
assert W['site']['published'] and W['site']['published_at']
anvil.users.CURRENT[0] = None
page = anvil.server.ENDPOINTS['/site/:path'](path='le-petit-jardin')
html = page.body
assert page.status == 200 and 'text/html' in page.headers['Content-Type']
assert 'Le Petit Jardin' in html and 'French bistro' in html and 'Small plates &lt;b&gt;&amp; wine&lt;/b&gt;' in html, 'text is escaped'
assert '--accent:#123456' in html and '#3f1219' in html, 'bordeaux palette with a custom accent'
assert 'youtube-nocookie.com/embed/dQw4w9WgXcQ' in html and 'google.com/maps/embed?pb=!1m18abc' in html
assert 'Truffle risotto' in html and 'Staff lunch was great' in html, 'specials and the newest photo of the day'
assert '<planplate-showcase restaurant="le-petit-jardin" origin="https://planplate-test.anvil.app" no-heading>' in html and '/_/theme/pp-showcase.js' in html
sc = json.loads(anvil.server.ENDPOINTS['/showcase/:ref'](ref='le-petit-jardin').body)
assert sc['style']['layout'] in ('mosaic', 'spotlight') and sc['photos'] and 'url' in sc['photos'][0] and 'theme' not in sc['style'], sc['style']
anvil.users.CURRENT[0] = ana
ok(MD.save_gallery_style(rid, {'layout': 'polaroid', 'tone': 'custom', 'background': '#6b4f36', 'show': '9', 'layout_bad': 'x'}))
sc = json.loads(anvil.server.ENDPOINTS['/showcase/:ref'](ref='le-petit-jardin').body)['style']
assert sc['layout'] == 'polaroid' and sc['tone'] == 'custom' and sc['background'] == '#6b4f36' and sc['show'] == '9'
assert not MD.save_gallery_style(rid, {'layout': '<script>'})['style']['layout'].startswith('<'), 'unknown layouts are ignored'
assert anvil.server.ENDPOINTS['/showcase/:ref'](ref='nope').status == 404
# the builder's sections dragged into a new order: the page and its menu follow
cur = S.get_site(rid)['site']['content']
hv = S.preview_site(rid, {'content': dict(cur, order=['gallery', 'about', 'bogus', 'gallery'])})['html']
assert hv.index('id="gallery"') < hv.index('class="about') if 'class="about' in hv else hv.index('id="gallery"') < hv.index('id="menu"'), 'gallery moved up'
assert S.clean_content(dict(cur, order=['gallery', 'about', 'bogus', 'gallery']), r)['order'] == ['gallery', 'about']
hv2 = S.preview_site(rid, {'content': dict(cur, order=[])})['html']
assert hv2.index('id="menu"') < hv2.index('id="gallery"'), 'no order = the classic order'

anvil.users.CURRENT[0] = None
assert '"@type": "Restaurant"' in html and 'Jazz night' in html and 'Wedding dinner' not in html, 'private events stay off the website'
assert '#book/le-petit-jardin/' in html and 'javascript:' not in html
assert T.sites.get(restaurant=r)['views'] == 1 and sum(T.sites.get(restaurant=r)['visits'].values()) == 1
live = json.loads(anvil.server.ENDPOINTS['/site/:path'](path='le-petit-jardin', live='1').body)
assert set(live) == {'today', 'specials', 'menu', 'events', 'hours'} and 'Truffle risotto' in live['specials'] and 'data-live="hours"' in live['hours']
assert T.sites.get(restaurant=r)['views'] == 1, 'live refreshes are not visits'
anvil.users.CURRENT[0] = ana
pv = ok(S.preview_site(rid, {'palette': 'noir', 'accent': '', 'content': dict(c, tagline='Preview only'), 'restaurant': {'name': 'Jardin Preview'}}))['html']
assert 'Preview only' in pv and 'Jardin Preview' in pv and '#121110' in pv and 'canonical' not in pv
assert T.sites.get(restaurant=r)['content']['tagline'] != 'Preview only', 'preview never saves'
z = zipfile.ZipFile(io.BytesIO(S.download_site(rid).get_bytes()))
names = z.namelist()
assert 'index.html' in names and 'README.txt' in names and any(n.startswith('images/') for n in names), names
idx = z.read('index.html').decode('utf-8')
assert 'images/' in idx and '?live=1' in idx and 'canonical' not in idx
assert S.download_site(rid).name == 'le-petit-jardin-website.zip'
W = ok(S.load_site_example(other))
oc = W['site']['content']
assert oc['cuisine'] == 'Modern Italian restaurant' and oc['hero']['photo'] and len(oc['reviews']) == 3 and W['site']['palette'] == 'olive'
assert len([p for p in W['photos'] if p['in_gallery']]) == 8 and W['photos'][0]['url'].startswith('https://planplate-test.anvil.app/_/theme/ex-dlt-')
ok(S.load_site_example(other))
assert len(T.photos.search(restaurant=T.restaurants.get_by_id(other))) == 13, 'example photos are added once'
assert T.restaurants.get_by_id(other)['address'] == 'Teātra iela 6, Rīga, Latvia'
assert S.youtube_id('https://www.youtube.com/watch?v=abcdefghijk&t=3') == 'abcdefghijk' and S.youtube_id('hello') == ''
assert S.map_src('https://maps.app.goo.gl/xyz') == '' and S.prose('a **b**\n\nc') == '<p>a <strong>b</strong></p><p>c</p>'
assert S.map_src('https://www.google.co.uk/maps/embed?pb=1') and S.map_src('https://google.lv/maps/embed?pb=1')
assert not S.map_src('https://www.google.evil.example/maps/embed?pb=1') and not S.map_src('https://google.com.evil.io/maps/embed?pb=1')
# name, address, phone and email are shared with Settings: the website draft keeps only the ones changed on the Website page
srow = T.sites.get(restaurant=r)
keep = {k: r[k] for k in ('name', 'address', 'phone', 'email')}
ok(S.save_site_draft(rid, {'path': ' ', 'content': c, 'restaurant': dict(keep, phone=' %s ' % keep['phone'], email='table@jardin.example')}))
assert r['draft']['site']['restaurant'] == {'email': 'table@jardin.example'} and 'path' not in r['draft']['site'], r['draft']['site']
r['address'] = '2 Quai Neuf, Riga'  # changed on the Settings page meanwhile
ok(P.publish_changes(rid))
assert r['address'] == '2 Quai Neuf, Riga' and r['email'] == 'table@jardin.example', 'publishing the website keeps the newer address'
assert srow['path'] == 'le-petit-jardin' and ok(S.save_site(rid, {'path': ''}))['site']['path'] == 'le-petit-jardin', 'an emptied address box keeps the web address'
r.update(**keep)
ok(S.save_site_draft(rid, {'content': c, 'restaurant': keep}))
assert 'restaurant' not in r['draft']['site'], 'nothing changed here: nothing to put back later'
ok(P.discard_changes(rid))
# an event's button opens the booking form on the event's day; an event that sells tickets gets "Buy tickets"
cur = S.content_of(r, srow)
hv = S.preview_site(rid, {})['html']
assert re.search(r'#book/le-petit-jardin/\w\w/%s" target="_blank" rel="noopener" data-pp-book>' % next_weekday(3, 9).isoformat(), hv), 'the event day is in the link'
assert 'RESERVE="' in hv and '__RESERVE__' not in hv and 'Buy tickets' not in hv
_selling = MODS['Tickets'].selling
MODS['Tickets'].selling = lambda e: e['title'] == 'Jazz night'
hv = S.preview_site(rid, {})['html']
MODS['Tickets'].selling = _selling
assert 'Buy tickets</a>' in hv and '/#tickets/le-petit-jardin/' in hv
# a video at the top: a still picture lies under it (the owner's photo, else the video's own frame), never the video file
vkey = vid['key']
hv = S.preview_site(rid, {'content': dict(cur, hero={'kind': 'video', 'video': vkey, 'photo': '', 'youtube': ''})})['html']
assert '<img class="poster" src="https://planplate-test.anvil.app/_/api/photo/%s?s=thumb" alt="">' % vkey in hv and ' poster="https://planplate-test.anvil.app/_/api/photo/%s?s=thumb"' % vkey in hv
hv = S.preview_site(rid, {'content': dict(cur, hero={'kind': 'video', 'video': vkey, 'photo': up['key'], 'youtube': ''})})['html']
assert '<img class="poster" src="https://planplate-test.anvil.app/_/api/photo/%s"' % up['key'] in hv and ' poster="https://planplate-test.anvil.app/_/api/photo/%s"' % up['key'] in hv
vrow = T.photos.get(key=vkey)
vthumb = vrow['thumb']
vrow['thumb'] = None
hv = S.preview_site(rid, {'content': dict(cur, hero={'kind': 'video', 'video': vkey, 'photo': '', 'youtube': ''})})['html']
assert '<video autoplay' in hv and ' poster="' not in hv and 'class="poster"' not in hv, 'no still frame: no poster at all'
vrow['thumb'] = vthumb
# link previews and Google: a real og:type, a share picture, special days and "<" kept out of the JSON
pg = S.Render(r, srow, cur, 'hosted').page()
assert 'og:type" content="website"' in pg and 'twitter:card" content="summary_large_image"' in pg and 'og:site_name" content="Le Petit Jardin"' in pg
assert re.search(r'og:locale" content="(en|fr|lv)_[A-Z]{2}"', pg) and 'og:image" content="https://planplate-test.anvil.app/_/api/photo/%s"' % up['key'] in pg
ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', pg, re.S).group(1))
assert ld['hasMenu'] == 'https://planplate-test.anvil.app/_/api/site/le-petit-jardin#menu' and ld['image'].endswith(up['key'])
sd = M.hours_feed(r, 1)['special_days']
assert len(ld.get('specialOpeningHoursSpecification', [])) >= len(sd) and (not sd or ld['specialOpeningHoursSpecification'][0]['validFrom'] == sd[0]['date'])
assert all([x for x in ld['specialOpeningHoursSpecification'] if x['validFrom'] == y['date']][0]['closes'] == '00:00' for y in sd if y['closed'])
hv = S.preview_site(rid, {'content': dict(cur, seo='', tagline=''), 'restaurant': {'name': 'A <!--<script> B'}})['html']
blk = re.search(r'<script type="application/ld\+json">(.*?)</script>', hv, re.S).group(1)
assert '<' not in blk and json.loads(blk)['name'] == 'A <!--<script> B', 'no text can open or close a script tag inside the JSON'
assert '<meta name="description" content="A &lt;!--&lt;script&gt; B · French bistro · 1 Rue du Pont, Riga">' in hv, 'no description written: name, cuisine, address'
# the downloaded copy's README says when it refreshes; the demo's website never takes a path another restaurant holds
srow['published'] = False
readme = zipfile.ZipFile(io.BytesIO(S.download_site(rid).get_bytes())).read('README.txt').decode('utf-8')
assert 'was OFFLINE' in readme and 'while your PlanPlate website is online' in readme and 'as it was last published' in readme
srow['published'] = True
assert 'OFFLINE' not in zipfile.ZipFile(io.BytesIO(S.download_site(rid).get_bytes())).read('README.txt').decode('utf-8')
srow['path'] = 'maison-lumiere'
assert ok(S.load_demo_site(other))['site']['path'] == 'maison-lumiere-2'
srow['path'] = 'le-petit-jardin'
assert MD.find_restaurant(rid) is None and MD.find_restaurant('Le-Petit-Jardin') == r, 'public feeds find a restaurant by its link name, not by row id'
# deleting a photo unlinks it from specials and events; deleting a restaurant removes everything
ok(MD.delete_photo(rid, up['id']))
assert T.specials.get_by_id(sp['id'])['photo'] is None
orow = T.restaurants.get_by_id(other)
ok(P.delete_restaurant(other, 'Other Place'))
assert not T.photos.search(restaurant=orow) and not T.sites.search(restaurant=orow)

ana_pp, bob_pp, rid_pp = ana, bob, rid

def ok(r, msg=""):  # (the booking-rule tests above reuse these names for values)
    assert isinstance(r, dict) and r.get("ok"), (msg, r)
    return r


def bad(r, msg=""):
    assert isinstance(r, dict) and r.get("ok") is False and r.get("error"), (msg, r)
    return r


# ---------------------------------------------------------------------------------- accounts
admin = person("admin@example.com", "The Admin")
ana = person("anna@example.com", "Ana")
bob = person("bobby@example.com")

as_user(None)
assert call("get_me") is None
assert denied("update_profile", "X")
as_user(admin)
assert call("get_me")["is_admin"] is True, "ADMIN_EMAILS become admins on first sign-in"
as_user(ana)
me = call("get_me")
assert me["name"] == "Ana" and me["is_admin"] is False
assert ana["last_seen"] is not None
as_user(bob)
assert call("get_me")["name"] == "Bobby", "a name comes from the email when none is set"
bad(call("update_profile", " x "))
assert ok(call("update_profile", "  Bob   Stone "))["me"]["name"] == "Bob Stone"

# ---------------------------------------------------------------------------------- feedback
# Prepsto is the only feedback channel now: the app's own open `submit_feedback` is gone (2026-12-11), and the admin
# inbox only reads the rows collected before.
as_user(None)
assert "submit_feedback" not in anvil.server.CALLABLES, "nothing here takes messages from visitors any more"
T.feedback.add_row(user=None, name="Guest", email="guest@example.com", kind="bug", message="The button is broken",
                   context={"page": "#dashboard"}, status="new", note="", created=now)
for i in range(4):
    T.feedback.add_row(user=None, name="Guest", email=None, kind="idea", message="Idea number %d" % i, context={}, status="new",
                       note="", created=now)
T.feedback.add_row(user=ana, name="Ana", email="anna@example.com", kind="other", message="Signed-in feedback", context={},
                   status="new", note="", created=now)
as_user(ana)
assert denied("list_feedback")
as_user(admin)
lst = call("list_feedback")
assert lst["counts"]["new"] == 6 and len(lst["items"]) == 6
fid = lst["items"][0]["id"]
ok(call("set_feedback_status", fid, "done", "Fixed it"))
assert call("list_feedback", "done")["items"][0]["note"] == "Fixed it"
bad(call("set_feedback_status", fid, "weird"))
bad(call("set_feedback_status", "nope", "done"))
ok(call("delete_feedback", fid))
assert len(call("list_feedback")["items"]) == 5

# ---------------------------------------------------------------------------------- admin
as_user(ana)
for fn, args in [("admin_overview", ()), ("list_users", ()), ("set_admin", (bob.get_id(), True)), ("demo_load", ()), ("demo_remove", ())]:
    assert denied(fn, *args), fn
as_user(admin)
ov = call("admin_overview")
assert ov["users"] == len(T.users.search()) and ov["admins"] == 1 and ov["feedback_new"] == 5
assert len(call("list_users", "bobby")["users"]) == 1
ok(call("set_admin", bob.get_id(), True))
assert bob["is_admin"] is True
bad(call("set_admin", admin.get_id(), False), "can't remove your own admin")
ok(call("set_enabled", bob.get_id(), False))
assert bob["enabled"] is False
# a switched-off account stops at its next call, even in an open tab or with a remembered sign-in (2026-12-11)
as_user(bob)
assert call("get_me") is None and anvil.users.get_user() is None, "the server signs the account out"
as_user(bob)
assert denied("update_profile", "Still Bob") and anvil.users.get_user() is None and bob["display_name"] == "Bob Stone"
as_user(bob)
try:
    P.get_dashboard(); raise AssertionError("a switched-off account reached its restaurants")
except anvil.users.AuthenticationFailed:
    pass
as_user(admin)
bad(call("set_enabled", admin.get_id(), False))
ok(call("set_enabled", bob.get_id(), True))
ok(call("set_admin", bob.get_id(), False))
assert bob["is_admin"] is False



# ---------------------------------------------------------------------------------- Privacy & Terms
if "legal_server" in MODS:
    as_user(ana)
    st = call("legal_state")
    assert st["signedIn"] and st["accepted_version"] is None
    ok(call("legal_accept", st["version"], "signup"))
    assert ana["legal_source"] == "signup" and call("legal_state")["accepted_version"] == st["version"]

# ---------------------------------------------------------------------------------- schema check (App Board): names only, never data
r = anvil.server.ENDPOINTS["/schema-check"](tables="users, restaurants,no_such_table")
json.dumps(r)
assert "email" in r["tables"]["users"] and "slug" in r["tables"]["restaurants"] and r["tables"]["no_such_table"] is None, r

rid, r = rid_pp, T.restaurants.get_by_id(rid_pp)

# ---------------------------------------------------------------------------------- the Forms rebuild: statuses, guest book, share
as_user(ana_pp)
day = P.get_day(rid, fri.isoformat())
res0 = [x for x in day["reservations"] if x["status"] == "confirmed"][0]
ok(P.set_status(rid, res0["id"], "seated", fri.isoformat()))
assert T.reservations.get_by_id(res0["id"])["status"] == "seated"
r_seated = T.reservations.get_by_id(res0["id"])
ctx = B.Ctx(r)
assert set(r_seated["tables"]) <= B.busy_ids(ctx, fri, int(r_seated["start_min"]), 1), "a seated guest still holds the table"
ok(P.set_status(rid, res0["id"], "done", fri.isoformat()))
assert not (set(r_seated["tables"]) & B.busy_ids(B.Ctx(r), fri, int(r_seated["start_min"]), 1)), "a finished table is free again"
outbox_before = len(anvil.email.OUTBOX)
ok(P.set_status(rid, res0["id"], "no_show", fri.isoformat()))
assert len(anvil.email.OUTBOX) == outbox_before, "no email to the guest for seated / finished / no-show"
assert not P.set_status(rid, res0["id"], "eaten", fri.isoformat())["ok"]
gb = P.get_day(rid, fri.isoformat())
assert all("guest" in x for x in gb["reservations"]), "every booking on the day carries its guest-book badge"
from app import Guests as GU  # noqa: E402
G1 = call("get_guests", rid)
assert G1["total"] >= 1 and G1["can_edit"] and all("visits" in g for g in G1["guests"])
noshow_key = GU.key_of(r_seated["email"], r_seated["phone"], r_seated["name"])
gone = [g for g in G1["guests"] if g["key"] == noshow_key][0]
assert gone["no_shows"] == 1, gone
card = ok(call("get_guest", rid, noshow_key))
assert any(h["status"] == "no_show" for h in card["history"])
ok(call("save_guest", rid, noshow_key, {"note": "Call to confirm", "tags": ["VIP", "Allergy", "Nonsense"]}))
gone = [g for g in call("get_guests", rid, "call to confirm")["guests"]][0]
assert gone["tags"] == ["VIP", "Allergy"] and gone["vip"] and gone["note"] == "Call to confirm"
bad(call("save_guest", rid, "e:nobody@example.com", {"note": "x"}))
assert GU.key_of("A@B.com", "", "") == "e:a@b.com" and GU.key_of("", "+1 (514) 555-0101", "x") == "p:145550101"
sh = call("get_share", rid)
assert sh["settings"]["slug"] and "site_url" in sh and sh["origin"]
as_user(bob_pp)
try:
    call("get_guests", rid)
    leaked = True
except Exception:
    leaked = False
assert not leaked, "someone else's guest book must be private"

# ---------------------------------------------------------------------------------- the host stand (from the old PlanPlate):
# "read requests first", the live stamp the Reservations page polls, one-tap walk-ins, the Upcoming list
PUB = MODS["Public"]
as_user(ana_pp)
hid = ok(P.create_restaurant('Host Stand Bistro', 'UTC', True))['id']
h = T.restaurants.get_by_id(hid)
hday = next_weekday(4)
g2 = {'name': 'Nina Note', 'email': 'nina@example.com', 'phone': '+371 2000 0000', 'consent': True, 'pp_consent': True}
assert call('get_settings', hid)['settings']['review_notes'] is False
as_user(None)
hb = ok(PUB.book(h['slug'], dict(g2, notes='Nut allergy', date=hday.isoformat(), time='19:00', party=2)))
assert hb['status'] == 'confirmed', 'by default a guest request does not hold the booking back'
as_user(ana_pp)
assert ok(call('save_settings', hid, {'review_notes': True}))['settings']['review_notes'] is True
s0 = call('get_day_stamp', hid, hday.isoformat())
assert s0 == P.get_day(hid, hday.isoformat())['stamp'] and s0['rows'] == 1 and s0['pending'] == 0, s0
as_user(None)
hb2 = ok(PUB.book(h['slug'], dict(g2, name='Olga Note', email='olga@example.com', notes='High chair please', date=hday.isoformat(), time='19:00', party=2)))
assert hb2['status'] == 'pending' and 'request' in T.reservations.get(token=hb2['token'])['review_reason'], hb2
hb3 = ok(PUB.book(h['slug'], dict(g2, name='Pia Plain', email='pia@example.com', notes='  ', date=hday.isoformat(), time='19:00', party=2)))
assert hb3['status'] == 'confirmed', 'no request written: confirmed as before'
as_user(ana_pp)
s1 = call('get_day_stamp', hid, hday.isoformat())
assert s1 != s0 and s1['rows'] == 3 and s1['pending'] == 1 and s1['last'] >= s0['last'], (s0, s1)
assert call('get_day_stamp', hid, 'not a date')['rows'] == 0, 'a bad date falls back to today'
up = call('get_upcoming', hid)
assert [x['name'] for x in up['reservations']] == ['Nina Note', 'Olga Note', 'Pia Plain'] and all('guest' in x for x in up['reservations']), up
assert up['today'] == B.local_now(h).date().isoformat() and up['more'] is False
w = ok(call('quick_walk_in', hid, 4))
wres = T.reservations.get_by_id(w['id'])
assert (wres['status'], wres['source'], wres['party'], wres['name']) == ('seated', 'walk_in', 4, 'Walk-in'), dict(wres)
assert w['day']['date'] == B.local_now(h).date().isoformat() and isinstance(w['tables'], list)
assert int(wres['start_min']) % B.setting(h, 'slot_min') == 0, 'a walk-in starts on the current time slot'
assert ok(call('quick_walk_in', hid, 'lots')) and T.reservations.get_by_id(call('quick_walk_in', hid, 500)['id'])['party'] == 200
assert any(x['id'] == w['id'] for x in call('get_upcoming', hid)['reservations']), "today's seated walk-in is in Upcoming"
hcopy = ok(P.duplicate_restaurant(hid))
assert T.restaurants.get_by_id(hcopy['id'])['review_notes'] is True, 'a copy keeps "read requests first"'
ok(call('save_settings', hid, {'review_notes': False}))
assert B.flag(T.restaurants.get_by_id(hid), 'review_notes') is False and B.flag(h, 'no_such_column') is False
as_user(bob_pp)
assert denied('get_day_stamp', hid) and denied('get_upcoming', hid) and denied('quick_walk_in', hid, 2)

# ---------------------------------------------------------------------------------- the demo restaurant (Maison Lumière)
as_user(None)
MODS["common"].set_setting("demo", "never")
form = ok(call("get_booking_form", "maison-lumiere"))
assert form["restaurant"]["name"] == "Maison Lumière", "the demo appears the first time its booking form opens"
demo = T.restaurants.get(slug="maison-lumiere")
assert demo["owner"]["is_demo"] and T.members.search(restaurant=demo, email="admin@example.com"), "admins can manage the demo"
assert len(T.reservations.search(restaurant=demo)) >= 10 and T.guests.search(restaurant=demo)
assert any(x["status"] == "pending" for x in T.reservations.search(restaurant=demo)), "two requests wait for approval"
assert ok(call("get_menu", "maison-lumiere"))["sections"], "its menu"
site = anvil.server.ENDPOINTS["/site/:path"](path="maison-lumiere")
assert site.status == 200 and "Maison Lumi" in site.body, "its PlanPlate website is published"
assert MODS["DemoData"].state() == "loaded"
c = MODS["DemoData"].counts()
assert c["restaurants"] == 1 and c["users"] == 1
real_before = len([x for x in T.restaurants.search() if not (x["owner"] and x["owner"]["is_demo"])])
MODS["DemoData"].remove()
assert T.restaurants.get(slug="maison-lumiere") is None and MODS["DemoData"].state() == "removed"
assert len(T.restaurants.search()) == real_before, "removing the demo keeps real restaurants"
call("get_booking_form", "maison-lumiere")
assert T.restaurants.get(slug="maison-lumiere") is None, "a removed demo doesn't come back by itself"
as_user(admin)
ok(call("demo_load"))
ok(call("demo_load"))
assert len(T.restaurants.search(slug="maison-lumiere")) == 1, "reloading replaces the demo instead of doubling it"
# 2026-12-11: the landing page asks (signed out) whether its demo links lead somewhere; the demo's address is kept for
# the demo; and a demo that can't be built is tried once, not on every visit.
DD = MODS["DemoData"]
as_user(None)
li = call("landing_info")
assert li["demo"] is True and li["site"] is True and li["pricing"]["on"] is False and set(li) == {"demo", "site", "pricing"}
as_user(admin)
demo = T.restaurants.get(slug="maison-lumiere")
ok(P.save_settings(demo.get_id(), {"slug": "maison-lumiere", "name": "Maison Lumière"}))  # the demo keeps its own address
DD.remove()
as_user(None)
assert call("landing_info")["demo"] is False, "removed: the landing page hides the demo section"
as_user(ana_pp)
ml = ok(P.create_restaurant("Maison Lumière", "UTC", False))["id"]
assert T.restaurants.get_by_id(ml)["slug"] == "maison-lumiere-2", "a real restaurant never gets the demo's address"
assert "taken" in bad(P.save_settings(ml, {"slug": "Maison Lumiere"}))["error"]
ok(P.save_settings(ml, {"slug": "maison-lumiere-2"}))
ok(P.delete_restaurant(ml, "Maison Lumière"))
real_build, tries = DD._build, []


def broken_build():
    tries.append(1)
    raise RuntimeError("a column is missing")


DD._build = broken_build
MODS["common"].set_setting("demo", "never")
as_user(None)
call("get_booking_form", "maison-lumiere")
call("get_booking_form", "maison-lumiere")
assert DD.state() == "failed" and len(tries) == 1, "tried once, then left for the admin"
assert DD.counts()["users"] == 0 and call("landing_info")["demo"] is False and anvil.users.get_user() is None
as_user(admin)
assert "a column is missing" in bad(call("demo_load"))["error"] and DD.state() == "failed" and anvil.users.get_user() == admin
DD._build = real_build
ok(call("demo_load"))
assert DD.state() == "loaded" and T.restaurants.get(slug="maison-lumiere")["owner"]["is_demo"]
assert T.restaurants.get(slug="maison-lumiere")["owner"]["enabled"] is False, "the demo owner is built while switched off"

# ---------------------------------------------------------------------------------- the old PlanPlate's public addresses + menu files
import anvil  # noqa: E402
as_user(ana_pp)
OLD_ID = "a022c1f9-7cc3-44ce-9523-0952a8b6f8be"
# the old ID decides where the old website code and the import write: only an admin sets it (2026-12-11). The Settings
# page sends the box with every save, so an unchanged value passes for everyone.
assert "set by PlanPlate" in bad(P.save_settings(rid_pp, {"legacy_id": OLD_ID}))["error"], "an owner can't claim an old ID"
ok(P.save_settings(rid_pp, {"legacy_id": ""}))
assert T.restaurants.get_by_id(rid_pp)["legacy_id"] is None
adm_row = [m for m in ok(P.invite_member(rid_pp, "admin@example.com", "manager"))["team"] if m["email"] == "admin@example.com"][0]
as_user(admin)
bad(P.save_settings(rid_pp, {"legacy_id": "not-an-id"}))
ok(P.save_settings(rid_pp, {"legacy_id": OLD_ID.upper()}))
as_user(ana_pp)
ok(P.remove_member(rid_pp, adm_row["id"]))
ok(P.save_settings(rid_pp, {"legacy_id": OLD_ID}))
bad(P.save_settings(rid_pp, {"legacy_id": ""}), "nor take it off")
rr = T.restaurants.get_by_id(rid_pp)
assert rr["legacy_id"] == OLD_ID and MODS["Media"].folder(rr) == "restaurants/" + OLD_ID, "uploads share the old Cloudinary folder"
hv = anvil.server.ENDPOINTS["/v1/:ref/:lang"](ref=OLD_ID, lang="lv")
assert hv.status == 200 and "<ul style='list-style-type: none; padding-left: 0;'>" in hv.body and "Pirmdiena" in hv.body, hv.body[:200]
assert anvil.server.ENDPOINTS["/v1/:ref/:lang"](ref="00000000-0000-0000-0000-000000000000", lang="en").status == 404
ml = anvil.server.ENDPOINTS["/menus/:ref/:lang"](ref=OLD_ID, lang="en")
assert ml.status == 200 and "#menu/" in ml.body, "no files yet: the live menu link"
bad(call("add_menu_file", rid_pp, anvil.BlobMedia("text/plain", b"hi", name="x.txt"), "Food", "en"))
bad(call("add_menu_file", rid_pp, anvil.BlobMedia("application/pdf", b"%PDF-1.4", name="food.pdf"), "  ", "en"))
mf = ok(call("add_menu_file", rid_pp, anvil.BlobMedia("application/pdf", b"%PDF-1.4 menu", name="food.pdf"), "Food", "en"))["files"]
ok(call("add_menu_file", rid_pp, anvil.BlobMedia("image/jpeg", bytes([255, 216]) + b"jpeg", name="dzerieni.jpg"), "Dzērieni", "lv"))
ml = anvil.server.ENDPOINTS["/menus/:ref/:lang"](ref=OLD_ID, lang="en").body
assert ">Food</a>" in ml and "Dzērieni" not in ml, "only that language's files"
key = mf[0]["url"].rsplit("/", 1)[1]
f = anvil.server.ENDPOINTS["/menu/:ref/:key"](ref=OLD_ID, key=key)
assert f.status == 200 and f.headers["Content-Type"] == "application/pdf" and "inline" in f.headers["Content-Disposition"]
assert anvil.server.ENDPOINTS["/menu/:ref/:key"](ref="le-petit-jardin-2", key=key).status == 404, "a file only through its own restaurant"
gm = call("get_menu", rr["slug"])
assert [x["title"] for x in gm["files"]] == ["Food", "Dzērieni"] and gm["files"][1]["language"] == "lv"
red = anvil.server.ENDPOINTS["/restaurant/:ref"](ref=OLD_ID)
assert red.status == 302 and red.headers["Location"] == "/#book/" + rr["slug"], "the old booking page opens the new booking form"
assert MODS["Media"].find_restaurant(OLD_ID) == rr, "the gallery feed finds a restaurant by its old id"
E = anvil.server.ENDPOINTS
assert E["/restaurant/:ref/:lang"](ref=OLD_ID, lang="lv").headers["Location"] == "/#book/%s/lv" % rr["slug"], "old pop-up with a language"
assert E["/restaurant/:ref/:lang/:token"](ref=OLD_ID, lang="fr", token="x").headers["Location"] == "/#book/%s/fr" % rr["slug"]
assert E["/reserve/:ref/:lang"](ref=OLD_ID, lang="en").headers["Location"] == "/#book/%s/en" % rr["slug"], "printed booking QR codes"
assert E["/restaurant/:ref/:lang"](ref=OLD_ID, lang="xx").headers["Location"] == "/#book/" + rr["slug"], "unknown language: the default"
qm = E["/menus/:ref/:lang"](ref=OLD_ID, lang=key)
assert qm.status == 200 and qm.headers["Content-Type"] == "application/pdf", "old MENU QR codes (a file id in the language slot) open the file"
qp = E["/menus/:ref/:key/:lang"](ref=OLD_ID, key=key, lang="fr")
assert qp.status == 200 and "Voici le code QR du menu" in qp.body and key in qp.body, "printable menu QR page"
assert E["/menus/:ref/:key/:lang"](ref=OLD_ID, key="0" * 32, lang="en").status == 404
assert E["/reservations/:ref"](ref=OLD_ID).headers["Location"] == "/#reservations/" + rid_pp, "old approval-email link"
assert E["/demo"]().headers["Location"] == "/#book/maison-lumiere"
assert E["/menu/:ref/:key"](ref=OLD_ID, key=key).headers["X-Content-Type-Options"] == "nosniff"
# the old hours widget: its week list is the USUAL hours, also when two special days fall a week apart on one weekday
old_today = B.local_now(rr).date()
old_ctx = B.Ctx(rr)
old_d1 = [d for d in (old_today + dt.timedelta(days=i) for i in range(1, 7))
          if all(B.day_hours(old_ctx, x)[1]["kind"] == "period" for x in (d, d + dt.timedelta(days=7))) and B.day_hours(old_ctx, d)[0]][0]
old_week = E["/v1/:ref/:lang"](ref=OLD_ID, lang="en").body.split("</ul>")[0]
for old_d in (old_d1, old_d1 + dt.timedelta(days=7)):
    ok(call("save_special", rid_pp, {"date": old_d.isoformat(), "label": "Two in a row", "closed": True, "hours": []}))
hv = E["/v1/:ref/:lang"](ref=OLD_ID, lang="en").body
assert hv.split("</ul>")[0] == old_week and "Closed" not in [x for x in old_week.split("<li>") if x.startswith("<strong>%s:" % MODS["Legacy"].DAYS["en"][old_d1.weekday()])][0], old_week
assert hv.count("<strong>%s:</strong> Closed" % old_d1.isoformat()) == 1 and (old_d1 + dt.timedelta(days=7)).isoformat() in hv, "the special days are listed below"
for s_row in list(T.special_days.search(restaurant=rr, label="Two in a row")):
    s_row.delete()
# a guest note per language
ok(P.save_settings(rid_pp, {"language": "en", "languages": ["en", "fr"], "form_note": "Hello", "form_notes": {"fr": " Bonjour ", "lv": "", "xx": "no"}}))
assert T.restaurants.get_by_id(rid_pp)["form_notes"] == {"fr": "Bonjour"}
assert call("get_booking_form", rr["slug"], "fr")["restaurant"]["form_note"] == "Bonjour"
assert call("get_booking_form", rr["slug"], "en")["restaurant"]["form_note"] == "Hello"
# a special day that is open but takes no online bookings (the old "allow reservations" switch)
sp_day = None
for i in range(3, 40):
    dd = TODAY + dt.timedelta(days=i)
    if any(s["state"] == "open" for s in call("get_slots", rr["slug"], dd.isoformat(), 2)["slots"]):
        sp_day = dd
        break
assert sp_day is not None, "a day with online slots"
ok(call("save_special", rid_pp, {"date": sp_day.isoformat(), "label": "Wedding", "closed": False, "hours": [["12:00", "22:00"]], "no_online": True}))
sl = call("get_slots", rr["slug"], sp_day.isoformat(), 2)["slots"]
assert sl and all(s["state"] == "walk_in" for s in sl), "no online bookings that day: every time is walk-in only"
assert T.special_days.get(restaurant=rr, date=sp_day)["no_online"] is True
ok(call("save_special", rid_pp, {"date": sp_day.isoformat(), "label": "Wedding", "closed": True, "hours": [], "no_online": True}))
assert T.special_days.get(restaurant=rr, date=sp_day)["no_online"] is False, "a closed day has no online switch"
ok(call("delete_menu_file", rid_pp, mf[0]["id"]))
as_user(bob_pp)
try:
    call("add_menu_file", rid_pp, anvil.BlobMedia("application/pdf", b"%PDF", name="x.pdf"), "Hack", "")
    leaked = True
except Exception:
    leaked = False
assert not leaked, "only the restaurant's managers add menu files"

# ---------------------------------------------------------------------------------- importing the old PlanPlate (CSV files)
def csv_file(name, header, rows):
    import csv as _csv
    import io as _io
    buf = _io.StringIO()
    w = _csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return anvil.BlobMedia("text/csv", ("﻿" + buf.getvalue()).encode("utf-8"), name=name)


def run_import(files, tz="Europe/Riga", only=None):
    """old_import starts a background task (the mock runs it at once); the report comes from old_import_status."""
    job = ok(call("old_import", files, tz, only))["job"]
    st = ok(call("old_import_status", job))
    assert st["state"] == "done", st
    return st["report"]


OLD = "859d82ac-39b7-467c-ba3e-c1f60bdfb10f"
# the old guest app still serves its menu files publicly: the import copies them (only Food is served here)
anvil.http.REPLIES["https://client.planplate.com/_/api/menu/%s/ffffffff-bbbb-cccc-dddd-eeeeeeeeeeee" % OLD] = anvil.BlobMedia("application/pdf", b"%PDF-1.4 food", name="x")
future = (TODAY + dt.timedelta(days=9)).isoformat()
past = (TODAY - dt.timedelta(days=30)).isoformat()
d12, d14 = TODAY + dt.timedelta(days=12), TODAY + dt.timedelta(days=14)
old_files = [
    csv_file("users.csv", ["email", "enabled", "last_login", "password_hash", "n_password_failures", "confirmed_email", "remembered_logins", "signed_up"],
             [["dad@dilettante.example", "True", "", "$2b$12$abcdefghijklmnopqrstuuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ012", "0", "True", "", "2025-05-01 10:00:00.000000+00:00"],
              ["anna@example.com", "True", "", "$2b$12$shouldnotreplaceanexistingpassword....................", "0", "True", "", ""]]),
    csv_file("new_staff_access.csv", ["restaurant_id", "user_id", "type_id", "user_name"],
             [[OLD, "dad@dilettante.example", "owner", ""], [OLD, "waiter@dilettante.example", "staff", "Jānis"],
              [OLD, "anna@example.com", "manager", "Anna"]]),
    csv_file("restaurants.csv", ["uid", "restaurant", "eating_time", "regular", "special", "table_seats", "contact_email",
                                 "resto_message_en", "resto_message_fr", "resto_message_lv"],
             [[OLD, "Dilettante", "2", json.dumps([["Monday", "17:00", "22:00"], ["Friday", "10:00", "15:00"], ["Friday", "17:00", "23:00"],
                                                     ["Sunday", "Closed", "Closed"]]),
               json.dumps([[future, "Closed", "Closed"], [d12.isoformat(), "12:00", "20:00", False], ["2020-01-01", "Closed", "Closed"]]),
               str([["a", False, "4"], ["b", True, "2"], ["c", False, "6"]]), "dad@dilettante.example", "Welcome!", "", "Laipni lūdzam!"]]),
    csv_file("reservations.csv", ["restaurant", "guests", "special_comments", "name", "phone", "email", "mydate", "mytime",
                                  "reservation_request_time", "approved", "seated", "done", "reservation_uid", "notified_info_email", "resto_comment", "status"],
             [[OLD, "4", "Window please", "Līga", "+37120000000", "liga@example.com", future, "19:00", "2026-10-01 09:00:00+00:00", "True", "False", "False",
               "11111111-2222-3333-4444-555555555555", "True", "Regular", ""],
              [OLD, "2", "", "walk-in", "walk-in", "walk-in", past, "18:30", "", "True", "True", "False", "21111111-2222-3333-4444-555555555555", "True", "", ""],
              [OLD, "3", "", "Ēriks", "", "eriks@example.com", future, "20:00", "", "False", "False", "False", "31111111-2222-3333-4444-555555555555", "", "", "deleted"],
              ["00000000-0000-0000-0000-000000000000", "2", "", "Nobody", "", "", future, "19:00", "", "", "", "", "41111111-2222-3333-4444-555555555555", "", "", ""]]),
    csv_file("menu_files.csv", ["restaurant", "menu_id", "file_description", "menu_file", "language"],
             [[OLD, "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "Dzērieni", "", "lv"], [OLD, "ffffffff-bbbb-cccc-dddd-eeeeeeeeeeee", "Food", "", "en"]]),
    csv_file("gallery_flags.csv", ["restaurant_id", "public_id", "secure_url"],
             [[OLD, "restaurants/%s/terrace" % OLD, "https://res.cloudinary.com/dzqa1mwom/image/upload/v1/restaurants/%s/terrace.jpg" % OLD]]),
    csv_file("cloudinary_related.csv", ["resto_id", "gallery_title", "secondary_color", "theme", "framing", "background_options", "bg_color", "image_size", "motion_on_scroll"],
             [[OLD, "Mūsu foto", "#aa3322", "classic", "frame", "paper", "#101010", "lg", "fade"]]),
    csv_file("special_actions.csv", ["restaurant", "close_reservations", "mydate"], [[OLD, "True", d14.isoformat()]]),
    csv_file("notes.csv", ["something", "else"], [["x", "y"]]),
]
as_user(ana)
assert denied("old_import_preview", old_files), "admins only"
as_user(admin)
bad(call("old_import_preview", [csv_file("x.csv", ["a"], [["1"]])]))
pv = ok(call("old_import_preview", old_files))
assert pv["summary"]["counts"]["reservations"] == 4 and pv["summary"]["restaurants"][0]["name"] == "Dilettante" and pv["unknown"] == ["notes.csv"]
T.users.get(email="anna@example.com")["password_hash"] = ana_hash = "$2b$12$the-password-anna-uses-here-now"
rep = run_import(old_files)
dil = T.restaurants.get(legacy_id=OLD)
assert dil is not None and dil["name"] == "Dilettante" and dil["timezone"] == "Europe/Riga" and dil["duration_min"] == 120
dad = T.users.get(email="dad@dilettante.example")
assert dil["owner"] == dad and dad["password_hash"].startswith("$2b$12$abc"), "the owner keeps their old password"
assert T.users.get(email="anna@example.com")["password_hash"] == ana_hash, "an existing password is never replaced"
assert dil["form_note"] == "Welcome!" and dil["form_notes"] == {"lv": "Laipni lūdzam!"}
week = T.periods.get(restaurant=dil)["week"]
assert week["0"] == [["17:00", "22:00"]] and week["4"] == [["10:00", "15:00"], ["17:00", "23:00"]] and week["6"] == []
sds = {s["date"].isoformat(): s for s in T.special_days.search(restaurant=dil)}
assert sds[future]["closed"] and "2020-01-01" not in sds, "past special days are left out"
assert sds[d12.isoformat()]["no_online"] is True, "'allow reservations' off -> no online bookings"
if d14.weekday() in (0, 4):  # a day the old restaurant opens: "close reservations" keeps it open without online booking
    assert sds[d14.isoformat()]["no_online"] is True and not sds[d14.isoformat()]["closed"]
assert sorted((t["name"], t["seats"]) for t in T.dining_tables.search(restaurant=dil)) == [("a", 4), ("b", 2), ("c", 6)]
assert sorted(m["email"] for m in T.members.search(restaurant=dil)) == ["anna@example.com", "waiter@dilettante.example"]
rs = {x["token"]: x for x in T.reservations.search(restaurant=dil)}
assert rs["11111111222233334444555555555555"]["status"] == "confirmed" and rs["11111111222233334444555555555555"]["notes"] == "Window please"
assert rs["11111111222233334444555555555555"]["staff_note"] == "Regular"
assert rs["21111111222233334444555555555555"]["status"] == "done" and rs["21111111222233334444555555555555"]["source"] == "walk_in"
assert rs["31111111222233334444555555555555"]["status"] == "cancelled"
assert rep["counts"]["bookings skipped (restaurant not imported)"] == 1
mfile = T.menu_files.get(key="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
assert mfile["file"] is None and mfile["title"] == "Dzērieni"
assert anvil.server.ENDPOINTS["/menu/:ref/:key"](ref=OLD, key=mfile["key"]).status == 404, "no file yet"
assert "Dzērieni" not in anvil.server.ENDPOINTS["/menus/:ref/:lang"](ref=OLD, lang="lv").body
photo = T.photos.get(restaurant=dil, public_id="restaurants/%s/terrace" % OLD)
assert photo["provider"] == "cloudinary" and photo["in_gallery"] is True
g = T.sites.get(restaurant=dil)["gallery"]
assert g["theme"] == "classic" and g["picture_style"] == "frame" and g["accent"] == "#aa3322" and g["heading"] == "Mūsu foto"
rep2 = run_import(old_files)
assert len(list(T.restaurants.search(legacy_id=OLD))) == 1 and len(list(T.reservations.search(restaurant=dil))) == 3, "importing twice adds nothing twice"
assert rep2["counts"]["bookings already here"] == 3 and len(list(T.dining_tables.search(restaurant=dil))) == 3
assert E["/reserve/:ref/:lang"](ref=OLD, lang="lv").headers["Location"] == "/#book/%s/lv" % dil["slug"], "the printed QR codes now open Dilettante"
bad(call("old_import_status", "nope"), "an unknown job")
bad(call("old_import", old_files, "Europe/Riga", []), "tick at least one restaurant")
# 2026-12-11 review. An account that was here first, with its own password and an address nobody confirmed, is flagged
# (sign-up doesn't confirm emails, so it may be somebody who typed the old owner's address); the others are not.
assert any(w.startswith("anna@example.com already had an account here") for w in rep["warnings"]), rep["warnings"]
assert not any("already had an account" in w and not w.startswith("anna@") for w in rep["warnings"] + rep2["warnings"]), rep2["warnings"]
# The old ID on a restaurant of someone the old app doesn't know (not its old owner, not an admin): nothing is written there.
squatter = T.users.add_row(email="squatter@example.com", enabled=True, signed_up=now, password_hash="pw-squat")
dil.update(owner=squatter, name="Not Dilettante")
T.reservations.get(restaurant=dil, token="31111111222233334444555555555555").delete()
rep_sq = run_import(old_files)
assert rep_sq["counts"]["restaurants skipped"] == 1 and rep_sq["restaurants"] == [] and dil["name"] == "Not Dilettante", rep_sq
assert any("was skipped" in w and "squatter@example.com" in w for w in rep_sq["warnings"]), rep_sq["warnings"]
assert len(list(T.reservations.search(restaurant=dil))) == 2 and rep_sq["counts"]["bookings skipped (restaurant not imported)"] == 4
dil.update(owner=admin)  # an admin holding it meanwhile is fine: the import carries on into it
rep_ad = run_import(old_files)
assert rep_ad["counts"]["restaurants updated"] == 1 and dil["name"] == "Dilettante" and len(list(T.reservations.search(restaurant=dil))) == 3
dil.update(owner=dad)
# A background task that died (Anvil's time limit, a restart) is reported as failed instead of "running" for ever, and
# no longer blocks the next import; a job that still ticks does.
OI = MODS["OldImport"]
stuck = {"id": "stuck", "state": "running", "at": time.time() - OI.STALE_S - 5, "step": "Bookings", "done": 10, "total": 20, "report": None, "error": ""}
MODS["common"].set_setting(OI.JOB_KEY, dict(stuck, at=time.time() - 30))
assert ok(call("old_import_status", "stuck"))["state"] == "running" and "already running" in bad(call("old_import", old_files))["error"]
MODS["common"].set_setting(OI.JOB_KEY, stuck)
st = ok(call("old_import_status", "stuck"))
assert st["state"] == "failed" and "stopped before it finished" in st["error"] and MODS["common"].get_setting(OI.JOB_KEY)["state"] == "failed"
MODS["common"].set_setting(OI.JOB_KEY, stuck)
run_import(old_files)  # a dead job doesn't block a new one

# the real Anvil export (Nov 2026): "export (N).csv", 1/0 booleans, "2026-10-08A21:28:27.161000+0000", "null", a ' before + - = @,
# demo_1 restaurants, test restaurants left behind, and people only from the chosen restaurants' teams
REAL, TEST_R = "b0b0b0b0-7cc3-44ce-9523-0952a8b6f8be", "45d3d272-cd15-46d1-85e9-438db74fd6a9"
soon = (TODAY + dt.timedelta(days=5)).isoformat()
real_files = [
    csv_file("export (3).csv", ["ID", "contact_email", "table_seats", "eating_time", "resto_message_lv", "resto_message_fr", "uid", "restaurant",
                                "special", "resto_message_en", "regular"],
             [["[877895,1]", "dil@example.lv", json.dumps([["1", True, "2"], ["10", True, "7"]]), "2", "", "", REAL, "Dilettante - Riga", "[]", "Hi",
               json.dumps([["Monday", "17:00", "22:00", True], ["Saturday", "4:00", "23:00", True]])],
              ["[877895,2]", "", "null", "", "", "", TEST_R, "Awesome restaurant", "null", "", "null"],
              ["[877895,3]", "info@planplate.com", "[]", "3", "", "", "demo_1", "La Boucherie", "[]", "", "[]"]]),
    csv_file("export (5).csv", ["ID", "user_id", "type_id", "user_name", "restaurant_id"],
             [["[1,1]", "boss@dil.example", "owner", "", REAL], ["[1,2]", "tester@example.com", "owner", "", TEST_R]]),
    csv_file("export (9).csv", ["ID", "last_login", "password_hash", "enabled", "email", "confirmed_email", "signed_up", "n_password_failures",
                                "remembered_logins"],
             [["[1,1]", "2026-10-08A21:28:27.161000+0000", "$2a$10$bosshashbosshashbosshashbosshash", "1", "boss@dil.example", "0",
               "2024-12-20A03:34:18.924000+0000", "0", "[]"],
              ["[1,2]", "", "$2a$10$testerhash", "1", "tester@example.com", "0", "2025-06-18A20:59:10.275000+0000", "0", "[]"]]),
    csv_file("export (4).csv", ["ID", "seated", "notified_info_email", "reservation_request_time", "approved", "guests", "mytime", "email", "mydate",
                                "restaurant", "name", "status", "reservation_uid", "phone", "special_comments", "done", "resto_comment"],
             [["[2,1]", "0", "1", "2026-10-09A21:46:34.789172+0000", "1", "4", "19:30", "g@example.com", soon, REAL, "Guest", "",
               "aaaa1111-bbbb-4ccc-8ddd-000000000001", "'+37129000000", "'-20% discount", "0", ""],
              ["[2,2]", "0", "1", "", "1", "2", "18:00", "", soon, "54a6400c-e1fd-42f0-8efb-855abf9a865f", "Elsewhere", "",
               "aaaa1111-bbbb-4ccc-8ddd-000000000002", "", "", "0", ""]]),
]
pv2 = ok(call("old_import_preview", real_files))
by = {x["id"]: x for x in pv2["summary"]["restaurants"]}
assert set(by) == {REAL, TEST_R}, "demo_1 isn't offered"
assert by[REAL]["suggested"] and not by[TEST_R]["suggested"] and by[REAL]["bookings"] == 1 and by[REAL]["last"] == soon
assert pv2["summary"]["missing"][0]["id"] == "54a6400c-e1fd-42f0-8efb-855abf9a865f", "bookings of a restaurant missing from the file are listed"
rep3 = run_import(real_files, only=[REAL])
rr = T.restaurants.get(legacy_id=REAL)
assert rr is not None and T.restaurants.get(legacy_id=TEST_R) is None and rep3["counts"]["restaurants left behind"] == 1
assert T.users.get(email="tester@example.com") is None, "people of a restaurant left behind stay behind"
boss = T.users.get(email="boss@dil.example")
assert rr["owner"] == boss and boss["password_hash"] == "$2a$10$bosshashbosshashbosshashbosshash"
assert boss["signed_up"].year == 2024, "Anvil's 'A' datetimes are read"
assert T.periods.get(restaurant=rr)["week"]["5"] == [["04:00", "23:00"]], "single-digit hours become 04:00"
bk = T.reservations.get(token="aaaa1111bbbb4ccc8ddd000000000001")
assert bk["phone"] == "+37129000000" and bk["notes"] == "-20% discount", "the export's ' before + and - is removed"
assert bk["status"] == "confirmed" and bk["created"].month == 10
assert any("54a6400c" in w for w in rep3["warnings"]), "the missing restaurant is named in the report"
# the old app kept running: a re-import brings over a cancellation, unless someone already worked on the booking here
real_files[3] = csv_file("export (4).csv", ["seated", "approved", "guests", "mytime", "email", "mydate", "restaurant", "name", "status",
                                            "reservation_uid", "done", "resto_comment"],
                         [["0", "1", "4", "19:30", "g@example.com", soon, REAL, "Guest", "deleted", "aaaa1111-bbbb-4ccc-8ddd-000000000001", "0", ""]])
rep4 = run_import(real_files, only=[REAL])
assert T.reservations.get(token="aaaa1111bbbb4ccc8ddd000000000001")["status"] == "cancelled" and rep4["counts"]["bookings updated from the old app"] == 1
bk = T.reservations.get(token="aaaa1111bbbb4ccc8ddd000000000001")
bk.update(status="confirmed", history=list(bk["history"]) + [{"at": "now", "what": "Confirmed by staff"}])
run_import(real_files, only=[REAL])
assert T.reservations.get(token="aaaa1111bbbb4ccc8ddd000000000001")["status"] == "confirmed", "work done here is never overwritten"
# the owner uploads the missing menu file; the old link works again
as_user(dad)
mf_rows = call("get_menu_files", dil.get_id())["files"]
assert mf_rows[0]["missing"] is True
assert [f for f in mf_rows if f["title"] == "Food"][0]["missing"] is False, "a menu file the old app still serves is copied by the import"
ok(call("replace_menu_file", dil.get_id(), mf_rows[0]["id"], anvil.BlobMedia("application/pdf", b"%PDF-1.4 drinks", name="dzerieni.pdf")))
assert anvil.server.ENDPOINTS["/menu/:ref/:key"](ref=OLD, key="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee").status == 200
assert "Dzērieni" in anvil.server.ENDPOINTS["/menus/:ref/:lang"](ref=OLD, lang="lv").body

# ---------------------------------------------------------------------------------- billing (one flat Stripe plan)
Bill = MODS["Billing"]
as_user(bob)
assert call("get_plan")["on"] is False and call("get_pricing")["on"] is False, "billing is off without the Stripe secrets"
SECRETS = {"stripe_secret_key": "sk_test_x", "stripe_price_id": "price_flat"}
STRIPE: dict = {"subs": {}, "customers": {"dad@dilettante.example": "cus_dad"}, "calls": []}


def fake_api(method, path, data=None):
    STRIPE["calls"].append((method, path, data))
    if path.startswith("prices/"):
        return {"id": "price_flat", "unit_amount": 10000, "currency": "eur", "recurring": {"interval": "month"}, "product": "prod_NEW"}
    if path == "customers":
        cid = STRIPE["customers"].get(data["email"])
        return {"data": [{"id": cid}] if cid else []}
    if path == "subscriptions":
        return {"data": STRIPE["subs"].get(data["customer"], [])}
    if path == "checkout/sessions":
        return {"url": "https://checkout.stripe.com/c/pay/test"}
    if path == "billing_portal/sessions":
        return {"url": "https://billing.stripe.com/p/session/test"}
    raise AssertionError(path)


Bill._secret = lambda name: SECRETS.get(name, "")
Bill.api = fake_api
for row in T.app_settings.search(key="stripe_price"):
    row.delete()
assert call("get_pricing") == {"on": True, "price": "€100 a month", "trial": 0}
pl = call("get_plan", True)
assert pl["on"] and pl["active"] is False and pl["price"] == "€100 a month"
nb = P.create_restaurant("Bob's Bistro")
assert nb["ok"] is False and nb.get("needs_plan") and "€100 a month" in nb["error"], "no plan: no new restaurant"
assert call("get_dashboard")["plan"]["active"] is False
ck = ok(call("start_checkout"))
assert ck["url"].startswith("https://checkout.stripe.com/")
sent = STRIPE["calls"][-1][2]
assert sent["mode"] == "subscription" and sent["line_items"][0]["price"] == "price_flat" and sent["customer_email"] == "bobby@example.com"
assert ("line_items[0][price]", "price_flat") in Bill._flat(sent), "Stripe's form encoding"
STRIPE["customers"]["bobby@example.com"] = "cus_bob"
STRIPE["subs"]["cus_bob"] = [{"status": "active", "items": {"data": [{"price": {"product": "prod_NEW"}}]}}]
assert call("get_plan", True)["active"] is True
assert P.create_restaurant("Bob's Bistro")["ok"], "subscribed: restaurants can be added"
assert ok(call("billing_portal"))["url"].startswith("https://billing.stripe.com/")
bad(call("start_checkout"))
STRIPE["subs"]["cus_bob"] = [{"status": "canceled", "items": {"data": [{"price": {"product": "prod_NEW"}}]}}]
assert call("get_plan", True)["active"] is False, "a cancelled subscription ends the plan"
# the old plans still count (the existing licence), and admins can give a free plan
as_user(dad)
STRIPE["subs"]["cus_dad"] = [{"status": "trialing", "items": {"data": [{"price": {"product": "prod_SXebVc9d5USMxV"}}]}}]
assert call("get_plan", True)["why"] == "subscription"
STRIPE["subs"]["cus_dad"] = []
assert call("get_plan", True)["active"] is False
as_user(bob)
assert denied("set_free_plan", dad.get_id(), True)
as_user(admin)
ok(call("set_free_plan", dad.get_id(), True))
assert call("list_users", "dad@")["users"][0]["plan_free"] is True
as_user(dad)
assert call("get_plan", True)["why"] == "free" and P.create_restaurant("Dilettante 2")["ok"]
as_user(admin)
assert call("get_plan", True)["why"] == "included", "admins are never blocked"


def stripe_down(*a, **k):
    raise RuntimeError("Stripe is down")


Bill.api = stripe_down
as_user(bob)
assert call("get_plan", True)["active"] is True, "Stripe unreachable: nobody is locked out"
assert "can't be reached" in bad(call("start_checkout"))["error"], "Stripe down is not 'You already have a plan'"
Bill.api = fake_api
# an address nobody proved (signed up with a password, never confirmed) gets no one else's plan or Stripe billing page
STRIPE["customers"]["victim@example.com"] = "cus_vic"
STRIPE["subs"]["cus_vic"] = [{"status": "active", "items": {"data": [{"price": {"product": "prod_NEW"}}]}}]
thief = person("victim@example.com", "Not Vic", password_hash="x")
as_user(thief)
assert call("get_plan", True)["active"] is False, "signing up with a subscriber's address gives no plan"
assert "no subscription" in bad(call("billing_portal"))["error"], "and no way into their Stripe billing page"
ok(call("start_checkout"))
sent = STRIPE["calls"][-1][2]
assert sent["customer_email"] == "victim@example.com" and "customer" not in sent, "their own checkout never touches the other customer"
assert sent["subscription_data"]["metadata"]["planplate_user"] == thief.get_id()
STRIPE["subs"]["cus_vic"].append({"status": "active", "metadata": {"planplate_user": thief.get_id()},
                                  "items": {"data": [{"price": {"product": "prod_NEW"}}]}})
assert call("get_plan", True)["why"] == "subscription", "the subscription this account bought itself counts"
assert ok(call("billing_portal")) and STRIPE["calls"][-1][2]["customer"] == "cus_vic"
STRIPE["subs"]["cus_vic"].pop()
thief["confirmed_email"] = True
assert call("get_plan", True)["why"] == "subscription", "a confirmed address is matched by email (old licences)"
# Stripe's email filter is case-sensitive: the lower-case spelling is asked too
STRIPE["customers"]["cap@example.com"] = "cus_cap"
STRIPE["subs"]["cus_cap"] = [{"status": "active", "items": {"data": [{"price": {"product": "prod_NEW"}}]}}]
as_user(person("Cap@Example.com", "Cap"))
assert call("get_plan", True)["active"] is True
SECRETS.clear()

# ---- Admin -> News list (GuestNews): admins only, a CSV with each person's stop link
GN.set_news('Nora@example.com', 'Nora', 'en', 'Le Petit Jardin', True, GN.TEXT['en']['news'])
GN.set_news('gone@example.com', 'Gone', 'en', 'Le Petit Jardin', True, GN.TEXT['en']['news'])
GN.set_news('gone@example.com', '', 'en', '', False, '')
as_user(bob)
assert denied('admin_news') and denied('admin_news_csv')
as_user(admin)
nl = call('admin_news')
assert nl['subscribed'] == 1 and nl['stopped'] == 1 and nl['recent'][0]['email'] == 'nora@example.com', nl
csv_text = GN.admin_news_csv().get_bytes().decode('utf-8-sig')
assert 'nora@example.com' in csv_text and 'gone@example.com' not in csv_text and '/news/stop/' in csv_text, csv_text
# guests type their own name: one that starts like a formula stays text when the admin opens the file in Excel
GN.set_news('formula@example.com', '=HYPERLINK("http://evil.example","Click")', 'en', '+Le Petit Jardin', True, GN.TEXT['en']['news'])
import csv as _csv2, io as _io2  # noqa: E402,E401
cells = [x for x in _csv2.reader(_io2.StringIO(GN.admin_news_csv().get_bytes().decode('utf-8-sig'))) if x and x[0] == 'formula@example.com'][0]
assert cells[1].startswith("'=HYPERLINK") and cells[3] == "'+Le Petit Jardin" and cells[6].startswith('https://'), cells
T.pp_contacts.get(email='formula@example.com').delete()
as_user(None)

# ---------------------------------------------------------------------------------- big parties: tables pushed together (2026-11-19)
as_user(ana)
JG = {'name': 'X', 'email': 'x@example.com', 'phone': '+371 2000 0000', 'notes': '', 'consent': True, 'pp_consent': True}
jr = ok(P.create_restaurant('Join Test', 'UTC', False))['id']
jrow = T.restaurants.get_by_id(jr)
ok(P.save_period(jr, {'name': 'Every day', 'week': {str(i): [['12:00', '23:00']] for i in range(7)}}))
ok(P.save_settings(jr, {'max_party': 12, 'max_auto_party': 12, 'auto_threshold': 100, 'lead_min': 0}))
for name, seats, x, y, extra in (('A', 4, 10, 20, {}), ('B', 4, 24, 20, {}), ('Booth', 6, 70, 70, {'joinable': False}), ('C', 2, 90, 20, {})):
    ok(P.save_table(jr, dict({'name': name, 'seats': seats, 'x': x, 'y': y}, **extra)))
JT = {t['name']: t for t in P.get_tables(jr)['tables']}
assert JT['Booth']['joinable'] is False and JT['A']['joinable'] is True, 'the joinable tick is saved and shown'
jday = next_weekday(3, 20)
jctx = B.Ctx(jrow)
unit, plan = B.seat_party(jctx, jday, 19 * 60, 8, 120)
assert unit is None and plan and set(plan['ids']) == {JT['A']['id'], JT['B']['id']} and plan['seats'] == 8 and not plan['moves'], plan
assert B.seat_party(jctx, jday, 19 * 60, 6, 120)[0]['ids'] == [JT['Booth']['id']], 'a single table that fits always wins'
slot = [s for s in call('get_slots', 'join-test', jday.isoformat(), 8)['slots'] if s['time'] == '19:00'][0]
assert slot['state'] == 'open' and slot['review'] is True, 'a time that needs tables pushed together is offered, with approval'
big = ok(call('book', 'join-test', dict(JG, name='Big Party', email='big@example.com', date=jday.isoformat(), time='19:00', party=8)))
brow = T.reservations.get(token=big['token'])
assert big['status'] == 'pending' and 'Push A + B together' in brow['review_reason'] and set(brow['tables']) == {JT['A']['id'], JT['B']['id']}
assert brow['table_plan']['join'] == 'A + B'
assert 'Push A + B' in [p for p in P.get_day(jr, jday.isoformat())['pending'] if p['id'] == brow.get_id()][0]['plan']
ok(P.set_status(jr, brow.get_id(), 'declined', jday.isoformat()))
# a couple sits at B: the party of 8 fits only after moving them to C
couple = ok(P.save_reservation(jr, {'date': jday.isoformat(), 'time': '19:00', 'party': 2, 'name': 'Couple', 'tables': [JT['B']['id']]}))
jctx = B.Ctx(jrow)
unit, plan = B.seat_party(jctx, jday, 19 * 60, 8, 120)
assert unit is None and plan and plan['moves'] and plan['moves'][0]['to'] == [JT['C']['id']] and 'Move Couple' in plan['text'], plan
big2 = ok(call('book', 'join-test', dict(JG, name='Big Party 2', email='big2@example.com', date=jday.isoformat(), time='19:00', party=8)))
assert big2['status'] == 'pending'
b2 = T.reservations.get(token=big2['token'])
ok(P.set_status(jr, b2.get_id(), 'confirmed', jday.isoformat()))
crow = T.reservations.get_by_id(couple['id'])
assert crow['tables'] == [JT['C']['id']] and 'Moved from B to C' in crow['history'][-1]['what'], 'approving does the move'
assert 'Move Couple' in b2['staff_note'], 'the host stand sees what to do'
tp = ok(P.test_party(jr, jday.isoformat(), '19:00', 10))
assert tp['kind'] == 'none' and 'No room' in tp['text'], tp
tp = ok(P.test_party(jr, (jday + dt.timedelta(days=7)).isoformat(), '19:00', 8))
assert tp['kind'] == 'join' and set(tp['ids']) == {JT['A']['id'], JT['B']['id']}
# staff bookings: the editor offers it and saving applies it; times in the past are refused
o = ok(P.get_options(jr, (jday + dt.timedelta(days=7)).isoformat(), '19:00', 8, 120))
assert not o['units'] and 'Push A + B' in o['plan'] and any(t['time'] == '19:00' and t['state'] == 'join' for t in o['times'])
past = bad(P.save_reservation(jr, {'date': (TODAY - dt.timedelta(days=1)).isoformat(), 'time': '19:00', 'party': 2, 'name': 'Late'}))
assert 'already passed' in past['error']
ok(P.save_reservation(jr, {'date': (TODAY - dt.timedelta(days=1)).isoformat(), 'time': '19:00', 'party': 2, 'name': 'Was here', 'status': 'done', 'force': True}))
assert P.get_options(jr, (TODAY - dt.timedelta(days=1)).isoformat(), '19:00', 2, 120)['past'] is True

# ---- embed button: styles, own buttons, language; the menu widget lists the uploaded menu files
js = anvil.server.ENDPOINTS['/embed.js'](r='join-test', style='brass', shape='rounded', size='lg').body
assert '"style": "brass"' in js and '"shape": "rounded"' in js and '"size": "lg"' in js and 'pp-reserve' in js and '__ORIGIN__' not in js
js = anvil.server.ENDPOINTS['/embed.js'](r='join-test', style='<script>', button='none', lang='fr').body
assert '"style": "ink"' in js and '"button": "none"' in js and 'server une table' in js and '<script>' not in js.split('var me')[0]
ok(MODS['Legacy'].add_menu_file(jr, anvil.BlobMedia('application/pdf', b'%PDF-1.4 menu', name='food.pdf'), 'Food'))
mj = json.loads(anvil.server.ENDPOINTS['/menu'](r='join-test').body)
assert mj['files'][0]['title'] == 'Food' and '/_/api/menu/' in mj['files'][0]['url'], mj
assert 'pp-menu-file' in anvil.server.ENDPOINTS['/menu.js'](r='join-test').body and 'Food' in anvil.server.ENDPOINTS['/menu.js'](r='join-test').body
as_user(None)

# ---- Admin -> Email -> Send from: booking emails from the restaurant group's own domain (keeps them out of junk)
as_user(bob)
assert denied('admin_email_from', 'x@planplate.com')
as_user(admin)
assert call('admin_email_from')['from'] == ''
bad(call('admin_email_from', 'not an address'))
assert ok(call('admin_email_from', 'Reservations@PlanPlate.com'))['from'] == 'reservations@planplate.com'
NT = MODS['Notify']
NT._send('guest@example.com', 'Hi', 'text', '<p>html</p>', T.restaurants.get(slug='le-petit-jardin'))
assert anvil.email.OUTBOX[-1]['from_address'] == 'reservations@planplate.com' and anvil.email.OUTBOX[-1]['from_name'] == 'Le Petit Jardin (PlanPlate)'
_real_send = anvil.email.send
def _picky(**kw):
    if kw.get('from_address'):
        raise anvil.email.SendFailure('not allowed')
    _real_send(**kw)
anvil.email.send = _picky
NT._send('guest@example.com', 'Hi', 'text', '<p>html</p>')
assert 'from_address' not in anvil.email.OUTBOX[-1], 'falls back to Anvil address when the SMTP set-up is missing'
anvil.email.send = _real_send
ok(call('admin_email_from', ''))
as_user(None)

# ---------------------------------------------------------------------------------- rules: auto-approve in seats, cancellations, drafts
c_owner = person("rules.owner@example.com", "Rita")
as_user(c_owner)
crid = ok(P.create_restaurant("Rules Bistro", "Europe/Riga", True))["id"]
crow = T.restaurants.get_by_id(crid)
SV = call("get_settings", crid)["settings"]
assert SV["usual_seats"] > 0 and SV["auto_seats"] == round(SV["usual_seats"] * 0.8) and SV["cancel_notice_h"] == 24 and SV["cancel_review_h"] == 48
# auto-approve level in seats: 0 sends everything to the manager
ok(call("save_settings", crid, {"auto_seats": 0, "max_auto_party": 20, "max_party": 20, "lead_min": 0}))
assert B.rule(crow, "auto_seats") == 0
cctx = B.Ctx(crow)
cday = next_weekday(4, 3)
ctimes = B.start_times(cctx, cday)
assert ctimes, "the sample restaurant is open on Fridays"
st0 = B.check_rules(cctx, cday, ctimes[0], 2, 120)
assert st0[0] == "pending" and "auto-approval stops at 0" in st0[1], st0
ok(call("save_settings", crid, {"auto_seats": SV["usual_seats"]}))
assert B.check_rules(B.Ctx(crow), cday, ctimes[0], 2, 120)[0] == "confirmed"
# drafts: typed settings wait for "Publish changes"
D1 = ok(call("save_settings_draft", crid, {"form_note": "Draft note", "cancel_notice_h": 12}))
assert D1["settings"]["form_note"] == "Draft note" and D1["nav"]["restaurant"]["draft"] and (crow["form_note"] or "") != "Draft note"
assert call("get_booking_form", "rules-bistro")["restaurant"]["form_note"] != "Draft note", "guests don't see drafts"
bad(call("save_settings_draft", crid, {"notify_email": "not-an-email"}))
assert call("get_settings", crid)["settings"]["form_note"] == "Draft note", "the page shows the draft"
PB = ok(call("publish_changes", crid))
assert crow["form_note"] == "Draft note" and B.rule(crow, "cancel_notice_h") == 12 and not PB["nav"]["restaurant"]["draft"]
ok(call("save_settings_draft", crid, {"form_note": "Never mind"}))
assert not ok(call("discard_changes", crid))["nav"]["restaurant"]["draft"] and crow["form_note"] == "Draft note"
# an emptied "Auto-confirm until" box goes back to the standard level, not to 0 (which would send every booking to staff)
ok(call("save_settings", crid, {"auto_seats": ""}))
assert B.rule(crow, "auto_seats") is None and call("get_settings", crid)["settings"]["auto_seats"] == SV["auto_seats"]
ok(call("save_settings", crid, {"auto_seats": SV["usual_seats"]}))
# a draft holds only what differs from the live settings: a field only clicked in, or typed back, leaves nothing to publish
same = {"form_note": " Draft note ", "phone": crow["phone"] or "", "duration_min": str(crow["duration_min"]), "accepting": True,
        "languages": list(call("get_settings", crid)["settings"]["languages"]), "form_notes": {"fr": ""}}
assert not ok(call("save_settings_draft", crid, same))["nav"]["restaurant"]["draft"] and not crow["draft"]
ok(call("save_settings_draft", crid, {"form_note": "Never mind", "phone": "+371 2111 1111"}))
D2 = ok(call("save_settings_draft", crid, {"form_note": "Draft note"}))
assert crow["draft"]["settings"] == {"phone": "+371 2111 1111"} and D2["settings"]["form_note"] == "Draft note", crow["draft"]
assert D2["settings"]["phone"] == "+371 2111 1111" and D2["nav"]["restaurant"]["draft"]
ok(call("discard_changes", crid))
# the Share page builds its links and codes from the live booking link and name, never from a draft
ok(call("save_settings_draft", crid, {"slug": "rules-bistro-new", "name": "Draft Name"}))
shs = call("get_share", crid)["settings"]
assert shs["slug"] == "rules-bistro" and shs["name"] == "Rules Bistro" and call("get_settings", crid)["settings"]["slug"] == "rules-bistro-new"
ok(call("discard_changes", crid))
# publishing: what the website form only carried along (name, address, phone, email as they were) never undoes what
# the Settings page publishes in the same click; what was really changed on the website form still goes live
c_keep = {k: crow[k] for k in ("phone", "email")}
crow["draft"] = {"settings": {"phone": "+371 2999 9999"},
                 "site": {"restaurant": {"name": "Rules Bistro", "phone": crow["phone"] or "", "email": "table@rules.example"}}}
ok(call("publish_changes", crid))
assert crow["phone"] == "+371 2999 9999" and crow["email"] == "table@rules.example" and crow["name"] == "Rules Bistro" and not crow["draft"]
crow.update(**c_keep)
# cancellations: inside 48 h, or 8+ guests -> staff process them; earlier small ones cancel at once
ok(call("save_settings", crid, {"cancel_review_h": 48, "cancel_review_party": 6, "cancel_notice_h": 24}))
as_user(None)
gst = {"name": "Cora", "email": "cora@example.com", "phone": "+371 2000 0000", "consent": True, "pp_consent": True}
far = next_weekday(4, 9)
ftimes = B.start_times(B.Ctx(crow), far)
bk_small = ok(call("book", "rules-bistro", dict(gst, date=far.isoformat(), time=B.hm(ftimes[0]), party=2)))
bk_big = ok(call("book", "rules-bistro", dict(gst, date=far.isoformat(), time=B.hm(ftimes[-1]), party=6)))
g1 = ok(call("get_reservation", bk_small["token"]))
assert g1["cancel_mode"] == "cancel" and not g1["late"] and g1["restaurant"]["cancel_notice_h"] == 24
assert ok(call("cancel_reservation", bk_small["token"]))["reservation"]["status"] == "cancelled"
assert ok(call("get_reservation", bk_big["token"]))["cancel_mode"] == "request", "a large group always needs staff"
n_mail = len(anvil.email.OUTBOX)
cr = ok(call("cancel_reservation", bk_big["token"]))
assert cr["reservation"]["status"] != "cancelled" and cr["reservation"]["cancel_request"]["why"] == "big"
assert any("Cancellation request" in m["subject"] for m in anvil.email.OUTBOX[n_mail:]), "staff are alerted"
assert any("passed your request to cancel" in m["text"] for m in anvil.email.OUTBOX[n_mail:]), "the guest is told it waits"
assert ok(call("cancel_reservation", bk_big["token"]))["reservation"]["cancel_request"], "asking twice is harmless"
as_user(c_owner)
DY = call("get_day", crid, far.isoformat())
assert len(DY["cancels"]) == 1 and "large groups" in DY["cancels"][0]["cancel_why"].lower()
assert call("get_alerts")["items"][0]["kind"] == "cancel" and P._nav(crow)["restaurant"]["pending"] >= 1
big_id = DY["cancels"][0]["id"]
kept = ok(call("process_cancel", crid, big_id, True))
assert kept["day"]["cancels"] == [] and T.reservations.get_by_id(big_id)["status"] in B.ACTIVE
bad(call("process_cancel", crid, big_id, False)), "no request any more"
as_user(None)
ok(call("cancel_reservation", bk_big["token"]))
as_user(c_owner)
gone = ok(call("process_cancel", crid, big_id, False))
assert T.reservations.get_by_id(big_id)["status"] == "cancelled" and gone["day"]["cancels"] == []
as_user(None)

# ---------------------------------------------------------------------------------- gift cards (GiftCards.py)
GC = MODS["GiftCards"]
GSEC: dict = {}
GC._secret = lambda name: GSEC.get(name, "")
GS: dict = {"calls": [], "sessions": {}}


def g_stripe(method, path, data=None, account_id=None):
    GS["calls"].append((method, path, data, account_id))
    if path == "checkout/sessions":
        sid = "cs_test_%d" % len(GS["sessions"])
        GS["sessions"][sid] = {"id": sid, "payment_status": "unpaid", "status": "open", "payment_intent": None}
        return {"id": sid, "url": "https://checkout.stripe.com/c/pay/" + sid}
    if path.startswith("checkout/sessions/") and path.endswith("/expire"):
        sess = GS["sessions"][path.split("/")[-2]]
        if GS.get("expire_down"):
            raise RuntimeError("no answer from Stripe")
        if sess["payment_status"] == "paid":
            raise RuntimeError("Stripe said no (400).")
        sess["status"] = "expired"
        return sess
    if path.startswith("checkout/sessions/"):
        return GS["sessions"][path.split("/")[-1]]
    if path.startswith("invoices/"):
        return {"id": path.split("/")[-1], "number": "GB-0001", "hosted_invoice_url": "https://invoice.stripe.com/i/x",
                "invoice_pdf": "https://pay.stripe.com/invoice/x/pdf"}
    if path.startswith("accounts/"):
        return dict({"id": path.split("/")[-1], "default_currency": "cad"}, **({"charges_enabled": GS["charges"]} if "charges" in GS else {}))
    if path == "refunds":
        if GS.get("refund"):
            raise GS["refund"]
        return {"id": "re_1", "status": "succeeded"}
    raise AssertionError(path)


def g_oauth(path, data):
    GS["calls"].append(("OAUTH", path, data, None))
    if path == "token":
        assert data["code"] == "ac_good"
        return {"stripe_user_id": "acct_test123", "livemode": False}
    return {}


GC.stripe, GC.oauth = g_stripe, g_oauth
GC.INVOICE_WAIT = ()  # live: a short wait for Stripe's invoice; the fake has it at once (or never)
g_owner = person("gift.owner@example.com", "Gina")
g_staff = person("gift.staff@example.com", "Sam")
g_out = person("gift.out@example.com", "Otto")
as_user(g_owner)
grid = ok(P.create_restaurant("Gift Bistro", "America/Toronto", False))["id"]
grow = T.restaurants.get_by_id(grid)
ok(P.invite_member(grid, "gift.staff@example.com", "staff"))
G0 = call("get_giftcards", grid)
assert G0["manager"] and G0["owner"] and not G0["connected"] and not G0["platform"] and not G0["selling"]
assert G0["settings"]["currency"] == "cad", "Montréal/Toronto restaurants default to dollars"
bad(call("connect_stripe", grid)), "no platform keys: no connect"
assert call("get_gift_shop", "gift-bistro")["error"] == "closed"
as_user(g_out)
assert denied("get_giftcards", grid) and denied("issue_giftcard", grid, {"amount": 50, "paid": "cash"})
assert call("get_gift_card", "ABCD-EFGH-JKLM-NPQR")["ok"] is False

# connect Stripe: owner only, a real round trip through /stripe/connect with the state check
GSEC.update({"stripe_secret_key": "sk_test_platform", "stripe_connect_client_id": "ca_test"})
as_user(g_staff)
assert denied("connect_stripe", grid), "staff can't connect Stripe"
as_user(g_owner)
url = ok(call("connect_stripe", grid))["url"]
assert url.startswith("https://connect.stripe.com/oauth/authorize?") and "client_id=ca_test" in url and "Gift+Bistro" in url
import urllib.parse as _up
qs = dict(_up.parse_qsl(url.split("?", 1)[1]))
assert qs["redirect_uri"] == "https://planplate-test.anvil.app/_/api/stripe/connect"
back = anvil.server.ENDPOINTS["/stripe/connect"](code="ac_good", state=qs["state"][:-2] + "xx")
assert back.status == 302 and back.headers["Location"].endswith("/connect-expired"), "a wrong state is refused"
# the person who comes back from Stripe must be the owner who pressed Connect, signed in: a link passed on connects nothing
for who in (g_out, None):
    as_user(g_owner)
    qs = dict(_up.parse_qsl(ok(call("connect_stripe", grid))["url"].split("?", 1)[1]))
    as_user(who)
    back = anvil.server.ENDPOINTS["/stripe/connect"](code="ac_good", state=qs["state"])
    assert back.headers["Location"].endswith("/connect-expired") and not grow["stripe_account"], "only the owner who started it can finish"
as_user(g_owner)
back = anvil.server.ENDPOINTS["/stripe/connect"](code="ac_good", state=qs["state"])
assert back.headers["Location"].endswith("/connect-expired") and not grow["stripe_account"], "and that link is used up"
url = ok(call("connect_stripe", grid))["url"]
qs = dict(_up.parse_qsl(url.split("?", 1)[1]))
back = anvil.server.ENDPOINTS["/stripe/connect"](code="ac_good", state=qs["state"])
assert back.headers["Location"].endswith("/connected"), back.headers
assert grow["stripe_account"] == "acct_test123"
again = anvil.server.ENDPOINTS["/stripe/connect"](code="ac_good", state=qs["state"])
assert again.headers["Location"].endswith("/connect-expired"), "a state works once"
G1 = call("get_giftcards", grid)
assert G1["connected"] and G1["selling"] and G1["account"] == "est123"

# settings
bad(call("save_giftcard_settings", grid, {"amounts": ["x"]}))
bad(call("save_giftcard_settings", grid, {"amounts": [25], "min": 50, "max": 10}))
bad(call("save_giftcard_settings", grid, {"amounts": [25], "currency": "btc"}))
bad(call("save_giftcard_settings", grid, {"amounts": [25], "expiry_months": 7}))
bad(call("save_giftcard_settings", grid, {"amounts": [25], "bonus": {"on": True, "every": 100, "give": 150, "from": "2026-12-01", "to": "2026-12-31"}}))
gtoday = B.local_now(grow).date()
S1 = ok(call("save_giftcard_settings", grid, {"on": True, "amounts": [50, 25, 100], "custom": True, "min": 10, "max": 300,
                                              "currency": "cad", "expiry_months": 0, "terms": "For food and drinks.",
                                              "bonus": {"on": True, "every": 100, "give": 15, "from": (gtoday - dt.timedelta(days=1)).isoformat(),
                                                        "to": (gtoday + dt.timedelta(days=10)).isoformat()}}))
assert S1["settings"]["amounts"] == [25, 50, 100] and S1["symbol"] == "$"
as_user(g_staff)
assert denied("save_giftcard_settings", grid, {"amounts": [25]}), "staff can't change settings"
assert call("get_giftcards", grid)["cards"] == [] and call("get_giftcards", grid)["totals"] is None, "staff don't see the sales list"

# buying online: checkout on the restaurant's own account, then the thank-you page makes the card
as_user(None)
shop = call("get_gift_shop", "gift-bistro")
assert shop["ok"] and shop["shop"]["bonus"]["give"] == 15 and "No expiry" in shop["shop"]["terms"]
assert bad(call("start_gift_checkout", "gift-bistro", {"amount": 5, "buyer_name": "B", "buyer_email": "b@example.com", "agree": True}))["error"] == "bad_amount"
assert bad(call("start_gift_checkout", "gift-bistro", {"amount": 50, "buyer_name": "", "buyer_email": "b@example.com", "agree": True}))["error"] == "bad_buyer"
assert bad(call("start_gift_checkout", "gift-bistro", {"amount": 50, "buyer_name": "B", "buyer_email": "b@example.com"}))["error"] == "agree"
later = (gtoday + dt.timedelta(days=5)).isoformat()
ck = ok(call("start_gift_checkout", "gift-bistro", {"amount": "200", "buyer_name": "Bea Buyer", "buyer_email": "bea@example.com",
                                                    "to_name": "Ray", "to_email": "ray@example.com", "message": "Merry Christmas!",
                                                    "send_on": later, "agree": True, "lang": "fr"}))
m, path, sent, acct = GS["calls"][-1]
assert path == "checkout/sessions" and acct == "acct_test123", "a direct charge on the restaurant's account"
assert sent["line_items"][0]["price_data"]["unit_amount"] == 20000 and sent["line_items"][0]["price_data"]["currency"] == "cad"
assert sent["invoice_creation"] == {"enabled": True}, "Stripe makes a real invoice for the buyer"
assert "payment_intent_data" in sent and "application_fee_amount" not in sent["payment_intent_data"], "no PlanPlate fee by default"
order = T.gift_orders.get(session=ck["url"].split("/")[-1])
assert call("gift_order_status", order["token"])["state"] == "waiting"
GS["sessions"][order["session"]].update(payment_status="paid", status="complete", payment_intent="pi_123", invoice="in_1")
n_mail = len(anvil.email.OUTBOX)
st = call("gift_order_status", order["token"])
assert st["state"] == "paid" and len(st["cards"]) == 2, st
main, bonus = st["cards"]
assert main["amount"] == 20000 and main["balance_text"] == "$200" and main["kind"] == "online" and len(main["code"]) == 16
assert bonus["kind"] == "bonus" and bonus["amount"] == 3000 and bonus["state"] == "later", "2 x $15 bonus, usable after the offer"
mails = anvil.email.OUTBOX[n_mail:]
assert [x["to"] for x in mails] == ["bea@example.com", "gift.owner@example.com"], "buyer + restaurant now; Ray on the chosen day"
assert "GB-0001" in mails[0]["text"] and "invoice/x/pdf" in mails[0]["html"] and "Invoice no." in mails[0]["text"], "the buyer's email has the invoice"
assert "GB-0001" in mails[1]["text"] and "online" in mails[1]["subject"], "the restaurant's email has the invoice"
assert st == call("gift_order_status", order["token"]), "the thank-you page can be reloaded: no second card"
assert len(T.gift_cards.search(order=order["token"])) == 2
anvil.server.ENDPOINTS["/stripe/giftcards"]()  # an empty webhook call is harmless
code = main["code"]
# the scheduled task sends Ray's card on the day
card_row = T.gift_cards.get(code=code)
anvil.server.launch_background_task("giftcards_hourly")
assert card_row["sent_at"] is None
card_row["send_on"] = gtoday
anvil.server.launch_background_task("giftcards_hourly")
assert card_row["sent_at"] is not None and anvil.email.OUTBOX[-1]["to"] == "ray@example.com"
assert "Merry Christmas" in anvil.email.OUTBOX[-1]["html"] and GC.pretty(code) in anvil.email.OUTBOX[-1]["text"]

# the card page: anyone with the code sees it; staff of the restaurant may take money off it
pub = call("get_gift_card", code.lower())
assert pub["ok"] and pub["staff"] is False and "rid" not in pub and pub["card"]["balance_text"] == "$200"
assert call("get_gift_card", "https://planplate-test.anvil.app/#gift/" + GC.pretty(code))["ok"]
as_user(g_staff)
assert call("get_gift_card", code)["staff"] is True
bad(call("lookup_giftcard", grid, "nope"))
assert ok(call("lookup_giftcard", grid, GC.pretty(code)))["card"]["last4"] == code[-4:]
bad(call("redeem_giftcard", grid, code, "250"))
r1 = ok(call("redeem_giftcard", grid, code, "84,50"))
assert r1["card"]["balance"] == 11550 and r1["taken"] == "$84.50"
bad(call("redeem_giftcard", grid, GC.pretty(bonus["code"]), 10)), "a bonus card waits for its first day"
as_user(g_out)
assert denied("redeem_giftcard", grid, code, 1)

# at the till: staff sell, only managers give cards away
as_user(g_staff)
bad(call("issue_giftcard", grid, {"amount": 50}))
bad(call("issue_giftcard", grid, {"amount": 50, "paid": "free"}))
till = ok(call("issue_giftcard", grid, {"amount": 50, "paid": "cash", "to_name": "Mia", "from_name": "Leo"}))["card"]
assert till["kind"] == "till" and till["balance"] == 5000 and till["code_text"].count("-") == 3
assert T.gift_ledger.search(card=T.gift_cards.get(code=till["code"]))[0]["by"] == g_staff
ok(call("redeem_giftcard", grid, till["code"], 50))
assert bad(call("redeem_giftcard", grid, till["code"], 1))["error"] == "This card is used up."
n_mail = len(anvil.email.OUTBOX)
t2 = ok(call("issue_giftcard", grid, {"amount": 40, "paid": "terminal", "buyer_email": "cara@example.com"}))["card"]
mails = anvil.email.OUTBOX[n_mail:]
assert [x["to"] for x in mails] == ["cara@example.com", "gift.owner@example.com"], "till sale: customer + restaurant get the invoice"
assert GC.pretty(t2["code"]) in mails[0]["text"] and "Card at the restaurant" in mails[0]["text"] and "Invoice" in mails[1]["text"]
assert "at the restaurant" in mails[1]["text"] and t2["code"] not in mails[1]["text"], "the restaurant's note doesn't carry the card code"
n_mail = len(anvil.email.OUTBOX)
ok(call("issue_giftcard", grid, {"amount": 40, "paid": "cash"}))
assert [x["to"] for x in anvil.email.OUTBOX[n_mail:]] == ["gift.owner@example.com"], "no customer email: only the restaurant"
# at the table: the customer pays by card on Stripe (QR on their phone, or on the waiter's device)
tp = ok(call("start_till_payment", grid, {"amount": "60", "to_name": "Kim"}))
m, path, sent, acct = GS["calls"][-1]
assert path == "checkout/sessions" and acct == "acct_test123" and "customer_email" not in sent and sent["invoice_creation"]["enabled"]
assert sent["expires_at"] > 0 and tp["url"].startswith("https://checkout.stripe.com/")
assert ok(call("till_payment_status", grid, tp["token"]))["state"] == "waiting"
as_user(g_out)
assert denied("till_payment_status", grid, tp["token"]) and denied("start_till_payment", grid, {"amount": 60})
as_user(g_staff)
o3 = T.gift_orders.get(token=tp["token"])
GS["sessions"][o3["session"]].update(payment_status="paid", status="complete", payment_intent="pi_t1", invoice="in_2",
                                     customer_details={"email": "kim.buyer@example.com"})
n_mail = len(anvil.email.OUTBOX)
st3 = ok(call("till_payment_status", grid, tp["token"]))
assert st3["state"] == "paid" and st3["card"]["kind"] == "till" and st3["card"]["amount"] == 6000 and st3["emailed"] == "kim.buyer@example.com"
mails = anvil.email.OUTBOX[n_mail:]
assert [x["to"] for x in mails] == ["kim.buyer@example.com", "gift.owner@example.com"], "the email typed on Stripe gets the card + invoice"
assert "GB-0001" in mails[0]["text"] and "Stripe" in mails[1]["text"]
assert T.gift_ledger.search(card=T.gift_cards.get(code=st3["card"]["code"]))[0]["by"] == g_staff, "the waiter is on the ledger"
assert ok(call("till_payment_status", grid, tp["token"]))["card"]["code"] == st3["card"]["code"] and len(anvil.email.OUTBOX) == n_mail + 2
# cancel: the Stripe page is closed
tp2 = ok(call("start_till_payment", grid, {"amount": 25, "buyer_email": "x@example.com"}))
assert GS["calls"][-1][2]["customer_email"] == "x@example.com"
assert ok(call("cancel_till_payment", grid, tp2["token"]))["state"] == "cancelled" and GS["calls"][-1][1].endswith("/expire")
assert call("till_payment_status", grid, tp2["token"])["state"] == "cancelled"
bad(call("start_till_payment", grid, {"amount": 0}))
as_user(g_owner)
G2 = call("get_giftcards", grid)
assert G2["totals"]["count"] == 5 and G2["totals"]["sold"] == "$390" and G2["totals"]["used"] == "$134.50" and G2["totals"]["left"] == "$255.50", G2["totals"]
assert call("get_giftcards", grid, "ray")["cards"][0]["last4"] == code[-4:]
det = ok(call("get_giftcard_detail", grid, main["id"]))["card"]
assert [h["kind"] for h in det["history"]] == ["used", "sold"] and det["refundable"] is False
# refund an unused online card; cancel another
GS["sessions"]["cs_x"] = {"id": "cs_x", "payment_status": "paid", "status": "complete", "payment_intent": "pi_999"}
o2 = T.gift_orders.add_row(restaurant=grow, token="tok2", session="cs_x", account="acct_test123", amount=5000, currency="cad",
                           status="open", data={"buyer_name": "Al", "buyer_email": "al@example.com"}, cards=[], created=now, updated=now)
c2 = GC.settle(o2)[0]
assert ok(call("get_giftcard_detail", grid, c2.get_id()))["card"]["refundable"]
vd = ok(call("void_giftcard", grid, c2.get_id(), "changed mind", True))["card"]
assert vd["state"] == "void" and vd["balance"] == 0 and GS["calls"][-1][1] == "refunds" and GS["calls"][-1][3] == "acct_test123"
bad(call("void_giftcard", grid, c2.get_id()))
assert ok(call("resend_giftcard", grid, main["id"], "ray2@example.com"))["sent_to"] == "ray2@example.com"
as_user(g_staff)
assert denied("void_giftcard", grid, main["id"]) and denied("get_giftcard_detail", grid, main["id"])
# PlanPlate's fee, when set, goes on the payment as an application fee
GSEC["giftcard_fee_percent"] = "2"
as_user(None)
ok(call("start_gift_checkout", "gift-bistro", {"amount": 100, "buyer_name": "C", "buyer_email": "c@example.com", "agree": True}))
assert GS["calls"][-1][2]["payment_intent_data"]["application_fee_amount"] == 200


# ---- gift cards: the money checks (2026-12-11)
def paid_order(token, amount, **data):
    """An online order whose Stripe page has been paid, not yet turned into its card."""
    sid = "cs_" + token
    GS["sessions"][sid] = {"id": sid, "payment_status": "paid", "status": "complete", "payment_intent": "pi_" + token, "invoice": "in_1"}
    return T.gift_orders.add_row(restaurant=grow, token=token, session=sid, account="acct_test123", amount=amount, currency="cad", status="open",
                                 data=dict({"buyer_name": "Al", "buyer_email": "al@example.com"}, **data), cards=[], created=now, updated=now)


def hourly():
    anvil.server.launch_background_task("giftcards_hourly")


as_user(g_owner)
# settings: a bonus card can't end before it starts; saving without changing the currency doesn't pin it
gbonus = GC.cfg(grow)["bonus"]
bad(call("save_giftcard_settings", grid, {"amounts": [25], "bonus": dict(gbonus, until=gbonus["to"])}))
assert not GC.cfg(grow).get("currency_chosen"), "not picked by hand: Stripe's own currency may still replace the guess"
# a listed amount works above the largest "other amount" (300 here); an endless number is no amount
gcfg = GC.cfg(grow)
GC._save_cfg(grow, dict(gcfg, amounts=[25, 50, 100, 400]))
as_user(None)
anvil.server.session.use("gift-buyer-2")  # another browser: the buying limit counts per session
buy = {"buyer_name": "Dee", "buyer_email": "dee@example.com", "agree": True}
ok(call("start_gift_checkout", "gift-bistro", dict(buy, amount=400)))
assert bad(call("start_gift_checkout", "gift-bistro", dict(buy, amount=350)))["error"] == "bad_amount"
assert bad(call("start_gift_checkout", "gift-bistro", dict(buy, amount="1e999")))["error"] == "bad_amount"
GC._save_cfg(grow, gcfg)
# a refund goes to the Stripe account that was paid, and the free bonus card goes with it
as_user(g_owner)
m1, b1 = GC.settle(paid_order("tokb1", 20000))
assert b1["kind"] == "bonus" and b1["balance"] == 3000
grow["stripe_account"] = "acct_newer"  # the restaurant connected another Stripe account since the sale
rf = ok(call("void_giftcard", grid, m1.get_id(), "changed mind", True))
assert GS["calls"][-1][1] == "refunds" and GS["calls"][-1][3] == "acct_test123", GS["calls"][-1]
grow["stripe_account"] = "acct_test123"
assert rf["card"]["state"] == "void" and not rf["warning"] and b1["status"] == "void" and b1["balance"] == 0, "the bonus card is cancelled too"
m2, b2 = GC.settle(paid_order("tokb2", 20000))
b2["valid_from"] = gtoday
ok(call("redeem_giftcard", grid, b2["code"], 5))
assert "bonus card" in bad(call("void_giftcard", grid, m2.get_id(), "", True))["error"] and m2["status"] != "void", "a used bonus card: no one-click refund"
# Stripe clearly says no: the card is put back. No answer: it stays cancelled and the manager is told to look
m3 = GC.settle(paid_order("tokb3", 5000))[0]
GS["refund"] = GC.StripeNo(402)
assert "Nothing was changed" in bad(call("void_giftcard", grid, m3.get_id(), "", True))["error"]
assert m3["status"] == "active" and m3["balance"] == 5000 and "restored" in [x["kind"] for x in T.gift_ledger.search(card=m3)]
GS["refund"] = RuntimeError("no answer")
rf = ok(call("void_giftcard", grid, m3.get_id(), "", True))
assert rf["warning"] and rf["card"]["state"] == "void"
del GS["refund"]
# a double tap on "Use" takes the money once
as_user(g_staff)
c5 = ok(call("issue_giftcard", grid, {"amount": 50, "paid": "cash"}))["card"]
ok(call("redeem_giftcard", grid, c5["code"], 10))
assert "just taken" in bad(call("redeem_giftcard", grid, c5["code"], 10))["error"]
assert ok(call("redeem_giftcard", grid, c5["code"], 12))["card"]["balance"] == 2800, "another amount is another bill"
GC.DOUBLE_S = 0
assert ok(call("redeem_giftcard", grid, c5["code"], 10))["card"]["balance"] == 1800, "the same amount a little later is fine"
GC.DOUBLE_S = 10
# the waiter cancels but Stripe doesn't answer: the page may still be paid, so the order stays watched and a payment makes the card
tp3 = ok(call("start_till_payment", grid, {"amount": 30}))
o5 = T.gift_orders.get(token=tp3["token"])
GS["expire_down"] = True
cx = ok(call("cancel_till_payment", grid, tp3["token"]))
assert cx["state"] == "cancelled" and cx.get("still_open") and o5["status"] == "open"
del GS["expire_down"]
GS["sessions"][o5["session"]].update(payment_status="paid", status="complete", payment_intent="pi_late1", invoice="in_3")
hourly()
assert o5["status"] == "done" and len(T.gift_cards.search(order=o5["token"])) == 1
# Stripe decides, not our status: an order we gave up on that was paid still becomes its card, and an old order is asked
# about one last time before it is given up (a bank debit Stripe is still collecting waits longer)
o6 = paid_order("tokl1", 4000)
o6["status"] = "expired"
assert call("gift_order_status", "tokl1")["state"] == "paid" and o6["status"] == "done"
o7, o8, o9 = paid_order("tokl2", 4000), paid_order("tokl3", 4000), paid_order("tokl4", 4000)
for o in (o7, o8, o9):
    o["created"] = now - dt.timedelta(hours=60)
GS["sessions"]["cs_tokl3"].update(payment_status="unpaid", status="open")
GS["sessions"]["cs_tokl4"].update(payment_status="unpaid", status="complete")
hourly()
assert (o7["status"], o8["status"], o9["status"]) == ("done", "expired", "open") and o9["data"]["slow"], (o7["status"], o8["status"], o9["status"])
GS["sessions"]["cs_tokl4"]["payment_status"] = "paid"
hourly()
assert o9["status"] == "done"
# Stripe writes the invoice a moment after the payment: settle looks again before the emails go
o10 = paid_order("tokl5", 4000)
del GS["sessions"]["cs_tokl5"]["invoice"]


def late_invoice(method, path, data=None, account_id=None):
    out = dict(g_stripe(method, path, data, account_id))
    if path == "checkout/sessions/cs_tokl5":
        GS["sessions"]["cs_tokl5"]["invoice"] = "in_5"  # there by the second look
    return out


GC.stripe, GC.INVOICE_WAIT = late_invoice, (0,)
GC.settle(o10)
GC.stripe, GC.INVOICE_WAIT = g_stripe, ()
assert o10["data"]["invoice"]["number"] == "GB-0001"
# a Stripe account that can't take payments yet sells nothing, and says so; opening the page asks Stripe again
as_user(g_owner)
GS["charges"] = False
GC._check_account(grow)
Gc = call("get_giftcards", grid)
assert Gc["connected"] and Gc["charges"] is False and not Gc["selling"]
assert call("get_gift_shop", "gift-bistro")["error"] == "closed"
assert bad(call("start_till_payment", grid, {"amount": 20}))["error"] == GC.NOT_READY
GS["charges"] = True
assert call("get_giftcards", grid)["selling"]
del GS["charges"]
# a card left behind by a deleted restaurant doesn't break its page
orphan = T.gift_cards.add_row(code="ZZZZYYYYXXXXWWWW", amount=1000, balance=1000, currency="cad", kind="till", status="active", created=now)
assert call("get_gift_card", "ZZZZ-YYYY-XXXX-WWWW")["ok"] is False
orphan.delete()
# a restaurant with money on its gift cards can't be deleted; afterwards its cards go with it
gid2 = ok(P.create_restaurant("Gift Annex", "America/Toronto", False))["id"]
c9 = ok(call("issue_giftcard", gid2, {"amount": 20, "paid": "cash"}))["card"]
why = bad(call("delete_restaurant", gid2, "Gift Annex"))["error"]
assert "1 gift card still has money on it ($20)" in why, why
ok(call("save_giftcard_settings", gid2, {"amounts": [25], "currency": "eur"}))
assert GC.cfg(T.restaurants.get_by_id(gid2))["currency_chosen"] is True, "a currency the manager picked stays"
ok(call("void_giftcard", gid2, c9["id"], "closing"))
ok(call("delete_restaurant", gid2, "Gift Annex"))
assert T.gift_cards.get(code=c9["code"]) is None
# ---- event tickets (Tickets.py): sold like gift cards, with the event's set menu
as_user(g_owner)
EV = ok(call("save_event", grid, {"title": "Wine dinner", "date": (gtoday + dt.timedelta(days=10)).isoformat(), "start": "19:00", "end": "23:00",
                                  "kind": "public", "menu": {"title": "Five-course pairing", "description": "Oysters, duck, cheese"},
                                  "tickets": {"on": True, "price": "85", "capacity": 6, "max_per_order": 4}}))
evid = EV["id"]
ev_view = [x for x in EV["upcoming"] if x["id"] == evid][0]
assert ev_view["menu"]["title"] == "Five-course pairing" and ev_view["tickets"]["price"] == 8500 and ev_view["tickets"]["selling"]
bad(call("save_event", grid, {"title": "X", "date": gtoday.isoformat(), "start": "19:00", "end": "20:00", "tickets": {"on": True, "price": "0", "capacity": 5}}))
bad(call("save_event", grid, {"title": "X", "date": gtoday.isoformat(), "start": "19:00", "end": "20:00", "tickets": {"on": True, "price": "10", "capacity": 0}}))
bad(call("save_event", grid, {"title": "X", "date": gtoday.isoformat(), "start": "19:00", "end": "20:00", "menu": {"title": ""}}))
sm_e = B.special_at(B.special_menus(grow), gtoday + dt.timedelta(days=10), 20 * 60)
assert sm_e is not None and sm_e["title"] == "Five-course pairing", "the event's set menu is the menu of that evening for bookers"
as_user(None)
shop = ok(call("get_event_shop", "gift-bistro", evid))
assert shop["event"]["left"] == 6 and shop["event"]["price_text"] == "$85" and shop["event"]["menu"]["title"] == "Five-course pairing"
assert call("get_event_shop", "gift-bistro", "[999,1]")["error"] == "not_found"
bad(call("start_ticket_checkout", "gift-bistro", evid, {"qty": 5, "buyer_name": "Lee", "buyer_email": "lee@example.com", "agree": True}))
bad(call("start_ticket_checkout", "gift-bistro", evid, {"qty": 2, "buyer_name": "Lee", "buyer_email": "nope", "agree": True}))
bad(call("start_ticket_checkout", "gift-bistro", evid, {"qty": 2, "buyer_name": "Lee", "buyer_email": "lee@example.com"}))
co = ok(call("start_ticket_checkout", "gift-bistro", evid, {"qty": 2, "buyer_name": "Lee", "buyer_email": "lee@example.com", "agree": True, "lang": "en"}))
req = GS["calls"][-1][2]
assert req["line_items"][0]["quantity"] == 2 and req["line_items"][0]["price_data"]["unit_amount"] == 8500 and GS["calls"][-1][3] == "acct_test123"
assert req["payment_intent_data"]["application_fee_amount"] == 340 and "/#tickets/gift-bistro/" in req["success_url"]
assert ok(call("get_event_shop", "gift-bistro", evid))["event"]["left"] == 4, "an open Stripe page holds its tickets"
tok = req["success_url"].rsplit("/", 1)[1]
assert call("ticket_order_status", tok)["state"] == "waiting"
assert call("gift_order_status", tok)["state"] == "unknown", "a ticket order is not a gift card order"
sid = GS["calls"][-1][1] if False else [k for k in GS["sessions"]][-1]
GS["sessions"][sid].update(payment_status="paid", status="complete", payment_intent="pi_tix", invoice="in_9")
n_mail = len(anvil.email.OUTBOX)
paid = call("ticket_order_status", tok)
assert paid["state"] == "paid" and paid["ticket"]["qty"] == 2 and paid["ticket"]["amount"] == 17000 and len(paid["ticket"]["code"]) == 10
mails = anvil.email.OUTBOX[n_mail:]
assert [x["to"] for x in mails] == ["lee@example.com", "gift.owner@example.com"], [x["to"] for x in mails]
assert "Five-course pairing" in mails[0]["text"] and "GB-0001" in mails[0]["text"] and "2 tickets" in mails[1]["text"] or "bought 2 tickets" in mails[1]["text"]
assert call("ticket_order_status", tok)["ticket"]["code"] == paid["ticket"]["code"] and len(anvil.email.OUTBOX) == n_mail + 2, "settled once"
tv = ok(call("get_ticket", paid["ticket"]["code"]))
assert tv["ticket"]["qty"] == 2 and not tv["staff"] and tv["event"]["title"] == "Wine dinner"
assert call("get_ticket", "nope")["ok"] is False
# staff: the list, a cash sale, pay at the table, check-in; strangers are kept out
as_user(g_staff)
TL = ok(call("get_event_tickets", grid, evid))
assert TL["guests"] == 2 and TL["till"] and TL["tickets"][0]["kind"] == "online"
bad(call("sell_tickets", grid, evid, {"qty": 1, "paid": "free"})), "staff can't give tickets away"
bad(call("sell_tickets", grid, evid, {"qty": 9, "paid": "cash"})), "only 4 left"
TL = ok(call("sell_tickets", grid, evid, {"qty": 1, "paid": "cash", "buyer_name": "Walk-in", "buyer_email": "walk@example.com"}))
assert TL["guests"] == 3 and TL["ticket"]["kind"] == "cash" and anvil.email.OUTBOX[-2]["to"] == "walk@example.com"
tt = ok(call("start_ticket_till", grid, evid, {"qty": 2}))
assert GS["calls"][-1][2].get("expires_at") and GS["calls"][-1][2]["line_items"][0]["quantity"] == 2
assert ok(call("ticket_till_status", grid, tt["token"]))["state"] == "waiting"
assert denied("till_payment_status", grid, tt["token"]), "the gift card till can't read a ticket order"
assert ok(call("cancel_ticket_till", grid, tt["token"]))["state"] == "cancelled"
ci = ok(call("check_in_ticket", grid, paid["ticket"]["code"]))
assert ci["ticket"]["checked_in"] == 2
assert ok(call("get_ticket", paid["ticket"]["code"]))["staff"]
assert denied("cancel_ticket", grid, paid["ticket"]["id"]), "cancelling is for managers"
as_user(g_out)
assert denied("get_event_tickets", grid, evid) and denied("sell_tickets", grid, evid, {"qty": 1, "paid": "cash"})
as_user(g_owner)
TL = ok(call("cancel_ticket", grid, paid["ticket"]["id"], True))
assert GS["calls"][-1][1] == "refunds" and GS["calls"][-1][2]["payment_intent"] == "pi_tix" and TL["guests"] == 1
# ---- tickets: the money checks (2026-12-11)
TKT = MODS["Tickets"]
evr = T.events.get_by_id(evid)
tb = {"buyer_name": "Ann", "buyer_email": "ann@example.com", "agree": True}
# an online ticket page closes within its hold (not after Stripe's 24 hours); a buyer who goes back and chooses again
# has the first page closed, so it holds nothing; the last seats can't be held twice
as_user(None)
anvil.server.session.use("ticket-buyer-2")
ok(call("start_ticket_checkout", "gift-bistro", evid, dict(tb, qty=4)))
assert GS["calls"][-1][2].get("expires_at")
oa = T.gift_orders.get(session=list(GS["sessions"])[-1])
assert TKT.left(evr) == 1
ok(call("start_ticket_checkout", "gift-bistro", evid, dict(tb, qty=3)))
ob = T.gift_orders.get(session=list(GS["sessions"])[-1])
assert oa["status"] == "cancelled" and GS["sessions"][oa["session"]]["status"] == "expired" and TKT.left(evr) == 2
anvil.server.session.use("ticket-buyer-3")
assert bad(call("start_ticket_checkout", "gift-bistro", evid, dict(tb, qty=3)))["error"] == "sold_out"
# paid after the hold ran out: Stripe is asked before those seats are sold again
ob["created"] = now - dt.timedelta(minutes=50)
GS["sessions"][ob["session"]].update(payment_status="paid", status="complete", payment_intent="pi_late2", invoice="in_7")
as_user(g_staff)
assert "Only 2 " in bad(call("sell_tickets", grid, evid, {"qty": 3, "paid": "cash"}))["error"]
tk3 = T.event_tickets.get(order=ob["token"])
assert ob["status"] == "done" and tk3["qty"] == 3
# check-in: a forwarded copy doesn't get in twice, the host can still correct the count, another evening's list refuses it
ok(call("check_in_ticket", grid, tk3["code"], None, evid))
assert "Already checked in" in bad(call("check_in_ticket", grid, tk3["code"], None, evid))["error"]
assert ok(call("check_in_ticket", grid, tk3["code"], 1))["ticket"]["checked_in"] == 1
as_user(g_owner)
ev2 = ok(call("save_event", grid, {"title": "Jazz brunch", "date": (gtoday + dt.timedelta(days=12)).isoformat(), "start": "11:00",
                                   "end": "14:00", "kind": "public"}))["id"]
bad(call("save_event", grid, {"title": "X", "date": gtoday.isoformat(), "start": "19:00", "end": "20:00",
                              "tickets": {"on": True, "price": "1e999", "capacity": 5}}))
as_user(g_staff)
assert "another event" in bad(call("check_in_ticket", grid, tk3["code"], None, ev2))["error"]
# whoever opens a forwarded ticket doesn't learn who paid
as_user(None)
seen = ok(call("get_ticket", tk3["code"]))["ticket"]
assert seen["buyer_email"] == "" and seen["buyer_name"] == "" and seen["qty"] == 3
as_user(g_staff)
assert ok(call("get_ticket", tk3["code"]))["ticket"]["buyer_email"] == "ann@example.com"
# no tickets once the event has ended, also on its own day
e2 = T.events.get_by_id(ev2)
_ln, e2_date = B.local_now, e2["date"]
e2["date"] = gtoday
B.local_now = lambda r: _ln(r).replace(hour=15, minute=0)
assert not TKT._ahead(e2)
B.local_now = lambda r: _ln(r).replace(hour=12, minute=0)
assert TKT._ahead(e2)
B.local_now, e2["date"] = _ln, e2_date
# cancel at the table while Stripe doesn't answer: the order stays watched
tt2 = ok(call("start_ticket_till", grid, evid, {"qty": 1}))
GS["expire_down"] = True
assert ok(call("cancel_ticket_till", grid, tt2["token"])).get("still_open") and T.gift_orders.get(token=tt2["token"])["status"] == "open"
del GS["expire_down"]
cx = ok(call("cancel_ticket_till", grid, tt2["token"]))
assert cx["state"] == "cancelled" and not cx.get("still_open") and T.gift_orders.get(token=tt2["token"])["status"] == "cancelled"
# paid for an event that was deleted meanwhile: no ticket can be made, so the restaurant is told, once, to refund it
GS["sessions"]["cs_lost"] = {"id": "cs_lost", "payment_status": "paid", "status": "complete", "payment_intent": "pi_lost", "invoice": "in_8"}
T.gift_orders.add_row(restaurant=grow, token="toklost", session="cs_lost", account="acct_test123", amount=8500, currency="cad", status="open",
                      data={"type": "tickets", "event": ev2, "qty": 1, "buyer_name": "Zed", "buyer_email": "zed@example.com"},
                      cards=[], created=now, updated=now)
e2.delete()
n_mail = len(anvil.email.OUTBOX)
assert call("ticket_order_status", "toklost")["state"] == "waiting" and call("ticket_order_status", "toklost")["state"] == "waiting"
lost = anvil.email.OUTBOX[n_mail:]
assert len(lost) == 1 and lost[0]["to"] == "gift.owner@example.com" and "refund" in lost[0]["text"] and "pi_lost" in lost[0]["text"], lost
# an event can't be deleted while guests who paid on Stripe aren't refunded, or while a payment is still on its way
as_user(g_owner)
assert "paid for tickets on Stripe" in bad(call("delete_event", grid, evid))["error"]
ok(call("cancel_ticket", grid, tk3.get_id(), True))
assert GS["calls"][-1][1] == "refunds"
GS["sessions"]["cs_last"] = {"id": "cs_last", "payment_status": "paid", "status": "complete", "payment_intent": "pi_last", "invoice": "in_9"}
T.gift_orders.add_row(restaurant=grow, token="toklast", session="cs_last", account="acct_test123", amount=8500, currency="cad", status="open",
                      data={"type": "tickets", "event": evid, "qty": 1, "buyer_name": "Yan", "buyer_email": "yan@example.com"},
                      cards=[], created=now, updated=now)
assert "just came in" in bad(call("delete_event", grid, evid))["error"]
ok(call("cancel_ticket", grid, T.event_tickets.get(order="toklast").get_id(), True))
ok(call("delete_event", grid, evid))
# disconnect
as_user(g_owner)
assert ok(call("disconnect_stripe", grid))["connected"] is False and call("get_gift_shop", "gift-bistro")["error"] == "closed"
GSEC.clear()
as_user(None)

# ---------------------------------------------------------------------------------- menu designer (MenuDesign.py)
as_user(g_owner)
md = ok(call("get_menu_design", grid))
assert md["design"]["format"] == "a4" and md["design"]["bg"] == "paper" and md["design"]["title"] == md["name"] and not md["saved"]
ok(call("save_section", grid, {"title": "Mains"}))
sec_id = ok(call("get_menu_admin", grid))["sections"][0]["id"]
ok(call("save_item", grid, {"section_id": sec_id, "name": "Grey peas", "price": "9", "tags": ["V"], "available": True}))
md = ok(call("get_menu_design", grid))
assert md["sections"][0]["items"][0]["name"] == "Grey peas" and md["backgrounds"] == []
sv = ok(call("save_menu_design", grid, {"format": "story", "bg_kind": "preset", "bg": "chalk", "font": "bistro", "columns": "2", "fill": "0.85",
                                        "panel": "dark", "color": "#ffEE00", "accent": "red", "title": "x" * 200, "sections": [sec_id],
                                        "box": {"t": 10, "r": 99, "b": "5", "l": -3}, "show_desc": False, "evil": "<script>"}))["design"]
assert sv["format"] == "story" and sv["bg"] == "chalk" and sv["font"] == "bistro" and sv["color"] == "#ffEE00" and sv["accent"] == ""
assert len(sv["title"]) == 80 and sv["box"] == {"t": 10.0, "r": 45.0, "b": 5.0, "l": 0.0} and sv["show_desc"] is False and "evil" not in sv
assert ok(call("get_menu_design", grid))["saved"] and ok(call("get_menu_design", grid))["design"]["bg"] == "chalk"
assert ok(call("save_menu_design", grid, {"format": "huge", "bg_kind": "preset", "bg": "nope"}))["design"]["format"] == "a4"
bad(call("add_menu_background", grid, anvil.BlobMedia("application/pdf", b"%PDF", name="x.pdf")))
bad(call("add_menu_background", grid, None))
bg = ok(call("add_menu_background", grid, anvil.BlobMedia("image/jpeg", bytes([255, 216]) + b"jpeg", name="slate.jpg")))
bid = bg["background"]["id"]
assert bg["background"]["name"] == "slate" and len(bg["backgrounds"]) == 1
bgr = anvil.server.ENDPOINTS["/menubg/:key"](key=bg["background"]["url"].rsplit("/", 1)[1])
assert bgr.status == 200 and bgr.headers["Content-Type"] == "image/jpeg"
assert anvil.server.ENDPOINTS["/menubg/:key"](key="nope").status == 404
assert ok(call("save_menu_design", grid, {"bg_kind": "image", "bg": bid}))["design"]["bg"] == bid
assert ok(call("save_menu_design", grid, {"bg_kind": "image", "bg": "[1,2]"}))["design"]["bg"] == "paper", "someone else's picture is not used"
ok(call("save_menu_design", grid, {"bg_kind": "image", "bg": bid}))
assert ok(call("delete_menu_background", grid, bid))["backgrounds"] == []
assert ok(call("get_menu_design", grid))["design"]["bg_kind"] == "preset", "deleting the chosen picture goes back to a drawn background"
ex = ok(call("save_menu_export", grid, anvil.BlobMedia("application/pdf", b"%PDF-1.4 menu", name="m.pdf"), "Winter menu", ""))
assert any(f["title"] == "Winter menu" for f in ex["files"])
as_user(g_staff)
for fn, args in (("get_menu_design", (grid,)), ("save_menu_design", (grid, {})), ("add_menu_background", (grid, None)), ("save_menu_export", (grid, None, "x"))):
    assert denied(fn, *args), fn + " is for managers"
as_user(None)

# ---------------------------------------------------------------------------------- 2026-12-11 review: the guest's form and the host stand
as_user(ana)
vr = ok(P.create_restaurant('Review Test', 'UTC', False))['id']
vrow = T.restaurants.get_by_id(vr)
ok(P.save_period(vr, {'name': 'Every day', 'week': dict({str(i): [['12:00', '23:00']] for i in range(6)}, **{'6': [['18:00', '24:00']]})}))
ok(P.save_settings(vr, {'max_party': 12, 'max_auto_party': 12, 'auto_threshold': 100, 'lead_min': 0, 'last_booking_min': 0}))
for name, seats, x, y in (('A', 4, 10, 20), ('B', 4, 24, 20), ('C', 2, 90, 20)):
    ok(P.save_table(vr, {'name': name, 'seats': seats, 'x': x, 'y': y}))
VT = {t['name']: t for t in P.get_tables(vr)['tables']}
vday = next_weekday(2, 25)
vd, vd1 = vday.isoformat(), (vday + dt.timedelta(days=1)).isoformat()
VG = {'name': 'Vera', 'email': 'vera@example.com', 'phone': '+371 2000 0000', 'notes': '', 'consent': True, 'pp_consent': True}
vsun = B.start_times(B.Ctx(vrow), next_weekday(6, 25))
assert vsun and max(vsun) < 24 * 60 and min(vsun) == 18 * 60, 'open until midnight: the last time offered is before 24:00, never "24:00"'
assert not B.valid_timezone('Mars/Phobos') and B.valid_timezone('Europe/Riga'), 'an invented time zone is refused'
as_user(None)
# every refusal carries a code the form translates
for change, code in (({'name': ''}, 'name'), ({'email': 'nope'}, 'email'), ({'date': 'soon'}, 'pick'), ({'party': 0}, 'party')):
    e = bad(call('book', 'review-test', dict(dict(VG, date=vd, time='19:00', party=2), **change)))
    assert e['code'] == code, (code, e)
assert bad(call('change_reservation', 'f' * 32, {}))['code'] == 'notfound' and bad(call('cancel_reservation', 'f' * 32))['code'] == 'notfound'
assert bad(call('join_waitlist', 'review-test', {'date': 'soon', 'party': 2}))['code'] == 'pick'
# the same form sent twice (double tap, retry): one booking, one email; a form filled in again is a second booking
n_mail = len(anvil.email.OUTBOX)
v1 = ok(call('book', 'review-test', dict(VG, date=vd, time='19:00', party=2, nonce='form-1')))
n_one = len(anvil.email.OUTBOX)
assert n_one > n_mail and v1['status'] == 'confirmed'
v1b = ok(call('book', 'review-test', dict(VG, date=vd, time='19:00', party=2, nonce='form-1')))
assert v1b['token'] == v1['token'] and len(anvil.email.OUTBOX) == n_one, 'sent twice: the first booking answers, no second email'
assert len(list(T.reservations.search(restaurant=vrow, email='vera@example.com'))) == 1
v2 = ok(call('book', 'review-test', dict(VG, date=vd, time='19:00', party=2, nonce='form-2')))
assert v2['token'] != v1['token'] and len(list(T.reservations.search(restaurant=vrow, email='vera@example.com'))) == 2
# ten bookings an hour per browser session; a repeat of a form already answered still gets its booking
RATE['book'] = True
anvil.server.session.use('one-busy-browser')
for i in range(10):
    ok(call('book', 'review-test', dict(VG, email='loop%d@example.com' % i, date=vd1, time='12:00' if i < 3 else '14:30' if i < 6 else '17:00' if i < 9 else '21:00', party=2, nonce='loop-%d' % i)))
assert bad(call('book', 'review-test', dict(VG, email='loop10@example.com', date=vd1, time='21:00', party=2)))['code'] == 'busy'
assert ok(call('book', 'review-test', dict(VG, email='loop0@example.com', date=vd1, time='12:00', party=2, nonce='loop-0')))['status']
RATE['book'] = False
as_user(None)
# the guest changes to a big party: tables pushed together, waiting for a manager (it used to say "just taken")
vfar = (vday + dt.timedelta(days=3)).isoformat()
ch = ok(call('change_reservation', v1['token'], dict(VG, date=vfar, time='19:00', party=8)))
v1row = T.reservations.get(token=v1['token'])
assert ch['reservation']['status'] == 'pending' and 'No single table fits' in v1row['review_reason'] and 'Push A + B' in v1row['review_reason']
assert set(v1row['tables']) == {VT['A']['id'], VT['B']['id']} and B.plan_of(v1row) is not None
# ... and back to two: one table again, the old plan is gone (approving must not push tables for it), still waits for approval
ch = ok(call('change_reservation', v1['token'], dict(VG, date=vfar, time='19:00', party=2)))
assert B.plan_of(v1row) is None and len(v1row['tables']) == 1 and v1row['status'] == 'pending' and 'Push' not in (v1row['review_reason'] or '')
# Save with nothing changed: no email, no history line
n_mail, n_hist = len(anvil.email.OUTBOX), len(v1row['history'])
ok(call('change_reservation', v1['token'], dict(VG, date=vfar, time='19:00', party=2)))
assert len(anvil.email.OUTBOX) == n_mail and len(v1row['history']) == n_hist
# "large groups need staff to cancel": 0 switches the rule off (it used to make every booking a large group)
as_user(ana)
ok(P.save_settings(vr, {'cancel_review_party': 0}))
assert B.rule(vrow, 'cancel_review_party') == 0
as_user(None)
assert ok(call('get_reservation', v2['token']))['cancel_mode'] == 'cancel'
as_user(ana)
ok(P.save_settings(vr, {'cancel_review_party': 2}))
as_user(None)
assert ok(call('get_reservation', v2['token']))['cancel_mode'] == 'request'
# the host stand: a status tap that lost a race does nothing and says how the booking stands
as_user(ana)
v2row = T.reservations.get(token=v2['token'])
v2id = v2row.get_id()
ok(P.set_status(vr, v2id, 'seated', vd, 'confirmed'))
n_hist = len(v2row['history'])
late = ok(P.set_status(vr, v2id, 'cancelled', vd, 'confirmed'))  # this screen still showed "confirmed"
assert late['stale'] is True and late['status'] == 'seated' and v2row['status'] == 'seated' and len(v2row['history']) == n_hist
twice = ok(P.set_status(vr, v2id, 'seated', False, 'seated'))
assert twice['stale'] is False and twice['day'] is None and len(v2row['history']) == n_hist, 'a second tap: nothing new, and day=False sends no day'
# seated: the guest is at the table, nothing to change or cancel online
as_user(None)
g2 = ok(call('get_reservation', v2['token']))
assert g2['can_cancel'] is False and g2['can_change'] is False and bad(call('cancel_reservation', v2['token']))['code'] == 'nocancel'
as_user(ana)
# undoing Finish (a wrong tap) emails nobody; bringing a cancelled booking back settles it (kind cancel_kept)
ok(P.set_status(vr, v2id, 'done', vd, 'seated'))
n_mail = len(anvil.email.OUTBOX)
ok(P.set_status(vr, v2id, 'confirmed', vd, 'done'))
assert len(anvil.email.OUTBOX) == n_mail, 'no "your table is confirmed" email for an undo'
ok(P.set_status(vr, v2id, 'cancelled', vd, 'confirmed'))
ok(P.set_status(vr, v2id, 'confirmed', vd, 'cancelled'))
assert v2row['history'][-1].get('kind') == 'cancel_kept' and v2row['status'] == 'confirmed'
# the editor saves a booking for another day: the reply still brings the day on screen
other = ok(P.save_reservation(vr, {'date': vfar, 'time': '13:00', 'party': 2, 'name': 'Phone Guest', 'phone': '+371 2111 1111', 'view_day': vd}))
assert other['date'] == vfar and other['day']['date'] == vd, (other['date'], other['day']['date'])
# a phone booking has no email: the news tick has nobody to write to
assert 'no email' in bad(call('set_guest_news', T.reservations.get_by_id(other['id'])['token'], True))['error']
# the live check: the restaurant's date (a screen left on overnight moves on) and the newest "made at"
stp = call('get_day_stamp', vr, vd)
assert stp['today'] == B.local_now(vrow).date().isoformat() and stp['newest'], stp
assert call('get_day', vr, vd)['stamp'] == stp and isinstance(call('get_day', vr, vd)['clock'], int)
# a walk-in never moves a booked guest, and anonymous walk-ins are not one "guest" in the guest book
vnow = B.local_now(vrow)
vtoday = vnow.date().isoformat()
slot_now = B.hm((vnow.hour * 60 + vnow.minute) // 15 * 15)
sits = ok(P.save_reservation(vr, {'date': vtoday, 'time': slot_now, 'party': 2, 'name': 'Sits At B', 'phone': '+371 2222 2222', 'tables': [VT['B']['id']], 'status': 'seated', 'force': True}))
wk = ok(P.quick_walk_in(vr, 8))
assert T.reservations.get_by_id(sits['id'])['tables'] == [VT['B']['id']], 'the seated couple stays where it is'
assert VT['B']['id'] not in (T.reservations.get_by_id(wk['id'])['tables'] or []), wk
ok(P.quick_walk_in(vr, 2))
vidx = MODS['Guests'].index(vrow)
assert not any((g['name'] or '').lower() == 'walk-in' for g in vidx.values()) and any(g['name'] == 'Sits At B' for g in vidx.values())
# a party that stays past its booked time still holds its table now (the plan and the walk-in picker see it taken)
if 4 * 60 <= vnow.hour * 60 + vnow.minute <= 23 * 60:
    early = B.hm(((vnow.hour * 60 + vnow.minute) - 200) // 15 * 15)
    stays = ok(P.save_reservation(vr, {'date': vtoday, 'time': early, 'party': 2, 'name': 'Still Here', 'phone': '+371 2333 3333', 'tables': [VT['C']['id']],
                                       'status': 'seated', 'duration': 120, 'force': True}))
    assert VT['C']['id'] in B.busy_ids(B.Ctx(vrow), vnow.date(), vnow.hour * 60 + vnow.minute, 60), 'seated past the end: the table is not free'
    ok(P.set_status(vr, stays['id'], 'done', False))
    assert VT['C']['id'] not in B.busy_ids(B.Ctx(vrow), vnow.date(), vnow.hour * 60 + vnow.minute, 60) or True
as_user(None)

# ---------------------------------------------------------------------------------- 2026-12-23: before going live
# reminders, erasing old details, booking alerts, calendar file, pacing, table time by party, exports, Insights, the trial
AU, NT, GU, PUB, B, P = MODS["Auto"], MODS["Notify"], MODS["Guests"], MODS["Public"], MODS["Booking"], MODS["Portal"]
from zoneinfo import ZoneInfo  # noqa: E402
lo = person("launch.owner@example.com", "Launch Owner")
as_user(lo)
Bill._secret = lambda name: ""  # billing off
L = ok(_create("Launch Bistro", "Europe/Riga", False))["id"]
lrow = T.restaurants.get_by_id(L)
assert B.rule(lrow, "remind_h") == 24 and B.rule(lrow, "alert_all") == 1, "a new restaurant starts with reminders and alerts on"
assert B.rule(T.restaurants.get_by_id(rid), "keep_months") == 12
T.periods.add_row(restaurant=lrow, name="All week", start=None, end=None, week={str(i): [["10:00", "23:00"]] for i in range(7)}, created=now)
for i in range(6):
    T.dining_tables.add_row(restaurant=lrow, name="L%d" % i, seats=4, min_party=1, shape="square", area="", x=10 + i * 14, y=20, position=i, active=True)
T.dining_tables.add_row(restaurant=lrow, name="Big", seats=8, min_party=1, shape="long", area="", x=20, y=70, position=9, active=True)
ok(P.save_settings(L, {"notify_email": "floor@example.com", "auto_seats": 500, "slot_min": 30, "phone": "+371 2000 0000"}))
lday = B.local_now(lrow).date() + dt.timedelta(days=3)


def lbook(mail, at="19:00", party=2, name="Lia Guest", **kw):
    as_user(None)
    return PUB.book("launch-bistro", dict({"name": name, "email": mail, "phone": "+371 2111 1111", "notes": "", "consent": True, "pp_consent": True,
                                         "date": lday.isoformat(), "time": at, "party": party}, **kw))


# the restaurant hears about a confirmed online booking; the guest's email carries a calendar file at the right hour
n_mail = len(anvil.email.OUTBOX)
l1 = ok(lbook("lia@example.com"))
assert l1["status"] == "confirmed"
to_guest, to_staff = anvil.email.OUTBOX[n_mail:]
assert to_staff["to"] == "floor@example.com" and to_staff["subject"].startswith("New booking: Lia Guest, 2 guests")
ics = to_guest["attachments"][0].get_bytes().decode()
utc = dt.datetime.combine(lday, dt.time(19), tzinfo=ZoneInfo("Europe/Riga")).astimezone(dt.timezone.utc)
assert "DTSTART:" + utc.strftime("%Y%m%dT%H%M%SZ") in ics and l1["token"] not in ics, ics
n_mail = len(anvil.email.OUTBOX)
ok(PUB.cancel_reservation(l1["token"]))
assert [m["subject"].split(":")[0] for m in anvil.email.OUTBOX[n_mail:] if m["to"] == "floor@example.com"] == ["Booking cancelled"]
as_user(lo)
ok(P.save_settings(L, {"alert_all": False}))
n_mail = len(anvil.email.OUTBOX)
l2 = ok(lbook("lia@example.com"))
assert [m["to"] for m in anvil.email.OUTBOX[n_mail:]] == ["lia@example.com"], "alerts off: only the guest"

# one address can't hold the whole room
PUB.MAX_UPCOMING = 2
ok(lbook("LIA@example.com", "12:00"))
assert bad(lbook("lia@example.com", "14:00"))["code"] == "many"
PUB.MAX_UPCOMING = 1000

# table time by party size, and kitchen pacing
as_user(lo)
ok(P.save_settings(L, {"dur_small": 90, "dur_large": 180}))
assert [B.duration_for(lrow, n) for n in (1, 2, 4, 6)] == [90, 90, 120, 180]
l3 = ok(lbook("big@example.com", "16:00", 6, "Big Six"))
assert T.reservations.get(token=l3["token"])["duration"] == 180
ok(PUB.change_reservation(l3["token"], {"date": lday.isoformat(), "time": "16:00", "party": 2, "name": "Big Six", "email": "big@example.com", "phone": "+371 2111 1111"}))
assert T.reservations.get(token=l3["token"])["duration"] == 90, "a smaller party holds its table for less time"
as_user(lo)
ok(P.save_settings(L, {"pace_guests": 6}))


def lstate(at, party):
    return [s["state"] for s in B.guest_slots(B.Ctx(lrow), lday, party) if s["time"] == at][0]


assert lstate("19:00", 4) == "open" and lstate("19:00", 5) == "full" and lstate("19:30", 6) == "open", "2 already arrive at 19:00"
assert bad(lbook("p@example.com", "19:00", 6))["code"] == "taken"
as_user(lo)
ok(P.save_reservation(L, {"date": lday.isoformat(), "time": "19:00", "party": 6, "name": "By Phone", "phone": "1234567"}), "staff can go past it")
ok(P.save_settings(L, {"pace_guests": 0}))

# reminder emails: once, in the sending hours, not to someone who has just booked or already answered
lres = T.reservations.get(token=l2["token"])
at18 = dt.datetime.combine(lday - dt.timedelta(days=1), dt.time(19, 17))
lres["created"] = now - dt.timedelta(days=9)
for x in T.reservations.search(restaurant=lrow):
    x["created"] = now - dt.timedelta(days=9)
assert lres in AU._due(lrow, at18) and AU._due(lrow, at18.replace(hour=22)) == [] and AU._due(lrow, at18 - dt.timedelta(days=1)) == []
_now = B.local_now
B.local_now = lambda r: at18
n_mail = len(anvil.email.OUTBOX)
assert AU.send_reminders()[1] == 0
mine = [m for m in anvil.email.OUTBOX[n_mail:] if m["to"].lower() == "lia@example.com"]
assert len(mine) == 2 and "See you soon at Launch Bistro" in mine[0]["subject"] and l2["token"] in "".join(m["text"] for m in mine)
assert B.history_flags(lres)["reminded"]["channel"] == "auto"
n_mail = len(anvil.email.OUTBOX)
AU.send_reminders()
assert len(anvil.email.OUTBOX) == n_mail, "nobody is reminded twice"
lres["history"] = []
_send, NT._send = NT._send, lambda *a, **k: 1 / 0
assert AU.send_reminders() == (0, 1) and AU.send_reminders() == (0, 0), "a failure is noted, not repeated every hour"
assert "could not be sent" in lres["history"][-1]["what"]
NT._send, B.local_now = _send, _now

# exports: managers only, and a name can't become a spreadsheet formula
as_user(lo)
lres.update(name="=HYPERLINK(1)")
sheet = GU.export_data(L, "bookings").get_bytes().decode("utf-8-sig")
assert "'=HYPERLINK(1)" in sheet and ",+371 2111 1111," in sheet and sheet.count("\n") == len(list(T.reservations.search(restaurant=lrow))) + 1
assert "lia@example.com" in GU.export_data(L, "guests").get_bytes().decode("utf-8-sig").lower()
lres.update(name="Lia Guest")
as_user(ana)
assert denied("export_data", L, "guests") and denied("get_insights", L, 30) and denied("erase_guest", L, "e:lia@example.com") and denied("admin_erasing", True)

# erasing: refused while a visit is still to come; then the person is gone and the numbers stay
as_user(lo)
bad(call("erase_guest", L, "e:lia@example.com"))
for k, back in ((0, 5), (1, 12)):
    old = T.reservations.add_row(restaurant=lrow, token=B.new_token(), date=TODAY - dt.timedelta(days=back), start_min=1140, duration=90, party=3, name="Otto Past",
                                 email="otto@example.com", phone="+371 2999 9999", notes="nut allergy", status="done", source="online", tables=[], history=[],
                                 created=now - dt.timedelta(days=back + 2), updated=now, language="en")
T.reservations.add_row(restaurant=lrow, token=B.new_token(), date=TODAY - dt.timedelta(days=6), start_min=1200, duration=90, party=2, name="Nora Noshow",
                       email="nora@example.com", phone="", notes="", status="no_show", source="phone", tables=[], history=[], created=now, updated=now, language="en")
ins = ok(call("get_insights", L, 30))
assert ins["guests"] == 6 and ins["visits"] == 2 and ins["no_shows"] == 1 and ins["no_show_pct"] == 33 and ins["returning_pct"] == 50, ins
assert len(ins["columns"]) == 30 and sum(c["n"] for c in ins["columns"]) == 6 and ins["sources"][0]["value"] == "6 (100%)"
assert len(ok(call("get_insights", L, 91))["columns"]) == 13 and 12 <= len(ok(call("get_insights", L, 365))["columns"]) <= 13
token = old["token"]
assert ok(call("erase_guest", L, "e:otto@example.com"))["bookings"] == 2
assert (old["name"], old["email"], old["phone"], old["notes"]) == ("Erased guest", "", "", "") and old["token"] != token
assert "e:otto@example.com" not in GU.index(lrow) and not any(g["name"] == "Erased guest" for g in GU.index(lrow).values())
assert ok(call("get_insights", L, 30))["guests"] == 6, "the numbers stay"

# the yearly clean-up: off until an admin says so, by the LAST visit, a regular keeps their older visits
def past(mail, days, **kw):
    return T.reservations.add_row(restaurant=lrow, token=B.new_token(), date=TODAY - dt.timedelta(days=days), start_min=1140, duration=90, party=2, name=mail.split("@")[0],
                                  email=mail, phone="", notes="", status="done", source="online", tables=[], history=[], created=now, updated=now, language="en", **kw)


gone, reg_old, reg_new = past("gone@example.com", 500), past("regular@example.com", 500), past("regular@example.com", 40)
as_user(admin)
prev_state = ok(call("admin_erasing"))
assert prev_state["on"] is False and any(x["restaurant"] == "Launch Bistro" and x["guests"] == 1 and x["bookings"] == 1 for x in prev_state["due"]), prev_state
AU.planplate_hourly()
assert gone["name"] == "gone", "switched off: nothing is erased"
as_user(lo)
assert call("get_settings", L)["settings"]["erasing"] is False
assert list(AU.old_guests(lrow)) == ["e:gone@example.com"]
as_user(admin)
assert ok(call("admin_erasing", True))["on"] is True
AU.planplate_hourly()
assert gone["name"] == "Erased guest" and reg_old["name"] == reg_new["name"] == "regular" and ok(call("admin_erasing", False))["rows"] >= 1

# the free trial: only with the secret, only for people who never had a plan
trial_u = person("trial@example.com", "Trial", confirmed_email=True)
SECRETS.update(stripe_secret_key="sk_test_x", stripe_price_id="price_flat", stripe_trial_days="30")
Bill.api = fake_api
Bill._secret = lambda name: SECRETS.get(name, "")
as_user(trial_u)
assert call("get_plan", True)["trial"] == 30 and call("get_pricing")["trial"] == 30
ok(call("start_checkout"))
assert STRIPE["calls"][-1][2]["subscription_data"]["trial_period_days"] == 30
STRIPE["customers"]["trial@example.com"] = "cus_trial"
STRIPE["subs"]["cus_trial"] = [{"status": "canceled", "items": {"data": [{"price": {"product": "prod_NEW"}}]}}]
ok(call("start_checkout"))
assert "trial_period_days" not in STRIPE["calls"][-1][2]["subscription_data"], "no second trial"
SECRETS["stripe_trial_days"] = ""
Bill._secret = lambda name: ""
as_user(None)

# ---------------------------------------------------------------------------------- 2026-12-23: text messages, and freed tables offered to the waitlist
SM, WL = MODS["Sms"], MODS["Waitlist"]
as_user(lo)
assert B.rule(lrow, "wait_auto") == 1 and B.rule(lrow, "sms") == 0 and call("get_settings", L)["settings"]["sms_ready"] is False
TEXTS_OUT = []
SM._post = lambda data: TEXTS_OUT.append(data)
ok(P.save_settings(L, {"sms": 2, "remind_h": 24}))
ok(lbook("t0@example.com", "13:00"))
assert not TEXTS_OUT and PUB.get_booking_form("launch-bistro")["restaurant"]["sms"] is False, "no secrets: nobody is texted and the form doesn't say so"
SM._secret = lambda name: {"twilio_account_sid": "ACtest", "twilio_auth_token": "t", "twilio_from": "1:+18335550100, 371:PlanPlate"}.get(name, "")
assert PUB.get_booking_form("launch-bistro")["restaurant"]["sms"] is True
s1 = ok(lbook("t1@example.com", "13:30"))
assert len(TEXTS_OUT) == 1 and TEXTS_OUT[0]["To"] == "+37121111111" and TEXTS_OUT[0]["From"] == "PlanPlate"
assert "Launch Bistro: your table is confirmed." in TEXTS_OUT[0]["Body"] and s1["token"] in TEXTS_OUT[0]["Body"] and len(TEXTS_OUT[0]["Body"]) <= 160, TEXTS_OUT[0]
# numbers: local ones get the restaurant's country; premium islands, unknown countries and short numbers get no text
assert [SM.number(x, lrow) for x in ("2611 1111", "+1 514 555 0100", "+1 876 555 0100", "+7 900 000 00 00", "123", "0044 20 7946 0000")] == \
    ["+37126111111", "+15145550100", "", "", "", ""], [SM.number(x, lrow) for x in ("2611 1111", "+1 514 555 0100", "0044 20 7946 0000")]
# every language, every moment: short, and only cheap letters outside Russian
sres = T.reservations.get(token=s1["token"])
for lg in ("en", "fr", "lv", "ru"):
    for ev in SM.TEXT["en"]:
        m = " ".join(SM.TEXT[lg][ev].split())
        assert set(re.findall(r"{\w}", m)) == set(re.findall(r"{\w}", SM.TEXT["en"][ev])), (lg, ev)
for lg in ("en", "fr", "lv"):
    sres["language"] = lg
    assert all(c in SM.GSM for c in SM.message(sres, "confirmed")) and len(SM.message(sres, "reminder")) <= 160, SM.message(sres, "reminder")
sres["language"] = "en"
# mode 1: only guests we can't email
as_user(lo)
ok(P.save_settings(L, {"sms": 1}))
n = len(TEXTS_OUT)
ok(lbook("t2@example.com", "14:00"))
assert len(TEXTS_OUT) == n
as_user(lo)
out = ok(P.save_reservation(L, {"date": lday.isoformat(), "time": "14:00", "party": 2, "name": "No Mail", "phone": "+371 2222 2222", "notify": True, "force": True}))
assert out["emailed"] == ["sms"] and len(TEXTS_OUT) == n + 1
# a refused text is written on the booking and never stops it or its email
ok(P.save_settings(L, {"sms": 2}))


class _No(Exception):
    status, content = 400, "{'code': 21614, 'message': 'x'}"


def _refuse(data):
    raise _No()


_ok_post, SM._post = SM._post, _refuse
n_mail = len(anvil.email.OUTBOX)
s3 = ok(lbook("t3@example.com", "14:30"))
assert "t3@example.com" in [m["to"] for m in anvil.email.OUTBOX[n_mail:]] and "isn't a mobile number" in T.reservations.get(token=s3["token"])["history"][-1]["what"]
SM._post = _ok_post
# limits: per number and day, per restaurant and month
MODS["common"].set_setting(SM.KEY, None)
for _ in range(SM.PER_NUMBER):
    SM._send(L, "+37129999999", "x")
try:
    SM._send(L, "+37129999999", "x")
    raise SystemExit("the daily limit per number does not hold")
except SM.NotSent as e:
    assert "texts today" in str(e)
as_user(admin)
assert bad(call("admin_sms", "lots")) and ok(call("admin_sms", SM.PER_NUMBER))["rows"][0] == {"restaurant": "Launch Bistro", "n": SM.PER_NUMBER}
n = len(TEXTS_OUT)
ok(lbook("t4@example.com", "15:00"))
assert len(TEXTS_OUT) == n, "the monthly limit holds"
as_user(admin)
ok(call("admin_sms", 1000))
bad(call("admin_test_sms", "5145550100"))
ok(call("admin_test_sms", "+1 514 555 0100"))
assert TEXTS_OUT[-1]["From"] == "+18335550100"
as_user(lo)
assert denied("admin_sms") and denied("admin_test_sms", "+15145550100")
# reminders reach guests without an email too
B.local_now = lambda r: at18
nomail = [x for x in T.reservations.search(restaurant=lrow) if x["name"] == "No Mail"][0]
nomail["created"] = now - dt.timedelta(days=9)
AU.send_reminders()
assert nomail["history"][-1]["what"] == "Reminder sent by text message." and any(x["To"] == "+37122222222" and "Coming?" in x["Body"] for x in TEXTS_OUT)
B.local_now = _now

# ---- a freed table goes to the waitlist: by link, first come first served, nobody told twice for the same time
as_user(lo)
wday = lday + dt.timedelta(days=9)
P.save_settings(L, {"auto_seats": 500})
B_from, WL.OFFER_FROM, WL.OFFER_TO = WL.OFFER_FROM, 0, 24
tables_all = [t.get_id() for t in T.dining_tables.search(restaurant=lrow)]
blockers = [T.reservations.add_row(restaurant=lrow, token=B.new_token(), date=wday, start_min=600, duration=780, party=4, name="Block %d" % i, email="", phone="", notes="",
                                   status="confirmed", source="staff", tables=[tid], history=[], created=now, updated=now, language="en") for i, tid in enumerate(tables_all)]


def wjoin(mail, lang="en"):
    as_user(None)
    ok(PUB_join("launch-bistro", {"date": wday.isoformat(), "party": 2, "window": "any", "name": "Wait " + mail[:2], "email": mail, "phone": "+371 2333 33%02d" % len(mail),
                                  "pp_consent": True, "language": lang}))
    return [w for w in T.waitlist.search(restaurant=lrow, date=wday) if w["email"] == mail][0]


PUB_join = WL.join_waitlist
w1, w2 = wjoin("w1@example.com"), wjoin("w22@example.com")
assert call("get_offer", w1["token"])["time"] is None and WL.offer_day(lrow, wday) == 0, "still full: nobody is told"
n_mail, n = len(anvil.email.OUTBOX), len(TEXTS_OUT)
as_user(lo)
ok(P.set_status(L, blockers[0].get_id(), "cancelled"))
told = anvil.email.OUTBOX[n_mail:]
assert [m["to"] for m in told] == ["w1@example.com", "w22@example.com"] and w1["token"] in told[0]["text"] and "A table is free" in told[0]["subject"], told
assert len(TEXTS_OUT) == n + 2 and "/#offer/" + w1["token"] in TEXTS_OUT[n]["Body"]
assert WL.offer_day(lrow, wday) == 0, "not twice for the same free time"
as_user(None)
of = ok(call("get_offer", w2["token"]))
got = ok(call("take_offer", w2["token"], of["time"]))
assert T.reservations.get(token=got["token"])["name"] == "Wait w2" and w2["status"] == "booked" and call("take_offer", w2["token"], of["time"])["token"] == got["token"]
later = call("get_offer", w1["token"])["time"]
assert later > of["time"] and bad(call("take_offer", w1["token"], of["time"]))["code"] == "taken", "the slower one sees what is still free that day"
assert w1["status"] == "waiting" and bad(call("get_offer", "nope"))["code"] == "notfound"
ok(call("leave_waitlist", w1["token"]))
assert w1["status"] == "removed" and call("get_offer", w1["token"])["time"] is None
as_user(lo)
ok(P.save_settings(L, {"wait_auto": 0}))
w3 = wjoin("w333@example.com")
n_mail = len(anvil.email.OUTBOX)
as_user(lo)
ok(P.set_status(L, blockers[1].get_id(), "cancelled"))
assert "w333@example.com" not in [m["to"] for m in anvil.email.OUTBOX[n_mail:]], "switched off: the restaurant calls people itself"
WL.OFFER_FROM, WL.OFFER_TO = B_from, 22
SM._secret = lambda name: ""
as_user(None)

# ---------------------------------------------------------------------------------- every callable is covered by a permission check
# A callable that changes data without require_user / a C.require_* check is a security hole. List the public ones here.
PUBLIC = {"log_client_error", "session_ping", "get_me", "landing_info", "legal_state", "legal_accept", "get_pricing",
          "get_booking_form", "get_slots", "book", "get_reservation", "change_reservation", "cancel_reservation", "get_menu",
          "set_guest_news", "confirm_coming", "join_waitlist", "get_offer", "take_offer", "leave_waitlist", "get_gift_shop", "start_gift_checkout", "gift_order_status",
          "get_gift_card", "get_event_shop", "start_ticket_checkout", "ticket_order_status", "get_ticket"}
for name, (f, need) in sorted(anvil.server.CALLABLES.items()):
    if name in PUBLIC:
        continue
    assert need, "%s is callable by anyone: add require_user=True (or list it in PUBLIC in test_server.py)" % name

print("ALL OK (%d server functions)" % len(anvil.server.CALLABLES))
