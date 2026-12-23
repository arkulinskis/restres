"""Page addresses: #name/arg1/arg2 -> a page Form (open_form), with sign-in rules.

Links in templates are plain <a href="#dashboard">; code calls router.go("hours", rid).

    PAGES[name] = (who may open it, browser-tab title)   who: None = anyone, "guest" = signed out only, "user", "admin"
    NAV = the main menu (header + phone tab bar, signed-in people): (page, label, icon). At most 4.
    PUBLIC = guest pages without the app's header and footer (the booking form is embedded in restaurants' websites).
    RESTAURANT = per-restaurant pages, #<page>/<restaurant id>[/more]; their tabs are in Components/RestaurantNav.
The guest addresses are the same as before the Forms rebuild (#book/<slug>[/<lang>], #r/<token>, #menu/<slug>), so
links in emails, QR codes and websites keep working.
"""
import anvil
import anvil.js
import anvil.server
from anvil.js import window

from . import state

PAGES = {
    "landing": (None, "Restaurant reservations, made simple"),
    "auth": ("guest", "Sign in"),
    "dashboard": ("user", "Your restaurants"),
    "today": ("user", "Today"),
    "reservations": ("user", "Reservations"),
    "guests": ("user", "Guests"),
    "giftcards": ("user", "Gift cards"),
    "insights": ("user", "Insights"),
    "hours": ("user", "Opening hours"),
    "special": ("user", "Special days & periods"),
    "tables": ("user", "Tables & layout"),
    "events": ("user", "Events"),
    "dishes": ("user", "Menu"),
    "menudesign": ("user", "Menu designer"),
    "gallery": ("user", "Gallery"),
    "website": ("user", "Website"),
    "elements": ("user", "Website elements"),
    "share": ("user", "Share & QR codes"),
    "settings": ("user", "Settings"),
    "profile": ("user", "Your profile"),
    "join": ("user", "Join a restaurant"),
    "howto": (None, "How to use PlanPlate"),
    "admin": ("admin", "Admin"),
    "book": (None, "Book a table"),
    "r": (None, "Your reservation"),
    "offer": (None, "A table is free"),
    "menu": (None, "Menu"),
    "giftcard": (None, "Gift cards"),
    "gift": (None, "Gift card"),
    "tickets": (None, "Tickets"),
    "ticket": (None, "Your ticket"),
}
NAV = [("dashboard", "Restaurants", "grid"), ("howto", "How to", "book")]
PUBLIC = ("book", "r", "offer", "menu", "giftcard", "gift", "tickets", "ticket")
RESTAURANT = ("today", "reservations", "guests", "giftcards", "insights", "hours", "special", "tables", "events", "dishes", "menudesign", "gallery", "website", "elements", "share", "settings")
APP_NAME = "PlanPlate"
_r: dict = {"after": "", "listening": False, "page": "", "asked": False}


def _form(name):
    """The page's Form class (imported when first needed, so start-up and the booking form stay quick)."""
    if name == "landing":
        from .Pages.Landing import Landing
        return Landing
    if name == "auth":
        from .Pages.Auth import Auth
        return Auth
    if name == "dashboard":
        from .Pages.Dashboard import Dashboard
        return Dashboard
    if name == "today":
        from .Pages.Today import Today
        return Today
    if name == "reservations":
        from .Pages.Reservations import Reservations
        return Reservations
    if name == "guests":
        from .Pages.Guests import Guests
        return Guests
    if name == "giftcards":
        from .Pages.GiftCards import GiftCards
        return GiftCards
    if name == "insights":
        from .Pages.Insights import Insights
        return Insights
    if name == "offer":
        from .Pages.Offer import Offer
        return Offer
    if name == "giftcard":
        from .Pages.GiftShop import GiftShop
        return GiftShop
    if name == "gift":
        from .Pages.GiftView import GiftView
        return GiftView
    if name == "hours":
        from .Pages.Hours import Hours
        return Hours
    if name == "special":
        from .Pages.Special import Special
        return Special
    if name == "tickets":
        from .Pages.EventShop import EventShop
        return EventShop
    if name == "ticket":
        from .Pages.TicketView import TicketView
        return TicketView
    if name == "tables":
        from .Pages.Tables import Tables
        return Tables
    if name == "events":
        from .Pages.Events import Events
        return Events
    if name == "dishes":
        from .Pages.Dishes import Dishes
        return Dishes
    if name == "menudesign":
        from .Pages.MenuDesign import MenuDesign
        return MenuDesign
    if name == "gallery":
        from .Pages.Gallery import Gallery
        return Gallery
    if name == "website":
        from .Pages.Website import Website
        return Website
    if name == "elements":
        from .Pages.Elements import Elements
        return Elements
    if name == "share":
        from .Pages.Share import Share
        return Share
    if name == "settings":
        from .Pages.Settings import Settings
        return Settings
    if name == "profile":
        from .Pages.Profile import Profile
        return Profile
    if name == "join":
        from .Pages.Join import Join
        return Join
    if name == "howto":
        from .Pages.HowTo import HowTo
        return HowTo
    if name == "book":
        from .Pages.Book import Book
        return Book
    if name == "r":
        from .Pages.Manage import Manage
        return Manage
    if name == "menu":
        from .Pages.PublicMenu import PublicMenu
        return PublicMenu
    from .Pages.Admin import Admin
    return Admin


