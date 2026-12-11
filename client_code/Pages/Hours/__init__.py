from anvil import *
import anvil.server
from anvil.js import window

from ._anvil_designer import HoursTemplate
from ... import pp, router, state

COLORS = ["#7d8b6a", "#3d5a80", "#9c7a43", "#8a5a6a", "#5b7f86", "#a0714f", "#6b6f8a"]
SPECIAL = "#b5523b"


class Hours(HoursTemplate):
    """#hours/<rid>: the regular week's opening hours, and a month calendar showing what applies on each day. Special
    days and special periods (dated) are set on #special (Pages/Special); the calendar shows them in their colours."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        self.rid = args[0]
        self.D = anvil.server.call("get_hours", self.rid)
        self.periods_panel.add_event_handler("x-edit", self._edit_period)
        self.periods_panel.add_event_handler("x-delete", self._delete_period)
        self.days_panel.add_event_handler("x-day", self._day)
        self._draw()

    def color(self, pid):
        ids = [p["id"] for p in self.D["periods"]]
        if pid in ids:
            return COLORS[ids.index(pid) % len(COLORS)]
        return SPECIAL if pid else "transparent"  # a dated (special) period

    def _draw(self):
        D = self.D
        self.rnav.show(D["nav"])
        self.periods_panel.items = [dict(p, _color=self.color(p["id"])) for p in D["periods"]]
        self.periods_empty.visible = not D["periods"]
        # one regular week only: a second one would compete with the first for every date (dated hours are a special period)
        self.new_period_button.visible = not D["periods"]
        n = len([s for s in D["specials"] if s["date"] >= D["today"]]) + (D.get("special_periods") or 0)
        self.special_label.text = ("%s planned" % state.plural(n, "special day or period", "special days and periods")) if n else "No special days or periods yet"
        state.set_attr(self.special_link, "href", router.href("special", self.rid))
        y, m = D["month"].split("-")
        self.month_label.text = "%s %s" % (pp.MONTHS[int(m) - 1], y)
        lead = pp.weekday(D["month"] + "-01")
        cells: list = [{"blank": True} for _ in range(lead)]
        for c in D["calendar"]:
            cells.append(dict(c, _color=SPECIAL if c["kind"] == "special" else self.color(c.get("period_id")),
                              _today=c["date"] == D["today"], _past=c["date"] < D["today"]))
        self.days_panel.items = cells
        legend = "".join('<span style="--c:%s"><i></i>%s</span>' % (self.color(p["id"]), window.PP.esc(p["name"])) for p in D["periods"])
        self.dom_nodes["legend"].innerHTML = legend + '<span style="--c:%s"><i></i>Special day or period</span>' % SPECIAL

    def _apply(self, res, msg=None):
        if res:
            self.D = res
            self._draw()
            if msg:
                state.toast(msg, "ok")

    # ---------------------------------------------------------------- month
    def _month(self, n):
        y, m = [int(x) for x in self.D["month"].split("-")]
        m += n
        if m < 1:
            y, m = y - 1, 12
        elif m > 12:
            y, m = y + 1, 1
        self._apply(state.call("get_hours", self.rid, "%04d-%02d" % (y, m)))

    @handle("prev_month", "click")
    def prev_month_click(self, **event_args):
        self._month(-1)

    @handle("next_month", "click")
    def next_month_click(self, **event_args):
        self._month(1)

    # ---------------------------------------------------------------- periods
    def _period_editor(self, period=None):
        from ...Dialogs.PeriodEditor import PeriodEditor
        res = alert(PeriodEditor(self.rid, self.D, period), buttons=[], role="app-dialog", large=True, dismissible=True)
        self._apply(res, "Hours saved" if res else None)

    @handle("new_period_button", "click")
    def new_period_button_click(self, **event_args):
        self._period_editor()

    def _edit_period(self, period, **event_args):
        self._period_editor(period)

    def _delete_period(self, period, **event_args):
        if confirm("Dates it covered fall back to your other periods, or are closed if none apply.",
                   title="Delete “%s”?" % period["name"], buttons=[("Keep it", False), ("Delete period", True)]):
            self._apply(state.call("delete_period", self.rid, period["id"], self.D["month"]), "Period deleted")

    # ---------------------------------------------------------------- special days live on #special
    def _day(self, date, **event_args):
        router.go("special", self.rid)
