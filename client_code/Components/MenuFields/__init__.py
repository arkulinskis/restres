from anvil import *

from ._anvil_designer import MenuFieldsTemplate
from ... import pp


class MenuFields(MenuFieldsTemplate):
    """The set menu of a special day, special period or event. set(menu dict or None); value() -> dict or None."""

    def __init__(self, **properties):
        super().__init__(**properties)
        pp.time_input(self.start_box, self.end_box)
        self.set(None)

    def set(self, menu, on_text=None):
        m = menu or {}
        self.on_box.checked = bool(menu)
        if on_text:
            self.on_box.text = on_text
        self.title_box.text, self.price_box.text = m.get("title") or "", m.get("price") or ""
        self.desc_box.text = m.get("description") or ""
        self.start_box.text, self.end_box.text = m.get("start") or "", m.get("end") or ""
        self.fields_box.visible = bool(menu)

    def value(self):
        if not self.on_box.checked:
            return None
        return {"on": True, "title": self.title_box.text or "", "price": self.price_box.text or "", "description": self.desc_box.text or "",
                "start": (self.start_box.text or "")[:5], "end": (self.end_box.text or "")[:5]}

    @handle("on_box", "change")
    def on_box_change(self, **event_args):
        self.fields_box.visible = self.on_box.checked
        if self.on_box.checked:
            self.title_box.focus()