def parse(hash_text):
    h = (hash_text or "").lstrip("#").lstrip("!").lstrip("/").split("?")[0]
    parts = [window.decodeURIComponent(p) for p in h.split("/") if p]
    return (parts[0] if parts else ""), parts[1:]


def href(name, *args):
    """'#name/arg1/arg2' with every part URL-encoded (row ids contain brackets and commas)."""
    return "#" + "/".join([name] + [window.encodeURIComponent(str(a)) for a in args if a not in (None, "")])


def home_page():
    return "dashboard" if state.me() else "landing"


def current():
    return _r["page"]


def _who():
    """Ask the server who is signed in: once, at the first page that needs to know. The guest pages (PUBLIC) open
    without asking, so a manager who follows a booking link and then opens a page of their own is still known."""
    if _r["asked"]:
        return
    _r["asked"] = True
    state.set_me(anvil.server.call("get_me"))
    if state.me():
        from . import legal
        legal.refresh_soon()


def refused(err):
    """True when the server refused a call: nobody is signed in, or no access to that restaurant
    (anvil.server.PermissionDenied, anvil.users.AuthenticationFailed). Matched by name, like session_guard.is_expired:
    the validator's stubs don't have the first class."""
    return type(err).__name__ in ("PermissionDenied", "AuthenticationFailed")


def _mark(name):
    """The page that is about to open: its name, the browser-tab title, and no app frame on the guest pages."""
    _r["page"] = name
    window.document.title = PAGES[name][1] + " · " + APP_NAME
    root = window.document.documentElement
    if root is not None:
        root.classList.toggle("pp-public", name in PUBLIC)
        window.PPL.page()  # the staff's language, also after a guest page in another one


def show():
    """Open the page for the current address."""
    name, args = parse(window.location.hash)
    if name not in PUBLIC:
        _who()
    if name not in PAGES:
        name, args = home_page(), []
    who = PAGES[name][0]
    if name == "landing" and state.me():
        name, args = "dashboard", []
    if who == "guest" and state.me():
        name, args = "dashboard", []
    elif who in ("user", "admin") and not state.me():
        _r["after"] = window.location.hash
        if name == "join":  # a team invitation: most people it reaches have no account yet
            state.toast("Create an account, or sign in, to join the restaurant.")
            name, args = "auth", ["signup"]
        else:
            name, args = "auth", []
    elif who == "admin" and not state.is_admin():
        state.toast("That page is for admins only.", "error")
        name, args = "dashboard", []
    if name in RESTAURANT and not args:
        name, args = "dashboard", []
    _mark(name)
    window.UI_READY = False
    try:
        page = _form(name)(args=args)
    except Exception as e:
        # The server refused the page's first call: a deleted restaurant, a link to somebody else's, access taken
        # away, or signed out in another tab. Say so and open a page that works, instead of leaving this one blank.
        if not refused(e):
            raise
        state.set_me(anvil.server.call("get_me"))
        if state.me():
            if name == "dashboard":
                raise
            state.toast(str(e.args[0]) if getattr(e, "args", None) else "You don't have access to that page.", "error")
            name, args = "dashboard", []
            replace("dashboard")
        else:
            _r["after"] = window.location.hash
            name, args = "auth", []
        _mark(name)
        page = _form(name)(args=args)
    anvil.open_form(page)
    shell = getattr(page, "layout", None)
    if shell is not None and hasattr(shell, "refresh"):
        shell.refresh(name)  # Anvil reuses the layout between pages: tell it who is signed in and which page is open
    window.scrollTo(0, 0)
    window.UI_READY = True  # tests and screenshots wait for this


def go(name, *args):
    """Go to a page. Same address again = reload the page."""
    target = href(name, *args)
    if window.location.hash == target:
        show()
    else:
        window.location.hash = target


def replace(name, *args):
    """Change the address without opening anything (a page that switches its own view)."""
    window.history.replaceState(None, "", href(name, *args))


def after_sign_in():
    """Where to go once someone signs in: the page they were heading for, or their restaurants."""
    target = _r["after"]
    _r["after"] = ""
    if not target:
        go("dashboard")
    elif target == window.location.hash:
        show()  # the address never changed (the sign-in box was shown in the page's place): open the page itself
    else:
        window.location.hash = target


def remember_after(target):
    _r["after"] = target


def waiting():
    """True while the sign-in box stands in for the page in the address bar (an invitation or approval link opened
    signed out): the address must stay as it is, so that a reload still leads to that page."""
    return bool(_r["after"]) and _r["after"] == window.location.hash


def _on_hash(event):
    show()


def start():
    if not _r["listening"]:
        window.addEventListener("hashchange", anvil.js.report_exceptions(_on_hash))
        _r["listening"] = True
    show()
