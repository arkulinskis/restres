import datetime

from anvil import *
import anvil.server

from ._anvil_designer import SpecialMenuEditorTemplate
from ... import pp


class SpecialMenuEditor(SpecialMenuEditorTemplate):
    """Add or change a special menu day (Menu.save_special_menu): name, first/last day, optional times, what guests
    should know, price. Guests booking a table then see it and tick "I understand". Closes with the menu editor's new
    data, or None."""

    def __init__(self, rid, special=None, **properties):
        super().__init__(**properties)
        self.rid, self.special = rid, special or {}
        s = self.special
        self.title_label.text = "Change the special menu" if s else "Add a special menu day"
        self.name_box.text = s.get("title") or ""
        self.from_picker.date = datetime.date.fromisoformat(s["from"]) if s.get("from") else None
        self.to_picker.date = datetime.date.fromisoformat(s["to"]) if s.get("to") and s.get("to") != s.get("from") else None
        self.start_box.text, self.end_box.text = s.get("start") or "", s.get("end") or ""
        self.desc_box.text, self.price_box.text = s.get("description") or "", s.get("price") or ""
        pp.time_input(self.start_box, self.end_box)

    @handle("cancel_button", "click")
    def cancel_button_click(self, **event_args):
        self.raise_event("x-close-alert", value=None)

    @handle("save_button", "click")
    def save_button_click(self, **event_args):
        d1, d2 = self.from_picker.date, self.to_picker.date
        data = {"id": self.special.get("id"), "title": self.name_box.text or "", "from": d1.isoformat() if d1 else "",
                "to": d2.isoformat() if d2 else "", "start": (self.start_box.text or "").strip(), "end": (self.end_box.text or "").strip(),
                "description": self.desc_box.text or "", "price": self.price_box.text or ""}
        r = anvil.server.call("save_special_menu", self.rid, data)
        if not r or r.get("ok") is False:
            self.message.visible, self.message.text = True, (r or {}).get("error") or "Could not save."
            return
        self.raise_event("x-close-alert", value=r)
