import datetime

from anvil import *
import anvil.server
from anvil.js import window

from ._anvil_designer import SlotPickerTemplate
from ... import i18n, pp, state

T = i18n.T


class SlotPicker(SlotPickerTemplate):
    """Guests, date and time for a booking (see the help text in form_template.html)."""

    def __init__(self, **properties):
        self.slug, self.token, self.days, self.today, self.max_party = "", None, [], None, 8
        self.party, self.date, self.time, self.review = 2, None, None, False
        self.kept = None  # the guest's own (date, time, party) on their reservation page: see setup(keep=True)
        self.has_waitlist = False  # the booking form sets it when the restaurant has the waitlist (Waitlist.available)
        self.special = None  # the special menu at the chosen time (Booking.special_view), or None
        self.special_ok = True  # no special menu, or the guest ticked "I understand"
        self.known_special = None  # the guest's own booking already agreed to this special menu (its id)
        self.open: dict = {}
        self.sp_days: set = set()  # dates with a special menu (a dot on the calendar)
        self.month = ""
        self.slots: dict = {}
        self.error = ""
        self.init_components(**properties)
        state.live(self.sr_status)  # screen readers hear "12 free times on Friday 6 November" after each choice
        state.live(self.times_msg)
        self.party_panel.add_event_handler("x-chip", self._party)
        self.times_panel.add_event_handler("x-chip", self._time)
        self.days_panel.add_event_handler("x-day", self._day)
        self.alt_panel.add_event_handler("x-chip", self._alt)

    def setup(self, slug, days, today=None, max_party=8, party=2, date=None, time=None, token=None, known_special=None,
              keep=False):
        """days = [{date, open, special?}] from the server; token = the guest's own booking (left out of the availability);
        known_special = the id of the special menu that booking already agreed to; keep = the guest's own date, time and
        party stay chosen even when that time is no longer offered online (they may only be correcting their phone)."""
        self.slug, self.days, self.today, self.max_party, self.token = slug, days, today, max_party or 8, token
        self.kept = (date, time, party or 2) if keep and date and time else None
        self.known_special = known_special
        self.open = {d["date"]: d["open"] for d in days}
        self.sp_days = {d["date"] for d in days if d.get("special")}
        self.party, self.time = party or 2, time
        self.date = date if (date in self.open or self.kept) else None
        if not self.date:
            first = [d["date"] for d in days if d["open"]]
            self.date = first[0] if first else None
        self.month = (self.date or (days[0]["date"] if days else today) or pp.today_iso())[:7]
        self._load()

    # ---------------------------------------------------------------- drawing
    def _draw(self):
        self.guests_h.text, self.date_h.text = T("guests"), T("date")
        self.time_h.text = T("time") + (" · " + pp.fmt_date(self.date) if self.date else "")
        top = min(self.max_party, 8)
        self.party_panel.items = [{"label": str(i), "value": i, "on": self.party == i} for i in range(1, top + 1)]
        self.more_drop.visible = self.max_party > 8
        if self.max_party > 8:
            self.more_drop.items = [(T("more"), 0)] + [(str(i), i) for i in range(9, self.max_party + 1)]
            self.more_drop.selected_value = self.party if self.party > 8 else 0
        self._draw_month()
        self._draw_times()

    def _draw_month(self):
        y, m = [int(x) for x in self.month.split("-")]
        first = datetime.date(y, m, 1)
        self.month_label.text = window.PP.parseDate(self.month + "-01").toLocaleDateString(i18n.LOCALES[i18n.lang()], {"month": "long", "year": "numeric"})
        loc = i18n.LOCALES[i18n.lang()]
        self.wd_panel.items = [{"head": window.PP.parseDate("2024-01-0%d" % (i + 1)).toLocaleDateString(loc, {"weekday": "short"})[:2]} for i in range(7)]
        cells: list = [{"blank": True} for _ in range(first.weekday())]
        d = first
        while d.month == m:
            iso = d.isoformat()
            cells.append({"date": iso, "day": d.day, "open": self.open.get(iso) is True, "on": iso == self.date, "today": iso == self.today,
                          "special": iso in self.sp_days})
            d += datetime.timedelta(days=1)
        self.days_panel.items = cells
        dates = [x["date"] for x in self.days]
        self.prev_button.enabled = bool(dates) and self.month > dates[0][:7]
        self.next_button.enabled = bool(dates) and self.month < dates[-1][:7]

    def _draw_times(self):
        r: dict = self.slots
        self.times_panel.items = []
        self.review_note.visible = self.walk_note.visible = False
        self.alt_box.visible = self.wait_box.visible = False
        msg = ""
        if not self.date:
            msg = T("pickDate")
        elif self.error:
            msg = str(self.error)
        elif not r:
            msg = T("loading")
        elif r.get("closed"):
            msg = T("closedDay") + ((" · " + r["label"]) if r.get("label") else "")
        else:
            any_open = any(s["state"] == "open" for s in r["slots"])
            walk = any(s["state"] == "walk_in" for s in r["slots"])
            rev = any(s.get("review") and s["state"] == "open" for s in r["slots"])
            own = self.kept is not None and self.kept[0] == self.date and self.kept[2] == self.party
            if not any_open and not own:
                msg = T("noTimes", n=self.party)
            items: list = []
            slots: list = list(r.get("slots") or [])
            if own and not any(s["time"] == self.kept[1] and s["state"] == "open" for s in slots):
                # the guest's own time, though it is no longer offered online: it stays theirs until they pick another
                items.append({"label": self.kept[1], "value": self.kept[1], "on": self.time == self.kept[1]})
            for s in slots:
                if s["state"] == "open":
                    items.append({"label": s["time"] + (" •" if s.get("review") else ""), "value": s["time"], "on": self.time == s["time"],
                                  "aria": "%s, %s" % (s["time"], T("reviewTime")) if s.get("review") else None})
                elif s["state"] == "walk_in" and any_open:
                    items.append({"label": "%s · %s" % (s["time"], T("walkIn")), "value": None, "disabled": True, "title": T("walkNote")})
            self.times_panel.items = items
            self.review_note.visible, self.review_note.text = rev, "• " + T("reviewNote")
            self.walk_note.visible, self.walk_note.text = walk, T("walkNote")
            self._draw_full_day(r, any_open, slots)
        self._draw_special()
        self.times_msg.visible = bool(msg)
        self.times_msg.text = msg
        free = len([x for x in self.times_panel.items or [] if x.get("value")])
        self.sr_status.text = msg or (T("timesFree", n=free, d=pp.fmt_date(self.date)) if self.date else "")

    def _specials(self):
        r: dict = self.slots or {}
        return list(r.get("specials") or []) if not r.get("closed") else []

    def _special_for(self, t):
        for s in self._specials():
            if not s.get("start") or (s["start"] <= t < s["end"]):
                return s
        return None

    def _set_special(self):
        """After a new date or time: which special menu applies, and does it still need the tick?"""
        sp = self._special_for(self.time) if self.time else None
        if (sp or {}).get("id") != (self.special or {}).get("id"):
            self.sp_ok_box.checked = False
        self.special = sp
        self.special_ok = sp is None or sp.get("id") == self.known_special or bool(self.sp_ok_box.checked)

    def _draw_special(self):
        """The special menu box: the chosen time's special menu with the tick, or (no time yet) the day's ones."""
        self._set_special()
        sp = self.special
        day = self._specials()
        show = [sp] if sp else ([] if self.time else day)
        self.sp_box.visible = bool(show)
        if not show:
            return
        def when(s):
            return "%s–%s" % (s["start"], s["end"]) if s.get("start") else T("spAllDay")
        self.sp_head.text = T("spAt") if sp else T("spDay")
        self.sp_title.text = " · ".join("%s (%s)%s" % (s["title"], when(s), (", " + s["price"]) if s.get("price") else "") for s in show)
        self.sp_text.text = sp.get("description") or "" if sp else ""
        self.sp_text.visible = bool(sp and sp.get("description"))
        need = bool(sp) and sp.get("id") != self.known_special
        self.sp_ok_box.visible = need
        self.sp_ok_box.text = T("spOk")

    @handle("sp_ok_box", "change")
    def sp_ok_box_change(self, **event_args):
        self._set_special()
        self.raise_event("change")

    def _draw_full_day(self, r, any_open, slots):
        """A full day is no dead end: the nearest days with room, and the waitlist (when the restaurant has it)."""
        alts: list = list(r.get("alt_days") or [])
        self.alt_box.visible = bool(alts) and not any_open
        self.alt_label.text = T("altDays")
        self.alt_panel.items = [{"label": window.PP.fmtShort(a["date"]), "value": a["date"], "group": "alt",
                                 "aria": pp.fmt_date(a["date"])} for a in alts]
        self.wait_box.visible = bool(self.has_waitlist) and bool(slots)
        self.wait_q.visible = any_open
        self.wait_q.text = T("waitNone")
        self.wait_button.text = T("waitJoin")
        self.wait_button.role = ["btn", "btn-sm", "ic-clock"] + ([] if any_open else ["btn-primary"])

    def _load(self):
        self.slots, self.error = {}, ""
        self._draw()
        if not self.date:
            return
        asked = (self.date, self.party)
        try:
            r: dict = anvil.server.call("get_slots", self.slug, self.date, self.party, self.token)
        except Exception as e:
            r = {"ok": False, "error": str(e)}
        if (self.date, self.party) != asked:
            return  # the guest tapped another day or party meanwhile: that newer answer is the one to show
        if not r or r.get("ok") is False:
            self.error = str((r or {}).get("error") or "Could not load times.")
        else:
            self.slots = r
            slots: list = list(r.get("slots") or [])
            still = [s for s in slots if s["time"] == self.time and s["state"] == "open"]
            own = self.kept is not None and self.kept == (self.date, self.time, self.party)
            self.time = self.time if (still or own) else None
            self.review = bool(still and still[0].get("review"))
        self._draw()
        self.raise_event("change")

    # ---------------------------------------------------------------- choices
    def _party(self, value, **event_args):
        self.party, self.time = value, None
        self._load()

    @handle("more_drop", "change")
    def more_drop_change(self, **event_args):
        if self.more_drop.selected_value:
            self._party(self.more_drop.selected_value)

    def _day(self, date, **event_args):
        self.date, self.time = date, None
        self._load()

    def _alt(self, value, **event_args):
        """One of the nearest days with room: show that day (and its month)."""
        if value:
            self.date, self.time, self.month = value, None, value[:7]
            self._load()

    @handle("wait_button", "click")
    def wait_button_click(self, **event_args):
        self.raise_event("waitlist")

    def _time(self, value, **event_args):
        if value:
            self.time = value
            self.review = any(s["time"] == value and s.get("review") for s in list(self.slots.get("slots") or []))
            self._draw_times()
            self.raise_event("change")

    def _shift(self, n):
        y, m = [int(x) for x in self.month.split("-")]
        m += n
        if m < 1:
            y, m = y - 1, 12
        elif m > 12:
            y, m = y + 1, 1
        self.month = "%04d-%02d" % (y, m)
        self._draw_month()
        self.sr_status.text = self.month_label.text
        # the last (or first) month disables its own arrow: move the keyboard to the other one
        pressed, other = (self.next_button, self.prev_button) if n > 0 else (self.prev_button, self.next_button)
        if not pressed.enabled and other.enabled:
            state.focus(other)

    @handle("prev_button", "click")
    def prev_button_click(self, **event_args):
        self._shift(-1)

    @handle("next_button", "click")
    def next_button_click(self, **event_args):
        self._shift(1)

    def redraw(self):
        """After a language change."""
        self._draw()
