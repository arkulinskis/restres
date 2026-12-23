from anvil import *

from ._anvil_designer import BarRowTemplate


class BarRow(BarRowTemplate):
    """A horizontal bar with its number (Insights). item = {label, value, pct}: pct = the bar's length, 100 = the longest."""

    def __init__(self, **properties):
        super().__init__(**properties)
        self.fill.visible = bool(self.item["pct"])  # nothing = no bar, not a sliver
        self.fill.style["width"] = "%s%%" % self.item["pct"]
