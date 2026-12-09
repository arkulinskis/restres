from anvil import *

from ._anvil_designer import TicketRowTemplate

HOW = {"online": "Online", "till": "Stripe at the table", "cash": "Cash", "terminal": "Card terminal", "free": "Free"}


class TicketRow(TicketRowTemplate):
    """One ticket in Dialogs/TicketList. item = Tickets.ticket_view (with code) + _manager. Raises x-checkin, x-resend,
    x-cancel (ticket=)."""

    def __init__(self, **properties):
        super().__init__(**properties)
        t = self.item
        self.who_label.text = "%s · %d guest%s" % (t["buyer_name"] or t["buyer_email"] or "Ticket " + t["code_text"], t["qty"], "" if t["qty"] == 1 else "s")
        self.meta_label.text = " · ".join(x for x in (t["code_text"], t["amount_text"], HOW.get(t["kind"], t["kind"]), t.get("buyer_email") or "") if x)
        live = t["status"] != "cancelled"
        done = live and t["checked_in"] >= t["qty"]
        self.state_label.text = "Cancelled" if not live else ("Checked in" if done else "Valid")
        self.state_label.role = ["badge"] if not live else (["badge", "badge-good"] if done else ["badge", "badge-brand"])
        self.checkin_button.visible = live and not done
        self.resend_button.visible = live
        self.cancel_button.visible = live and t.get("_manager")

    @handle("checkin_button", "click")
    def checkin_button_click(self, **event_args):
        self.parent.raise_event("x-checkin", ticket=self.item)

    @handle("resend_button", "click")
    def resend_button_click(self, **event_args):
        self.parent.raise_event("x-resend", ticket=self.item)

    @handle("cancel_button", "click")
    def cancel_button_click(self, **event_args):
        self.parent.raise_event("x-cancel", ticket=self.item)
