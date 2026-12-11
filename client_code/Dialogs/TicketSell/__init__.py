from anvil import *
import anvil.server
from anvil.js import window

from ._anvil_designer import TicketSellTemplate
from ... import pp


class TicketSell(TicketSellTemplate):
    """Sell tickets for an event at the restaurant (Tickets.sell_tickets / start_ticket_till), the same way as gift cards:
    cash, card terminal, card now on Stripe (QR code on the customer's phone, or this device), or free (managers). The
    customer gets the ticket + invoice by email when they give an email; the restaurant gets the invoice. Closes with
    True when tickets were made. event = an event view (with tickets), till = Stripe connected, manager = may give away."""

    def __init__(self, rid, event, till=False, manager=False, **properties):
        super().__init__(**properties)
        self.rid, self.event, self.till, self.manager = rid, event, till, manager
        self.tk = event.get("tickets") or {}
        self.qty, self.paid, self.ticket, self.pay = None, None, None, {}
        self.title_label.text = "Sell tickets · %s" % event["title"]
        self.info_label.text = "%s · %s · %s each · %d left" % (pp.fmt_date(event["date"]), event["start"], self.tk.get("price_text") or "",
                                                               self.tk.get("left") or 0)
        self.qty_panel.add_event_handler("x-chip", self._qty)
        self.paid_panel.add_event_handler("x-chip", self._paid)
        self._draw()

    def _n(self):
        try:
            return max(0, int(self.qty_box.text or 0))
        except ValueError:
            return 0

    def _draw(self):
        self.qty_panel.items = [{"label": str(n), "value": n, "on": self.qty == n} for n in range(1, 7)]
        choices = [("cash", "Cash"), ("terminal", "Card terminal")]
        if self.till:
            choices.append(("stripe", "Card now (Stripe)"))
        if self.manager:
            choices.append(("free", "Free (guest of the house)"))
        self.paid_panel.items = [{"label": t, "value": v, "on": self.paid == v} for v, t in choices]
        n = self._n()
        price = (self.tk.get("price") or 0) / 100.0
        sym = self.tk.get("symbol") or ""
        self.total_label.visible = bool(n)
        self.total_label.text = "Total: %s%s" % (sym, ("%g" % (0 if self.paid == "free" else n * price)))
        self.make_button.text = "Take the payment" if self.paid == "stripe" else "Make the tickets"
        self.form_box.visible = self.ticket is None and not self.pay
        self.pay_box.visible = self.ticket is None and bool(self.pay)
        self.done_box.visible = self.ticket is not None

    def _qty(self, value, **event_args):
        self.qty = value
        self.qty_box.text = value
        self._draw()

    @handle("qty_box", "change")
    def qty_box_change(self, **event_args):
        self.qty = self._n()
        self._draw()

    def _paid(self, value, **event_args):
        self.paid = value
        self._draw()

    def _data(self):
        return {"qty": self._n(), "paid": self.paid, "buyer_name": self.name_box.text or "", "buyer_email": self.email_box.text or ""}

    def _fail(self, text):
        self.message.visible, self.message.text = True, text

    @handle("make_button", "click")
    def make_button_click(self, **event_args):
        # a second tap while the server answers would make the tickets twice for one payment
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
        if not self.paid:
            return self._fail("Say how it was paid.")
        if self.paid == "stripe":
            r = anvil.server.call("start_ticket_till", self.rid, self.event["id"], self._data())
            if not r.get("ok"):
                return self._fail(r.get("error"))
            self.pay = {"token": r["token"], "url": r["url"]}
            self.pay_amount.text = "%d × %s" % (self._n(), self.event["title"])
            self.dom_nodes["qr"].innerHTML = pp.qr_svg(r["url"], 200)
            self.pay_timer.interval = 3
            self._draw()
            return
        r = anvil.server.call("sell_tickets", self.rid, self.event["id"], self._data())
        if not r.get("ok"):
            return self._fail(r.get("error"))
        self._show(r["ticket"])

    def _show(self, t, emailed=""):
        self.ticket = t
        self.pay_timer.interval = 0
        self.dom_nodes["done_qr"].innerHTML = pp.qr_svg(t["url"], 160)
        self.done_code.text = t["code_text"]
        sent = emailed or (self.email_box.text or "").strip()
        self.done_label.text = " ".join(x for x in [
            "%d ticket%s for %s." % (t["qty"], "" if t["qty"] == 1 else "s", self.event["title"]),
            "Paid on Stripe." if self.pay else "",
            ("Emailed to %s with the invoice." % sent) if sent else "No email given: show the guest this code, or let them scan it.",
            "Guests show the code at the door."] if x)
        self._draw()

    @handle("here_button", "click")
    def here_button_click(self, **event_args):
        window.open(self.pay["url"], "_blank", "noopener")

    @handle("pay_timer", "tick")
    def pay_timer_tick(self, **event_args):
        if not self.pay:
            self.pay_timer.interval = 0
            return
        try:
            r = anvil.server.call_s("ticket_till_status", self.rid, self.pay["token"])
        except Exception:
            return
        if r.get("state") == "paid":
            self._show(r["ticket"], r.get("emailed", ""))
        elif r.get("state") in ("expired", "cancelled"):
            self.pay_timer.interval = 0
            self.pay = {}
            self._fail("The payment page closed without a payment. Try again, or choose another way to pay.")
            self._draw()

    @handle("pay_cancel", "click")
    def pay_cancel_click(self, **event_args):
        self.pay_timer.interval = 0
        r = anvil.server.call("cancel_ticket_till", self.rid, self.pay["token"])
        if r.get("state") == "paid":
            return self._show(r["ticket"], r.get("emailed", ""))
        self.pay = {}
        # still_open: Stripe didn't answer, so its page couldn't be closed and stays payable for up to half an hour
        self._fail("Nothing was charged, but the payment page couldn't be closed. If the customer still pays on it, the tickets "
                   "are made and emailed, and you get the invoice." if r.get("still_open") else "Payment cancelled: nothing was charged.")
        self._draw()

    @handle("cancel_button", "click")
    def cancel_button_click(self, **event_args):
        self.raise_event("x-close-alert", value=None)

    @handle("close_button", "click")
    def close_button_click(self, **event_args):
        self.raise_event("x-close-alert", value=True)
