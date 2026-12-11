import datetime

from anvil import *
import anvil.server

from ._anvil_designer import SpecialDayTemplate
from ... import pp


class SpecialDay(SpecialDayTemplate):
    """A special day (or a run of them) on the Special days & periods page: its hours (usual, different, closed),
    online booking, a set menu. The room is set up on the page afterwards ("Save and set up the room").
    Closes with the page's new data (+ "_room": the saved day's id when the room button was used), or None."""

    def __init__(self, rid, data, day=None, date=None, **properties):
        super().__init__(**properties)
        self.rid, self.D, self.day = rid, data, day
        is_new = day is None
        s: dict = day or {"date": date or data["today"], "label": "", "mode": "same", "hours": [], "menu": None}
        self.title_label.text = "Add a special day" if is_new else "%s · %s" % (s.get("label") or "Special day", pp.fmt_date(s["date"]))
        self.date_picker.date = datetime.date.fromisoformat(s["date"])
        self.to_field.visible = is_new
        self.label_box.text = s.get("label") or ""
        self.mode = s["mode"]
        self.no_online_box.checked = bool(s.get("no_online"))
        self.ivs_panel.items = [{"open": a, "close": b} for a, b in (s.get("hours") or [["12:00", "22:00"]])]
        self.ivs_panel.add_event_handler("x-remove", self._remove)
        self.menu.set(s.get("menu"), "Serve a set menu this day (guests see it and agree to it when they book)")
        n = len((day or {}).get("changes") or [])
        self.room_label.text = ("The room has %s for this day." % ("1 change" if n == 1 else "%d changes" % n)) if n else \
            "The room: your standard layout, unless you set up a different one."
        self.room_button.text = "Save and change the room" if n else "Save and set up the room"
        self._mode()

    def _mode(self):
        for b, m in ((self.mode_same, "same"), (self.mode_hours, "hours"), (self.mode_closed, "closed")):
            b.classes["on"] = self.mode == m
        self.ivs_box.visible = self.mode == "hours"
        self.open_box.visible = self.mode != "closed"
        self.room_button.visible = self.mode != "closed"
        self.same_label.visible = self.mode == "same"
        self.same_label.text = "The hours of your regular week, or of a special period running on this date."

    def mode_click(self, event):
        self.mode = event.currentTarget.getAttribute("data-mode")
        self._mode()

    def _remove(self, item, **event_args):
        if len(list(self.ivs_panel.items)) > 1:
            self.ivs_panel.items = [iv for iv in self.ivs_panel.items if iv is not item]

    @handle("add_button", "click")
    def add_button_click(self, **event_args):
        self.ivs_panel.items = list(self.ivs_panel.items) + [{"open": "18:00", "close": "22:00"}]

    @handle("cancel_button", "click")
    def cancel_button_click(self, **event_args):
        self.raise_event("x-close-alert", value=None)

    def _err(self, text):
        self.message.visible, self.message.text = True, text

    def _save(self, room):
        ivs = [[iv["open"][:5], iv["close"][:5]] for iv in self.ivs_panel.items]
        if self.mode == "hours" and any(b != "00:00" and b <= a for a, b in ivs):
            return self._err("Each closing time must be after its opening time (use 00:00 for midnight).")
        if not self.date_picker.date:
            return self._err("Pick a date.")
        to = self.to_picker.date if self.day is None else None
        if room and to and to != self.date_picker.date:
            return self._err("Set up the room one day at a time: leave “Until” empty, or use a special period.")
        data = {"id": self.day["id"] if self.day else None, "date": self.date_picker.date.isoformat(),
                "to": to.isoformat() if to else None, "label": self.label_box.text or "", "mode": self.mode, "hours": ivs,
                "no_online": bool(self.no_online_box.checked) and self.mode != "closed",
                "menu": self.menu.value() if self.mode != "closed" else None, "room": room}
        self.save_button.enabled = self.room_button.enabled = False  # no second save while this one is on its way
        try:
            r = anvil.server.call("save_special_day", self.rid, data, self.D["month"])
        finally:
            self.save_button.enabled = self.room_button.enabled = True
        if r and r.get("ok") is False:
            return self._err(r.get("error") or "Could not save.")
        if room:
            r["_room"] = r.get("saved") or (self.day or {}).get("id")
        self.raise_event("x-close-alert", value=r)

    @handle("save_button", "click")
    def save_button_click(self, **event_args):
        self._save(False)

    @handle("room_button", "click")
    def room_button_click(self, **event_args):
        self._save(True)
