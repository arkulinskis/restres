from anvil import *
import anvil.server
from anvil.js import window

from ._anvil_designer import SettingsTemplate
from ... import pp, router, state

TEXT = ["name", "description", "address", "phone", "email", "website", "form_note", "notify_email", "msg_confirmed", "msg_pending", "msg_declined"]
RULES = [("duration_min", "Table time", "How long each booking holds its table. You can change it per booking.", "min"),
         ("dur_small", "Table time for 1 or 2", "Couples often need less time: a shorter time frees tables for a second sitting. 0 = the table time above.", "min"),
         ("dur_large", "Table time for 6 or more", "Big tables stay longer. 0 = the table time above.", "min"),
         ("slot_min", "Time slots", "Spacing of the times guests can pick.", "min"),
         ("last_booking_min", "Last booking", "How long before closing the last table can be booked.", "min"),
         ("lead_min", "Minimum notice", "How far ahead a guest must book.", "min"),
         ("window_days", "Booking window", "How many days ahead guests can book.", "days"),
         ("max_party", "Largest party online", "Bigger groups are asked to contact you.", "guests"),
         ("pace_guests", "Guests per time slot", "Keeps the kitchen from getting everyone at once: when this many guests already arrive at a time, "
          "the form offers other times. Your team can still add more. 0 = no limit.", "guests")]
REMIND = [("remind_h", "Remind guests", "How long before the visit confirmed guests get one reminder, with a button to say they're coming and a "
           "link to cancel. 24 is a good start; 0 = no reminder. Sent between 9:00 and 20:00.", "hours")]
KEEP = [("keep_months", "Erase guests' details after", "A guest who hasn't come back for this long loses their name, contact details and notes; the booking "
         "stays as a number. The standard privacy notice promises 12 months at most.", "months")]
APPROVAL = [("auto_seats", "Auto-confirm until", "Once this many seats are taken at the same time, new bookings wait for your approval. "
             "You usually have {usual} seats bookable at once ({tables} tables; tables you always join count as one). "
             "{usual} confirms everything that fits; 0 sends every booking to you. On special days with a different room it scales with that room.",
             "seats taken"),
            ("max_auto_party", "Large parties", "Parties bigger than this always wait for approval.", "guests")]
CANCEL = [("cancel_notice_h", "Cancellation notice", "What you ask guests for: shown on the booking form, the guest page and in the "
           "emails. Cancelling later still works but is marked late. 0 = no notice asked.", "hours"),
          ("cancel_review_h", "Staff process late cancellations", "Inside this many hours before the visit, a guest's cancellation waits "
           "for a waiter to process it. 0 = guests can always cancel by themselves.", "hours"),
          ("cancel_review_party", "Staff process large groups", "Cancellations for this many guests or more always wait for a waiter, "
           "however early. 0 = off.", "guests")]
WAIT_MS = 800


