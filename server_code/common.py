"""Shared server helpers: time, permissions, input cleaning, rate limits, app settings.

Every other server module imports this as `from . import common as C`.
Rules every callable follows:
  - check who is calling (C.me() / C.require_user() / C.require_admin()) before touching data
  - return JSON-friendly values only (dicts, lists, str, numbers, bools, None); dates via C.iso()
  - expected problems return C.fail("Message the user can read"); the page shows it
"""
import datetime as dt
import hashlib
import hmac
import secrets
import typing
import re
import urllib.parse

import anvil.server
import anvil.users
from anvil.tables import app_tables


def now():
    return dt.datetime.now(dt.timezone.utc)


def iso(v):
    """date/datetime -> ISO string (datetimes in UTC), anything else unchanged."""
    if isinstance(v, dt.datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=dt.timezone.utc)
        return v.astimezone(dt.timezone.utc).isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    return v


def fail(message):
    return {"ok": False, "error": message}


def ok(**data):
    data["ok"] = True
    return data


def text(value, limit=200, multiline=False):
    """Clean user text: str, trimmed, length-capped; single-line unless multiline."""
    s = "" if value is None else str(value)
    s = s.replace("\r\n", "\n").strip()
    if not multiline:
        s = re.sub(r"\s+", " ", s)
    else:
        s = re.sub(r"\n{3,}", "\n\n", s)
    return s[:limit]


def signed_in():
    """The signed-in user, or None. An account switched off on the Admin page (Users -> Active) is signed out
    here, so an open tab or a remembered sign-in stops at its next call. The demo owner is a row nobody signs
    in to (enabled is off on purpose): DemoData acts as it while it builds the demo restaurant."""
    u = anvil.users.get_user()
    if u is not None and u["enabled"] is False and not u["is_demo"]:
        try:
            anvil.users.logout()
        except Exception as e:
            print("sign-out of a switched-off account failed:", e)
        return None
    return u


def me():
    return signed_in()


def require_user():
    u = signed_in()
    if u is None:
        raise anvil.server.PermissionDenied("Please sign in first.")
    return u


def is_admin(user):
    return bool(user is not None and user["is_admin"])


def require_admin():
    u = require_user()
    if not is_admin(u):
        raise anvil.server.PermissionDenied("Only admins can do that.")
    return u


def name_of(user):
    if user is None:
        return "Someone"
    return user["display_name"] or (user["email"] or "Someone").split("@")[0].capitalize()


def row_by_id(table, row_id):
    """get_by_id that returns None for a missing or malformed id (ids come from the browser)."""
    if not isinstance(row_id, str) or not row_id:
        return None
    try:
        return table.get_by_id(row_id)
    except Exception:
        return None


def rate_limited(key, limit, seconds):
    """True if this browser session already did `key` `limit` times in the last `seconds`."""
    stamp = now()
    store = "rate_" + key
    recent = [t for t in (anvil.server.session.get(store) or [])
              if (stamp - dt.datetime.fromisoformat(t)).total_seconds() < seconds]
    if len(recent) >= limit:
        return True
    typing.cast(dict, anvil.server.session)[store] = recent + [stamp.isoformat()]
    return False


def get_setting(key, default=None):
    row = app_tables.app_settings.get(key=key)
    return default if row is None else row["value"]


def set_setting(key, value):
    row = app_tables.app_settings.get(key=key)
    if row is None:
        app_tables.app_settings.add_row(key=key, value=value)
    else:
        row["value"] = value


# ---------------------------------------------------------------- team invitations (Portal.invite_member)
def invite_sig(member_id):
    """The signature in an invitation link: only the server can make one for a given team row, so holding the
    link proves the invitation email was received. The key is made once and kept in app_settings."""
    key = get_setting("invite_key")
    if not key:
        key = secrets.token_hex(32)
        set_setting("invite_key", key)
    return hmac.new(str(key).encode("utf-8"), str(member_id).encode("utf-8"), hashlib.sha256).hexdigest()[:40]


def invite_link(member):
    """The address in the invitation email: #join/<team row id>/<signature> (client_code/Pages/Join)."""
    mid = member.get_id()
    try:
        origin = anvil.server.get_app_origin() or ""
    except Exception:
        origin = ""
    return "%s/#join/%s/%s" % (origin, urllib.parse.quote(mid, safe=""), invite_sig(mid))
