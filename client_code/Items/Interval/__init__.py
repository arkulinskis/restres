from anvil import *

from ... import pp
from ._anvil_designer import IntervalTemplate


class Interval(IntervalTemplate):
    """Opening and closing time (written back into item = {open, close}). Raises x-remove(item=)."""

    def __init__(self, **properties):
        super().__init__(**properties)
        if self.item.get("close") == "24:00":  # midnight: the browser's time field only knows 00:00 (it would show empty)
            self.item["close"] = "00:00"
            self.close_box.text = "00:00"
        pp.time_input(self.open_box, self.close_box)

    @handle("remove_button", "click")
    def remove_button_click(self, **event_args):
        self.parent.raise_event("x-remove", item=self.item)
