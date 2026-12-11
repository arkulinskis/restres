from anvil import *
import anvil.server
from anvil.js import window

from ._anvil_designer import GiftCardsTemplate
from ... import giftcard, gift_i18n, i18n, pp, router, state

CURRENCIES = [("Euro (€)", "eur"), ("Canadian dollar ($)", "cad"), ("US dollar ($)", "usd"), ("Pound (£)", "gbp"),
              ("Swiss franc", "chf"), ("Swedish krona", "sek"), ("Norwegian krone", "nok")]
EXPIRY = [("No expiry date", 0), ("6 months", 6), ("12 months", 12), ("24 months", 24), ("36 months", 36)]
BACK = {"connected": ("Stripe is connected. You can sell gift cards online now.", "ok"),
        "connect-cancelled": ("Stripe wasn't connected (you went back). Press Connect Stripe to try again.", "error"),
        "connect-failed": ("Stripe couldn't be connected. Try again, or write to us with Submit feedback.", "error"),
        "connect-expired": ("That Stripe link had expired. Press Connect Stripe again.", "error")}


class GiftCards(GiftCardsTemplate):
    """#giftcards/<rid>[/<back from Stripe>]: gift cards. Everyone: take a card (find by code or scan, then take an
    amount off) and sell one at the till. Managers: totals, settings, the card list (Dialogs/GiftDetail). Owner:
    connect the restaurant's Stripe account (GiftCards.connect_stripe -> Stripe -> /_/api/stripe/connect -> back here)."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        i18n.set_lang("en")
        self.rid = args[0]
        self.card = None
        self.D = anvil.server.call("get_giftcards", self.rid)
        self.currency_dd.items, self.expiry_dd.items = CURRENCIES, EXPIRY
        self.cards_panel.add_event_handler("x-open", self._open)
        state.set_control_attr(self.code_box, "autocapitalize", "characters")
        state.set_control_attr(self.code_box, "aria-label", "Gift card code")
        self.scan_button.visible = bool(window.PP.canScan())
        self._fill()
        self._draw()
        self._show_found()
        if len(args) > 1 and args[1] in BACK:
            msg, kind = BACK[args[1]]
            state.toast(msg, kind)
            router.replace("giftcards", self.rid)

    # ---------------------------------------------------------------- drawing
    def _draw(self):
        D = self.D
        self.rnav.show(D["nav"])
        m = D["manager"]
        self.stats_box.visible = self.online_box.visible = self.settings_box.visible = m
        self.list_box.visible = m
        if m and D.get("totals"):
            t = D["totals"]
            self.n_cards.text, self.n_sold.text, self.n_used.text, self.n_left.text = str(t["count"]), t["sold"], t["used"], t["left"]
        self.platform_off.visible = not D["platform"] and not D["connected"]
        self.connect_box.visible = D["platform"] and not D["connected"]
        self.connect_button.visible = D["owner"]
        self.owner_note.visible = not D["owner"]
        self.connected_box.visible = D["connected"]
        if D["connected"]:
            # charges False: Stripe says this account can't take payments yet (a new account not fully set up)
            self.connected_label.text = ("Stripe connected (account …%s). " % D["account"]) + (
                "It can't take payments yet: finish setting up your account at stripe.com, then open this page again. "
                "Until then cards are sold at the till only." if not D.get("charges", True) else
                "Guests can buy cards online." if D["selling"] else "Online sales are switched off below.")
            self.shop_url_label.text = D["shop_url"]
            state.set_attr(self.shop_link, "href", D["shop_url"])
            state.set_attr(self.elements_link, "href", router.href("elements", self.rid) + "#el-gift")
        self.disconnect_button.visible = D["owner"]
        self.cards_panel.items = [dict(c, _rid=self.rid) for c in D.get("cards") or []]
        self.empty_label.visible = not D.get("cards")
        self.empty_label.text = "No cards match." if (self.search_box.text or "").strip() else "No gift cards yet."

    def _fill(self):
        s = self.D["settings"]
        self.on_box.checked = bool(s["on"])
        self.amounts_box.text = ", ".join(str(a) for a in s["amounts"])
        self.currency_dd.selected_value = s["currency"]
        self.custom_box.checked = bool(s["custom"])
        self.min_box.text, self.max_box.text = s["min"], s["max"]
        self.expiry_dd.selected_value = s["expiry_months"]
        self.terms_box.text = s["terms"]
        self.terms_hint.text = "Always on the card: " + self.D.get("default_terms", "")
        b = s.get("bonus") or {}
        self.bonus_box.checked = bool(b.get("on"))
        self.every_box.text, self.give_box.text = b.get("every", ""), b.get("give", "")
        import datetime
        for picker, key in ((self.from_picker, "from"), (self.to_picker, "to"), (self.until_picker, "until")):
            picker.date = datetime.date.fromisoformat(b[key]) if b.get(key) else None

    # ---------------------------------------------------------------- taking a card
    def _show_found(self):
        c = self.card
        self.found_box.visible = c is not None
        if c is None:
            return
        self.dom_nodes["found_card"].innerHTML = giftcard.card_html(c, qr=False)
        self.use_row.visible = c["state"] == "active"
        if c["state"] == "active":
            self.amount_box.focus()
        self.use_msg.visible = False

    def _find(self, code):
        self.use_msg.visible = False
        r = anvil.server.call("lookup_giftcard", self.rid, code)
        self.find_msg.visible = not r.get("ok")
        if not r.get("ok"):
            self.find_msg.text = r.get("error") or "Not found."
            self.card = None
        else:
            self.card = r["card"]
            self.code_box.text = r["card"]["code_text"]
        self._show_found()

    @handle("find_button", "click")
    def find_button_click(self, **event_args):
        self._find(self.code_box.text)

    @handle("code_box", "pressed_enter")
    def code_box_pressed_enter(self, **event_args):
        self._find(self.code_box.text)

    @handle("scan_button", "click")
    def scan_button_click(self, **event_args):
        window.PP.scanQr(self._scanned)

    def _scanned(self, text):
        self.code_box.text = str(text)
        self._find(str(text))

    def _use(self, amount):
        # one at a time: a second tap (or Enter, then the button) while the server answers would take the money twice
        card = self.card
        if card is None or getattr(self, "_busy", False):
            return
        self._busy = True
        self.use_button.enabled = self.all_button.enabled = False
        try:
            self._take(card, amount)
        finally:
            self._busy = False
            self.use_button.enabled = self.all_button.enabled = True

    def _take(self, card, amount):
        r = anvil.server.call("redeem_giftcard", self.rid, card["code"], amount)
        self.use_msg.visible = True
        if r.get("ok"):
            self.card = r["card"]
            self.amount_box.text = ""
            self._show_found()
            self.use_msg.visible = True
            self.use_msg.role = "msg-ok"
            self.use_msg.text = "%s taken off. %s left on the card." % (r["taken"], r["card"]["balance_text"])
            if self.D["manager"]:
                self.D = anvil.server.call("get_giftcards", self.rid, (self.search_box.text or "").strip() or None)
                self._draw()
        else:
            self.use_msg.role = "msg-error"
            self.use_msg.text = r.get("error") or "That didn't work."

    @handle("use_button", "click")
    def use_button_click(self, **event_args):
        self._use(self.amount_box.text)

    @handle("amount_box", "pressed_enter")
    def amount_box_pressed_enter(self, **event_args):
        self._use(self.amount_box.text)

    @handle("all_button", "click")
    def all_button_click(self, **event_args):
        if self.card:
            self._use(self.card["balance"] / 100.0)

    @handle("sell_button", "click")
    def sell_button_click(self, **event_args):
        from ...Dialogs.GiftSell import GiftSell
        alert(GiftSell(self.rid, self.D), large=True, buttons=[], dismissible=True, role="app-dialog")
        self._reload()

    # ---------------------------------------------------------------- online
    @handle("connect_button", "click")
    def connect_button_click(self, **event_args):
        r = state.call("connect_stripe", self.rid)
        if r:
            window.location.href = r["url"]

    @handle("disconnect_button", "click")
    def disconnect_button_click(self, **event_args):
        if confirm("Disconnect Stripe? Guests can't buy cards online until you connect it again. Cards already sold keep working."):
            r = state.call("disconnect_stripe", self.rid)
            if r:
                self.D = r
                self._draw()

    @handle("shop_copy", "click")
    def shop_copy_click(self, **event_args):
        pp.copy(self.D["shop_url"], "Gift card link")

    @handle("shop_qr", "click")
    def shop_qr_click(self, **event_args):
        pp.qr_png(self.D["shop_url"], "gift-card-qr.png", "Gift cards")

    # ---------------------------------------------------------------- settings and list
    @handle("save_button", "click")
    def save_button_click(self, **event_args):
        d = lambda p: p.date.isoformat() if p.date else ""
        data = {"on": self.on_box.checked, "amounts": [a.strip() for a in (self.amounts_box.text or "").split(",")],
                "custom": self.custom_box.checked, "min": self.min_box.text, "max": self.max_box.text,
                "currency": self.currency_dd.selected_value, "expiry_months": self.expiry_dd.selected_value,
                "terms": self.terms_box.text,
                "bonus": {"on": self.bonus_box.checked, "every": self.every_box.text, "give": self.give_box.text,
                          "from": d(self.from_picker), "to": d(self.to_picker), "until": d(self.until_picker)}}
        r = anvil.server.call("save_giftcard_settings", self.rid, data)
        self.save_msg.visible = not r.get("ok")
        if r.get("ok"):
            self.D = dict(r, cards=self.D.get("cards"))
            self._fill()
            self._draw()
            state.toast("Saved", "ok")
        else:
            self.save_msg.text = r.get("error")

    def _reload(self):
        self.D = anvil.server.call("get_giftcards", self.rid, (self.search_box.text or "").strip() or None)
        self._draw()

    @handle("search_button", "click")
    def search_button_click(self, **event_args):
        self._reload()

    @handle("search_box", "pressed_enter")
    def search_box_pressed_enter(self, **event_args):
        self._reload()

    def _open(self, card, **event_args):
        from ...Dialogs.GiftDetail import GiftDetail
        if alert(GiftDetail(self.rid, card["id"]), large=True, buttons=[], dismissible=True, role="app-dialog"):
            self._reload()
