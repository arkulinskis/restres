from anvil import *
import anvil.server
from anvil.js import window

from ._anvil_designer import GiftViewTemplate
from ... import giftcard, gift_i18n, i18n, pp, state

T = i18n.T


class GiftView(GiftViewTemplate):
    """#gift/<code>: the gift card for whoever has it (the email's button, the QR code). Printable.
    Signed-in staff of the restaurant get a box to take money off it, so scanning the QR code with the phone's own
    camera is all a waiter needs."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        self.code = args[0] if args else ""
        self.D = anvil.server.call("get_gift_card", self.code)
        card = self.D.get("card") or {}
        i18n.set_lang((card.get("restaurant") or {}).get("language") or "en")
        self._draw()

    def _draw(self):
        D = self.D
        ok = bool(D.get("ok"))
        self.problem_card.visible, self.card_box.visible = not ok, ok
        if not ok:
            self.problem_title.text, self.problem_text.text = T("gc_not_found"), T("gc_not_found_t")
            return
        c = D["card"]
        R = c["restaurant"]
        self.dom_nodes["card"].innerHTML = giftcard.card_html(c, big=True)
        self.show_label.text = T("gc_show")
        self.staff_card.visible = bool(D.get("staff")) and c["state"] == "active"
        self.print_button.text, self.book_label.text = T("gc_print"), T("gc_book")
        state.set_attr(self.book_link, "href", pp.book_url(R["slug"]))
        self.dom_nodes["terms_h"].textContent = T("gc_terms")
        self.dom_nodes["terms_text"].textContent = c.get("terms") or ""
        window.document.title = "%s · %s" % (T("gc_kind"), R["name"])

    def _use(self, amount):
        # one at a time: a second tap while the server answers would take the money twice
        if getattr(self, "_busy", False):
            return
        self._busy = True
        self.use_button.enabled = self.all_button.enabled = False
        try:
            self._take(amount)
        finally:
            self._busy = False
            self.use_button.enabled = self.all_button.enabled = True

    def _take(self, amount):
        r = anvil.server.call("redeem_giftcard", self.D["rid"], self.code, amount)
        self.use_msg.visible = True
        if r.get("ok"):
            self.D["card"] = r["card"]
            self.amount_box.text = ""
            self._draw()
            self.use_msg.visible = True
            self.use_msg.role = "msg-ok"
            self.use_msg.text = "%s taken off. %s left on the card." % (r["taken"], r["card"]["balance_text"])
        else:
            self.use_msg.role = "msg-error"
            self.use_msg.text = r.get("error") or "That didn't work."

    @handle("use_button", "click")
    def use_button_click(self, **event_args):
        self._use(self.amount_box.text)

    @handle("all_button", "click")
    def all_button_click(self, **event_args):
        self._use(self.D["card"]["balance"] / 100.0)

    @handle("print_button", "click")
    def print_button_click(self, **event_args):
        giftcard.print_cards([self.D["card"]])
