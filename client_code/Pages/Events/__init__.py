from anvil import *
import anvil.js
import anvil.server
from anvil.js import window

from ._anvil_designer import EventsTemplate
from ... import pp, state


class Events(EventsTemplate):
    """#events/<rid>: planned events (wine dinners, live music, private parties): each one's room set-up (Components/
    RoomEditor, saved as you change it), its set menu, and tickets sold like gift cards (Dialogs/TicketSell,
    Dialogs/TicketList; Tickets.py). A private event can close online booking for its hours; a public one shows on the
    website. During an event, bookings use its room (Booking.units_at) and its set menu (Booking.special_menus)."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        self.rid = args[0]
        self.D = anvil.server.call("get_events", self.rid)
        self.sel = None
        for p in (self.upcoming_panel, self.past_panel):
            p.add_event_handler("x-edit", self._edit)
            p.add_event_handler("x-delete", self._delete)
            p.add_event_handler("x-setup", self._start_setup)
            p.add_event_handler("x-tickets", self._tickets)
            p.add_event_handler("x-sell", self._sell)
        self._draw()

    def _event(self, eid):
        for e in self.D["upcoming"] + self.D["past"]:
            if e["id"] == eid:
                return e
        return None

    def _everyday(self, e):
        hour, wd = int(e["start"].split(":")[0]), pp.weekday(e["date"])
        return [{"tables": list(j["tables"]), "seats": j["seats"], "label": j.get("label") or ""} for j in self.D["joins"]
                if hour in j["hours"] and (not j["days"] or wd in j["days"])]

    def _draw(self):
        D = self.D
        self.rnav.show(D["nav"])
        e = self._event(self.sel) if self.sel else None
        self.list_part.visible = e is None
        self.setup_part.visible = e is not None
        if e is None:
            self.upcoming_panel.items = [dict(x, _past=False) for x in D["upcoming"]]
            self.empty.visible = not D["upcoming"]
            self.past_box.visible = bool(D["past"])
            self.past_panel.items = [dict(x, _past=True) for x in D["past"]]
            anvil.js.get_dom_node(self.past_summary).textContent = "Past events (%d)" % len(D["past"])

    def _apply(self, res, msg=None):
        if res and res.get("ok") is not False:
            self.D = res
            self._draw()
            if msg:
                state.toast(msg, "ok")
            return True
        if res:
            state.toast(res.get("error") or "That didn't work.", "error")
            if res.get("upcoming") is not None:
                self.D = res
                self._draw()
        return False

    # ---------------------------------------------------------------- the list
    def _editor(self, event=None):
        from ...Dialogs.EventEditor import EventEditor
        res = alert(EventEditor(self.rid, self.D, event), buttons=[], role="app-dialog", large=True, dismissible=True)
        if res and self._apply(res, "Event saved") and event is None and res.get("id"):
            self._start_setup(self._event(res["id"]))

    @handle("new_button", "click")
    def new_button_click(self, **event_args):
        self._editor()

    def _edit(self, event, **event_args):
        self._editor(event)

    def _delete(self, event, **event_args):
        text = "Its room set-up goes too. Bookings are not touched" + (", and online booking reopens for those hours." if event.get("blocks") else ".")
        if (event.get("tickets") or {}).get("sold"):
            text += " %d tickets were sold: refund them first (Tickets)." % event["tickets"]["sold"]
        if confirm(text, title="Delete “%s”?" % event["title"], buttons=[("Keep it", False), ("Delete event", True)]):
            self._apply(state.call("delete_event", self.rid, event["id"]), "Event deleted")

    def _refresh(self):
        self._apply(anvil.server.call("get_events", self.rid))

    def _tickets(self, event, **event_args):
        from ...Dialogs.TicketList import TicketList
        if alert(TicketList(self.rid, event["id"], manager=True), buttons=[], role="app-dialog", large=True, dismissible=True):
            self._refresh()

    def _sell(self, event, **event_args):
        from ...Dialogs.TicketSell import TicketSell
        till = bool((event.get("tickets") or {}).get("selling"))
        if alert(TicketSell(self.rid, event, till=till, manager=True), buttons=[], role="app-dialog", dismissible=True):
            self._refresh()

    # ---------------------------------------------------------------- the room set-up (saved as it changes)
    def _start_setup(self, event, **event_args):
        if event is None:
            return
        self.sel = event["id"]
        setup = {"layout": event.get("layout") or {}, "groups": event.get("groups") or [], "removed": event.get("removed") or []} \
            if event.get("has_setup") else {"layout": {}, "groups": self._everyday(event), "removed": []}
        meta = " · ".join(x for x in [("%d guests expected" % event["guests"]) if event.get("guests") else "",
                                      "Private event" if event["kind"] == "private" else "Public event", event.get("host") or ""] if x)
        self.room.start(self.D["tables"], setup, self._save_room, title=event["title"],
                        when="Room set-up · %s · %s–%s" % (pp.fmt_date(event["date"]), event["start"], event["end"]),
                        meta=meta, notes=event.get("notes") or "", usual=self.D["seats"])
        self._draw()
        window.scrollTo(0, 0)

    def _save_room(self, setup):
        res = state.call_quiet("save_event_setup", self.rid, self.sel, setup if setup is not None else {"reset": True})
        if res and res.get("ok") is not False:
            self.D = res
            return res  # the room editor reads "booked" from it
        if res:
            state.toast(res.get("error") or "Not saved.", "error")
        return False

    @handle("back_button", "click")
    def back_button_click(self, **event_args):
        self.room.flush()
        self.sel = None
        self._refresh()

    @handle("", "hide")
    def form_hide(self, **event_args):
        if self.sel is not None:  # leaving by a tab or the browser's Back within a second of the last change: save it
            self.room.flush()
