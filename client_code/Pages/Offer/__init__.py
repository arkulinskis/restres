from anvil import *
import anvil.server

from ._anvil_designer import OfferTemplate
from ... import i18n, pp, router, state

T = i18n.T


class Offer(OfferTemplate):
    """#offer/<token>: the link in a waitlist offer (server: Waitlist.get_offer). Shows the table that is free right now;
    "Take this table" books it, if nobody was quicker. No account: the token in the link is the key."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        state.heading(self.name_label, 1)
        self.token = args[0] if args else ""
        self.D = anvil.server.call("get_offer", self.token)
        i18n.set_lang(self.D.get("language") or "en")
        self._draw()

    def _draw(self):
        D = self.D
        R, status, free = D.get("restaurant") or {}, D.get("status"), bool(D.get("time"))
        self.name_label.text, self.addr_label.text = R.get("name") or "", R.get("address") or ""
        self.take_button.visible = self.facts.visible = free
        self.leave_button.visible = status == "waiting"
        self.leave_button.text, self.take_button.text = T("ofLeave"), T("ofTake")
        self.again_link.visible = bool(D.get("ok")) and status != "waiting"
        self.again_label.text = T("yourRes") if D.get("booking") else T("bookAgain")
        state.set_attr(self.again_link, "href", router.href("r", D["booking"]) if D.get("booking") else pp.book_url(R.get("slug") or ""))
        if not D.get("ok"):
            self.title_label.text, self.text_label.text = T("badLink"), ""
        elif D.get("booking"):
            self.title_label.text, self.text_label.text = T("st_confirmed"), ""
        elif status != "waiting":
            self.title_label.text, self.text_label.text = T("ofLeft"), T("ofLeftText")
        elif not free:
            self.title_label.text, self.text_label.text = T("ofGone"), T("ofGoneText")
        else:
            self.title_label.text, self.text_label.text = T("ofTitle"), T("ofFirst")
            self.f_date.text, self.f_time.text, self.f_party.text = pp.fmt_date(D["date"], "short"), D["time"], str(D["party"])
            self.f_date_l.text, self.f_time_l.text, self.f_party_l.text = T("date"), T("time"), T("guests")
        self.special_label.visible = bool(D.get("special"))
        self.special_label.text = pp.special_text(D.get("special"), T)

    @handle("take_button", "click")
    def take_button_click(self, **event_args):
        self.take_button.enabled = False
        try:
            r = anvil.server.call("take_offer", self.token, self.D["time"])
        finally:
            self.take_button.enabled = True
        if r.get("ok"):
            router.go("r", r["token"])
            return
        state.toast(i18n.err(r), "error")
        self.D = anvil.server.call("get_offer", self.token)  # maybe a later time is still free
        self._draw()

    @handle("leave_button", "click")
    def leave_button_click(self, **event_args):
        anvil.server.call("leave_waitlist", self.token)
        self.D = anvil.server.call("get_offer", self.token)
        self._draw()
