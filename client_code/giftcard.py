"""Draws a gift card (HTML) the same way everywhere: the thank-you page, the card page #gift/<code>, and the staff
screens. card = GiftCards.view(card, code=True)."""
from anvil.js import window

from . import i18n, pp

T = i18n.T


def esc(s):
    return window.PP.esc(str(s or ""))


def state_text(card):
    st = card.get("state")
    if st == "later":
        return T("gc_st_later", d=pp.fmt_date(card.get("valid_from")))
    return {"used": T("gc_st_used"), "void": T("gc_st_void"), "expired": T("gc_st_expired")}.get(st, "")


def card_html(card, qr=True, big=False):
    R = card.get("restaurant") or {}
    bonus = card.get("kind") == "bonus"
    who = []
    if card.get("to_name"):
        who.append(esc(T("gc_for_n", n=card["to_name"])))
    if card.get("from_name") and not bonus:
        who.append(esc(T("gc_from_n", n=card["from_name"])))
    msg = ('<p class="pp-gc-msg">“%s”</p>' % esc(card["message"])) if card.get("message") and not bonus else ""
    until = T("gc_until", d=pp.fmt_date(card["expires"])) if card.get("expires") else T("gc_no_expiry")
    st = state_text(card)
    left = ""
    if card.get("balance") != card.get("amount") or st:
        left = '<div class="pp-gc-left"><span>%s</span><b>%s</b></div>' % (esc(T("gc_left")), esc(card.get("balance_text")))
    code = card.get("code_text") or ("…" + card.get("last4", ""))
    qr_html = ('<div class="pp-gc-qr" aria-hidden="true">%s</div>' % pp.qr_svg(card["url"], 132 if big else 104)) if qr and card.get("url") else ""
    return ('<article class="pp-gc%s%s" aria-label="%s">'
            '<div class="pp-gc-top"><span class="pp-gc-kind">%s</span>%s</div>'
            '<div class="pp-gc-name">%s</div>'
            '<div class="pp-gc-amount">%s</div>%s'
            '%s%s'
            '<div class="pp-gc-foot"><div><div class="pp-gc-cap">%s</div><div class="pp-gc-code">%s</div>'
            '<div class="pp-gc-until">%s</div></div>%s</div>'
            '</article>') % (
        " big" if big else "", " off" if st and card.get("state") != "later" else "", esc(T("gc_kind") + " · " + R.get("name", "")),
        esc(T("gc_bonus_card") if bonus else T("gc_kind")), ('<span class="pp-gc-st">%s</span>' % esc(st)) if st else "",
        esc(R.get("name", "")), esc(card.get("amount_text")), left,
        ('<p class="pp-gc-who">%s</p>' % " · ".join(who)) if who else "", msg,
        esc(T("gc_code")), esc(code), esc(until), qr_html)


def print_cards(cards):
    """Each card on its own sheet with its terms, then the browser's print dialog."""
    node = window.document.getElementById("pp-gc-print")
    if node is None:
        node = window.document.createElement("div")
        node.id = "pp-gc-print"
        body = window.document.body
        if body is not None:
            body.appendChild(node)
    node.innerHTML = "".join('<section class="pp-gc-sheet">%s<p class="pp-gc-show">%s</p><p class="pp-gc-terms">%s</p></section>'
                             % (card_html(c, big=True), esc(T("gc_show")), esc(c.get("terms"))) for c in cards)
    pp.html_class("pp-print-gift", True)
    window.print()
    pp.html_class("pp-print-gift", False)
