from anvil import *
import anvil.server

from ._anvil_designer import TicketListTemplate
from ... import pp, state


class TicketList(TicketListTemplate):
    """Everyone with a ticket for one event (Tickets.get_event_tickets): check guests in (tap, or type the code), resend,
    cancel (managers; Stripe sales can be refunded), sell more, copy the shop link. Closes with True when something changed."""

    def __init__(self, rid, eid, manager=False, **properties):
        super().__init__(**properties)
        self.rid, self.eid, self.manager, self.changed = rid, eid, manager, False
        self.tix_panel.add_event_handler("x-checkin", self._checkin)
        self.tix_panel.add_event_handler("x-cancel", self._cancel)
        self.tix_panel.add_event_handler("x-resend", self._resend)
        self._apply(anvil.server.call("get_event_tickets", rid, eid))

    def _apply(self, D):
        if not D:
            return
        self.D = D
        e, tk = D["event"], D["event"]["tickets"]
        self.title_label.text = "Tickets · %s" % e["title"]
        self.sum_label.text = "%s · %s–%s · %d guests with tickets (%d sold of %d) · %d checked in" % (
            pp.fmt_date(e["date"]), e["start"], e["end"], D["guests"], tk["sold"], tk["capacity"], D["checked_in"])
        m = e.get("menu")
        self.menu_label.visible = bool(m)
        if m:
            self.menu_label.text = "Set menu: %s" % m["title"]
        self.schema_label.visible = not D.get("table_ok", True)
        self.sell_button.visible = bool(tk.get("on"))
        self.copy_button.visible = bool(tk.get("selling"))
        self.tix_panel.items = [dict(t, _manager=self.manager) for t in D["tickets"]]
        self.empty.visible = not D["tickets"]

    def _checkin(self, ticket, **event_args):
        # the event goes along so a ticket for another evening is refused here
        r = state.call("check_in_ticket", self.rid, ticket["code"], None, self.eid)
        if r:
            self.changed = True
            state.toast("%s checked in" % (ticket["buyer_name"] or ticket["code_text"]), "ok")
            self._apply(anvil.server.call("get_event_tickets", self.rid, self.eid))

    @handle("checkin_button", "click")
    def checkin_button_click(self, **event_args):
        code = (self.code_box.text or "").strip()
        if not code:
            return
        r = state.call("check_in_ticket", self.rid, code, None, self.eid)
        if r:
            t = r["ticket"]
            self.code_box.text = ""
            state.toast("Welcome: %d guest%s on %s" % (t["qty"], "" if t["qty"] == 1 else "s", t["code_text"]), "ok")
            self._apply(anvil.server.call("get_event_tickets", self.rid, self.eid))

    def _cancel(self, ticket, **event_args):
        buttons = [("Keep it", None), ("Cancel the ticket", "cancel")]
        if ticket.get("refundable"):
            buttons.append(("Cancel and refund on Stripe", "refund"))
        how = alert("Its seats go back on sale.", title="Cancel %s's ticket?" % (ticket["buyer_name"] or ticket["code_text"]),
                    buttons=buttons, role="app-dialog")
        if not how:
            return
        r = state.call("cancel_ticket", self.rid, ticket["id"], how == "refund")
        if r:
            self.changed = True
            self._apply(r)
            state.toast("Ticket cancelled" + (" and refunded" if how == "refund" else ""), "ok")

    def _resend(self, ticket, **event_args):
        box = TextBox(text=ticket.get("buyer_email") or "", type="email", placeholder="guest@example.com")
        if alert(box, title="Send the ticket to", buttons=[("Cancel", False), ("Send", True)], role="app-dialog"):
            r = state.call("resend_ticket", self.rid, ticket["id"], box.text or "")
            if r:
                state.toast("Sent to %s" % r["sent_to"], "ok")

    @handle("sell_button", "click")
    def sell_button_click(self, **event_args):
        from ..TicketSell import TicketSell
        e = dict(self.D["event"], tickets=dict(self.D["event"]["tickets"], left=self.D["event"]["left"]))
        if alert(TicketSell(self.rid, e, self.D.get("till"), self.manager), buttons=[], role="app-dialog", dismissible=True):
            self.changed = True
            self._apply(anvil.server.call("get_event_tickets", self.rid, self.eid))

    @handle("copy_button", "click")
    def copy_button_click(self, **event_args):
        pp.copy(self.D["event"]["tickets"]["url"])

    @handle("close_button", "click")
    def close_button_click(self, **event_args):
        self.raise_event("x-close-alert", value=self.changed)
