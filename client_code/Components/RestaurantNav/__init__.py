from anvil import *
import anvil.js

from ._anvil_designer import RestaurantNavTemplate
from ... import pp, router, state

# the how-to guide's section for each tab (docs/howto/guide.json ids; staff land on their own section for Today)
HELP = {"today": "today", "reservations": "reservations", "guests": "guests", "giftcards": "giftcards", "hours": "hours", "tables": "tables",
        "events": "events", "dishes": "menu", "gallery": "gallery", "website": "website", "elements": "elements", "share": "share",
        "settings": "settings", "special": "special"}


class RestaurantNav(RestaurantNavTemplate):
    """The restaurant sub-menu (see the help text in form_template.html)."""

    def __init__(self, **properties):
        self._nav: dict = {"restaurant": {}}
        self.blocked = False
        self.init_components(**properties)

    def show(self, nav):
        """nav = {restaurant: {id, name, slug, role, pending}, restaurants: [{id, name}]} from the server."""
        self._nav = nav
        r = nav["restaurant"]
        role = r.get("role") or "owner"
        self.name_label.text = r["name"]
        self.role_badge.visible = role != "owner"
        self.role_badge.text = pp.ROLE.get(role, role)
        others = nav.get("restaurants") or []
        self.switcher.visible = len(others) > 1
        self.switcher.items = [(x["name"], x["id"]) for x in others]
        if len(others) > 1:
            self.switcher.selected_value = r["id"]
        state.set_attr(self.book_link, "href", pp.book_url(r["slug"]))
        section = "staff-view" if role == "staff" and self.tab == "today" else HELP.get(self.tab, "")
        state.set_attr(self.help_link, "href", router.href("howto", section))
        self.tabs_panel.items = [{"href": router.href(page, r["id"]), "label": label, "icon": icon, "on": page == self.tab,
                                  "count": r.get("pending") if page == "reservations" else 0}
                                 for page, label, icon, need in pp.TABS if pp.can(role, need)]
        manager = pp.can(role, "manager")
        self.spec_bar.visible = manager
        state.set_attr(self.spec_link, "href", router.href("special", r["id"]))
        anvil.js.get_dom_node(self.spec_link).classList.toggle("on", self.tab == "special")
        sp = r.get("special")
        if sp:
            when = pp.fmt_date(sp["date"]) if sp["date"] > pp.today_iso() else "now"
            self.spec_next.text = "%s: %s%s" % ("Next" if when != "now" else "Now", sp["label"], (", " + when) if when != "now" else "") + (
                " · %d planned" % sp["count"] if sp.get("count", 0) > 1 else "")
        else:
            self.spec_next.text = "None planned"
        self.set_draft(bool(r.get("draft")) and manager)
        window_title = dict((p, label) for p, label, icon, need in pp.TABS).get(self.tab, "")
        window_title = window_title or ("Special days & periods" if self.tab == "special" else "")
        from anvil.js import window
        waiting = ((state.me() or {}).get("alerts") or {}).get("pending") or 0  # the bell's count stays in the tab title
        window.document.title = "%s%s · %s · PlanPlate" % ("(%d) " % waiting if waiting else "", window_title, r["name"])

    def set_draft(self, on):
        """Show or hide "Publish changes" (a page saved a draft: Settings, Website)."""
        self.draft_box.visible = bool(on)

    @handle("publish_button", "click")
    def publish_button_click(self, **event_args):
        # the page under the menu saves by itself a moment after each change: it saves now what is still waiting
        # (x-flush), so the last thing typed is published too. A page whose change was refused sets blocked.
        self.blocked = False
        self.raise_event("x-flush")
        if self.blocked:
            return state.toast("Not published: your last change isn't saved. See the message on this page.", "error")
        r = state.call("publish_changes", self._nav["restaurant"]["id"])
        if r:
            self.set_draft(False)
            state.toast("Published: guests see your changes now.", "ok")
            self.raise_event("x-published")

    @handle("discard_button", "click")
    def discard_button_click(self, **event_args):
        if not confirm("Everything you changed since the last publish goes back to what guests see now.",
                       title="Discard your changes?", buttons=[("Keep them", False), ("Discard", True)]):
            return
        self.raise_event("x-drop")  # a change still waiting to save by itself is dropped too (or it would come back as a new draft)
        r = state.call("discard_changes", self._nav["restaurant"]["id"])
        if r:
            self.set_draft(False)
            state.toast("Changes discarded", "ok")
            self.raise_event("x-discarded")

    @handle("switcher", "change")
    def switcher_change(self, **event_args):
        router.go(self.tab, self.switcher.selected_value)
