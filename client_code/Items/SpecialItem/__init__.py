from anvil import *
from anvil.js import window

from ._anvil_designer import SpecialItemTemplate
from ... import pp


def week_text(week):
    """Mon–Thu 12:00–22:00 · Fri–Sat 12:00–00:00 · Sun closed (days with the same hours grouped)."""
    runs: list = []
    for i in range(7):
        h = pp.hours_text(week.get(str(i)) or [])
        if runs and runs[-1][2] == h:
            runs[-1][1] = i
        else:
            runs.append([i, i, h])
    if len(runs) == 1:
        return "Every day " + runs[0][2]
    return " · ".join("%s %s" % (pp.DAYS3[a] if a == b else "%s–%s" % (pp.DAYS3[a], pp.DAYS3[b]), h) for a, b, h in runs)


def _d(iso):
    return pp.fmt_date(iso, "short") + " " + iso[:4]


class SpecialItem(SpecialItemTemplate):
    """A special day or special period on the Special days & periods page: what it changes (hours, set menu, room,
    online booking). item = a day or period view + _kind "day" | "period". Raises x-edit / x-room / x-delete (item=)."""

    def __init__(self, **properties):
        super().__init__(**properties)
        s = self.item
        day = s["_kind"] == "day"
        if day:
            self.when_label.text = pp.fmt_date(s["date"], "short") + " " + s["date"][:4]
            self.name_label.text = s.get("label") or "Special day"
            hours = {"closed": "Closed all day", "same": "Usual hours"}.get(s["mode"]) or "Open " + pp.hours_text(s.get("hours") or [])
        else:
            self.when_label.text = "%s – %s" % (_d(s["start"]), _d(s["end"])) if s.get("start") and s.get("end") else "Dates missing"
            self.name_label.text = s["name"]
            if s["mode"] == "same":
                hours = "Regular hours"
            else:
                hours = week_text(s["week"])
            self.state_label.visible = bool(s.get("now") or s.get("past"))
            self.state_label.text = "Now" if s.get("now") else "Ended"
            self.state_label.role = ["badge", "badge-good"] if s.get("now") else ["badge"]
        lines = [("ic-clock", hours)]
        if s.get("no_online"):
            lines.append(("ic-lock", "No online bookings"))
        m = s.get("menu")
        if m:
            t = m["title"] + ((" · " + m["price"]) if m.get("price") else "") + ((" · %s–%s" % (m["start"], m["end"])) if m.get("start") else "")
            lines.append(("ic-book", "Set menu: " + t))
        n = len(s.get("changes") or [])
        lines.append(("ic-grid", ("Room: %s for the waiters" % ("1 change" if n == 1 else "%d changes" % n)) if n else "Room: standard layout"))
        esc = window.PP.esc
        self.dom_nodes["lines"].innerHTML = "".join('<li><i class="ic %s"></i>%s</li>' % (ic, esc(t)) for ic, t in lines)
        self.room_button.visible = not (day and s["mode"] == "closed")

    @handle("edit_button", "click")
    def edit_button_click(self, **event_args):
        self.parent.raise_event("x-edit", item=self.item)

    @handle("room_button", "click")
    def room_button_click(self, **event_args):
        self.parent.raise_event("x-room", item=self.item)

    @handle("delete_button", "click")
    def delete_button_click(self, **event_args):
        self.parent.raise_event("x-delete", item=self.item)
