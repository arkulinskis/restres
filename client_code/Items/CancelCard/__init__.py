from anvil import *

from ._anvil_designer import CancelCardTemplate
from ... import pp, state


class CancelCard(CancelCardTemplate):
    """A guest asked to cancel, and staff must process it (close to the visit, or a large group: Settings ->
    Cancellations). item = a reservation view + cancel_why. Raises x-process(res=, keep=) and x-edit(res=)."""

    def __init__(self, **properties):
        super().__init__(**properties)
        r = self.item
        self.when.text = "%s · %s–%s" % (pp.fmt_date(r["date"], "short"), r["time"], r["end"])
        self.name_label.text = r["name"]
        self.party_label.text = " · " + state.plural(r["party"], "guest")
        self.why.text = "Asked to cancel. " + (r.get("cancel_why") or "")
        self.late_label.visible = bool(r.get("late_cancel"))
        self.late_label.text = "Inside your cancellation notice"
        self.table_label.text = " + ".join(r.get("table_names") or []) or "No table"
        self.phone_link.visible = bool(r.get("phone"))
        self.phone_label.text = r.get("phone") or ""
        state.set_attr(self.phone_link, "href", "tel:" + (r.get("phone") or ""))

    @handle("cancel_button", "click")
    def cancel_button_click(self, **event_args):
        self.parent.raise_event("x-process", res=self.item, keep=False)

    @handle("keep_button", "click")
    def keep_button_click(self, **event_args):
        self.parent.raise_event("x-process", res=self.item, keep=True)

    @handle("details_button", "click")
    def details_button_click(self, **event_args):
        self.parent.raise_event("x-edit", res=self.item)
