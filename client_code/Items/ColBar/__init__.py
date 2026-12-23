from anvil import *

from ._anvil_designer import ColBarTemplate
from ... import state


class ColBar(ColBarTemplate):
    """One column of Insights' "Guests over time". item = {label, short, n, pct, show_x, side}; the number shows on hover or
    focus (the ::after of data-tip) and is read out by screen readers."""

    def __init__(self, **properties):
        super().__init__(**properties)
        i = self.item
        text = "%s: %s" % (i["label"], state.plural(i["n"], "guest"))
        state.set_attr(self, "aria-label", text)
        state.set_attr(self, "data-tip", text)
        state.set_attr(self, "data-side", i["side"])
        self.fill.style["height"] = "%s%%" % i["pct"]
        self.dom_nodes["x"].textContent = i["short"] if i["show_x"] else ""
