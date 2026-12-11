import copy

from anvil import *
from anvil.js import window

from ._anvil_designer import RoomEditorTemplate
from ... import pp, state

HELP = {"move": "Drag tables to where they stand on these dates.",
        "group": "Tap tables to push them together, then make them one table.",
        "out": "Tap tables to take them out of the room (a dance floor, a buffet, a band). Tap again to put one back."}


class RoomEditor(RoomEditorTemplate):
    """See the help text in form_template.html. start(tables, setup, save, title=, when=, meta=, notes=, usual=):
    tables = Booking.table_view list (the standard positions), setup = {layout, groups, removed} or None (start from the
    standard layout), save(setup or None) -> the server's reply (falsy on failure; its "booked" = bookings already at a
    table this room takes out, shown as a warning). Pages call flush() before they leave (Back, and their hide event)."""

    def __init__(self, **properties):
        self.tables, self.setup, self._save = [], {"layout": {}, "groups": [], "removed": []}, None
        self.mode, self.picks, self.usual, self._booked = "move", [], 0, 0
        self.init_components(**properties)
        self.groups_panel.add_event_handler("x-ungroup", self._ungroup)
        self.groups_panel.add_event_handler("x-seats", self._group_seats)

    # ---------------------------------------------------------------- public
    def start(self, tables, setup, save, title="", when="", meta="", notes="", usual=0):
        self.tables, self._save, self.usual = list(tables), save, usual or sum(t["seats"] for t in tables)
        s = copy.deepcopy(setup) if setup else {}
        layout = {}
        for t in self.tables:
            p = (s.get("layout") or {}).get(t["id"])
            layout[t["id"]] = [p[0], p[1]] if p else [t["x"], t["y"]]
        self.setup: dict = {"layout": layout, "groups": list(s.get("groups") or []), "removed": list(s.get("removed") or [])}
        self.mode, self.picks, self._booked = "move", [], 0
        self.title_label.text, self.when_label.text = title, when
        self.meta_label.text, self.meta_label.visible = meta, bool(meta)
        self.notes_label.text, self.notes_label.visible = "Notes: " + notes if notes else "", bool(notes)
        self.status_label.text = "Changes save by themselves."
        self._draw()

    def changes(self):
        return pp.room_changes(self.tables, self.setup)

    # ---------------------------------------------------------------- drawing
    def _table(self, tid):
        for t in self.tables:
            if t["id"] == tid:
                return t
        return None

    def _group_of(self, tid):
        for i, g in enumerate(self.setup["groups"]):
            if tid in g["tables"]:
                return i
        return -1

    def _draw(self):
        S: dict = self.setup
        tables = [dict(t, x=S["layout"][t["id"]][0], y=S["layout"][t["id"]][1]) for t in self.tables]
        groups = [{"tables": g["tables"], "tag": "%s · %s" % (g.get("label") or "Together", g["seats"])} for g in S["groups"]]
        moved = [t["id"] for t in self.tables if t["id"] not in S["removed"] and
                 (abs(S["layout"][t["id"]][0] - t["x"]) > 2 or abs(S["layout"][t["id"]][1] - t["y"]) > 2)]
        self.floor.draw({"tables": tables, "groups": groups, "out": S["removed"], "selected": self.picks,
                         "draggable": self.mode == "move", "suggest": moved})
        for name, el in (("move", self.m_move), ("group", self.m_group), ("out", self.m_out)):
            el.classes["on"] = self.mode == name
        self.mode_help.text = HELP[self.mode]
        picks = [self._table(i) for i in self.picks if self._table(i)]
        self.group_form.visible = self.mode == "group" and len(picks) >= 2
        self.group_names.text = " + ".join(t["name"] for t in picks)
        seats, units, used = 0, 0, set()
        for g in S["groups"]:
            live = [i for i in g["tables"] if i not in S["removed"] and self._table(i)]
            if len(live) >= 2:
                seats += int(g["seats"] or 0)
                units += 1
                used.update(live)
        for t in self.tables:
            if t["id"] not in used and t["id"] not in S["removed"]:
                seats += t["seats"]
                units += 1
        self.capacity_label.text = "Guests can be seated at %s with %d seats (usually %d)." % (state.plural(units, "table"), seats, self.usual)
        self.groups_panel.items = [{"i": i, "label": g.get("label") or " + ".join((self._table(t) or {}).get("name", "?") for t in g["tables"]),
                                    "seats": g["seats"]} for i, g in enumerate(S["groups"])]
        self.removed_label.visible = bool(S["removed"])
        self.removed_label.text = "Taken out: " + ", ".join((self._table(i) or {}).get("name", "?") for i in S["removed"])
        ch = self.changes()
        self.changes_none.visible = not ch
        esc = window.PP.esc
        self.dom_nodes["changes_list"].innerHTML = "".join("<li>%s</li>" % esc(c) for c in ch)

    # ---------------------------------------------------------------- saving (a second after the last change)
    def _changed(self):
        self.status_label.text = "Saving…"
        self.save_timer.interval = 0
        self.save_timer.interval = 0.9
        self._draw()

    @handle("save_timer", "tick")
    def save_timer_tick(self, **event_args):
        self.save_timer.interval = 0
        if self._save is None:
            return
        r = self._save(copy.deepcopy(self.setup) if self.changes() else None)  # no changes = the standard layout
        self.status_label.text = "Saved. The waiters see these changes." if r else "Not saved. Try again."
        n = (r.get("booked") or 0) if isinstance(r, dict) else 0  # bookings already at a table this room takes out
        if n:
            note = "%s on these dates at a table you took out. They keep that table: give them another one on Reservations." % (
                "1 booking sits" if n == 1 else "%d bookings sit" % n)
            self.status_label.text = "Saved. " + note
            if n != self._booked:
                state.toast(note, "error")
        if r:
            self._booked = n

    def flush(self):
        """Save now if a change is still waiting (call before leaving the page)."""
        if self.save_timer.interval:
            self.save_timer_tick()

    # ---------------------------------------------------------------- tools
    def mode_click(self, event):
        self.mode, self.picks = event.currentTarget.getAttribute("data-mode"), []
        self._draw()

    @handle("floor", "move")
    def floor_move(self, id, x, y, **event_args):
        self.setup["layout"][id] = [x, y]
        self._changed()

    @handle("floor", "pick")
    def floor_pick(self, id, **event_args):
        S: dict = self.setup
        if self.mode == "group":
            if id in S["removed"]:
                return state.toast("That table is taken out. Put it back first.", "error")
            if self._group_of(id) >= 0:
                return state.toast("Already pushed together. Split that group first.", "error")
            self.picks = [p for p in self.picks if p != id] if id in self.picks else self.picks + [id]
            self.g_seats.text = str(sum((self._table(i) or {}).get("seats", 0) for i in self.picks))
            self._draw()
        elif self.mode == "out":
            if id in S["removed"]:
                S["removed"] = [x for x in S["removed"] if x != id]
            else:
                g = self._group_of(id)
                if g >= 0:
                    S["groups"].pop(g)
                S["removed"].append(id)
            self._changed()

    @handle("make_group_button", "click")
    def make_group_button_click(self, **event_args):
        try:
            seats = max(1, int(self.g_seats.text or 2))
        except ValueError:
            seats = 2
        groups: list = self.setup["groups"]
        groups.append({"tables": list(self.picks), "seats": seats, "label": self.g_label.text or ""})
        self.picks = []
        self.g_label.text = ""
        self._changed()

    def _ungroup(self, index, **event_args):
        self.setup["groups"].pop(index)
        self._changed()

    def _group_seats(self, index, seats, **event_args):
        groups: list = self.setup["groups"]
        group: dict = groups[index]
        group["seats"] = seats
        self._changed()

    @handle("standard_button", "click")
    def standard_button_click(self, **event_args):
        for t in self.tables:
            self.setup["layout"][t["id"]] = [t["x"], t["y"]]
        self.setup["groups"], self.setup["removed"], self.picks = [], [], []
        self._changed()

    @handle("print_button", "click")
    def print_button_click(self, **event_args):
        pp.html_class("pp-print-setup", True)
        window.print()
        pp.html_class("pp-print-setup", False)
