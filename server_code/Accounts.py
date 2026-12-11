"""Who is signed in, their profile, and who is an admin.

The emails in the App Secret `admin_emails` become admins the first time they sign in with a proven
address (Google sign-in or a confirmed email): see AdminAccess.py. The address is never in the code.
"""
import hmac

import anvil.server
import anvil.users
from anvil.tables import app_tables

from . import common as C
from . import AdminAccess

ADMIN_EMAILS = AdminAccess.ADMIN_EMAILS  # from the App Secret `admin_emails`


def me_dict(user):
    if user is None:
        return None
    return {"id": user.get_id(), "email": user["email"], "name": C.name_of(user),
            "is_admin": C.is_admin(user), "joined": C.iso(user["signed_up"])}


def current_me():
    """The signed-in user as a dict (or None), refreshing admin + last_seen. Portal.get_me adds the approvals."""
    user = C.signed_in()  # None too for an account switched off on the Admin page
    if user is None:
        return None
    changes: dict = {}
    if AdminAccess.may_promote(user) and not user["is_admin"]:
        changes["is_admin"] = True
    seen = user["last_seen"]
    if seen is None or (C.now() - seen).total_seconds() > 3600:
        changes["last_seen"] = C.now()
    if changes:
        user.update(**changes)
    return me_dict(user)


@anvil.server.callable(require_user=True)
def update_profile(name):
    user = C.require_user()
    name = C.text(name, 60)
    if len(name) < 2:
        return C.fail("Please use at least 2 characters for your name.")
    user["display_name"] = name
    return C.ok(me=me_dict(user))


@anvil.server.callable(require_user=True)
def claim_invite(member_id, sig):
    """The link in a team invitation email (#join/<team row>/<signature>): give the signed-in account the access
    that was offered. Only the invited inbox has the link, so it works for any account, whatever its address; the
    team list then shows the address of the account that joined."""
    user = C.require_user()
    if C.rate_limited("claim_invite", 20, 600):
        return C.fail("Too many tries. Wait a few minutes and open the link again.")
    member_id, sig = str(member_id or ""), str(sig or "")
    if not member_id or not hmac.compare_digest(C.invite_sig(member_id).encode("utf-8"), sig.encode("utf-8")):
        return C.fail("This invitation link is not complete. Open the link in the invitation email again.")
    m = C.row_by_id(app_tables.members, member_id)
    r = m["restaurant"] if m is not None else None
    if r is None:
        return C.fail("This invitation was withdrawn. Ask the restaurant to invite you again.")
    from . import Portal
    if m["user"] == user or Portal._role(r, user):  # used before, the owner, or someone who joined another way
        return C.ok(id=r.get_id(), name=r["name"], already=True)
    if m["user"] is not None:
        return C.fail("This invitation was already used by another account. Ask the restaurant to invite you again.")
    m.update(user=user, email=(user["email"] or "").strip().lower() or m["email"])
    return C.ok(id=r.get_id(), name=r["name"], role=m["role"] if m["role"] in Portal.ROLES else "staff")
