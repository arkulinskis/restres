from anvil import *
import anvil.server

from ._anvil_designer import GiftDetailTemplate
from ... import giftcard, pp, state

KINDS = {"sold": "Sold", "bonus": "Bonus card made", "used": "Used", "void": "Cancelled", "refund": "Refunded",
         "restored": "Put back (refund failed)"}


class GiftDetail(GiftDetailTemplate):
    """One gift card for managers: the card, who bought it for whom, every use, and email / cancel / refund.
    Closes with True when something changed."""

    def __init__(self, rid, card_id, **properties):
        super().__init__(**properties)
        self.rid, self.card_id = rid, card_id
        self.changed = False
        self.card = state.call("get_giftcard_detail", rid, card_id)["card"]
        self._draw()

    def _draw(self):
        c = self.card
        self.dom_nodes["card"].innerHTML = giftcard.card_html(c)
        bits = [c["kind_text"]]
        if c.get("buyer_email"):
            bits.append("bought by " + c["buyer_email"])
        if c.get("to_email"):
            bits.append(("sent to " if c.get("sent") else "to be sent to ") + c["to_email"] +
                        (" on " + pp.fmt_date(c["send_on"]) if c.get("send_on") and not c.get("sent") else ""))
        self.who_label.text = " · ".join(bits)
        esc = giftcard.esc
        rows = "".join("<tr><td>%s</td><td>%s</td><td class='n'>%s%s</td><td class='n'>%s</td><td>%s</td></tr>" % (
            esc(pp.fmt_date(h["at"][:10], "short")), esc(KINDS.get(h["kind"], h["kind"])), "−" if h["minus"] else "",
            esc(h["amount_text"]), esc(h["balance_text"]), esc(" · ".join(x for x in (h["by"], h["note"]) if x)))
            for h in c.get("history") or [])
        self.dom_nodes["history"].innerHTML = ("<table><thead><tr><th>Day</th><th>What</th><th class='n'>Amount</th>"
                                               "<th class='n'>Left</th><th>Who / note</th></tr></thead><tbody>%s</tbody></table>" % rows)
        live = c["state"] != "void"
        self.acts_box.visible = live
        self.refund_button.visible = bool(c.get("refundable"))
        self.email_box.text = self.email_box.text or c.get("to_email") or c.get("buyer_email") or ""

    def _say(self, text, ok=True):
        self.message.visible = True
        self.message.role = "msg-ok" if ok else "msg-error"
        self.message.text = text

    @handle("resend_button", "click")
    def resend_button_click(self, **event_args):
        r = anvil.server.call("resend_giftcard", self.rid, self.card_id, self.email_box.text)
        self._say("Sent to %s." % r["sent_to"] if r.get("ok") else r.get("error"), r.get("ok"))

    def _void(self, refund):
        q = "Refund the buyer on Stripe and cancel this card?" if refund else "Cancel this card? It can't be used any more."
        if not confirm(q):
            return
        r = anvil.server.call("void_giftcard", self.rid, self.card_id, self.reason_box.text, refund)
        if r.get("ok"):
            self.card = r["card"]
            self.changed = True
            self._draw()
            # warning: the card is cancelled but Stripe didn't confirm the refund, so the owner has to look
            self._say(r.get("warning") or ("Refunded and cancelled." if refund else "Cancelled."), not r.get("warning"))
        else:
            self._say(r.get("error"), False)

    @handle("void_button", "click")
    def void_button_click(self, **event_args):
        self._void(False)

    @handle("refund_button", "click")
    def refund_button_click(self, **event_args):
        self._void(True)

    @handle("print_button", "click")
    def print_button_click(self, **event_args):
        r = anvil.server.call("lookup_giftcard", self.rid, self.card["code"]) if not self.card.get("url") else {"card": self.card}
        giftcard.print_cards([r.get("card") or self.card])

    @handle("close_button", "click")
    def close_button_click(self, **event_args):
        self.raise_event("x-close-alert", value=self.changed)
