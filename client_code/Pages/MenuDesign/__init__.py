from anvil import *
import anvil.js
import anvil.server
from anvil.js import window

from ._anvil_designer import MenuDesignTemplate
from ... import router, state

FLAGS = [("show_desc", "Descriptions"), ("show_tags", "Dietary labels"), ("show_prices", "Prices"), ("show_sold", "Sold-out dishes")]
LOOK = [("font", "Lettering", None), ("align", "Text", [("center", "Centred"), ("left", "Left, prices on the right")]),
        ("columns", "Columns", [("auto", "Automatic"), ("1", "1"), ("2", "2"), ("3", "3")]),
        ("fill", "Text size", [("1", "Fill the space"), ("0.85", "Roomy"), ("0.7", "Airy")]),
        ("panel", "Card behind the text", [("none", "None"), ("light", "Light"), ("dark", "Dark")])]
PRINT = ("a4", "a5", "letter", "dl", "tent", "a4l")


class MenuDesign(MenuDesignTemplate):
    """#menudesign/<rid>: the menu designer. The restaurant's dishes placed on a background (an uploaded empty picture
    or one of the 10 drawn by theme/assets/pp-menucard.js) in 10 formats, then a PDF, a PNG, print, or straight onto
    the guest menu as a menu file. The drawing is all in pp-menucard.js (window.PPMenu); this page holds the choices
    (self.d, saved with save_menu_design) and redraws the preview after each one (2026-12-07)."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        self.rid = args[0]
        window.PP.loadScript("_/theme/pp-menucard.js")  # a Promise: Anvil waits for it
        self.M = window.PPMenu
        self.D = anvil.server.call("get_menu_design", self.rid)
        self.d = dict(self.D["design"])
        self.guide = False
        self.rnav.show(self.D["nav"])
        state.set_attr(self.dishes_link, "href", router.href("dishes", self.rid))
        for box in (self.title_box, self.subtitle_box, self.footer_box):
            box.add_event_handler("change", self._texts)
        self.format_panel.add_event_handler("x-chip", self._format)
        self.sections_panel.add_event_handler("x-chip", self._section)
        self.flags_panel.add_event_handler("x-chip", self._flag)
        self.options_panel.add_event_handler("x-style", self._look)
        self.title_box.text, self.subtitle_box.text, self.footer_box.text = self.d["title"], self.d["subtitle"], self.d["footer"]
        self._draw_all()

    # ---------------------------------------------------------------- what the engine gets
    def _bg_url(self):
        for b in self.D["backgrounds"]:
            if b["id"] == self.d["bg"]:
                return b["url"]
        return ""

    def _chosen(self):
        pick = self.d.get("sections")
        return [s for s in self.D["sections"] if pick is None or s["id"] in pick]

    def spec(self):
        sp = {k: v for k, v in self.d.items() if k != "sections"}
        if sp["bg_kind"] == "image":
            sp["bg_url"] = self._bg_url()
            if not sp["bg_url"]:
                sp["bg_kind"], sp["bg"] = "preset", "paper"
        secs = []
        for s in self._chosen():
            items = [{"name": i["name"], "description": i["description"], "price": i["price"], "tags": i["tags"]}
                     for i in s["items"] if self.d.get("show_sold") or i["available"]]
            if items:
                secs.append({"title": s["title"], "description": s["description"], "items": items})
        sp["sections"] = secs
        return sp

    def _box(self):
        b = self.d.get("box")
        if b:
            return b
        if self.d["bg_kind"] == "image":
            return {"t": 12, "r": 12, "b": 12, "l": 12}
        o = self.M.presetBox(self.d["bg"])
        return {k: o[k] for k in ("t", "r", "b", "l")}

    # ---------------------------------------------------------------- drawing the controls
    def _draw_all(self):
        self._draw_format()
        self._draw_bgs()
        self._draw_text()
        self._draw_look()
        self._draw_box()
        self.render()

    def _draw_format(self):
        f = self.d["format"]
        self.format_panel.items = [{"label": x.name, "value": x.key, "on": x.key == f, "group": "format", "title": x.hint} for x in self.M.FORMATS]
        self.format_hint.text = next((x.hint for x in self.M.FORMATS if x.key == f), "")

    def _draw_bgs(self):
        ups = [{"id": b["id"], "name": b["name"], "url": b["url"]} for b in self.D["backgrounds"]]
        self.M.grid(self.dom_nodes["bg_grid"], {"format": self.d["format"], "kind": self.d["bg_kind"], "key": self.d["bg"], "uploads": ups},
                    anvil.js.report_exceptions(self._pick_bg), anvil.js.report_exceptions(self._delete_bg))

    def _draw_text(self):
        chosen = [s["id"] for s in self._chosen()]
        self.sections_panel.items = [{"label": "%s (%d)" % (s["title"], len(s["items"])), "value": s["id"], "on": s["id"] in chosen, "group": "sec"}
                                     for s in self.D["sections"]]
        self.no_dishes.visible = not any(s["items"] for s in self.D["sections"])
        self.flags_panel.items = [{"label": label, "value": k, "on": bool(self.d.get(k)), "group": "flag"} for k, label in FLAGS]

    def _draw_look(self):
        fonts = [(k, self.M.FONTS[k].name) for k in ("classic", "elegant", "modern", "bistro", "typewriter", "clean")]
        self.options_panel.items = [{"key": k, "label": label, "choices": ch or fonts, "value": self.d.get(k)} for k, label, ch in LOOK]
        sp = self.spec()
        p = next((x for x in self.M.PRESETS if x.key == sp["bg"]), self.M.PRESETS[0])
        setattr(anvil.js.get_dom_node(self.ink_in), "value", self.d.get("color") or p.ink)
        setattr(anvil.js.get_dom_node(self.accent_in), "value", self.d.get("accent") or p.accent)

    def _draw_box(self):
        b = self._box()
        for k in ("t", "r", "b", "l"):
            setattr(anvil.js.get_dom_node(getattr(self, "box_" + k)), "value", str(b[k]))
        self.guide_button.text = "Hide the text area" if self.guide else "Show the text area"

    def render(self):
        node = self.dom_nodes["prev"]
        full = self.M.fullSize(self.d["format"])
        avail = max(240, node.clientWidth or 520)
        tall = max(320, (window.innerHeight or 900) * 0.78)
        w = min(avail, tall * full.w / full.h)
        canvas = self.dom_nodes["canvas"]
        canvas.style.width = "%dpx" % w
        dpr = min(2, window.devicePixelRatio or 1)
        try:
            res = self.M.render(canvas, self.spec(), {"width": w * dpr, "guide": self.guide})
        except Exception as e:
            self.fit_label.text = str(e)
            return
        if not self.spec()["sections"]:
            self.fit_label.text = "No dishes chosen: pick at least one section with dishes."
            self.fit_label.role = ["small", "msg-note"]
        elif res.fits:
            self.fit_label.text = "Everything fits%s." % (" in %d columns" % res.columns if res.columns > 1 else "")
            self.fit_label.role = ["small", "muted"]
        else:
            self.fit_label.text = "Too many dishes for this size: choose fewer sections, hide the descriptions, make the text area bigger, or pick a larger format."
            self.fit_label.role = ["small", "msg-note"]
        canvas.setAttribute("aria-label", "Preview of the menu: %s, %s" % (self.format_hint.text, self.d.get("title") or "menu"))

    # ---------------------------------------------------------------- choices
    def _format(self, value, **event_args):
        self.d["format"] = value
        self._draw_format()
        self._draw_bgs()
        self.render()

    def _pick_bg(self, kind, key):
        self.d["bg_kind"], self.d["bg"], self.d["box"] = kind, key, None
        self.d["color"] = self.d["accent"] = ""
        self._draw_bgs()
        self._draw_look()
        self._draw_box()
        self.render()

    def _delete_bg(self, bid):
        b = next((x for x in self.D["backgrounds"] if x["id"] == bid), None)
        if b is None or not confirm("It goes from your backgrounds. Menus you already made keep it.", title="Delete %s?" % b["name"],
                                    buttons=[("Keep it", False), ("Delete", True)]):
            return
        r = state.call("delete_menu_background", self.rid, bid)
        if r:
            self.D["backgrounds"] = r["backgrounds"]
            if self.d["bg_kind"] == "image" and self.d["bg"] == bid:
                self.d["bg_kind"], self.d["bg"], self.d["box"] = "preset", "paper", None
            self._draw_all()

    @handle("bg_loader", "change")
    def bg_loader_change(self, file, **event_args):
        if file is None:
            return
        r = state.call("add_menu_background", self.rid, file, file.name or "")
        self.bg_loader.clear()
        if r:
            self.D["backgrounds"] = r["backgrounds"]
            state.toast("Background added", "ok")
            self._pick_bg("image", r["background"]["id"])

    def _texts(self, **event_args):
        self.d["title"] = (self.title_box.text or "").strip()
        self.d["subtitle"] = (self.subtitle_box.text or "").strip()
        self.d["footer"] = (self.footer_box.text or "").strip()
        self.render()

    def _section(self, value, **event_args):
        chosen = [s["id"] for s in self._chosen()]
        chosen = [x for x in chosen if x != value] if value in chosen else chosen + [value]
        order = [s["id"] for s in self.D["sections"]]
        self.d["sections"] = [x for x in order if x in chosen]
        self._draw_text()
        self.render()

    def _flag(self, value, **event_args):
        self.d[value] = not self.d.get(value)
        self._draw_text()
        self.render()

    def _look(self, key, value, **event_args):
        self.d[key] = value
        if key == "panel":
            self.d["color"] = self.d["accent"] = ""
        self._draw_look()
        self.render()

    def color_input(self, event):
        k = event.currentTarget.getAttribute("data-k")
        self.d[k] = event.currentTarget.value
        self.render()

    @handle("auto_colors", "click")
    def auto_colors_click(self, **event_args):
        self.d["color"] = self.d["accent"] = ""
        self._draw_look()
        self.render()

    def box_input(self, event):
        b = dict(self._box())
        b[event.currentTarget.getAttribute("data-k")] = float(event.currentTarget.value)
        self.d["box"] = b
        self.guide = True
        self.guide_button.text = "Hide the text area"
        self.render()

    @handle("guide_button", "click")
    def guide_button_click(self, **event_args):
        self.guide = not self.guide
        self._draw_box()
        self.render()

    @handle("box_reset", "click")
    def box_reset_click(self, **event_args):
        self.d["box"] = None
        self._draw_box()
        self.render()

    # ---------------------------------------------------------------- files
    def _name(self, ext):
        return "%s-menu-%s.%s" % (self.D["slug"] or "planplate", self.d["format"], ext)

    def _save(self, quiet=True):
        r = anvil.server.call_s("save_menu_design", self.rid, self.d) if quiet else state.call("save_menu_design", self.rid, self.d)
        if r and not quiet:
            state.toast("Design saved", "ok")

    def _download(self, kind, ext):
        if not self.spec()["sections"]:
            state.toast("Pick at least one section with dishes first.", "error")
            return
        with Notification("Making the file…", timeout=None):
            f = self.M.file(self.spec(), kind, self._name(ext))
        self.M.download(f)
        self._save()

    @handle("pdf_button", "click")
    def pdf_button_click(self, **event_args):
        self._download("pdf", "pdf")

    @handle("png_button", "click")
    def png_button_click(self, **event_args):
        self._download("png", "png")

    @handle("print_button", "click")
    def print_button_click(self, **event_args):
        self.M.print(self.spec())
        self._save()

    @handle("empty_button", "click")
    def empty_button_click(self, **event_args):
        sp = self.spec()
        name = "%s-background-%s.png" % (sp["bg"] if sp["bg_kind"] == "preset" else "own", self.d["format"])
        self.M.download(self.M.emptyFile(sp, name))

    @handle("guest_button", "click")
    def guest_button_click(self, **event_args):
        if not self.spec()["sections"]:
            state.toast("Pick at least one section with dishes first.", "error")
            return
        pdf = self.d["format"] in PRINT
        title = (self.d.get("subtitle") or "Menu")[:60]
        self.guest_button.enabled = False  # making and sending the file takes a moment: a second click would add it twice
        try:
            with Notification("Making the file…", timeout=None):
                f = self.M.file(self.spec(), "pdf" if pdf else "jpg", self._name("pdf" if pdf else "jpg"))
            r = state.call("save_menu_export", self.rid, anvil.js.to_media(f), title, "")
        finally:
            self.guest_button.enabled = True
        if r:
            self._save()
            state.toast("Added to the guest menu as “%s”. Rename or remove it on the Menu tab." % title, "ok")

    @handle("save_button", "click")
    def save_button_click(self, **event_args):
        self._save(quiet=False)
