from anvil import *
import anvil.js
import anvil.media
import anvil.server
from anvil.js import window

from ._anvil_designer import WebsiteTemplate
from ... import pp, site_model, state


class Website(WebsiteTemplate):
    """#website/<rid>: the website builder. One form (sections in site_model.sections) generates the restaurant's site
    on the PlanPlate template (server_code/Site.py), hosted at /_/api/site/<path> or downloaded as a .zip, with a live
    computer/phone preview. Hours, menu, specials, events, photo of the day and gallery stay live.
    No Save button: changes save into a draft as you type (Site.save_site_draft) and the live site gets them with
    "Publish changes" in the restaurant menu. "Put online" / "Take offline" switches the site itself on or off."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        self.rid = args[0]
        self.m = site_model.Model(anvil.server.call("get_site", self.rid))
        self.m.on_change = self._changed
        self.timer = None
        self.rnav.add_event_handler("x-published", self._reload)
        self.rnav.add_event_handler("x-discarded", self._reload)
        self.rnav.add_event_handler("x-flush", self._flush)  # "Publish changes" is about to run: save what's still waiting
        self.rnav.add_event_handler("x-drop", self._drop)    # "Discard": what's still waiting is thrown away too
        self.began, self.device, self.open = False, "desktop", {"look": True}
        self.sections_panel.add_event_handler("x-redraw", self._redraw_event)
        self.sections_panel.add_event_handler("x-toggle-open", self._open_event)
        self._resize = anvil.js.report_exceptions(lambda e: self._fit())
        window.PP.sortable(self.dom_nodes["sec_list"], {"item": "[data-sort-id]", "handle": ".pp-drag",
                                                        "onEnd": anvil.js.report_exceptions(self._reorder)})
        self._draw()

    # ---------------------------------------------------------------- drawing
    def _draw(self):
        D, s = self.m.D, self.m.D["site"]
        self.rnav.show(D["nav"])
        self.url_label.text = D["origin"].split("//")[-1] + "/_/api/site/" + s["path"]
        self.visits_label.visible = s["published"]
        self.visits_label.text = "%s this week · %d in all" % (state.plural(s["visits_week"], "visit"), s["views"])
        self.live_badge.text = "Live" if s["published"] else "Not published"
        self.live_badge.role = ["badge", "badge-good"] if s["published"] else ["badge"]
        self.open_link.visible = s["published"]
        state.set_attr(self.open_link, "href", s.get("url") or "#")
        self.publish_button.text = "Take offline" if s["published"] else "Put online"
        self.publish_button.role = ["btn", "btn-sm", "btn-ghost"] if s["published"] else ["btn", "btn-sm", "btn-primary"]
        started = s["started"] or self.began
        self.welcome.visible = not started
        self.builder.visible = started
        self._dirty_ui()
        if started:
            self._sections()
            self.dev_desktop.classes["on"] = self.device == "desktop"
            self.dev_phone.classes["on"] = self.device == "phone"
            self._preview()

    def _sections(self):
        self.sections_panel.items = [dict(sec, model=self.m, rid=self.rid, open=bool(self.open.get(sec["id"]))) for sec in site_model.sections(self.m)]

    def _dirty_ui(self):
        if not self.m.dirty:
            self.saved_label.text = "Changes save by themselves" if not self.m.D.get("draft") else "Draft saved: Publish changes (top) to update the site"

    def _changed(self, path):
        self.pv_status.text = "Preview"
        self.preview_timer.interval = 0.9
        self.saved_label.text = "Saving…"
        if self.timer is not None:
            window.clearTimeout(self.timer)
        self.timer = window.setTimeout(self._save_draft, 1200)

    def _save_draft(self):
        self.timer = None
        r = state.call_quiet("save_site_draft", self.rid, self.m.F)
        if not r:
            self.saved_label.text = "Not saved: offline? Change something again to retry."
        elif r.get("ok") is False:
            self.saved_label.text = "Not saved: " + (r.get("error") or "check the form.")
        elif r.get("live"):
            self.m.load(r)
            self.saved_label.text = "Saved. Your website is updated."
        else:
            self.m.dirty = False
            self.m.D["draft"] = dict(self.m.F)
            self.saved_label.text = "Draft saved: Publish changes (top) to update the site"
            self.rnav.set_draft(True)

    def _flush(self, **event_args):
        if self.timer is not None:
            window.clearTimeout(self.timer)
            self._save_draft()
            if (self.saved_label.text or "").startswith("Not saved"):
                self.rnav.blocked = True  # the publish waits: the last change did not reach the draft

    def _drop(self, **event_args):
        if self.timer is not None:
            window.clearTimeout(self.timer)
            self.timer = None

    def _reload(self, **event_args):
        self.m.load(anvil.server.call("get_site", self.rid))
        self._draw()

    def _redraw_event(self, **event_args):
        self._sections()
        self._changed("")

    def _reorder(self, ids):
        """A section was dragged (or moved with the arrow keys on its grip): that is the page's new order."""
        self.m.set("content.order", [str(i) for i in ids if str(i) in site_model.MOVABLE])
        self._sections()
        state.toast("Section moved", "ok")

    def _open_event(self, sid, is_open, **event_args):
        self.open[sid] = is_open

    # ---------------------------------------------------------------- preview
    @handle("preview_timer", "tick")
    def preview_timer_tick(self, **event_args):
        self.preview_timer.interval = 0
        self._preview()

    def _preview(self):
        self.pv_status.text = "Updating…"
        try:
            r = anvil.server.call_s("preview_site", self.rid, self.m.F)
        except Exception:
            self.pv_status.text = "Preview failed"
            return
        if r and r.get("html"):
            self.dom_nodes["frame"].srcdoc = r["html"]
        self.pv_status.text = "Preview"
        self._fit()

    def _fit(self):
        box, fr = self.dom_nodes["pvbox"], self.dom_nodes["frame"]
        if not box.clientWidth:
            return
        phone = self.device == "phone"
        w = 390 if phone else 1280
        k = min(1, (box.clientHeight - 32) / 844.0, box.clientWidth / 420.0) if phone else box.clientWidth / float(w)
        fr.style.width = "%dpx" % w
        fr.style.height = "%dpx" % (844 if phone else box.clientHeight / k)
        fr.style.transform = ("translateX(-50%%) scale(%f)" % k) if phone else ("scale(%f)" % k)
        fr.style.transformOrigin = "50% 0" if phone else "0 0"
        box.classList.toggle("phone", phone)

    def device_click(self, event):
        self.device = event.currentTarget.getAttribute("data-dev")
        self.dev_desktop.classes["on"] = self.device == "desktop"
        self.dev_phone.classes["on"] = self.device == "phone"
        self._fit()

    @handle("", "show")
    def form_show(self, **event_args):
        window.addEventListener("resize", self._resize)
        self._fit()

    @handle("", "hide")
    def form_hide(self, **event_args):
        window.removeEventListener("resize", self._resize)

    # ---------------------------------------------------------------- start, save, publish, download
    def begin_click(self, event):
        self.began = True
        self._draw()

    def example_click(self, event):
        if self.m.D["site"]["started"] and not confirm("Your own texts on the website form are replaced by the example. Your restaurant's details stay.",
                                                       title="Load the Dilettante example?", buttons=[("Keep mine", False), ("Load it", True)]):
            return
        r = state.call("load_site_example", self.rid)
        if r:
            self.m.load(r)
            self.began = True
            self._draw()
            state.toast("Example loaded. Change anything: it saves by itself.", "ok")

    def _save(self, extra=None):
        if self.timer is not None:
            window.clearTimeout(self.timer)
            self.timer = None
        data = dict(self.m.F, **(extra or {}))
        r = state.call("save_site", self.rid, data)
        if not r:
            return False
        self.m.load(r)
        self.began = True
        self._draw()
        self.rnav.show(r["nav"])
        if extra and "published" in extra:
            state.toast("Your website is live" if extra["published"] else "Your website is offline", "ok")
        return True

    @handle("publish_button", "click")
    def publish_button_click(self, **event_args):
        self._save({"published": not self.m.D["site"]["published"]})

    @handle("download_button", "click")
    def download_button_click(self, **event_args):
        notes = []  # say what the .zip will and won't hold before making it
        if self.m.dirty or self.timer is not None or self.m.D.get("draft"):
            notes.append("The download holds your website as it was last published: the changes you made since then are not in it. "
                         "To include them, press Publish changes (top) first.")
        if not self.m.D["site"]["published"]:
            notes.append("Your PlanPlate website is offline. The downloaded copy still opens, takes bookings and shows your gallery, "
                         "but its hours, specials, events and menu stay as they are today until you press Put online.")
        if notes and not confirm(" ".join(notes), title="Download this copy?", buttons=[("Not now", False), ("Download anyway", True)]):
            return
        media = anvil.server.call("download_site", self.rid)
        if media:
            anvil.media.download(media)
