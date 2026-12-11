"""Admin page callables: overview, users (make admin, disable), demo data. Admins only.
Feedback admin calls live in Feedback.py."""
import anvil.server
from anvil.tables import app_tables
import anvil.tables as tables

from . import common as C
from . import DemoData, Feedback


@anvil.server.callable(require_user=True)
def admin_overview():
    C.require_admin()
    return {"users": len([u for u in app_tables.users.search() if not u["is_demo"]]),
            "admins": len(app_tables.users.search(is_admin=True)),
            "feedback_new": Feedback.new_count(),
            "restaurants": len(app_tables.restaurants.search()),
            "demo": {"state": DemoData.state(), "counts": DemoData.counts()}}


def _user(u):
    return {"id": u.get_id(), "email": u["email"], "name": C.name_of(u), "is_admin": C.is_admin(u),
            "enabled": u["enabled"] is not False, "joined": C.iso(u["signed_up"]), "last_seen": C.iso(u["last_seen"]),
            "plan_free": bool(u["plan_free"])}


@anvil.server.callable(require_user=True)
def list_users(query=None):
    C.require_admin()
    query = C.text(query, 80).lower()
    rows = [u for u in app_tables.users.search(tables.order_by("signed_up", ascending=False)) if not u["is_demo"]]
    if query:
        rows = [u for u in rows if query in (u["email"] or "").lower() or query in (u["display_name"] or "").lower()]
    return {"users": [_user(u) for u in rows[:200]], "total": len(rows)}


@anvil.server.callable(require_user=True)
def set_admin(user_id, flag):
    me = C.require_admin()
    u = C.row_by_id(app_tables.users, user_id)
    if u is None:
        return C.fail("That account no longer exists.")
    if u == me and not flag:
        return C.fail("You can't remove your own admin rights.")
    u["is_admin"] = bool(flag)
    return C.ok(user=_user(u))


@anvil.server.callable(require_user=True)
def set_free_plan(user_id, flag):
    """A free plan: this person has everything without a Stripe subscription (family, friends, partners)."""
    C.require_admin()
    u = C.row_by_id(app_tables.users, user_id)
    if u is None:
        return C.fail("That account no longer exists.")
    u["plan_free"] = bool(flag)
    return C.ok(user=_user(u))


@anvil.server.callable(require_user=True)
def set_enabled(user_id, flag):
    me = C.require_admin()
    u = C.row_by_id(app_tables.users, user_id)
    if u is None:
        return C.fail("That account no longer exists.")
    if u == me:
        return C.fail("You can't disable your own account.")
    u["enabled"] = bool(flag)
    return C.ok(user=_user(u))


@anvil.server.callable(require_user=True)
def admin_test_email(to):
    """Send one test email through Anvil's email service (Admin -> Photos & email), the same way booking emails go."""
    C.require_admin()
    to = str(to or "").strip()
    if "@" not in to or len(to) > 200:
        raise ValueError("That isn't an email address.")
    from . import Notify
    html = Notify._page("PlanPlate test email", ["This is a test from PlanPlate's Admin page.",
                                                 "Booking confirmations, changes, staff alerts and invites go out the same way."])
    Notify._send(to, "PlanPlate test email", "This is a test from PlanPlate's Admin page.", html)
    return True


@anvil.server.callable(require_user=True)
def admin_email_from(address=None):
    """Admin -> Email -> Send from: read (address None) or set the address booking emails come from ("" = Anvil's own)."""
    C.require_admin()
    if address is not None:
        address = str(address or "").strip().lower()
        if address and ("@" not in address or " " in address or len(address) > 120):
            return {"ok": False, "error": "That isn't an email address."}
        C.set_setting("email_from", address)
    return {"ok": True, "from": str(C.get_setting("email_from") or "")}


@anvil.server.callable(require_user=True)
def demo_load():
    C.require_admin()
    try:
        DemoData.load()
    except Exception as e:  # say why on the Admin page, and leave no half-built demo behind
        print("demo_load failed:", repr(e))
        DemoData.remove(remember=False)
        C.set_setting("demo", "failed")
        return C.fail("The demo could not be built (%s: %s). Nothing of it was kept." % (type(e).__name__, e))
    return C.ok(demo={"state": DemoData.state(), "counts": DemoData.counts()})


@anvil.server.callable(require_user=True)
def demo_remove():
    C.require_admin()
    DemoData.remove()
    return C.ok(demo={"state": DemoData.state(), "counts": DemoData.counts()})
