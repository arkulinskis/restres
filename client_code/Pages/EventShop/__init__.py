from anvil import *
import anvil.server
from anvil.js import window

from ._anvil_designer import EventShopTemplate
from ... import i18n, pp, state, ticket_i18n  # noqa: F401 (ticket_i18n adds the texts)

T = i18n.T
ERRORS = {"bad_qty": "tk_bad_qty", "bad_buyer": "tk_bad_buyer", "agree": "tk_need_agree", "sold_out": "tk_too_many", "closed": "tk_closed"}


class EventShop(EventShopTemplate):
    """#tickets/<slug>/<event id>[/<lang>]: buy tickets for an event (Stripe Checkout on the restaurant's own account,
    Tickets.start_ticket_checkout). Shows the event, its set menu and the price. #tickets/<slug>/<event>/done/<token>:
    where Stripe sends the buyer back; shows the ticket (code + QR) once the payment is in."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        state.heading(self.name_label, 1)
        a = list(args)
        self.slug = a[0] if a else ""
        self.eid = a[1] if len(a) > 1 else ""
        self.token = a[3] if len(a) > 3 and a[2] == "done" else ""
        lang = ([x for x in a[2:] if x in i18n.TEXTS] or [None])[0]
        self.qty, self.tries, self.done = None, 0, {}
        self.D = anvil.server.call("get_event_shop", self.slug, self.eid)
        self.E = self.D.get("event") or {}
        i18n.set_lang(lang or (self.E.get("restaurant") or {}).get("language") or "en")
        pp.html_class("pp-embedded", window.self != window.top)
        self.langs_panel.add_event_handler("x-chip", self._lang)
        self.qty_panel.add_event_handler("x-chip", self._pick)
        for box, kind in ((self.your_name_box, "name"), (self.your_email_box, "email")):
            state.set_control_attr(box, "autocomplete", kind)
        if self.token:
            self._check()
        self._draw()

    def _money(self, cents):
        n = (cents or 0) / 100.0
        return "%s%s" % (self.E.get("symbol", ""), ("%d" % n) if n == int(n) else ("%.2f" % n))

    def _draw(self):
        E = self.E
        R = E.get("restaurant") or {}
        self.name_label.text = R.get("name") or T("tk_missing")
        self.kind_label.text = T("tk_kind")
        langs = R.get("languages") or []
        self.langs_panel.visible = len(langs) > 1 and not self.token
        self.langs_panel.items = [{"label": l.upper(), "value": l, "on": l == i18n.lang(), "title": i18n.NAMES.get(l, l),
                                   "aria": i18n.NAMES.get(l, l)} for l in langs]
        self.event_card.visible = bool(E)
        if E:
            self.ev_title.text = E["title"]
            self.ev_when.text = "%s · %s–%s" % (pp.fmt_date(E["date"]), E["start"], E["end"])
            self.ev_desc.text, self.ev_desc.visible = E.get("description") or "", bool(E.get("description"))
            src = pp.thumb(E.get("photo"))
            self.img.visible = bool(src)
            if src:
                state.set_attr(self.img, "src", src)
            m = E.get("menu")
            self.menu_box.visible = bool(m)
            if m:
                self.menu_cap.text = T("tk_menu")
                self.menu_title.text = m["title"] + ((" · %s" % m["price"]) if m.get("price") else "")
                self.menu_desc.text, self.menu_desc.visible = m.get("description") or "", bool(m.get("description"))
            self.ev_note.text, self.ev_note.visible = E.get("note") or "", bool(E.get("note"))
            window.document.title = "%s · %s" % (E["title"], R.get("name") or "")
        # lost: a "done" link whose order the server doesn't know (mistyped or cut short), so waiting would never end
        lost = self.done.get("state") == "unknown"
        step = "done" if self.done.get("state") == "paid" else "problem" if lost else "wait" if self.token else \
            "buy" if self.D.get("ok") else "problem"
        self.problem_card.visible, self.buy_card.visible = step == "problem", step == "buy"
        self.wait_card.visible, self.done_card.visible = step == "wait", step == "done"
        if step == "problem" and lost:
            self.problem_title.text, self.problem_text.text = T("tk_not_found"), T("tk_not_found_t")
        elif step == "problem":
            err = self.D.get("error")
            self.problem_title.text = T({"not_found": "tk_missing", "sold_out": "tk_sold_out"}.get(err, "tk_closed"))
            self.problem_text.text = "" if err == "not_found" else T("tk_sold_out_t" if err == "sold_out" else "tk_closed_t")
        elif step == "buy":
            self._draw_buy()
        elif step == "wait":
            self.wait_title.text = T("tk_wait")
            self.wait_text.text = T("tk_wait_long") if self.tries > 8 or self.done.get("state") == "expired" else T("tk_wait_t")
        else:
            t = self.done["ticket"]
            self.done_title.text, self.done_text.text = T("tk_thanks"), T("tk_sent")
            self.dom_nodes["qr"].innerHTML = pp.qr_svg(t["url"], 160)
            self.code_label.text = t["code_text"]
            self.guests_label.text = T("tk_guest") if t["qty"] == 1 else T("tk_guests", n=t["qty"])
            self.open_label.text = T("tk_open")
            state.set_attr(self.open_link, "href", "#ticket/" + t["code"])

    def _draw_buy(self):
        E = self.E
        self.price_label.text = T("tk_price", p=E["price_text"])
        self.left_label.text = T("tk_left", n=E["left"])
        self.qty_cap.text = T("tk_how_many")
        top = max(1, min(int(E.get("max_per_order") or 10), int(E.get("left") or 0)))
        self.qty_panel.items = [{"label": str(n), "value": n, "on": self.qty == n} for n in range(1, top + 1)]
        self.your_name_cap.text, self.your_email_cap.text = T("tk_your_name"), T("tk_your_email")
        self.agree_box.text = T("tk_agree")
        self.pay_button.text = T("tk_pay", v=self._money(E["price"] * self.qty)) if self.qty else T("tk_pay", v="").strip()
        self.secure_label.text = T("tk_secure", r=(E.get("restaurant") or {}).get("name") or "")

    def _pick(self, value, **event_args):
        self.qty = value
        self.error_label.visible = False
        self._draw_buy()

    def _lang(self, value, **event_args):
        i18n.set_lang(value)
        self._draw()

    def _fail(self, key):
        self.error_label.visible = True
        self.error_label.text = T(ERRORS[key]) if key in ERRORS else key
        self.pay_button.enabled = True

    @handle("pay_button", "click")
    def pay_button_click(self, **event_args):
        if not self.qty:
            return self._fail("bad_qty")
        if not (self.your_name_box.text or "").strip() or "@" not in (self.your_email_box.text or ""):
            return self._fail("bad_buyer")
        if not self.agree_box.checked:
            return self._fail("agree")
        self.pay_button.enabled = False
        self.pay_button.text = T("tk_paying")
        r = anvil.server.call("start_ticket_checkout", self.slug, self.eid, {
            "qty": self.qty, "buyer_name": self.your_name_box.text, "buyer_email": self.your_email_box.text, "agree": True,
            "lang": i18n.lang()})
        if not r.get("ok"):
            self._draw_buy()
            return self._fail(r.get("error") or "")
        if window.self != window.top:
            window.open(r["url"], "_top")
        else:
            window.location.href = r["url"]

    def _check(self):
        self.done = anvil.server.call("ticket_order_status", self.token)
        self.tries += 1
        if self.done.get("state") == "waiting" and self.tries <= 30:
            window.setTimeout(self._again, 2000 if self.tries < 10 else 5000)

    def _again(self):
        self._check()
        self._draw()