class Settings(SettingsTemplate):
    """#settings/<rid>: the restaurant's details, booking rules, approvals, the booking form's texts, emails, languages,
    the team (owner and managers) and deleting it (owner only). Sharing and QR codes are on #share.
    No Save button: every change goes into a draft (Portal.save_settings_draft) and guests see it after "Publish
    changes" in the restaurant menu (RestaurantNav)."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        state.set_control_attr(self.over_drop, "aria-label", "When the limit is reached")
        state.set_control_attr(self.invite_email, "aria-label", "Colleague's email")
        state.set_control_attr(self.invite_role, "aria-label", "Their role")
        self.rid = args[0]
        self.D = anvil.server.call("get_settings", self.rid)
        self.team_panel.add_event_handler("x-role", self._role)
        self.team_panel.add_event_handler("x-remove", self._remove)
        self.timer = None
        for p in (self.rules_panel, self.approval_panel, self.cancel_panel, self.remind_panel, self.keep_panel):
            p.add_event_handler("x-rule-change", self._changed)
        for k in TEXT:
            self._box(k).add_event_handler("lost_focus", self._changed)
        for box in (self.slug_box, self.legacy_box, self.privacy_box, self.note_en_box, self.note_fr_box, self.note_lv_box, self.note_ru_box):
            box.add_event_handler("lost_focus", self._changed)
        for box in (self.accepting_box, self.over_drop, self.review_notes_box, self.review_no_shows_box, self.emails_box, self.alert_all_box,
                    self.sms_drop, self.wait_auto_box,
                    self.language_drop, self.lang_en, self.lang_fr, self.lang_lv, self.lang_ru):
            box.add_event_handler("change", self._changed)
        self.dom_nodes["tz"].addEventListener("change", lambda e: self._changed())
        self.rnav.add_event_handler("x-published", self._reload)
        self.rnav.add_event_handler("x-discarded", self._reload)
        self.rnav.add_event_handler("x-flush", self._flush)  # "Publish changes" is about to run: save what's still waiting
        self.rnav.add_event_handler("x-drop", self._drop)    # "Discard": what's still waiting is thrown away too
        self._fill()
        self._base = self._values()  # what the page showed when it was read: only what differs from it is sent
        self._msg, self._saving = (self.save_msg.text, self.save_msg.role), False  # a flag: the shown text may be translated

    def _box(self, key):
        return getattr(self, key + "_box") if key not in ("notify_email",) else self.notify_box

    def _fill(self):
        D, s = self.D, self.D["settings"]
        self.rnav.show(D["nav"])
        for k in TEXT:
            box = self._box({"form_note": "form_note", "notify_email": "notify_email"}.get(k, k))
            box.text = s.get(k) or ""
        self.slug_box.text = s["slug"]
        self.legacy_box.text = s.get("legacy_id") or ""
        self.old_sec.visible = self.old_link.visible = state.is_admin()  # only PlanPlate's admins set the old ID (the server refuses others)
        self.slug_hint.text = pp.book_url(s["slug"])
        self.dom_nodes["tz"].innerHTML = pp.tz_field_html("timezone", s["timezone"], "st_timezone")
        self.accepting_box.checked = s["accepting"]
        self.rules_panel.items = [{"key": k, "title": t, "desc": d, "unit": u, "value": s[k]} for k, t, d, u in RULES]
        fmt = {"usual": s.get("usual_seats") or 0, "tables": s.get("tables") or 0}
        self.approval_panel.items = [{"key": k, "title": t, "desc": d.format(**fmt), "unit": u, "value": s[k]} for k, t, d, u in APPROVAL]
        self.cancel_panel.items = [{"key": k, "title": t, "desc": d, "unit": u, "value": s.get(k)} for k, t, d, u in CANCEL]
        self.remind_panel.items = [{"key": k, "title": t, "desc": d, "unit": u, "value": s.get(k)} for k, t, d, u in REMIND]
        # only while PlanPlate really erases (Admin -> Email & storage): a setting that did nothing would be a false promise
        self.keep_panel.items = [{"key": k, "title": t, "desc": d, "unit": u, "value": s.get(k)} for k, t, d, u in KEEP] if s.get("erasing") else []
        self.alert_all_box.checked = bool(s.get("alert_all"))
        self.wait_auto_box.checked = bool(s.get("wait_auto"))
        self.sms_field.visible = bool(s.get("sms_ready"))
        self.sms_drop.selected_value = str(s.get("sms") or 0)
        self.over_drop.selected_value = s["over_capacity"]
        self.review_notes_box.checked = bool(s.get("review_notes"))
        self.review_no_shows_box.checked = bool(s.get("review_no_shows"))
        self.privacy_box.text = s.get("privacy_text") or ""
        self.privacy_box.placeholder = s["default_privacy"]
        self.emails_box.checked = s["emails_on"]
        self.notify_box.placeholder = s["owner_email"]
        self.notify_hint.text = "Requests to approve, cancellation requests and the alerts above go here. Leave empty to use the owner's address (%s)." % s["owner_email"]
        self.language_drop.selected_value = s["language"]
        for l in ("en", "fr", "lv", "ru"):
            getattr(self, "lang_" + l).checked = l in s["languages"]
        notes = s.get("form_notes") or {}
        for l in ("en", "fr", "lv", "ru"):
            getattr(self, "note_%s_box" % l).text = notes.get(l) or ""
            getattr(self, "note_%s_field" % l).visible = l != s["language"]
        owner = D.get("role") == "owner"
        team_edit = pp.can(D.get("role"), "manager")
        self.team_lead.text = ("Give each person their own sign-in. Managers can change every setting and the team. Staff (waiters, "
                               "hosts) run the room: Today, reservations, walk-ins, seating and the guest book, but no settings.")
        self.team_panel.items = [dict(m, _owner_view=team_edit) for m in D.get("team") or []]
        self.invite_row.visible = self.invite_hint.visible = team_edit
        self.danger.visible = self.toc_danger.visible = owner
        self.delete_button.text = "Delete " + s["name"]

    def toc_click(self, event):
        window.PP.scrollToId(event.currentTarget.getAttribute("data-to"))

    # ---------------------------------------------------------------- autosave into the draft
    def _changed(self, **event_args):
        if self.timer is not None:
            window.clearTimeout(self.timer)
        if not self._saving:
            self._msg, self._saving = (self.save_msg.text, self.save_msg.role), True
        self.save_msg.text = "Saving…"
        self.timer = window.setTimeout(self._save, WAIT_MS)

    def _flush(self, **event_args):
        """Save now whatever changed (RestaurantNav raises x-flush before it publishes). A change the server refuses
        holds the publish back (rnav.blocked), so "Published" is never said about a page with an error on it."""
        if self.timer is not None:
            window.clearTimeout(self.timer)
        if self._save() is False:
            self.rnav.blocked = True

    def _drop(self, **event_args):
        if self.timer is not None:
            window.clearTimeout(self.timer)
            self.timer = None

    def _values(self):
        v = {k: self._box(k).text or "" for k in TEXT}
        v.update(slug=self.slug_box.text or "", legacy_id=(self.legacy_box.text or "").strip(), accepting=self.accepting_box.checked, over_capacity=self.over_drop.selected_value,
                 review_notes=bool(self.review_notes_box.checked), review_no_shows=bool(self.review_no_shows_box.checked),
                 privacy_text=self.privacy_box.text or "", emails_on=self.emails_box.checked, alert_all=bool(self.alert_all_box.checked),
                 wait_auto=bool(self.wait_auto_box.checked), sms=int(self.sms_drop.selected_value or 0), language=self.language_drop.selected_value,
                 languages=[l for l in ("en", "fr", "lv", "ru") if getattr(self, "lang_" + l).checked],
                 form_notes={l: getattr(self, "note_%s_box" % l).text or "" for l in ("en", "fr", "lv", "ru")
                             if l != self.language_drop.selected_value})
        node = self.dom_nodes["tz"].querySelector("input[type=hidden]")
        v["timezone"] = getattr(node, "value", None) or self.D["settings"]["timezone"]
        for row in list(self.rules_panel.items) + list(self.approval_panel.items) + list(self.cancel_panel.items) + \
                list(self.remind_panel.items) + list(self.keep_panel.items):
            v[row["key"]] = row["value"]
        return v

    def _save(self):
        """Send what changed on the page since it was read or last saved (never the whole page: a tab left open would
        put its old values back over newer ones). False when it could not be saved."""
        self.timer = None
        now = self._values()
        changed = {k: v for k, v in now.items() if v != self._base.get(k)}
        if not changed:  # a field was only clicked in and left
            if self._saving:
                self.save_msg.text, self.save_msg.role = self._msg
                self._saving = False
            return True
        r = state.call_quiet("save_settings_draft", self.rid, changed)
        self._saving = False
        if not r:
            self.save_msg.text, self.save_msg.role = "Not saved: you seem to be offline. Change something again to retry.", "msg-error"
            return False
        if r.get("ok") is False:
            self.save_msg.text, self.save_msg.role = "Not saved: %s" % (r.get("error") or "check this page."), "msg-error"
            return False
        self._base = now
        self.D["settings"] = r["settings"]
        self.save_msg.role = None
        if r.get("live"):
            self.save_msg.text = "Saved. Guests see it now."
        else:
            draft = bool(((r.get("nav") or {}).get("restaurant") or {}).get("draft"))
            self.save_msg.text = ("Saved as a draft. Press Publish changes at the top when you're ready." if draft
                                  else "Saved. It is back to what guests see now: nothing to publish.")
            self.rnav.set_draft(draft)
        return True

    def _reload(self, **event_args):
        self.D = anvil.server.call("get_settings", self.rid)
        self._fill()
        self._base = self._values()
        self.save_msg.role = None
        self.save_msg.text = "Changes save by themselves. Guests see them after you press Publish changes at the top."

    # ---------------------------------------------------------------- team
    def _team(self, r, msg):
        if r:
            self._flush()  # _fill redraws every field from the last save: save what was typed since, or it would be lost
            self.D["team"] = r["team"]
            self._fill()
            state.toast(msg, "ok")

    @handle("invite_button", "click")
    def invite_button_click(self, **event_args):
        r = state.call("invite_member", self.rid, self.invite_email.text or "", self.invite_role.selected_value)
        if r:
            self.invite_email.text = ""
        self._team(r, "Invitation sent")

    def _role(self, member, role, **event_args):
        self._team(state.call("set_member_role", self.rid, member["id"], role), "Role changed")

    def _remove(self, member, **event_args):
        if confirm("They lose access to this restaurant straight away.", title="Remove %s?" % (member.get("name") or member["email"]),
                   buttons=[("Keep them", False), ("Remove", True)]):
            self._team(state.call("remove_member", self.rid, member["id"]), "Removed")

    # ---------------------------------------------------------------- delete
    @handle("delete_button", "click")
    def delete_button_click(self, **event_args):
        name = self.D["settings"]["name"]
        box = TextBox(placeholder=name)
        if not alert(box, title="Type “%s” to delete it" % name, buttons=[("Cancel", False), ("Delete for good", True)], role="app-dialog"):
            return
        r = state.call("delete_restaurant", self.rid, box.text or "")
        if r:
            state.toast("%s was deleted." % name, "ok")
            router.go("dashboard")
