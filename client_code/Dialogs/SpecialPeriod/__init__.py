import datetime

from anvil import *
import anvil.server

from ._anvil_designer import SpecialPeriodTemplate


class SpecialPeriod(SpecialPeriodTemplate):
    """A special period (dated weeks, e.g. Summer terrace): its weekly hours or the regular ones, a set menu, and
    afterwards its room on the page. Special days inside it still win. Closes with the page's new data
    (+ "_room": the saved period's id when the room button was used), or None."""

    def __init__(self, rid, data, period=None, **properties):
        super().__init__(**properties)
        self.rid, self.D, self.period = rid, data, period
        p: dict = period or {"name": "", "start": None, "end": None, "mode": "same", "week": data.get("regular") or {}, "menu": None}
        self.title_label.text = "Add a special period" if period is None else p["name"]
        self.name_box.text = p["name"]
        self.start_picker.date = datetime.date.fromisoformat(p["start"]) if p.get("start") else None
        self.end_picker.date = datetime.date.fromisoformat(p["end"]) if p.get("end") else None
        week = p["week"] if p["mode"] == "hours" else (data.get("regular") or {})
        self.days_panel.items = [{"day": i, "ivs": [{"open": a, "close": b} for a, b in (week.get(str(i)) or [])]} for i in range(7)]
        self.mode = p["mode"]
        self.menu.set(p.get("menu"), "Serve a set menu during this period (guests see it and agree to it when they book)")
        n = len((period or {}).get("changes") or [])
        self.room_label.text = ("The room has %s during this period." % ("1 change" if n == 1 else "%d changes" % n)) if n else \
            "The room: your standard layout, unless you set up a different one."
        self.room_button.text = "Save and change the room" if n else "Save and set up the room"
        self._mode()

    def _mode(self):
        self.mode_same.classes["on"] = self.mode == "same"
        self.mode_hours.classes["on"] = self.mode == "hours"
        self.week_box.visible = self.mode == "hours"

    def mode_click(self, event):
        self.mode = event.currentTarget.getAttribute("data-mode")
        self._mode()

    @handle("copy_button", "click")
    def copy_button_click(self, **event_args):
        rows: list = list(self.days_panel.get_components())
        mon = [dict(iv) for iv in list(self.days_panel.items)[0]["ivs"]]
        for row in rows[1:]:
            getattr(row, "set_ivs")(mon)

    @handle("cancel_button", "click")
    def cancel_button_click(self, **event_args):
        self.raise_event("x-close-alert", value=None)

    def _save(self, room):
        days = list(self.days_panel.items)
        if self.mode == "hours" and any(iv["close"] != "00:00" and iv["close"] <= iv["open"] for d in days for iv in d["ivs"]):
            self.message.visible, self.message.text = True, "Each closing time must be after its opening time."
            return
        data = {"id": self.period["id"] if self.period else None, "name": self.name_box.text or "",
                "start": self.start_picker.date.isoformat() if self.start_picker.date else None,
                "end": self.end_picker.date.isoformat() if self.end_picker.date else None, "mode": self.mode,
                "week": {str(d["day"]): [[iv["open"][:5], iv["close"][:5]] for iv in d["ivs"]] for d in days},
                "menu": self.menu.value()}
        self.save_button.enabled = self.room_button.enabled = False  # a second click would add the period twice
        try:
            r = anvil.server.call("save_special_period", self.rid, data, self.D["month"])
        finally:
            self.save_button.enabled = self.room_button.enabled = True
        if r and r.get("ok") is False:
            self.message.visible, self.message.text = True, r.get("error") or "Could not save."
            return
        if room:
            r["_room"] = r.get("saved")
        self.raise_event("x-close-alert", value=r)

    @handle("save_button", "click")
    def save_button_click(self, **event_args):
        self._save(False)

    @handle("room_button", "click")
    def room_button_click(self, **event_args):
        self._save(True)
