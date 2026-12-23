from anvil import *
import anvil.server
from anvil.js import window

from ._anvil_designer import LandingTemplate
from ... import state

# The short pitch and the step-by-step how-to (APP_MAKER/youtube), the two frames in the Watch section.
YT_VIDEO = "4KcdhVtqgNQ"
YT_HOWTO = "TPWUEVKvBaE"


class Landing(LandingTemplate):
    """#landing: what PlanPlate is, for visitors. The hero fills the screen on any monitor (photo panel left, the
    sign-in box right); the sections below explain the product. Signed-in people go to #dashboard instead."""

    def __init__(self, args: tuple = (), **properties):
        super().__init__(**properties)
        if not state.store_get("known"):  # a first visit: "Open your account", not "Welcome back"
            self.auth_box.set_mode("signup")
        self.add_event_handler("show", self._price)  # after the page is on screen, so the price never slows it down

    def _price(self, **event_args):
        """One quiet call: the price (only while billing is on) and whether there is a demo restaurant to show."""
        try:
            info = anvil.server.call_s("landing_info")
        except Exception:
            return
        p = info.get("pricing") or {}
        if p.get("on") and p.get("price"):
            self.price_label.text = "%s, everything included. Cancel any time." % p["price"]
            self.price_label.visible = True
            hero = self.dom_nodes["hero_price"]  # the same line under the headline, so nobody has to scroll for it
            hero.textContent = ("%d days free, then %s, everything included." % (p["trial"], p["price"]) if p.get("trial")
                                else "%s, everything included." % p["price"])
            if p.get("trial"):
                self.price_label.text = "%d days free, then %s, everything included. Cancel any time." % (p["trial"], p["price"])
            hero.hidden = False
        # the demo was removed (Admin -> Demo data) or could not be built: no dead "Book a table" links
        self.demo_sec.visible = self.demo_jump.visible = bool(info.get("demo"))
        self.demo_site.visible = bool(info.get("site"))

    def jump_click(self, event):
        window.PP.scrollToId(event.currentTarget.getAttribute("data-jump"))

    def mode_click(self, event):
        self.auth_box.set_mode(event.currentTarget.getAttribute("data-mode"))
        self.dom_nodes_box().scrollIntoView({"behavior": "smooth", "block": "center"})
        self.auth_box.set_mode(self.auth_box.mode, focus=True)

    def dom_nodes_box(self):
        from anvil.js import get_dom_node
        return get_dom_node(self.box_holder)

    def film_click(self, event):
        """Swap the cover for YouTube's privacy-enhanced player only when it's pressed."""
        self._swap_in_player(event, YT_VIDEO, "PlanPlate video")

    def film_howto_click(self, event):
        self._swap_in_player(event, YT_HOWTO, "PlanPlate how-to video")

    def _swap_in_player(self, event, video_id, title):
        frame = window.document.createElement("iframe")
        for k, v in (("src", "https://www.youtube-nocookie.com/embed/" + video_id + "?autoplay=1&rel=0&playsinline=1"),
                     ("title", title), ("allow", "autoplay; encrypted-media; picture-in-picture; fullscreen"),
                     ("allowfullscreen", ""), ("referrerpolicy", "strict-origin-when-cross-origin")):
            frame.setAttribute(k, v)
        cover = event.currentTarget
        cover.parentNode.replaceChild(frame, cover)
