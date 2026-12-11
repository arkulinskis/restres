from anvil import *
import anvil.server
from anvil.js import window

from ._anvil_designer import GiftSellTemplate
from ... import giftcard, pp, state


class GiftSell(GiftSellTemplate):
    """Sell a gift card at the till (GiftCards.issue_giftcard): value, how it's paid (cash / card terminal / card now on
    Stripe when the restaurant's Stripe is connected; managers can also give one away), optional names, emails and
    message. "Card now (Stripe)" opens a payment (GiftCards.start_till_payment): the customer scans the QR code and pays
    on their phone, or pays on this device in a new tab; pay_timer asks till_payment_status until it's paid. The customer
    and the restaurant get the card + invoice by email. Then the card with its code, to print. Closes with the card or
    None. D = the Gift cards page's data (amounts, symbol, manager, connected, platform)."""

    def __init__(self, rid, D, **properties):
        super().__init__(**properties)
        self.rid, self.D = rid, D
        self.amount = None
        self.paid = None
        self.card = None
        self.pay: dict = {}  # the open Stripe payment: {"token", "url"}
        self.amounts_panel.add_event_handler("x-chip", self._amount)
        self.paid_panel.add_event_handler("x-chip", self._paid)
        self._draw()

    def _draw(self):
        sym = self.D.get("symbol", "")
        self.amounts_panel.items = [{"label": "%s%s" % (sym, a), "value": a, "on": self.amount == a} for a in self.D["settings"]["amounts"]]
        choices = [("cash", "Cash"), ("terminal", "Card terminal")]
        if self.D.get("connected") and self.D.get("charges", True):  # charges False: Stripe can't take payments yet
            choices.append(("stripe", "Card now (Stripe)"))
        if self.D.get("manager"):
            choices.append(("free", "Gift from us"))
        self.paid_panel.items = [{"label": t, "value": v, "on": self.paid == v} for v, t in choices]
        self.make_button.text = "Take the payment" if self.paid == "stripe" else "Make the card"
        self.form_box.visible = self.card is None and not self.pay
        self.pay_box.visible = self.card is None and bool(self.pay)
        self.done_box.visible = self.card is not None

    def _amount(self, value, **event_args):
        self.amount = value
        self.amount_box.text = value
        self._draw()

    def _paid(self, value, **event_args):
        self.paid = value
        self._draw()

    def _data(self):
        return {"amount": self.amount_box.text, "paid": self.paid, "to_name": self.to_box.text, "from_name": self.from_box.text,
                "buyer_email": self.buyer_box.text, "to_email": self.email_box.text, "message": self.message_box.text}

    def _fail(self, text):
        self.message.visible = True
        self.message.text = text

    @handle("make_button", "click")
    def make_button_click(self, **event_args):
        # a second tap while the server answers would make a second card for the same payment
        if getattr(self, "_busy", False):
            return
        self._busy = True
        self.make_button.enabled = False
        try:
            self._make()
        finally:
            self._busy = False
            self.make_button.enabled = True

    def _make(self):
        self.message.visible = False
        if self.paid == "stripe":
            r = anvil.server.call("start_till_payment", self.rid, self._data())
            if not r.get("ok"):
                return self._fail(r.get("error"))
            self.pay = {"token": r["token"], "url": r["url"]}
            self.pay_amount.text = "%s%s gift card" % (self.D.get("symbol", ""), (self.amount_box.text or "").strip())
            self.dom_nodes["qr"].innerHTML = pp.qr_svg(r["url"], 200)
            self.pay_status.text = "Waiting for the payment…"
            self.pay_timer.interval = 3
            self._draw()
            return
        r = anvil.server.call("issue_giftcard", self.rid, self._data())
        if not r.get("ok"):
            return self._fail(r.get("error"))
        self._show(r["card"])

    def _show(self, card, emailed=""):
        self.card = card
        self.pay_timer.interval = 0
        self.dom_nodes["card"].innerHTML = giftcard.card_html(card)
        sent = [e for e in ((self.buyer_box.text or "").strip(), (self.email_box.text or "").strip()) if e]
        if emailed and emailed.lower() not in [e.lower() for e in sent]:
            sent.insert(0, emailed)
        bits = []
        if self.pay:
            bits.append("Paid on Stripe.")
        if sent:
            bits.append("Emailed to %s." % " and ".join(dict.fromkeys(sent)))
        if self.paid != "free":
            bits.append("The restaurant got the invoice by email.")
        bits.append("Print it, or write the code on a card: %s" % card["code_text"])
        self.done_label.text = " ".join(bits)
        self._draw()

    # ---------------------------------------------------------------- Card now (Stripe)
    @handle("here_button", "click")
    def here_button_click(self, **event_args):
        window.open(self.pay["url"], "_blank", "noopener")

    @handle("pay_timer", "tick")
    def pay_timer_tick(self, **event_args):
        if not self.pay:
            self.pay_timer.interval = 0
            return
        try:
            r = anvil.server.call_s("till_payment_status", self.rid, self.pay["token"])
        except Exception:  # offline for a moment: the next tick tries again
            return
        if r.get("state") == "paid":
            self._show(r["card"], r.get("emailed", ""))
        elif r.get("state") in ("expired", "cancelled"):
            self.pay_timer.interval = 0
            self.pay = {}
            self._fail("The payment page closed without a payment. Try again, or choose another way to pay.")
            self._draw()

    @handle("pay_cancel", "click")
    def pay_cancel_click(self, **event_args):
        self.pay_timer.interval = 0
        r = anvil.server.call("cancel_till_payment", self.rid, self.pay["token"])
        if r.get("state") == "paid":
            return self._show(r["card"], r.get("emailed", ""))
        self.pay = {}
        # still_open: Stripe didn't answer, so its page couldn't be closed and stays payable for up to half an hour
        self._fail("Nothing was charged, but the payment page couldn't be closed. If the customer still pays on it, the card "
                   "is made and emailed, and you get the invoice." if r.get("still_open") else "Payment cancelled: nothing was charged.")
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
