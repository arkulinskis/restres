from anvil import *
import anvil.server

from ._anvil_designer import TicketViewTemplate
from ... import i18n, pp, state, ticket_i18n  # noqa: F401

T = i18n.T


class TicketView(TicketViewTemplate):
    """#ticket/<code>: an event ticket for whoever has the code (Tickets.get_ticket): event, date, guests, QR code, set
    menu. Signed-in staff of the restaurant get a "Check the guests in" button."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        self.code = (list(args) or [""])[0]
        self.D = anvil.server.call("get_ticket", self.code)
        i18n.set_lang(((self.D.get("restaurant") or {}).get("language")) or "en")
        self._draw()

    def _draw(self):
        D = self.D
        ok = bool(D.get("ok"))
        self.missing_card.visible, self.ticket_card.visible = not ok, ok
        if not ok:
            self.missing_title.text, self.missing_text.text = T("tk_not_found"), T("tk_not_found_t")
            return
        t, e = D["ticket"], D.get("event") or {}
        self.rest_label.text = "%s · %s" % (D["restaurant"]["name"], T("tk_ticket"))
        self.title_label.text = e.get("title") or ""
        self.when_label.text = "%s · %s–%s" % (pp.fmt_date(e["date"]), e["start"], e["end"]) if e else ""
        self.dom_nodes["qr"].innerHTML = pp.qr_svg(t["url"], 180)
        self.code_label.text = t["code_text"]
        self.guests_label.text = T("tk_guest") if t["qty"] == 1 else T("tk_guests", n=t["qty"])
        live = t["status"] != "cancelled"
        done = live and t["checked_in"] >= t["qty"]
        self.state_label.visible = not live or done
        self.state_label.text = T("tk_cancelled") if not live else T("tk_checked")
        self.state_label.role = ["badge", "badge-bad"] if not live else ["badge", "badge-good"]
        m = e.get("menu")
        self.menu_label.visible = bool(m)
        if m:
            self.menu_label.text = "%s: %s%s" % (T("tk_menu"), m["title"], ("\n" + m["description"]) if m.get("description") else "")
        self.show_label.text = T("tk_show")
        self.checkin_button.visible = bool(D.get("staff")) and live and not done
        self.checkin_button.text = T("tk_checkin")
        state.heading(self.title_label, 1)

    @handle("checkin_button", "click")
    def checkin_button_click(self, **event_args):
        r = state.call("check_in_ticket", self.D["rid"], self.D["ticket"]["code"])
        if r:
            self.D["ticket"] = r["ticket"]
            state.toast("Checked in", "ok")
            self._draw()
