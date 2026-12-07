from anvil import *

from ._anvil_designer import GiftRowTemplate
from ... import pp

STATE = {"active": ("Active", "good"), "used": ("Used up", ""), "void": ("Cancelled", "bad"),
         "expired": ("Expired", "bad"), "later": ("Bonus, later", "warn")}


class GiftRow(GiftRowTemplate):
    """A gift card in the Gift cards list. item = GiftCards.view(card) + _rid. Raises x-open(card=) on the panel."""

    def __init__(self, **properties):
        super().__init__(**properties)
        c = self.item
        n = self.dom_nodes
        n["code"].textContent = "…" + c["last4"]
        who = [x for x in (("for " + c["to_name"]) if c["to_name"] else "", ("from " + c["from_name"]) if c["from_name"] else "") if x]
        n["who"].textContent = " · ".join([pp.fmt_date(c["created"][:10], "short"), c["kind_text"]] + who)
        n["money"].textContent = c["balance_text"] + (" of " + c["amount_text"] if c["balance"] != c["amount"] else "")
        label, role = STATE.get(c["state"], ("", ""))
        n["badge"].className = "ui-badge " + role
        n["badge"].textContent = label

    def row_click(self, event):
        self.parent.raise_event("x-open", card=self.item)
