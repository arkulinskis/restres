from anvil import *
import anvil.js
import anvil.server

from ._anvil_designer import JoinTemplate
from ... import router, state


class Join(JoinTemplate):
    """#join/<team row id>/<signature>: the link in a team invitation email (Portal.invite_member, Notify.invite).
    A signed-out visitor passes the sign-in page first and lands back here (router.show, router.after_sign_in). The
    server then gives the signed-in account the access that was offered (Accounts.claim_invite): holding the link
    proves the invited inbox, so the account's own address may differ. This page says what happened."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        state.heading(self.title, 1)
        r = anvil.server.call("claim_invite", args[0] if args else "", args[1] if len(args) > 1 else "")
        if not r.get("ok"):
            self._say("This invitation can't be used", r.get("error") or "Ask the restaurant to invite you again.",
                      "Your restaurants", router.href("dashboard"))
            return
        if r.get("already"):
            self._say("You already have access", "%s is in your list of restaurants." % r["name"],
                      "Open %s" % r["name"], router.href("today", r["id"]))
            return
        state.set_me(anvil.server.call("get_me"))  # the header's bell now counts this restaurant's requests too
        self._say("You're in", "You now have access to %s as %s." % (r["name"], "a manager" if r.get("role") == "manager" else "a member of staff"),
                  "Open %s" % r["name"], router.href("today", r["id"]))

    def _say(self, title, line, button, href):
        self.title.text, self.line.text = title, line
        state.set_attr(self.open_link, "href", href)
        anvil.js.get_dom_node(self.open_link).textContent = button
