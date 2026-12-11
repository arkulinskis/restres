import datetime

from anvil import *
import anvil.server
from anvil.js import window

from ._anvil_designer import TablesTemplate
from ... import pp, router, state


def _dur(m):
    h, r = divmod(int(m), 60)
    return ("%d h %02d min" % (h, r) if r else "%d hours" % h) if h > 1 or (h == 1 and r) else ("1 hour" if h == 1 else "%d minutes" % r)


def _needs_table(n):
    """What happens to the bookings from today on at a table that is deleted or switched off (Portal._unseat)."""
    return "%s from today on %s another table: find %s under “No table” on Reservations." % (
        state.plural(n, "booking"), "needs" if n == 1 else "need", "it" if n == 1 else "them")


class Tables(TablesTemplate):
    """#tables/<rid>: the drag-and-drop floor plan. Pick a weekday and an hour to see the layout then; click a table to
    edit it (seats, shape, area, joinable or fixed); "Try a big party" shows what PlanPlate would do for a party on a
    day and time (Portal.test_party: one table, tables pushed together, a move, or no room) right on the plan; join
    tables for chosen hours and days (and split them again). Table changes save as you make them.
    "The room on a date" (Portal.get_room_on) shows the room of a special day, period or event at a time, read-only,
    with the list of changes the waiters make to the standard layout."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        self.rid = args[0]
        self.D = anvil.server.call("get_tables", self.rid)
        self.day = self.D["today_weekday"]
        oh = self.D["open_hours"]
        self.hour = self.D["now_hour"] if self.D["now_hour"] in oh else (19 if 19 in oh else (oh[0] if oh else 19))
        self.mode, self.sel, self.picks = "arrange", None, []
        self.j_hours, self.j_days = [], []
        self.trial = None  # the last "Try a big party" answer: its tables light up on the plan
        self._adding = False
        self.bp_date.date = datetime.date.today()
        self.view, self.room = "std", None  # "date": the room on room_date at room_time (get_room_on reply)
        self.room_date.date = datetime.date.fromisoformat(self.D.get("today") or datetime.date.today().isoformat())
        pp.time_input(self.bp_time, self.room_time)
        for box in (self.t_name, self.t_seats, self.t_min, self.t_area):
            box.add_event_handler("lost_focus", self._autosave)
            box.add_event_handler("pressed_enter", self._autosave)
        for box in (self.t_shape, self.t_active, self.t_joinable):
            box.add_event_handler("change", self._autosave)
        for panel in (self.days_panel, self.hours_panel, self.j_hours_panel, self.j_days_panel):
            panel.add_event_handler("x-chip", self._chip)
        self.joins_panel.add_event_handler("x-save-join", self._save_join_event)
        self.joins_panel.add_event_handler("x-delete-join", self._delete_join_event)
        self._draw()

    # ---------------------------------------------------------------- helpers
    def _table(self, tid):
        for t in self.D["tables"]:
            if t["id"] == tid:
                return t
        return None

    def _active_joins(self):
        used, out = {}, []
        for j in self.D["joins"]:
            live = [i for i in j["tables"] if (self._table(i) or {}).get("active")]
            if len(live) < 2 or self.hour not in j["hours"] or (j["days"] and self.day not in j["days"]):
                continue
            if any(i in used for i in live):
                continue
            for i in live:
                used[i] = j
            out.append(j)
        return out, used

    def _apply(self, res, ok_msg=None):
        if not res:
            return False
        self.D = res
        if self.sel and not self._table(self.sel):
            self.sel = None
        self._draw()
        if ok_msg:
            state.toast(ok_msg, "ok")
        return True

    # ---------------------------------------------------------------- drawing
    def _draw(self):
        D = self.D
        self.rnav.show(D["nav"])
        dur = int(D.get("duration_min") or 120)
        self.explain_title.text = "%d seats at %s · usually %d bookable at the same time" % (
            D["seats"], state.plural(len([t for t in D["tables"] if t["active"]]), "table"), D.get("usual_seats") or D["seats"])
        self.explain_label.text = ("A table takes one booking at a time. Each booking holds it for %s (Settings), so one table can be "
                                   "booked several times a day. This plan is your standard layout. A special day, a special period or "
                                   "an event can change the room for its dates: pick “The room on a date” to see it, and the list "
                                   "of changes the waiters make." % _dur(dur))
        self.view_std.classes["on"], self.view_date.classes["on"] = self.view == "std", self.view == "date"
        self.std_when.visible, self.date_when.visible = self.view == "std", self.view == "date"
        if self.view == "date":
            return self._draw_date()
        self.date_part.visible = False
        self.days_panel.items = [{"label": d, "value": i, "on": i == self.day, "group": "day"} for i, d in enumerate(pp.DAYS3)]
        self.hours_panel.items = [{"label": "%02d:00" % h, "value": h, "on": h == self.hour, "group": "hour"} for h in D["open_hours"]]
        joins, of = self._active_joins()
        sel = [self.sel] if self.mode == "arrange" and self.sel else (self.picks if self.mode == "join" else [])
        trial: dict = self.trial or {}
        self.floor.draw({"tables": D["tables"], "draggable": self.mode == "arrange", "selected": sel,
                         "groups": [{"tables": j["tables"], "tag": "Joined · %d" % j["seats"]} for j in joins],
                         "suggest": trial.get("ids") or [], "busy": trial.get("busy") or []})
        t = self._table(self.sel) if self.sel else None
        self.summary_part.visible = self.mode == "arrange" and t is None
        self.table_part.visible = self.mode == "arrange" and t is not None
        self.join_part.visible = self.mode == "join"
        if self.mode == "arrange" and t is None:
            units = len([x for x in D["tables"] if x["active"] and x["id"] not in of]) + len(joins)
            live = [x for x in D["tables"] if x["active"]]
            fixed = len([x for x in live if not x.get("joinable", True)])
            self.sum_title.text = "%s · %d seats" % (state.plural(len(D["tables"]), "table"), D["seats"])
            self.sum_text.text = ("Drag tables to arrange the room. Click one to edit it. On %s at %02d:00 guests can book %d separate tables."
                                  % (pp.DAYS[self.day], self.hour, units))
            self.bp_text.text = ("%d of %d tables can be pushed together%s. Try a party size to see how PlanPlate would seat it."
                                 % (len(live) - fixed, len(live), " (%d fixed: shown with a lock)" % fixed if fixed else ""))
            self.join_mode_button.enabled = len(D["tables"]) >= 2
        elif t is not None:
            self.t_name.text, self.t_seats.text, self.t_min.text = t["name"], str(t["seats"]), str(t["min_party"])
            self.t_shape.selected_value, self.t_area.text, self.t_active.checked = t["shape"], t.get("area") or "", t["active"]
            self.t_joinable.checked = t.get("joinable", True)
            self.t_saved.text = "Changes save by themselves"
            j = of.get(t["id"])
            self.join_note.visible = j is not None
            if j:
                others = ", ".join((self._table(i) or {}).get("name", "") for i in j["tables"] if i != t["id"])
                self.join_note_label.text = "Joined with %s on %s at %02d:00." % (others, pp.DAYS[self.day], self.hour)
        self._draw_joins()
        if self.mode == "join":
            picks = [self._table(i) for i in self.picks if self._table(i)]
            self.j_title.text = " + ".join(p["name"] for p in picks) if picks else "Pick tables"
            self.j_form.visible = len(picks) >= 2
            self._join_chips()

    def _draw_date(self):
        R = self.room or {}
        s = R.get("setup") or {}
        removed, layout = set(s.get("removed") or []), s.get("layout") or {}
        tables = []
        for t in self.D["tables"]:
            if t["active"] and t["id"] not in removed:
                p = layout.get(t["id"])
                tables.append(dict(t, x=p[0], y=p[1]) if p else t)
        groups = [{"tables": g["tables"], "tag": "Together · %d" % g["seats"]} for g in s.get("groups") or []]
        groups += [{"tables": j["tables"], "tag": "Joined · %d" % j["seats"]} for j in R.get("joins") or []]  # the standard joins then
        self.floor.draw({"tables": tables, "draggable": False, "selected": [], "groups": groups,
                         "suggest": [], "busy": R.get("busy") or []})
        self.summary_part.visible = self.table_part.visible = self.join_part.visible = False
        self.date_part.visible = True
        if not R:
            self.d_title.text, self.d_text.text = "Pick a date", ""
            return
        src = s.get("label") or "Standard layout"
        self.d_title.text = "%s at %s" % (pp.fmt_date(R["date"]), R["time"])
        self.d_text.text = ("%s. %s. Hours: %s (%s). %d seats can be booked at that time." % (
            src, "Open" if R["open"] else "Closed at that time", pp.hours_text(R["hours"]) if R["hours"] else "closed",
            R.get("hours_label") or "regular", R["seats"])) + (" Tables with a booking then are marked busy." if R.get("busy") else "")
        ch = R.get("changes") or []
        esc = window.PP.esc
        self.dom_nodes["d_changes"].innerHTML = "".join("<li>%s</li>" % esc(c) for c in ch)
        self.d_none.visible = not ch
        other = [n for n in R.get("notes") or [] if n["changes"] and n.get("label") != s.get("label")]
        self.d_notes.visible = bool(other)
        self.d_notes.text = "Also that day: " + "; ".join("%s (%s)" % (n["label"], n["when"]) for n in other)
        state.set_attr(self.d_special_link, "href", router.href("special", self.rid))

    def _load_room(self):
        day = self.room_date.date or datetime.date.today()
        r = state.call("get_room_on", self.rid, day.isoformat(), (self.room_time.text or "19:00")[:5])
        if r and r.get("ok") is not False:
            self.room = r
        elif r:
            state.toast(r.get("error") or "That didn't work.", "error")
        self._draw()

    def view_click(self, event):
        self.view = event.currentTarget.getAttribute("data-view")
        self.sel, self.mode, self.picks = None, "arrange", []
        if self.view == "date":
            self._load_room()
        else:
            self._draw()

    @handle("room_date", "change")
    def room_date_change(self, **event_args):
        self._load_room()

    @handle("room_time", "lost_focus")
    def room_time_lost_focus(self, **event_args):
        self._load_room()

    def _join_chips(self):
        if self.mode == "join":
            self.j_hours_panel.items = [{"label": "%02d:00" % h, "value": h, "on": h in self.j_hours, "group": "jh"} for h in self.D["open_hours"]]
            self.j_days_panel.items = [{"label": d, "value": i, "on": i in self.j_days, "group": "jd"} for i, d in enumerate(pp.DAYS3)]

    def _draw_joins(self):
        D = self.D
        hours = D["open_hours"]
        self.joins_panel.items = [dict(j, _names=" + ".join((self._table(i) or {}).get("name", "?") for i in j["tables"]),
                                       _hours=sorted(set(hours) | set(j["hours"]))) for j in D["joins"]]
        self.joins_empty.visible = not D["joins"]

    # ---------------------------------------------------------------- the day / hour pickers and the join form's chips
    def _chip(self, value, group, **event_args):
        if group == "day":
            self.day = value
        elif group == "hour":
            self.hour = value
        elif group == "jh":
            self.j_hours = [h for h in self.j_hours if h != value] if value in self.j_hours else self.j_hours + [value]
            return self._join_chips()
        elif group == "jd":
            self.j_days = [d for d in self.j_days if d != value] if value in self.j_days else self.j_days + [value]
            return self._join_chips()
        self._draw()

    # ---------------------------------------------------------------- the floor
    @handle("floor", "pick")
    def floor_pick(self, id, **event_args):
        if self.mode == "join":
            self.picks = [p for p in self.picks if p != id] if id in self.picks else self.picks + [id]
            self.j_seats.text = str(sum((self._table(i) or {}).get("seats", 0) for i in self.picks))
        else:
            self.sel = None if self.sel == id else id
        self._draw()

    @handle("floor", "move")
    def floor_move(self, id, x, y, **event_args):
        t = self._table(id)
        if t:
            t["x"], t["y"] = x, y
        if not state.call_quiet("save_positions", self.rid, [{"id": id, "x": x, "y": y}]):
            state.toast("The table's new place isn't saved: you seem to be offline. Move it again when you're back online.", "error")
        self._draw()

    # ---------------------------------------------------------------- tables
    @handle("add_button", "click")
    def add_button_click(self, **event_args):
        if self._adding:  # a second click while the first table is still being added
            return
        self._adding = True
        try:
            res = state.call("save_table", self.rid, {"name": "", "seats": 4})
        finally:
            self._adding = False
        if self._apply(res, "Table added"):
            self.sel = res.get("new_id") or self.D["tables"][-1]["id"]
            self._draw()

    @handle("add_more_button", "click")
    def add_more_button_click(self, **event_args):
        self.add_button_click()

    @handle("deselect_button", "click")
    def deselect_button_click(self, **event_args):
        self.sel = None
        self._draw()

    def _autosave(self, **event_args):
        """Save the selected table as soon as a field changes (no Save button)."""
        t = self._table(self.sel) if self.sel else None
        if t is None:
            return
        data = {"id": self.sel, "name": self.t_name.text, "seats": self.t_seats.text, "shape": self.t_shape.selected_value,
                "min_party": self.t_min.text, "area": self.t_area.text, "active": self.t_active.checked, "joinable": self.t_joinable.checked}
        same = (data["name"] == t["name"] and str(data["seats"]) == str(t["seats"]) and data["shape"] == t["shape"]
                and str(data["min_party"]) == str(t["min_party"]) and (data["area"] or "") == (t.get("area") or "")
                and data["active"] == t["active"] and data["joinable"] == t.get("joinable", True))
        if same:
            return
        res = state.call_quiet("save_table", self.rid, data)
        if res and res.get("ok") is not False:
            boxes = (("name", self.t_name), ("seats", self.t_seats), ("min_party", self.t_min), ("area", self.t_area))
            typed = {k: box.text for k, box in boxes}
            same_table = self.sel == data["id"]
            self._apply(res)  # redraws the form from the saved table
            if same_table and self.sel == data["id"]:
                for k, box in boxes:  # what was typed in another field while this save was on its way stays (it saves next)
                    if typed[k] != data[k]:
                        box.text = typed[k]
            self.t_saved.text = "Saved"
            if res.get("unseated"):
                state.toast("%s is switched off. %s" % (t["name"], _needs_table(res["unseated"])), "error")
        else:
            state.toast((res or {}).get("error") or "Not saved. Check the seats and the smallest party.", "error")
            self._draw()

    # ---------------------------------------------------------------- try a big party
    @handle("try_button", "click")
    def try_button_click(self, **event_args):
        day = self.bp_date.date or datetime.date.today()
        r = state.call("test_party", self.rid, day.isoformat(), (self.bp_time.text or "19:00")[:5], self.bp_party.text or "8")
        if not r:
            return
        self.trial = r
        self.try_result.visible = True
        self.try_result.text = r["text"] + (" (%s around then.)" % state.plural(r["bookings"], "other booking") if r.get("bookings") else "")
        self.try_result.role = "msg-error" if r["kind"] == "none" else "msg-note"
        self.try_clear_button.visible = True
        self._draw()

    @handle("try_clear_button", "click")
    def try_clear_button_click(self, **event_args):
        self.trial = None
        self.try_result.visible = self.try_clear_button.visible = False
        self._draw()

    @handle("delete_table_button", "click")
    def delete_table_button_click(self, **event_args):
        t = self._table(self.sel)
        if t is None:
            return
        n = t.get("upcoming") or 0
        text = "It is removed from the floor plan and from any joins. "
        if n:
            text += "The bookings stay, but: " + _needs_table(n)
        else:
            text += "No booking from today on sits at it. Past bookings keep their record."
        if confirm(text, title="Delete %s?" % t["name"], buttons=[("Keep it", False), ("Delete table", True)]):
            self.sel = None
            res = state.call("delete_table", self.rid, t["id"])
            lost = (res or {}).get("unseated") or 0
            if self._apply(res, None if lost else "Table deleted") and lost:
                state.toast("Table deleted. " + _needs_table(lost), "error")

    def _split(self, all_day):
        joins, of = self._active_joins()
        j = of.get(self.sel)
        if j:
            hours = [] if all_day else [h for h in j["hours"] if h != self.hour]
            self._apply(state.call("save_join", self.rid, dict(j, hours=hours)))

    @handle("split_hour_button", "click")
    def split_hour_button_click(self, **event_args):
        self._split(False)

    @handle("split_all_button", "click")
    def split_all_button_click(self, **event_args):
        self._split(True)

    # ---------------------------------------------------------------- joins
    def _join_mode(self, picks):
        self.mode, self.sel, self.picks = "join", None, picks
        self.j_hours, self.j_days = list(self.D["open_hours"]), list(range(7))
        self.j_seats.text = str(sum((self._table(i) or {}).get("seats", 0) for i in picks))
        self._draw()

    @handle("join_mode_button", "click")
    def join_mode_button_click(self, **event_args):
        self._join_mode([])

    @handle("join_from_button", "click")
    def join_from_button_click(self, **event_args):
        self._join_mode([self.sel])

    @handle("join_done_button", "click")
    def join_done_button_click(self, **event_args):
        self.mode, self.picks = "arrange", []
        self._draw()

    @handle("join_button", "click")
    def join_button_click(self, **event_args):
        days = [] if len(self.j_days) == 7 else sorted(self.j_days)
        res = state.call("save_join", self.rid, {"tables": self.picks, "seats": self.j_seats.text, "hours": sorted(self.j_hours), "days": days})
        if self._apply(res, "Tables joined"):
            self.mode, self.picks = "arrange", []
            self._draw()

    def _save_join_event(self, join, **event_args):
        self._apply(state.call("save_join", self.rid, join))

    def _delete_join_event(self, join_id, **event_args):
        self._apply(state.call("delete_join", self.rid, join_id), "Tables split")
