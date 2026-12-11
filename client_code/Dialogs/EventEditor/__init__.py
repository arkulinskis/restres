import datetime

from anvil import *
import anvil.js
import anvil.server

from ._anvil_designer import EventEditorTemplate
from ... import pp


class EventEditor(EventEditorTemplate):
    """Plan or change an event. Closes with the Events page's new data (with "id" for a new event), or None."""

    def __init__(self, rid, data, event=None, **properties):
        super().__init__(**properties)
        self.rid, self.event = rid, event
        e: dict = event or {"title": "", "date": pp.add_days(data["today"], 7), "start": "19:00", "end": "23:00", "kind": "public", "guests": 0,
                      "host": "", "description": "", "notes": "", "photo": None, "blocks": False, "on_site": True}
        self.title_label.text = e["title"] if event else "Plan an event"
        self.name_box.text = e["title"]
        self.date_picker.date = datetime.date.fromisoformat(e["date"])
        self.start_box.text = e["start"]
        self.end_box.text = "00:00" if e["end"] == "24:00" else e["end"]
        self.kind = e["kind"]
        self.blocks_box.checked, self.site_box.checked = bool(e.get("blocks")), bool(e.get("on_site"))
        self.guests_box.text = str(e.get("guests") or "")
        self.host_box.text, self.desc_box.text, self.notes_box.text = e.get("host") or "", e.get("description") or "", e.get("notes") or ""
        self.photo_field.rid = rid
        self.photo_field.photo = e.get("photo")
        m = e.get("menu") or {}
        self.menu_box.checked = bool(m)
        self.menu_title.text, self.menu_price.text, self.menu_desc.text = m.get("title") or "", m.get("price") or "", m.get("description") or ""
        tk = e.get("tickets") or {}
        self.tix_box.checked = bool(tk.get("on"))
        self.tix_price.text = ("%g" % (tk["price"] / 100.0)) if tk.get("price") else ""
        self.tix_cap.text = str(tk.get("capacity") or "")
        self.tix_max.text = str(tk.get("max_per_order") or 10)
        self.tix_note.text = tk.get("note") or ""
        if tk.get("symbol"):
            anvil.js.get_dom_node(self.tix_price_lbl).textContent = "Price per guest (%s)" % tk["symbol"].strip()
        self._parts()
        self.save_button.text = "Save" if event else "Save, then set up the room"
        self._kind()
        pp.time_input(self.start_box, self.end_box)

    def _parts(self):
        self.menu_part.visible = bool(self.menu_box.checked)
        self.tix_part.visible = bool(self.tix_box.checked)

    @handle("menu_box", "change")
    def menu_box_change(self, **event_args):
        self._parts()

    @handle("tix_box", "change")
    def tix_box_change(self, **event_args):
        self._parts()
        if self.tix_box.checked and not self.tix_cap.text and self.guests_box.text:
            self.tix_cap.text = self.guests_box.text

    def _kind(self):
        self.k_public.classes["on"] = self.kind == "public"
        self.k_private.classes["on"] = self.kind == "private"
        self.host_field.visible = self.kind == "private"

    def kind_click(self, event):
        self.kind = event.currentTarget.getAttribute("data-k")
        self.blocks_box.checked = self.kind == "private"
        self.site_box.checked = self.kind == "public"
        self._kind()

    @handle("cancel_button", "click")
    def cancel_button_click(self, **event_args):
        self.raise_event("x-close-alert", value=None)

    @handle("save_button", "click")
    def save_button_click(self, **event_args):
        photo = self.photo_field.photo
        data = {
            "id": self.event["id"] if self.event else None, "title": self.name_box.text or "",
            "date": self.date_picker.date.isoformat() if self.date_picker.date else "", "start": (self.start_box.text or "")[:5],
            "end": (self.end_box.text or "")[:5], "kind": self.kind, "blocks": bool(self.blocks_box.checked), "on_site": bool(self.site_box.checked),
            "guests": self.guests_box.text or 0, "host": self.host_box.text or "", "description": self.desc_box.text or "",
            "notes": self.notes_box.text or "", "photo": photo["key"] if photo else None,
            "menu": {"on": True, "title": self.menu_title.text or "", "price": self.menu_price.text or "",
                     "description": self.menu_desc.text or ""} if self.menu_box.checked else {},
            "tickets": {"on": bool(self.tix_box.checked), "price": self.tix_price.text or 0, "capacity": self.tix_cap.text or 0,
                        "max_per_order": self.tix_max.text or 10, "note": self.tix_note.text or ""}}
        self.save_button.enabled = False  # a second click while this is on its way would plan the event twice
        try:
            r = anvil.server.call("save_event", self.rid, data)
        finally:
            self.save_button.enabled = True
        if r and r.get("ok") is False:
            self.message.visible, self.message.text = True, r.get("error") or "Could not save."
            return
        self.raise_event("x-close-alert", value=r)
