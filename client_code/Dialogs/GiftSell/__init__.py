from anvil import *
import anvil.server

from ._anvil_designer import GiftSellTemplate
from ... import giftcard, state


class GiftSell(GiftSellTemplate):
    """Sell a gift card at the till (GiftCards.issue_giftcard): value, how it was paid (cash / card terminal; managers
    can also give one away), optional names, email and message. Then the card with its code, to print. Closes with the
    card or None. D = the Gift cards page's data (amounts, symbol, manager)."""

    def __init__(self, rid, D, **properties):
        super().__init__(**properties)
        self.rid, self.D = rid, D
        self.amount = None
        self.paid = None
        self.card = None
        self.amounts_panel.add_event_handler("x-chip", self._amount)
        self.paid_panel.add_event_handler("x-chip", self._paid)
        self._draw()

    def _draw(self):
        sym = self.D.get("symbol", "")
        self.amounts_panel.items = [{"label": "%s%s" % (sym, a), "value": a, "on": self.amount == a} for a in self.D["settings"]["amounts"]]
        choices = [("cash", "Cash"), ("terminal", "Card terminal")] + ([("free", "Gift from us")] if self.D.get("manager") else [])
        self.paid_panel.items = [{"label": t, "value": v, "on": self.paid == v} for v, t in choices]
        self.form_box.visible, self.done_box.visible = self.card is None, self.card is not None

    def _amount(self, value, **event_args):
        self.amount = value
        self.amount_box.text = value
        self._draw()

    def _paid(self, value, **event_args):
        self.paid = value
        self._draw()

    @handle("make_button", "click")
    def make_button_click(self, **event_args):
        r = anvil.server.call("issue_giftcard", self.rid, {"amount": self.amount_box.text, "paid": self.paid,
                                                           "to_name": self.to_box.text, "from_name": self.from_box.text,
                                                           "to_email": self.email_box.text, "message": self.message_box.text})
        if not r.get("ok"):
            self.message.visible = True
            self.message.text = r.get("error")
            return
        self.card = r["card"]
        self.dom_nodes["card"].innerHTML = giftcard.card_html(self.card)
        self.done_label.text = ("Emailed to %s. " % self.email_box.text if (self.email_box.text or "").strip() else "") + \
            "Print it, or write the code on a card: %s" % self.card["code_text"]
        self._draw()

    @handle("print_button", "click")
    def print_button_click(self, **event_args):
        giftcard.print_cards([self.card])

    @handle("cancel_button", "click")
    def cancel_button_click(self, **event_args):
        self.raise_event("x-close-alert", value=None)

    @handle("close_button", "click")
    def close_button_click(self, **event_args):
        self.raise_event("x-close-alert", value=self.card)
