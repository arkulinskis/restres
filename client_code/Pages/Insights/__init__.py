from anvil import *
import anvil.server

from ._anvil_designer import InsightsTemplate
from ... import pp, router, state


class Insights(InsightsTemplate):
    """#insights/<rid>: how full the restaurant is, no-shows, returning guests, what online booking brought in, and one
    suggestion. All numbers come from Insights.get_insights; managers only."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        self.rid = args[0]
        self._load(30)

    def range_click(self, event):
        self._load(int(event.currentTarget.getAttribute("data-d")))

    def _load(self, days):
        D = self.D = anvil.server.call("get_insights", self.rid, days)
        self.rnav.show(D["nav"])
        for n, button in ((30, self.r30), (91, self.r91), (365, self.r365)):
            button.classes["on"] = n == D["days"]
        self.range_label.text = "%s to today" % pp.fmt_date(D["start"])
        some = bool(D["visits"] or D["no_shows"] or D["online"])
        self.body.visible, self.empty.visible = some, not some
        state.set_attr(self.share_link, "href", router.href("share", self.rid))
        if not some:
            return
        self.n_guests.text = str(D["guests"])
        ch = D["change"]
        self.t_guests.text = ("Nothing to compare with yet" if ch is None else "Same as the period before" if ch == 0 else
                              "%d%% %s than the period before" % (abs(ch), "more" if ch > 0 else "fewer"))
        self.n_online.text = str(D["online"])
        self.t_online.text = "%d made while you were closed" % D["while_closed"] if D["while_closed"] else "%s so far" % state.plural(D["online_guests"], "guest")
        self.n_noshow.text = "-" if D["no_show_pct"] is None else "%d%%" % D["no_show_pct"]
        self.t_noshow.text = "%s, %d cancelled" % (state.plural(D["no_shows"], "booking"), D["cancelled"])
        self.n_back.text = "-" if D["returning_pct"] is None else "%d%%" % D["returning_pct"]
        self.t_back.text = "of visits by guests who came before"
        self._columns(D["columns"])
        self.weekday_panel.items, self.hours_panel.items = D["weekday"], D["hours"]
        self.source_panel.items, self.lead_panel.items = D["sources"], D["lead"]
        self.lead_box.visible = bool(D["lead"])
        self._tip()

    def _columns(self, cols):
        top = max([c["n"] for c in cols] or [0])
        best = [c for c in cols if c["n"] == top and top]
        self.peak_label.text = "Best: %s, %s" % (best[0]["label"], state.plural(top, "guest")) if best else ""
        step = max(1, (len(cols) + 5) // 6)  # about six dates under the chart, never on top of each other
        self.cols_panel.items = [dict(c, pct=round(100.0 * c["n"] / (top or 1), 1), show_x=i % step == 0,
                                      side="left" if i < len(cols) / 3 else "right" if i > 2 * len(cols) / 3 else "mid") for i, c in enumerate(cols)]

    def _tip(self):
        """One suggestion, the most useful one the numbers support (needs a few visits, not one unlucky evening)."""
        D = self.D
        tip = None
        week = D["weekday"]
        if D["no_shows"] >= 3 and (D["no_show_pct"] or 0) >= 5:
            tip = ("%d%% of your bookings didn't turn up. A reminder email the day before asks guests to confirm or cancel." % D["no_show_pct"],
                   "Reminder settings", router.href("settings", self.rid))
        elif D["visits"] >= 20 and len(week) > 2 and min(d["pct"] for d in week) < 50:
            low = min(week, key=lambda d: d["pct"])
            tip = ("%s is your quietest day, with about %s guests. Today has a ready-made post to fill it." % (low["label"], low["value"]),
                   "Open Today", router.href("today", self.rid))
        elif D["visits"] >= 10 and D["online"] * 4 < D["visits"]:
            tip = ("Most of your guests still book by phone or walk in. Put the booking link on Google, Instagram and your window.",
                   "Get the link and QR code", router.href("share", self.rid))
        self.tip_box.visible = bool(tip)
        if tip:
            self.tip_label.text = tip[0]
            self.dom_nodes["tip_action"].textContent = tip[1]
            state.set_attr(self.tip_link, "href", tip[2])
