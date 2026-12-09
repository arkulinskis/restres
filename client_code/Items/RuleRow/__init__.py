from anvil import *

from ._anvil_designer import RuleRowTemplate
from ... import state


class RuleRow(RuleRowTemplate):
    """A number setting with its explanation (Settings). item = {key, title, desc, unit, value}; value is written back,
    and the panel gets x-rule-change when it changes (Settings saves as you go)."""

    def __init__(self, **properties):
        super().__init__(**properties)
        state.set_control_attr(self.value_box, "aria-label", "%s (%s)" % (self.item.get("title") or "", self.item.get("unit") or ""))
        self.value_box.add_event_handler("lost_focus", self._changed)
        self.value_box.add_event_handler("pressed_enter", self._changed)

    def _changed(self, **event_args):
        if str(self.item.get("value")) != str(self.value_box.text):
            self.item["value"] = self.value_box.text
        if self.parent is not None:
            self.parent.raise_event("x-rule-change")
