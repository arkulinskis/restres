from anvil import *
import anvil.server
from anvil.js import window

from ._anvil_designer import GiftShopTemplate
from ... import giftcard, gift_i18n, i18n, pp, state

T = i18n.T
ERRORS = {"bad_amount": "gc_bad_amount", "bad_buyer": "gc_bad_buyer", "bad_to": "gc_bad_to", "bad_date": "gc_bad_date",
          "agree": "gc_need_agree"}


class GiftShop(GiftShopTemplate):
    """#giftcard/<slug>[/<lang>]: buy a gift card of the restaurant (Stripe Checkout on the restaurant's own account).
    #giftcard/<slug>/done/<order token>: where Stripe sends the buyer back; shows the card(s) once the payment is in.
    Works inside the website's gift card button pop-up (Public.embed_js, kind=gift)."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        state.heading(self.name_label, 1)
        a = list(args)
        self.slug = a[0] if a else ""
        self.token = a[2] if len(a) > 2 and a[1] == "done" else ""
        lang = ([x for x in a[1:] if x in i18n.TEXTS] or [None])[0]
        self.amount = None
        self.cards: list = []
        self.tries = 0
        self.D = anvil.server.call("get_gift_shop", self.slug)
        self.S = self.D.get("shop") or {}
        i18n.set_lang(lang or self.S.get("language") or "en")
        pp.html_class("pp-embedded", window.self != window.top)
        self.langs_panel.add_event_handler("x-chip", self._lang)
        self.amounts_panel.add_event_handler("x-chip", self._pick)
        for box, kind in ((self.your_name_box, "name"), (self.your_email_box, "email")):
            state.set_control_attr(box, "autocomplete", kind)
        self.when_picker.min_date = window.Date()
        self.done: dict = {}
        if self.token:
            self._check()
        self._draw()

    # ---------------------------------------------------------------- drawing
    def _money(self, n):
        n = float(n)
        return "%s%s" % (self.S.get("symbol", ""), ("%d" % n) if n == int(n) else ("%.2f" % n))

    def _draw(self):
        S = self.S
        self.name_label.text = S.get("name") or T("gc_missing")
        self.kind_label.text = T("gc_kind")
        langs = S.get("languages") or []
        self.langs_panel.visible = len(langs) > 1 and not self.token
        self.langs_panel.items = [{"label": l.upper(), "value": l, "on": l == i18n.lang(), "title": i18n.NAMES.get(l, l),
                                   "aria": i18n.NAMES.get(l, l)} for l in langs]
        # lost: a "done" link whose order the server doesn't know (mistyped or cut short), so waiting would never end
        lost = self.done.get("state") == "unknown"
        step = "done" if self.done.get("state") == "paid" else "problem" if lost else "wait" if self.token else \
            "buy" if self.D.get("ok") else "problem"
        self.problem_card.visible, self.buy_card.visible = step == "problem", step == "buy"
        self.wait_card.visible, self.done_card.visible = step == "wait", step == "done"
        if step == "problem" and lost:
            self.problem_title.text, self.problem_text.text = T("gc_not_found"), T("gc_not_found_t")
        elif step == "problem":
            missing = self.D.get("error") == "not_found"
            self.problem_title.text = T("gc_missing") if missing else T("gc_closed")
            self.problem_text.text = "" if missing else T("gc_closed_t")
        elif step == "buy":
            self._draw_buy()
        elif step == "wait":
            self.wait_title.text = T("gc_wait")
            self.wait_text.text = T("gc_wait_long") if self.tries > 8 or self.done.get("state") == "expired" else T("gc_wait_t")
        else:
            self._draw_done()

    def _draw_buy(self):
        S = self.S
        self.intro_label.text = T("gc_intro", r=S["name"])
        self.amount_cap.text = T("gc_amount")
        self.amounts_panel.items = [{"label": self._money(a), "value": a, "on": self.amount == a} for a in S["amounts"]] + \
            ([{"label": T("gc_other"), "value": "other", "on": self.amount == "other"}] if S.get("custom") else [])
        self.other_row.visible = self.amount == "other"
        self.other_cap.text = T("gc_range", a=self._money(S["min"]), b=self._money(S["max"]))
        b = S.get("bonus")
        self.bonus_label.visible = bool(b)
        if b:
            self.bonus_label.text = T("gc_bonus", e=self._money(b["every"]), g=self._money(b["give"]), f=pp.fmt_date(b["use_from"]))
        self.to_h.text, self.from_h.text = T("gc_to"), T("gc_from")
        self.to_name_cap.text, self.to_email_cap.text, self.to_hint.text = T("gc_to_name"), T("gc_to_email"), T("gc_to_hint")
        self.when_row.visible = bool((self.to_email_box.text or "").strip())
        self.when_cap.text, self.when_hint.text = T("gc_when"), T("gc_when_hint")
        self.message_cap.text = T("gc_message")
        self.your_name_cap.text, self.your_email_cap.text = T("gc_your_name"), T("gc_your_email")
        self.agree_box.text = T("gc_agree")
        v = self._value()
        self.pay_button.text = T("gc_pay", v=self._money(v)) if v else T("gc_pay", v="").strip()
        self.secure_label.text = T("gc_secure", r=S["name"])
        self.dom_nodes["terms_h"].textContent = T("gc_terms")
        self.dom_nodes["terms_text"].textContent = S.get("terms") or ""
        window.document.title = "%s · %s" % (T("gc_kind"), S["name"])

    def _draw_done(self):
        D = self.done
        to = D.get("to_email") or ""
        self.done_title.text = T("gc_thanks")
        if to and D.get("send_on") and D["send_on"] > pp.today_iso():
            self.done_text.text = T("gc_sent_later", e=to, d=pp.fmt_date(D["send_on"]))
        elif to:
            self.done_text.text = T("gc_sent_now", e=to)
        else:
            self.done_text.text = T("gc_sent_self")
        self.cards = D.get("cards") or []
        self.dom_nodes["cards"].innerHTML = "".join(giftcard.card_html(c) for c in self.cards)
        self.open_label.text, self.print_button.text, self.book_label.text = T("gc_open"), T("gc_print"), T("gc_book")
        if self.cards:
            state.set_attr(self.open_link, "href", "#gift/" + self.cards[0]["code"])
        state.set_attr(self.book_link, "href", pp.book_url(self.slug))

    # ---------------------------------------------------------------- buying
    def _value(self):
        if self.amount == "other":
            try:
                return float(str(self.other_box.text or "").replace(",", "."))
            except ValueError:
                return None
        return self.amount

    def _pick(self, value, **event_args):
        self.amount = value
        self.error_label.visible = False
        self._draw_buy()
        if value == "other":
            self.other_box.focus()

    @handle("other_box", "change")
    def other_box_change(self, **event_args):
        v = self._value()
        self.pay_button.text = T("gc_pay", v=self._money(v)) if v else T("gc_pay", v="").strip()

    @handle("to_email_box", "change")
    def to_email_box_change(self, **event_args):
        self.when_row.visible = bool((self.to_email_box.text or "").strip())

    def _lang(self, value, **event_args):
        i18n.set_lang(value)
        self._draw()

    def _fail(self, key):
        self.error_label.visible = True
        self.error_label.text = T(ERRORS[key]) if key in ERRORS else key
        self.pay_button.enabled = True

    @handle("pay_button", "click")
    def pay_button_click(self, **event_args):
        S, v = self.S, self._value()
        if not v or not (S["min"] <= v <= S["max"]) and self.amount == "other":
            return self._fail("bad_amount")
        if not (self.your_name_box.text or "").strip() or "@" not in (self.your_email_box.text or ""):
            return self._fail("bad_buyer")
        if not self.agree_box.checked:
            return self._fail("agree")
        to_email = (self.to_email_box.text or "").strip()
        when = self.when_picker.date if to_email else None
        self.pay_button.enabled = False
        self.pay_button.text = T("gc_paying")
        r = anvil.server.call("start_gift_checkout", self.slug, {
            "amount": v, "to_name": self.to_name_box.text, "to_email": to_email, "message": self.message_box.text,
            "send_on": when.isoformat() if when else "", "buyer_name": self.your_name_box.text,
            "buyer_email": self.your_email_box.text, "agree": True, "lang": i18n.lang()})
        if not r.get("ok"):
            self._draw_buy()
            return self._fail(r.get("error") or "")
        # Stripe's page can't open inside an iframe: the gift card pop-up on a website goes to the top window
        if window.self != window.top:
            window.open(r["url"], "_top")
        else:
            window.location.href = r["url"]

    # ---------------------------------------------------------------- back from Stripe
    def _check(self):
        self.done = anvil.server.call("gift_order_status", self.token)
        self.tries += 1
        if self.done.get("state") == "waiting" and self.tries <= 30:
            window.setTimeout(self._again, 2000 if self.tries < 10 else 5000)

    def _again(self):
        self._check()
        self._draw()

    @handle("print_button", "click")
    def print_button_click(self, **event_args):
        giftcard.print_cards(self.cards)
