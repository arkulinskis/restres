"""Feedback the app collected itself before Prepsto: admins read the rows in Admin -> Feedback.

New feedback goes to Prepsto ("Submit feedback" in the footer), the app's only feedback channel, so nothing here
takes messages from visitors any more (the open `submit_feedback` callable was removed 2026-12-11)."""
import anvil.server
from anvil.tables import app_tables
import anvil.tables as tables

from . import common as C

KINDS = {"bug": "Bug", "idea": "Idea", "question": "Question", "other": "Other"}
STATUSES = ["new", "read", "done"]


def _row(r):
    return {"id": r.get_id(), "kind": r["kind"], "kind_label": KINDS.get(r["kind"], "Other"), "message": r["message"],
            "name": r["name"], "email": r["email"], "status": r["status"], "note": r["note"] or "",
            "context": r["context"] or {}, "created": C.iso(r["created"]), "signed_in": r["user"] is not None}


@anvil.server.callable(require_user=True)
def list_feedback(status=None):
    C.require_admin()
    rows = app_tables.feedback.search(tables.order_by("created", ascending=False))
    counts = {s: 0 for s in STATUSES}
    for r in rows:
        counts[r["status"] if r["status"] in counts else "new"] += 1
    items = [_row(r) for r in rows if not status or r["status"] == status]
    return {"items": items, "counts": counts}


@anvil.server.callable(require_user=True)
def set_feedback_status(feedback_id, status, note=None):
    C.require_admin()
    row = C.row_by_id(app_tables.feedback, feedback_id)
    if row is None:
        return C.fail("That message no longer exists.")
    if status not in STATUSES:
        return C.fail("Unknown status.")
    row["status"] = status
    if note is not None:
        row["note"] = C.text(note, 2000, multiline=True)
    return C.ok(item=_row(row))


@anvil.server.callable(require_user=True)
def delete_feedback(feedback_id):
    C.require_admin()
    row = C.row_by_id(app_tables.feedback, feedback_id)
    if row is not None:
        row.delete()
    return C.ok()


def new_count():
    return len(app_tables.feedback.search(status="new"))
