from anvil import *
import anvil.media
import anvil.server

from ._anvil_designer import GuestsTemplate
from ... import state


class Guests(GuestsTemplate):
    """#guests/<rid>: the guest book. Regulars, no-shows, notes and tags, and each guest's visits (Dialogs.GuestCard)."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        state.set_control_attr(self.sort_drop, "aria-label", "Sort guests by")
        self.rid = args[0]
        self.guests_panel.add_event_handler("x-open", self._open)
        self.sort_drop.selected_value = "recent"
        self._load()

    def _load(self):
        self.D = anvil.server.call("get_guests", self.rid, self.search_box.text or "", self.sort_drop.selected_value)
        self.rnav.show(self.D["nav"])
        st = self.D["stats"]
        self.summary_label.text = "%s · %d regulars (3+ visits) · %d with a no-show" % (state.plural(self.D["total"], "guest"),
                                                                                       st["regulars"], st["no_show_guests"])
        self.guests_panel.items = self.D["guests"]
        self.list_card.visible = bool(self.D["guests"])
        self.empty.visible = not self.D["guests"]
        self.export_row.visible = bool(self.D["guests"]) and self.D["can_edit"]

    @handle("search_box", "pressed_enter")
    def search_box_pressed_enter(self, **event_args):
        self._load()

    @handle("search_box", "lost_focus")
    def search_box_lost_focus(self, **event_args):
        self._load()

    @handle("sort_drop", "change")
    def sort_drop_change(self, **event_args):
        self._load()

    def _export(self, what):
        media = state.call("export_data", self.rid, what)
        if media:
            anvil.media.download(media)

    @handle("export_guests", "click")
    def export_guests_click(self, **event_args):
        self._export("guests")

    @handle("export_bookings", "click")
    def export_bookings_click(self, **event_args):
        self._export("bookings")

    def _open(self, guest, **event_args):
        from ...Dialogs.GuestCard import GuestCard
        if alert(GuestCard(self.rid, guest["key"]), buttons=[], role="app-dialog", large=True, dismissible=True):
            self._load()
