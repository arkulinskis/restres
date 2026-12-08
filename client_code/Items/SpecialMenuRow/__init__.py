from anvil import *

from ._anvil_designer import SpecialMenuRowTemplate
from ... import pp


class SpecialMenuRow(SpecialMenuRowTemplate):
    """A special menu day in the menu editor. item = Booking.special_view. Raises x-edit-special(special=),
    x-delete-special(special=)."""

    def __init__(self, **properties):
        super().__init__(**properties)
        s = self.item
        when = pp.fmt_date(s["from"]) + ((" to " + pp.fmt_date(s["to"])) if s["to"] != s["from"] else "")
        when += (", %s to %s" % (s["start"], s["end"])) if s.get("start") else ", all day"
        self.title_label.text = s["title"] + ((" · " + s["price"]) if s.get("price") else "")
        self.when_label.text = when + (" (past)" if s.get("past") else "")
        self.desc_label.text = s.get("description") or ""
        self.desc_label.visible = bool(s.get("description"))
        self.classes["past"] = bool(s.get("past"))
        self.edit_button.tooltip = "Change %s" % s["title"]
        self.delete_button.tooltip = "Delete %s" % s["title"]

    @handle("edit_button", "click")
    def edit_button_click(self, **event_args):
        self.parent.raise_event("x-edit-special", special=self.item)

    @handle("delete_button", "click")
    def delete_button_click(self, **event_args):
        self.parent.raise_event("x-delete-special", special=self.item)
