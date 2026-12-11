"""The app starts here (anvil.yaml: startup module). The Privacy & Terms kit, then the page for the address in the
browser bar. The router asks the server who is signed in (one call, Anvil's loading spinner shows meanwhile) at the
first page that needs to know: guest pages (#book, #r, #menu) open without it, as they are often embedded in a
restaurant's website."""
from . import legal, pp, router
from . import session_guard

session_guard.start()  # an expired server session reloads quietly instead of "Session expired, refresh now"

LEGAL_THEME = {"accent": "#826638"}  # colours for the Privacy & Terms page (the brass of app.css)

legal.setup(LEGAL_THEME)
pp.setup()
router.start()  # router.show() -> router._who(): who is signed in
