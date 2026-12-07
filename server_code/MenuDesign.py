# MenuDesign — Server Module. The menu designer (#menudesign/<rid>): the restaurant's dishes laid out as a printable or
# screen menu on a background, in many formats, without Canva (2026-12-07).
#   The drawing happens in the browser (theme/assets/pp-menucard.js): it places the text on the background and makes
#   the PNG / PDF. The server only keeps:
#     restaurants.menu_design  (simpleObject)  the last design: format, background, texts, look, text area
#     menu_backgrounds table                    empty backgrounds the restaurant uploaded, served at /_/api/menubg/<key>
#                                               (same origin, so the browser canvas can export them)
#   A finished menu can go straight onto the guest menu as a menu file (Legacy.add_menu_file).
#   managers: get_menu_design, save_menu_design, add_menu_background, delete_menu_background, save_menu_export
import uuid

import anvil.server
from anvil.tables import app_tables

from . import Booking as B
from . import Legacy as L
from . import Menu as M
from .Portal import _rest, _child, _nav

FORMATS = ("a4", "a5", "letter", "dl", "tent", "a4l", "post", "story", "tv", "square")
PRESETS = ("paper", "chalk", "kraft", "botanical", "deco", "wash", "terracotta", "bands", "forest", "wood")
FONTS = ("classic", "elegant", "modern", "bistro", "typewriter", "clean")
CHOICES = {"format": FORMATS, "font": FONTS, "align": ("center", "left"), "columns": ("auto", "1", "2", "3"),
           "fill": ("1", "0.85", "0.7"), "panel": ("none", "light", "dark"), "bg_kind": ("preset", "image")}
TEXTS = {"title": 80, "subtitle": 120, "footer": 200}
FLAGS = ("show_desc", "show_tags", "show_sold", "show_prices")
BOX = ("t", "r", "b", "l")
MAX_BACKGROUNDS = 24
MAX_BG = 15 * 1048576
BG_TYPES = ("image/jpeg", "image/png", "image/webp")


def _bg_view(row):
    return {"id": row.get_id(), "name": row["name"] or "", "url": "%s/_/api/menubg/%s" % (anvil.server.get_app_origin(), row["key"])}


def _backgrounds(r):
    return [_bg_view(b) for b in sorted(app_tables.menu_backgrounds.search(restaurant=r), key=B._created_key, reverse=True)]


def _defaults(r):
    bits = [x for x in (r["address"], r["phone"]) if x]
    return {"format": "a4", "bg_kind": "preset", "bg": "paper", "font": "classic", "align": "center", "columns": "auto",
            "fill": "1", "panel": "none", "color": "", "accent": "", "title": r["name"] or "", "subtitle": "",
            "footer": " · ".join(bits), "show_desc": True, "show_tags": True, "show_sold": False, "show_prices": True,
            "sections": None, "box": None}


def clean(design, r):
    """A design from the browser, with only known keys and values (anything else is dropped or reset)."""
    d = dict(design or {}) if isinstance(design, dict) else {}
    out = _defaults(r)
    for k, allowed in CHOICES.items():
        if str(d.get(k)) in allowed:
            out[k] = str(d[k])
    for k, n in TEXTS.items():
        if k in d:
            out[k] = str(d.get(k) or "").strip()[:n]
    for k in FLAGS:
        if k in d:
            out[k] = bool(d[k])
    for k in ("color", "accent"):
        v = str(d.get(k) or "")
        out[k] = v if len(v) == 7 and v[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in v[1:]) else ""
    bg = str(d.get("bg") or "")
    if out["bg_kind"] == "preset":
        out["bg"] = bg if bg in PRESETS else "paper"
    else:
        out["bg"] = bg[:40]
    secs = d.get("sections")
    if isinstance(secs, list):
        out["sections"] = [str(s)[:40] for s in secs][:60]
    box = d.get("box")
    if isinstance(box, dict):
        try:
            out["box"] = {k: max(0.0, min(45.0, round(float(box.get(k, 0)), 1))) for k in BOX}
        except (TypeError, ValueError):
            out["box"] = None
    return out


def _saved(r):
    """The stored design, or {} (also before the owner accepts the new menu_design column)."""
    try:
        d = r["menu_design"]
    except Exception:
        return {}
    return d if isinstance(d, dict) else {}


def _state(r):
    saved = _saved(r)
    return {"ok": True, "nav": _nav(r), "name": r["name"] or "", "slug": r["slug"], "design": clean(saved, r) if saved else _defaults(r),
            "saved": bool(saved), "sections": M._menu(r, include_hidden=True), "tags": M.TAGS,
            "backgrounds": _backgrounds(r), "languages": list(B.LANGS)}


@anvil.server.callable(require_user=True)
def get_menu_design(rid):
    return _state(_rest(rid, "manager"))


@anvil.server.callable(require_user=True)
def save_menu_design(rid, design):
    r = _rest(rid, "manager")
    d = clean(design, r)
    if d["bg_kind"] == "image":
        try:
            _child(app_tables.menu_backgrounds, r, d["bg"])
        except Exception:
            d["bg_kind"], d["bg"] = "preset", "paper"
    r["menu_design"] = d
    return {"ok": True, "design": d}


@anvil.server.callable(require_user=True)
def add_menu_background(rid, media, name=""):
    r = _rest(rid, "manager")
    if media is None:
        return {"ok": False, "error": "Choose a picture (JPEG, PNG or WebP)."}
    if (media.content_type or "").lower() not in BG_TYPES:
        return {"ok": False, "error": "Backgrounds can be JPEG, PNG or WebP pictures."}
    if len(media.get_bytes()) > MAX_BG:
        return {"ok": False, "error": "That picture is over 15 MB. Make it smaller first."}
    if len(app_tables.menu_backgrounds.search(restaurant=r)) >= MAX_BACKGROUNDS:
        return {"ok": False, "error": "You have %d backgrounds. Delete one first." % MAX_BACKGROUNDS}
    name = str(name or getattr(media, "name", "") or "Background").rsplit(".", 1)[0].strip()[:60] or "Background"
    row = app_tables.menu_backgrounds.add_row(restaurant=r, key=uuid.uuid4().hex, name=name, image=media,
                                              content_type=(media.content_type or "").lower(), created=B.now_utc())
    return {"ok": True, "background": _bg_view(row), "backgrounds": _backgrounds(r)}


@anvil.server.callable(require_user=True)
def delete_menu_background(rid, bid):
    r = _rest(rid, "manager")
    _child(app_tables.menu_backgrounds, r, bid).delete()
    d = _saved(r)
    if d and d.get("bg_kind") == "image" and d.get("bg") == bid:
        r["menu_design"] = dict(d, bg_kind="preset", bg="paper")
    return {"ok": True, "backgrounds": _backgrounds(r)}


@anvil.server.callable(require_user=True)
def save_menu_export(rid, media, title, language=""):
    """The finished menu (PDF or picture) onto the guest menu, as a menu file."""
    _rest(rid, "manager")
    return L.add_menu_file(rid, media, title, language)


@anvil.server.http_endpoint("/menubg/:key")
def menu_background(key, **kw):
    """An uploaded background picture. The key is random, and the picture has no text on it."""
    row = app_tables.menu_backgrounds.get(key=str(key or "")[:40]) if key else None
    if row is None or row["image"] is None:
        return anvil.server.HttpResponse(404, "Not found", headers={"Content-Type": "text/plain; charset=utf-8"})
    return anvil.server.HttpResponse(200, row["image"], headers={"Content-Type": row["content_type"] or "image/jpeg",
                                                                 "Cache-Control": "private, max-age=86400"})
