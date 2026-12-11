from anvil import *
import anvil.server
from anvil.js import window

from ._anvil_designer import ManageTemplate
from ... import i18n, legal, pp, state

T = i18n.T
LIVE = ("pending", "confirmed")  # still to come: can be changed, cancelled, put in a calendar
BADGE = {"pending": "badge-warn", "confirmed": "badge-good", "declined": "badge-bad", "cancelled": "badge", "seated": "badge-brand",
         "done": "badge", "no_show": "badge-bad"}


class Manage(ManageTemplate):
    """#r/<token>: a guest's own reservation. No account: the token in the link is the key. See it, change the date,
    time, party or details, cancel it, or add it to a calendar."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        state.heading(self.name_label, 1)  # the restaurant's name is the main heading
        self.token = args[0] if args else ""
        self.D = anvil.server.call("get_reservation", self.token)
        self.mode = "view"
        r = self.D.get("reservation") or {}
        i18n.set_lang(r.get("language") or "en")
        self.langs_panel.add_event_handler("x-chip", self._lang)
        self._draw()

    def _draw(self):
        D, ok = self.D, bool(self.D.get("ok"))
        R, r = D.get("restaurant") or {}, D.get("reservation") or {}
        langs = R.get("languages") or []
        self.langs_panel.visible = ok and len(langs) > 1
        self.langs_panel.items = [{"label": l.upper(), "value": l, "on": l == i18n.lang(), "title": i18n.NAMES.get(l, l),
                                   "aria": i18n.NAMES.get(l, l)} for l in langs]
        self.masthead.visible = ok
        self.name_label.text = R.get("name") or ""
        self.addr_label.text = R.get("address") or ""
        self.problem_card.visible = not ok
        if not ok:
            self.problem_title.text, self.problem_text.text = T("badLink"), D.get("error") or ""
        self.view_part.visible = ok and self.mode == "view"
        self.change_part.visible = ok and self.mode == "change"
        self.tel_link.visible = ok and bool(R.get("phone"))
        self.tel_label.text = R.get("phone") or ""
        state.set_attr(self.tel_link, "href", "tel:" + (R.get("phone") or ""))
        self.mail_link.visible = ok and bool(R.get("email"))
        self.mail_label.text = R.get("email") or ""
        state.set_attr(self.mail_link, "href", "mailto:" + (R.get("email") or ""))
        if not ok:
            return
        window.document.title = T("yourRes") + " · " + R.get("name", "")
        st = r["status"]
        live = st in LIVE
        self.status_card.classes["gone"] = st in ("cancelled", "declined", "no_show")
        self.status_badge.text = T("bd_" + st)
        self.status_badge.role = ["badge", BADGE.get(st, "badge")]
        self.your_label.text, self.lead_label.text = T("yourRes"), T("st_" + st)
        self.f_date.text, self.f_time.text, self.f_party.text = pp.fmt_date(r["date"], "short"), r["time"], str(r["party"])
        self.f_date_l.text, self.f_time_l.text, self.f_party_l.text = T("date"), T("time"), T("guests")
        self.who_label.text = r["name"] + ("  ·  “%s”" % r["notes"] if r.get("notes") else "")
        self.special_label.visible = bool(D.get("special")) and live
        self.special_label.text = pp.special_text(D.get("special"), T)
        # the no-show shield: "Yes, we're coming" (from 48 h before, or once the restaurant sent a reminder)
        coming = bool(r.get("coming")) and st == "confirmed"
        self.coming_box.visible = coming or bool(D.get("can_confirm"))
        self.coming_q.visible = self.coming_button.visible = not coming
        self.coming_q.text, self.coming_button.text = T("comingQ"), T("coming")
        self.coming_done.visible = coming
        self.coming_done.text = "✓ " + T("comingDone")
        self.change_button.visible = bool(D.get("can_change"))
        self.change_button.text = T("changeRes")
        self.ics_button.visible = live
        self.ics_button.text = T("calendar")
        asked = bool(r.get("cancel_request")) and live
        request = D.get("cancel_mode") == "request"
        self.cancel_button.visible = bool(D.get("can_cancel")) and not asked
        self.cancel_button.text = T("cxReqBtn") if request else T("cancelRes")
        h = R.get("cancel_notice_h") or 0
        note = T("cxAsked") if asked else (T("cxLate", h=h) if D.get("late") and h else (T("notice", h=h) if h else ""))
        self.cancel_note.visible = live and bool(note)
        self.cancel_note.text = note
        self.cancel_note.role = ["badge", "badge-warn"] if asked else ["muted", "small"]
        self.again_link.visible = not live and st != "seated"  # at the table right now: no "Book another table"
        self.again_label.text = T("bookAgain")
        state.set_attr(self.again_link, "href", pp.book_url(R.get("slug") or ""))
        self.nochange_label.visible = live and not D.get("can_change") and bool(R.get("phone"))
        self.nochange_label.text = T("noChange")
        ppt = self._pp()
        self.news_row.visible = bool((D.get("guest") or {}).get("email"))  # a phone booking: nobody to email
        self.news_box.text = ppt.get("manage") or ""
        self.news_box.checked = bool(D.get("news"))
        self.pp_policy_link.text = ppt.get("policy") or ""
        if self.mode == "change":
            g = D.get("guest") or {}
            self.details_h.text = T("details")
            self.name_cap.text, self.email_cap.text, self.phone_cap.text, self.notes_cap.text = T("name"), T("email"), T("phone"), T("notes")
            self.back_button.text, self.save_button.text = T("back"), T("saveChanges")
            if not self.name_box.text:
                self.name_box.text, self.email_box.text = r["name"], g.get("email") or ""
                self.phone_box.text, self.notes_box.text = g.get("phone") or "", r.get("notes") or ""

    def _lang(self, value, **event_args):
        i18n.set_lang(value)
        if self.mode == "change":
            self.picker.redraw()
        self._draw()

    @handle("coming_button", "click")
    def coming_button_click(self, **event_args):
        """The guest confirms they're coming: the restaurant's host stand shows it next to the booking."""
        self.coming_button.enabled = False
        try:
            r = anvil.server.call("confirm_coming", self.token)
        finally:
            self.coming_button.enabled = True
        if r and r.get("ok"):
            self.D = r
            self._draw()
            state.toast(T("comingDone"), "ok")
        else:
            state.toast((r or {}).get("error") or "Something went wrong.", "error")

    @handle("change_button", "click")
    def change_button_click(self, **event_args):
        r, R = self.D["reservation"], self.D["restaurant"]
        self.mode = "change"
        self.name_box.text = ""
        self.picker.setup(R["slug"], self.D["days"], None, R.get("max_party"), r["party"], r["date"], r["time"], self.token,
                          known_special=(self.D.get("special") or {}).get("id"), keep=True)
        self._draw()

    @handle("back_button", "click")
    def back_button_click(self, **event_args):
        self.mode = "view"
        self._draw()

    @handle("save_button", "click")
    def save_button_click(self, **event_args):
        p = self.picker
        if not p.time:
            self.error_label.visible, self.error_label.text = True, T("pickDate")
            return
        if not p.special_ok:
            self.error_label.visible, self.error_label.text = True, T("spNeed")
            p.sp_ok_box.focus()
            return
        data = {"date": p.date, "time": p.time, "party": p.party, "name": self.name_box.text or "", "email": self.email_box.text or "",
                "phone": self.phone_box.text or "", "notes": self.notes_box.text or "", "special_ok": bool(p.special and p.special_ok)}
        self.save_button.enabled = False  # one tap, one change (and one email)
        try:
            r = anvil.server.call("change_reservation", self.token, data)
        finally:
            self.save_button.enabled = True
        if r and r.get("ok"):
            self.D, self.mode = r, "view"
            self.error_label.visible = False
            state.toast(T("saved"), "ok")
            self._draw()
            window.scrollTo(0, 0)
        else:
            err = i18n.err(r)
            self.error_label.visible, self.error_label.text = True, T("spNeed") if err == "special_menu" else err
            if err == "special_menu":  # a special menu was added meanwhile: show it with its tick
                R = self.D["restaurant"]
                p.setup(R["slug"], self.D["days"], None, R.get("max_party"), p.party, p.date, p.time, self.token,
                        known_special=(self.D.get("special") or {}).get("id"))

    @handle("cancel_button", "click")
    def cancel_button_click(self, **event_args):
        request = self.D.get("cancel_mode") == "request"
        h = (self.D.get("restaurant") or {}).get("cancel_notice_h") or 0
        text = T("cxReqText") if request else T("cancelText")
        if self.D.get("late") and h:
            text += " " + T("cxLate", h=h)
        if not confirm(text, title=T("cxReqQ") if request else T("cancelQ"),
                       buttons=[(T("keep"), False), (T("cxSend") if request else T("yesCancel"), True)]):
            return
        r = anvil.server.call("cancel_reservation", self.token)
        if r and r.get("ok"):
            self.D = r
            state.toast(T("cxSent") if request else T("cancelled"), "ok")
            self._draw()
        else:
            state.toast(i18n.err(r, "Could not cancel."), "error")

    def _pp(self):
        """PlanPlate's own texts (GuestNews.TEXT on the server) in the page's language."""
        texts: dict = self.D.get("pp") or {}
        return texts.get(i18n.lang()) or texts.get("en") or {}

    @handle("news_box", "change")
    def news_box_change(self, **event_args):
        """Start or stop PlanPlate's news emails (the optional tick from the booking form)."""
        on = bool(self.news_box.checked)
        r = anvil.server.call("set_guest_news", self.token, on, i18n.lang())
        if r and r.get("ok"):
            self.D["news"] = r["on"]
            state.toast(self._pp().get("saved") or "Saved", "ok")
        else:
            self.news_box.checked = not on
            state.toast((r or {}).get("error") or "Something went wrong.", "error")

    @handle("pp_policy_link", "click")
    def pp_policy_link_click(self, **event_args):
        legal.open("privacy")

    @handle("ics_button", "click")
    def ics_button_click(self, **event_args):
        pp.ics(self.D["reservation"], self.D["restaurant"], window.location.href)
