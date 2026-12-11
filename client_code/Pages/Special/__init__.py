from anvil import *
import anvil.server
from anvil.js import window

from ._anvil_designer import SpecialTemplate
from ... import pp, router, state

PERIOD = "#3d5a80"
DAY = "#b5523b"
EVENT = "#9c7a43"


class Special(SpecialTemplate):
    """#special/<rid>: special days and special periods, the setting above the tabs (RestaurantNav's bar). What is
    true on a day: regular hours/menu/room < special period < special day (< an event, during its hours). Each one
    can change the hours, serve a set menu and change the room (Components/RoomEditor, saved as it changes; the
    waiters get the list of changes on Today and Reservations). Server: Special.py."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        self.rid = args[0]
        self.D = anvil.server.call("get_special", self.rid)
        self.sel, self.picked = None, None  # sel = ("day"|"period", id) while the room editor is open
        for p in (self.periods_panel, self.days_list):
            p.add_event_handler("x-edit", self._edit)
            p.add_event_handler("x-room", self._room)
            p.add_event_handler("x-delete", self._delete)
        self.cal_panel.add_event_handler("x-day", self._pick_day)
        self._draw()

    # ---------------------------------------------------------------- drawing
    def _draw(self):
        D = self.D
        self.rnav.show(D["nav"])
        self.list_part.visible = self.sel is None
        self.room_part.visible = self.sel is not None
        if self.sel is not None:
            return
        self.periods_panel.items = [dict(p, _kind="period") for p in D["periods"]]
        self.periods_card.visible, self.periods_empty.visible = bool(D["periods"]), not D["periods"]
        self.days_list.items = [dict(s, _kind="day") for s in D["days"]]
        self.days_card.visible, self.days_empty.visible = bool(D["days"]), not D["days"]
        self.past_label.visible = bool(D.get("past_days"))
        self.past_label.text = state.plural(D.get("past_days") or 0, "older special day") + " not shown."
        esc = window.PP.esc
        self.dom_nodes["events"].innerHTML = "".join(
            '<li><b>%s</b> %s · %s–%s%s%s</li>' % (esc(pp.fmt_date(e["date"], "short")), esc(e["title"]), e["start"], e["end"],
                                                  (" · set menu: " + esc(e["menu"])) if e["menu"] else "", " · own room" if e["room"] else "")
            for e in D["events"])
        self.events_card.visible, self.events_empty.visible = bool(D["events"]), not D["events"]
        state.set_attr(self.events_link, "href", router.href("events", self.rid))
        y, m = D["month"].split("-")
        self.month_label.text = "%s %s" % (pp.MONTHS[int(m) - 1], y)
        cells: list = [{"blank": True} for _ in range(pp.weekday(D["month"] + "-01"))]
        for c in D["calendar"]:
            color = DAY if c["day"] else PERIOD if c["period"] else EVENT if c["events"] else "transparent"
            label = c["day_label"] or c["period_name"] or ", ".join(c["events"]) or c["label"]
            cells.append(dict(c, label=label, _color=color, _today=c["date"] == D["today"], _past=c["date"] < D["today"]))
        self.cal_panel.items = cells
        self.dom_nodes["legend"].innerHTML = "".join('<span style="--c:%s"><i></i>%s</span>' % (c, t) for c, t in (
            (DAY, "Special day"), (PERIOD, "Special period"), (EVENT, "Event")))
        self._info()

    def _info(self):
        c = next((x for x in self.D["calendar"] if x["date"] == self.picked), None)
        self.info_card.visible = c is not None
        if c is None:
            return
        self.info_title.text = pp.fmt_date(c["date"])
        lines = [("Hours", "Closed" if c["closed"] else pp.hours_text(c["hours"]),
                  c["day_label"] if c["day"] else c["period_name"] or "Regular")]
        lines.append(("Menu", c["menu"] or "Your usual menu", ""))
        lines.append(("Room", "Changed: see the list for the waiters" if c["room"] else "Standard layout", ""))
        if c["events"]:
            lines.append(("Events", ", ".join(c["events"]), ""))
        esc = window.PP.esc
        self.dom_nodes["info"].innerHTML = "".join('<li><b>%s</b> %s%s</li>' % (esc(a), esc(b), (' <span class="faint">(%s)</span>' % esc(f)) if f else "")
                                                   for a, b, f in lines)
        self.info_button.text = "Change this special day" if c["day"] else "Make it a special day"

    def _apply(self, res, msg=None):
        if res and res.get("ok") is not False:
            self.D = res
            self._draw()
            if msg:
                state.toast(msg, "ok")
            return True
        if res:
            state.toast(res.get("error") or "That didn't work.", "error")
            if res.get("calendar") is not None:
                self.D = res
                self._draw()
        return False

    # ---------------------------------------------------------------- month and calendar
    def _month(self, n):
        y, m = [int(x) for x in self.D["month"].split("-")]
        m += n
        if m < 1:
            y, m = y - 1, 12
        elif m > 12:
            y, m = y + 1, 1
        self._apply(state.call("get_special", self.rid, "%04d-%02d" % (y, m)))

    @handle("prev_month", "click")
    def prev_month_click(self, **event_args):
        self._month(-1)

    @handle("next_month", "click")
    def next_month_click(self, **event_args):
        self._month(1)

    def _pick_day(self, date, **event_args):
        self.picked = date
        self._info()

    @handle("info_button", "click")
    def info_button_click(self, **event_args):
        hit = [s for s in self.D["days"] if s["date"] == self.picked]
        self._day_editor(hit[0] if hit else None, self.picked)

    # ---------------------------------------------------------------- editing
    def _after(self, res, kind, msg):
        if res and self._apply(res, msg) and res.get("_room"):
            self._open_room(kind, res["_room"])

    def _day_editor(self, day=None, date=None):
        from ...Dialogs.SpecialDay import SpecialDay
        self._after(alert(SpecialDay(self.rid, self.D, day, date), buttons=[], role="app-dialog", large=True, dismissible=True),
                    "day", "Special day saved")

    def _period_editor(self, period=None):
        from ...Dialogs.SpecialPeriod import SpecialPeriod
        self._after(alert(SpecialPeriod(self.rid, self.D, period), buttons=[], role="app-dialog", large=True, dismissible=True),
                    "period", "Special period saved")

    @handle("new_day_button", "click")
    def new_day_button_click(self, **event_args):
        self._day_editor()

    @handle("new_period_button", "click")
    def new_period_button_click(self, **event_args):
        self._period_editor()

    def _edit(self, item, **event_args):
        if item["_kind"] == "day":
            self._day_editor(item)
        else:
            self._period_editor(item)

    def _delete(self, item, **event_args):
        if item["_kind"] == "day":
            if confirm("The day goes back to the usual hours, menu and room.", title="Remove “%s”?" % (item.get("label") or pp.fmt_date(item["date"])),
                       buttons=[("Keep it", False), ("Remove", True)]):
                self._apply(state.call("delete_special_day", self.rid, item["id"], self.D["month"]), "Special day removed")
        elif confirm("Its dates go back to your regular hours, menu and room. Special days inside it stay.",
                     title="Delete “%s”?" % item["name"], buttons=[("Keep it", False), ("Delete period", True)]):
            self._apply(state.call("delete_special_period", self.rid, item["id"], self.D["month"]), "Special period deleted")

    # ---------------------------------------------------------------- the room (saved as it changes)
    def _find(self, kind, rid):
        for x in self.D["days" if kind == "day" else "periods"]:
            if x["id"] == rid:
                return x
        return None

    def _room(self, item, **event_args):
        self._open_room(item["_kind"], item["id"])

    def _open_room(self, kind, row_id):
        x = self._find(kind, row_id)
        if x is None:
            return
        self.sel = (kind, row_id)
        if kind == "day":
            title = x.get("label") or "Special day"
            when = "Room for %s" % pp.fmt_date(x["date"])
        else:
            title = x["name"]
            when = "Room for every day from %s to %s" % (pp.fmt_date(x["start"]), pp.fmt_date(x["end"]))
        self._draw()
        self.room.start(self.D["tables"], x.get("room"), self._save_room, title=title, when=when,
                        meta="Your standard layout stays as it is. The waiters see this list of changes on Today and Reservations.",
                        usual=self.D["seats"])
        window.scrollTo(0, 0)

    def _save_room(self, setup):
        sel: tuple = self.sel or ("", "")
        kind, row_id = sel
        res = state.call_quiet("save_special_room", self.rid, kind, row_id, setup, self.D["month"])
        if res and res.get("ok") is not False:
            x = self._find(kind, row_id)
            if x is not None:
                x["room"], x["changes"] = setup, res.get("changes") or []
            return res  # the room editor reads "booked" from it
        if res:
            state.toast(res.get("error") or "Not saved.", "error")
        return False

    @handle("back_button", "click")
    def back_button_click(self, **event_args):
        self.room.flush()
        self.sel = None
        self._apply(anvil.server.call("get_special", self.rid, self.D["month"]))

    @handle("", "hide")
    def form_hide(self, **event_args):
        if self.sel is not None:  # leaving by a tab or the browser's Back within a second of the last change: save it
            self.room.flush()
