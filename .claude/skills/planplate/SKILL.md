---
name: planplate
description: Context, workflow and recipes for PlanPlate (the restres project, folder restres-forms), the user's Anvil app for restaurant reservations, built as native Anvil Forms since Nov 2026. Managers run bookings, hours, tables, guests, menu, events, gallery and a generated website for all their restaurants; guests book through a form embedded in the restaurant's site. Load this before any feature request, bug fix, restyle or deploy for PlanPlate.
---

# PlanPlate: working on the app (native Anvil Forms)

**What it is:** a reservation portal and one-stop restaurant platform (brand PlanPlate, planplate.com).
- Managers sign in, create restaurants (about 10 each), and for each one set opening hours, tables, booking rules,
  menu, events, specials, gallery and a website. Staff see reservations, Today and the guest book.
- Guests book through `#book/<slug>[/<lang>]` (also inside an iframe or the Reserve button's pop-up from
  `/_/api/embed.js`), manage their booking at `#r/<token>` (no account), and read the menu at `#menu/<slug>` (the QR code).
- Bookings confirm themselves until the restaurant is 80% full (setting); past that, or for a large party, they wait
  as **pending** (header bell, dashboard banner, Reservations).

**Where it lives:**
- Folder `C:\Users\arkvi\Documents\CLAUDE\restres-forms\` = git clone of **github.com/arkulinskis/restres**.
  The user merged the Forms rebuild (branch `forms`) into **`master`** on 2026-11-04; master runs at
  planplate-test.anvil.app. "git" layout: the folder *is* the Anvil app. Pushing master is the deploy.
  The old JS source folder `C:\Users\arkvi\Documents\CLAUDE\restres` is retired: **never run its tools/deploy.py**
  (it would overwrite master with the old version).
- planplate.com still runs the older PlanPlate apps (client.planplate.com, restaurant.planplate.com) until the user migrates.
- Made from `APP_MAKER\template-forms`; Anvil's own skills: `APP_MAKER\vendor\anvil-agent-references\skills\client-forms`.

**What the user wants:** a modern, calm, high-end restaurant look: ivory paper, warm ink, brass accent; Cormorant
Garamond headings, Inter text. Mobile-first (every page fits 390 px), light and dark, and it must also look right on big
monitors (the landing hero fills the screen; `--maxw` and the root font size grow at 1680 px and 2200 px). Claude assumes
details and deploys. Guest texts and the staff screens in English, French,
Latvian and Russian (Admin and the How-to guide are English only).

## Workflow for any change

1. `git pull --ff-only` (Anvil commits "Edited ..." from the IDE; read them).
2. Edit a page's template and Python side by side (`client_code/Pages/X/form_template.html` + `__init__.py`).
3. `python tools/check.py` -> **ALL CHECKS PASSED** (anvil validate, JS syntax, asset hashes, server tests).
4. `python -I tools/ui_test.py` (Docker Desktop running) -> **ALL UI TESTS PASSED**. Server edits: `--restart`.
   It includes tools/ui/a11y.js: axe-core (WCAG 2.2 AA) on every page in light + dark, and keyboard checks on the
   booking form and the Privacy page. `--only a11y.js` runs just that. It ends with tools/ui/design.js (the rendered
   design check, desktop + phone): bans and fails must be zero.
   `--shots DIR` = every page, desktop + phone, light + dark, guest + member. The local App Server runs with
   `--auto-migrate`, so new tables/columns appear locally by themselves.
   Member pages sign in as your admin email (App Secret `admin_emails`) **on the local server only** (password in the git-ignored
   `tools/live/.test-account-password.txt`); that address is a manager of the demo restaurant.
5. `python tools/assets.py` after changing theme assets or head_html.
6. Commit as arkulinskis with the Co-Authored-By line; push. New tables/columns: the user accepts the **Schema Mismatch**.

## Architecture

```
client_code/
  startup.py        get_me (skipped on guest pages), legal kit, pp.setup (toasts), router.start()
  router.py         PAGES / NAV / PUBLIC (#book #r #menu: no app chrome) / RESTAURANT (#<page>/<restaurant id>[/more])
  state.py, auth.py the template's helpers (call, toast, store, set_attr, sign in/up/Google)
  pp.py             TABS + roles (can), dates, links (book_url, menu_url, manage_url), QR (qr_svg, qr_png), copy,
                    time_input (browser time picker on a TextBox), html_class, upload() (Cloudflare, Cloudinary or PlanPlate)
  i18n.py           every guest text in en/fr/lv: T(key, **vars), set_lang
  site_model.py     the website builder's form data (Model.get/set by dotted path) and its sections
  Layouts/Shell     header (Restaurants, approvals bell polled by a Timer, account menu), footer, guest footer
  Components/       RestaurantNav (the restaurant sub-menu on every restaurant page), AuthBox (sign in/up/reset),
                    SlotPicker (guests/calendar/times for #book and #r), Timeline (pp-timeline.js),
                    FloorPlan (pp-floor.js: Tables and event room set-ups), PhotoField
  Pages/            Landing Auth Dashboard Today Reservations Guests Hours Tables Events Dishes Gallery Website Elements
                    Share Settings Profile Admin + guest pages Book Manage PublicMenu
  Items/            RepeatingPanel rows (Chip is the generic pill: {label, value, on, disabled, group} -> x-chip)
  Dialogs/          BookingEditor WalkIn DaySheet NewRestaurant PeriodEditor SpecialEditor QuickHours SpecialDish PostPhoto
                    PhotoPicker EventEditor DishEditor SectionEditor GuestCard
theme/assets/       app.css (template tokens set to PlanPlate's look + --pp-* aliases + each page's styles),
                    pp-kit.js (window.PP: dates, time-zone search field, QR, Cloudflare/Cloudinary upload, .ics), pp-timeline.js,
                    pp-floor.js, pp-showcase.js (<planplate-showcase>, the gallery since Nov 19 2026), planplate-gallery.js
                    (the OLD <planplate-gallery>, kept for embeds already on sites like dilettante.lv), photos, icons
server_code/        Booking (rules engine), Portal (manager callables), Public (guest callables, /embed.js),
                    Menu, Board (Today, specials, posts, events), Media (Cloudflare R2, Cloudinary or Anvil media, /photo, /gallery feed),
                    Site (website builder, /_/api/site/<path>), Notify (emails), Guests (guest book), GuestNews
                    (PlanPlate's own booking tick + optional news list, /_/api/news/stop/<token>), DemoData (Maison
                    Lumière), Legacy (old PlanPlate endpoints + menu files), Accounts/Admin/Feedback/common (template),
                    SchemaCheck, seo_routes, legal_server
```

Every restaurant page: `RestaurantNav` at the top (`self.rnav.show(D["nav"])`, `prop:tab="<page>"`), data from one server
call in `__init__`, `_draw()` sets Labels/panels, dialogs return the page's new data. Guest pages call `i18n.set_lang`.

## The rules (Booking.py) and statuses

- Hours: periods with weekly maps; the shorter period wins on overlap; special days override. 00:00 closing = midnight.
- Tables join into one bookable unit for chosen hours/days; events can have their own room set-up.
- Statuses: pending, confirmed, **seated**, **done**, **no_show**, declined, cancelled. `ACTIVE` (hold a table) = pending,
  confirmed, seated. `VISITED` = seated, done (+ confirmed in the past) — the guest book counts these. Seated/done/no-show
  send no guest email.
- Guest book (Guests.py): guests matched by email, else phone digits, else name (`key_of`); stats are computed from
  reservations; the team's notes/tags/VIP live in the `guests` table. `get_day` adds a `guest` badge to every booking.

- **Read requests first** (`restaurants.review_notes`, Settings -> Approvals; the old PlanPlate always did this): when
  on, an online booking where the guest wrote a request waits as pending (`check_rules(..., notes=)`). Off for new
  restaurants, switched on for restaurants imported from the old PlanPlate. Read yes/no columns with `B.flag(r, name)`:
  it answers False while the live database doesn't have the column yet, so bookings never break on a pending schema change.

## The host stand (Reservations and Today; audit against the old apps 2026-11-11)

The old restaurant app's reservations list was what staff kept open on a tablet; these are its habits, kept on purpose:
- **Live:** `Pages/Reservations` asks `get_day_stamp` every minute (`live_timer`, and at once when the tab or tablet
  comes back: `visibilitychange`), reloads the day only when the stamp changed (`Portal._stamp`: bookings, rows,
  pending, last change), and never redraws under an open dialog (`self._dialogs`, `PP.dialogOpen`).
- **Chime:** a new booking or request plays two notes (`PP.chime` in pp-kit.js; browsers need one tap on the page
  first). "Chime on/off" is remembered per browser (`resChime`).
- **Awake:** `PP.wake(True)` on show / `False` on hide holds a screen wake lock while Reservations is open.
- **One tap:** list rows (`Items/ResRow` with `_act`) carry the next step: Approve (pending), Seat (confirmed, today
  only: `_today`), Finish (seated). Today -> Who's coming (`Items/Arrival`) has Seat / Finish too. Both raise
  `x-status(res, status)`.
- **Walk-in:** `Dialogs/WalkIn` = tap the party size (1-12) -> `quick_walk_in` seats them now at the best free table
  (no table free: saved without one). "Add a name or a note" opens the full editor instead.
- **Upcoming** (the old "All reservations"): third view, `get_upcoming` = every booking from today that holds a table.
- **Contact:** the booking editor shows Call (tel:) and Email (mailto:) links for an existing booking.
Old features deliberately not carried over: three Stripe plans (one flat plan now), the 20-photo and 1 MB menu-file
limits, the back office "demo mode" without an account (the landing page's demo restaurant replaces it), the
"Almost full" wording beside times (a dot marks times that need approval).

## Design (facelift 2026-11-11, APP_MAKER/design)

`python -I APP_MAKER/tools/design_check.py restres` -> DESIGN CHECK CLEAN; `python -I tools/ui_test.py --only design.js`
checks the rendered pages (desktop + phone). The rules that bit here:
- No small uppercase label above a heading (the old `eyebrow-label` role is gone). Dialogs have one title; a status
  goes beside it as a badge (`.pp-dlg-head`); a date or place line goes under the heading as ordinary text.
- No thick coloured side stripe: approval cards are tinted, opening-hours periods and calendar days carry a small
  colour swatch (`.pp-pc-hd::before`, `.pp-day::after`, the legend's shape).
- Nothing under 12 px (.75rem). Motion uses the kit's tokens (`--ease-out`, `--dur-fast`...); reduced motion keeps fades.
- Deliberate exceptions are marked `design-ok: <rule>` with the reason: Inter + Cormorant (the chosen fonts), the
  timeline's hour lines and hatching (they carry meaning), the landing's three numbered set-up steps.

## Demo restaurant

`DemoData.py` builds **Maison Lumière** (fictional bistro, Old Montréal, demo owner camille.demo@example.com, slug
`maison-lumiere`): hours, a summer period, holidays, 9 tables + a join, a 4-section menu, specials, a note of the day, two
public events, past visits (regulars, a no-show), bookings for the next open days, two pending requests, guest notes,
and a published website (`/_/api/site/maison-lumiere`). It loads by itself the first time the dashboard or its booking
form/menu opens; ADMIN_EMAILS become its managers. Admin -> Demo data reloads or removes it (removing is remembered).

## Replacing the old PlanPlate (client.planplate.com, restaurant.planplate.com)

The old apps live only in Anvil and must not be changed. Read-only copies (Anvil CLI checkout, push disabled) are in
`Documents/CLAUDE/planplate-old/client` (app AYKERJ732EPKSD2F: guest booking + public APIs) and `.../restaurant`
(IBNHSVPERTSB5OFE: back office, Stripe plans, Cloudinary gallery, approval emails). `git pull` there to refresh.
Both used the same tables: restaurants (uid, regular/special hours as lists, table_seats, eating_time in hours,
resto_message_en/fr/lv), reservations (approved/seated/done + status "deleted"), menu_files, new_staff_access (owner/
manager/staff by email), gallery_flags, cloudinary_related, special_actions.

Everything public that old websites and printed QR codes use is answered by `server_code/Legacy.py` once a
restaurant's Settings has its **Old PlanPlate ID** (the old uuid, column `legacy_id`):
- `/restaurant/<id>[/<lang>[/<token>]]` and `/reserve/<id>/<lang>` (PRINTED booking QR codes) -> `#book/<slug>[/<lang>]`.
  On a `restaurant.*` host, `/reserve/...` and `/menus/<id>/<file>/<lang>` are the owners' printable QR pages instead.
- `/reservations/<id>` (old approval emails) -> `#reservations/<rid>`; `/demo` -> the demo booking form.
- `/_/api/v1/<id>/<lang>` hours HTML; `/_/api/menus/<id>/<lang>` menu-file links (with a file id in the `<lang>` slot,
  as the old, broken menu QR codes do, it serves that file); `/_/api/menu/<id>/<file>` the file.
- `/_/theme/planplate_client2.js` + `planplate_client.js`: the old embed scripts rewritten (same names: iframe_launcher,
  restaurant, menus/menu attributes, get_work_hours, get_menu_links, open_reservation_iframe), calling the origin they
  were loaded from. Test page: `maison-lumiere-site/old-code.html`.
- Gallery feed `/_/api/gallery/<id>`; Cloudinary uploads go to `restaurants/<id>/`. Media.cloudinary() reads
  `cloudinary_url` or the old three secrets `cloudinary_cloud` + `cloudinary_api` + `cloudinary_secret`.
- **Photos on Cloudflare (Nov 17 2026):** with the app secret `cloudflare_media` (value in ~/.planplate/cloudflare_media.txt,
  `https://<signing key>@planplate-media.addanapp.workers.dev`) new uploads go to R2 bucket `planplate-media` through the
  Worker `tools/cloudflare/worker.js` (deploy + live test: `python -I tools/cloudflare/deploy.py`). The browser shrinks
  photos (2000px + 600px preview; videos + poster frame, up to 90 MB) and PUTs them with HMAC-signed links from
  `media_ticket`; `register_cloudflare` checks they arrived (`?meta`). Rows: provider `cloudflare`, url = public address,
  version `t` = preview at url + "-thumb", public_id kept (old gallery ids). With Cloudflare on, Cloudinary is NEVER written
  to or deleted from (the old apps + dilettante.lv still use it). Admin -> Photos & email: "Move photos to Cloudflare"
  (`media_move`, copies at today's Cloudinary sizes; PlanPlate-stored files are uploaded and dropped from the table),
  "Put back on Cloudinary" (`media_unmove`, from app_settings `cloudinary_backup`), and a test email (Anvil email).
- dilettante.lv uses BOTH old hosts: client.planplate.com (booking iframe + postMessage origin check, hours, menus) and
  restaurant.planplate.com (`planplate-gallery.js` + `/_/api/gallery/<id>` feed).
Old behaviours ported: special day "open, no online bookings" (`special_days.no_online`), guest note per language
(`restaurants.form_notes`). The demo has the made-up old id 4d2c1f0a-9b7e-4c3d-8a6f-2e5b7c9d1a30.
**Moving the old data (the user chose CSV, Nov 2026):** Admin -> Old PlanPlate (`server_code/OldImport.py`). The
user downloads each old table as CSV from the old app's Data Tables (users, new_staff_access, restaurants, reservations,
menu_files, gallery_flags, cloudinary_related, special_actions); files are recognised by their columns. Passwords are
kept (old password_hash copied into an EMPTY password only). Re-importing updates restaurants by old id and replaces
their hours/special days/tables; bookings (token = old reservation_uid), photos and people are only added. CSVs carry
no media: imported menu files wait for their upload (Menu page -> "Upload the file", keeps the old id so old links work).
Tested on the REAL exports (Nov 3 2026, files `export (3..9).csv` in the user's Downloads; never commit them, they hold
guests' data and password hashes): Anvil writes datetimes as `2026-10-08A21:28:27.161000+0000`, booleans 1/0, `null`,
and puts `'` before text starting with + - = @ (all handled). The admin ticks which restaurants come over (recent
bookings = pre-ticked; only Dilettante - Riga a022c1f9 in the real data); people come only from those teams. ~4,300
bookings is too much for one server call, so `old_import` launches the background task `old_import_task` and the page
polls `old_import_status` (progress in app_settings "old_import"). A re-import also refreshes status/date/time/party of
bookings nobody touched here (history = just the import line), so a final import right before the DNS switch syncs.
The real restaurants export lacked Dilettante Jūrmala `54a6400c…` (308 bookings, 4 menus, 3 staff point to it): the
report names it; the user has to re-download the restaurants table.

**Billing (`server_code/Billing.py`, user's pricing Nov 2026: one flat plan, 100 a month, everything included):** on
only when the app secrets `stripe_secret_key` (or the old `stripe_live_key_secret`) and `stripe_price_id` are set;
otherwise everything is free. Stripe's REST API via anvil.http (no stripe package). Access = admin, demo owner, Admin ->
Users -> "Free plan" (the user's dad's restaurant), or a live subscription (active/trialing/past_due) for the price's
product or an old plan (OLD_PRODUCTS). Without a plan you can't ADD restaurants; existing ones keep running. Dashboard
plan card -> Stripe Checkout (back to `#dashboard/paid`); Profile -> Manage billing (Stripe portal); landing shows the
price from Stripe. Stripe unreachable = nobody locked out. Legal kit: provider `stripe_billing` + "Paid plan" terms.

Demo website using all of it: `Documents/CLAUDE/maison-lumiere-site` (static; `?planplate=http://localhost:3876` for
local testing).

## Accessibility (WCAG 2.2 AA; audit + fixes 2026-11-04)

tools/ui/a11y.js runs axe-core on every page (light +
dark, guest + member) and fails on serious problems; add new pages to its page lists. The rules:
- Text colours reach 4.5:1 on every surface: check new tokens (`--c-faint`, `--c-accent` used as text, status
  colours on their `-soft` fills). Text on good/bad/warn fills is `var(--c-on-status)` (white light, ink dark).
- Every field has a name: wrap it in `<label class="ui-field"><span>Caption</span>...</label>`, or
  `state.set_control_attr(box, "aria-label", "...")` when the caption isn't a label (set it AFTER `.items` on a
  DropDown: Anvil rebuilds the select). Name/email/phone/password get `autocomplete` (set_control_attr).
- The page's title Label is a heading: `state.heading(label, 1)` (one per page; Labels render as divs).
- Toggle buttons say they're on: `.ui-seg` buttons get aria-pressed from the "on" class automatically (app-kit.js);
  elsewhere `state.set_control_attr(btn, "aria-pressed", ...)`. Never `role="tablist"` without real tabs.
- Messages that appear are read out: roles msg-error/msg-note get role alert/status automatically; other changing
  Labels: `state.live(label)`. Hidden text just for screen readers: Label role `sr`.
- When a click redraws a RepeatingPanel, keep the keyboard's place: give the item's button a `data-key` and call
  `state.refocus(panel, key)` after the event (PlanPlate's Items/Chip). Buttons have no `.focus()`: `state.focus(btn)`.
- Images: content images get real alt text (photos: their caption); decorative ones `alt=""`; a Button icon image
  is set to alt="" automatically. Hidden anti-spam fields: `tabindex=-1`, `autocomplete=off`.
- PlanPlate specifics: Items/Chip and Items/PickDay carry `data-key` + aria-pressed and restore focus after the row
  redraws; SlotPicker's hidden `sr_status` says "N free times on <day>" (i18n `timesFree`); the booking form moves
  focus to the first empty field (`fillIn`, aria-invalid), shows "time taken" errors on the pick step (`pick_error`),
  focuses the done title; the guest pages' restaurant name is the h1. Website builder (Site.py): `--accent-text`
  (`_readable`) is the accent darkened/lightened to 4.5:1 for eyebrows, prices and icons; `_ink_for` picks button
  text by real contrast (black when neither ink passes); the menu tabs are toggle buttons (aria-pressed).
- The brass is `#826638` now (was #9c7a43, 3.4:1); `--c-faint` #70695e light / #8f8980 dark; `--c-warn` #8a5e0e.

## Big parties: tables pushed together (Nov 19 2026)

- `dining_tables.joinable` (bool; missing/None = joinable; read with `B.joinable(t)`): untick booths, bar, fixed tables
  (lock + hatching on the plan, pp-floor.js `fixed`).
- `B.seat_party(ctx, d, t, party, dur)` -> (unit, plan): a free table/fixed join first; else `B.plan_for`: free joinable
  tables in the same area within `NEAR` (34% of the floor) of each other, at most `MAX_JOIN` (4), fewest spare seats;
  else the same after moving ONE not-yet-seated single-table booking to another free unit. Plan = {ids, seats, join,
  moves, text}; stored in `reservations.table_plan` (`B.save_plan` / `B.plan_of`, both survive a missing column).
- Online (`Public._book`): a plan = always **pending**, the plan text starts the review reason; `guest_slots` offers
  such times with `review`. Approving (`Portal.set_status` pending -> confirmed) runs `B.apply_moves` (re-checks the
  destination, finds another free table if it got taken, history line on the moved booking) and copies the plan text
  into the staff note. Staff bookings (`_save_reservation`, tables "auto") apply the plan straight away.
- Tables page: joinable tick, "Try a big party" (`Portal.test_party` -> kind table/join/move/none, tables light up
  green, booked ones dim), "How PlanPlate seats a big party" card; the old joins are now "Always joined".
- Booking editor: opens at once (the table check runs on `show`), "Times that day" chips from `get_options.times`
  (free / join "+" / full), past dates/times refused for new or moved bookings (`Portal._is_past`, 15+ min grace;
  walk-ins and seated/done/no-show are exempt); `min_date` = today for new bookings.

## Website elements, Reserve button, gallery (Nov 19 2026)

- **Elements tab** (`Pages/Elements`, `#elements/<rid>`, manager): every paste-able code, grouped Booking / Menu /
  Opening hours / Photos / For developers. Share & QR keeps only QR codes, table cards and plain links.
- **Reserve button** (`Public.embed_js`, `/_/api/embed.js?r=<slug>`): PlanPlate-styled like a Google sign-in button,
  options `style=ink|brass|light|outline`, `shape=pill|rounded`, `size=sm|md|lg`, `lang`, `label`, `button=none` (own
  element with `data-planplate-open` only). Old pasted own-button snippets still work (no button when hooks exist and
  no `button` option). Binds each element once, so pasting twice is harmless. Its window has the ONLY Close button: the
  booking form has none of its own any more (`pp-embedded` html class pads the header for the window's X).
- **Menu widget** (`/_/api/menu.js`, `/_/api/menu`) now lists the uploaded menu files first (`Menu.menu_files`), then dishes.
- **Gallery** = `<planplate-showcase restaurant="<slug>">` + `/_/theme/pp-showcase.js` (shadow DOM, no deps). Feed
  `/_/api/showcase/<slug>` = {style, photos}; the look lives in `sites.gallery` (keys in `Media.GALLERY_CHOICES`:
  layout mosaic|masonry|spotlight|slideshow|carousel|editorial|grid|polaroid, tone, gap, corners, frame, captions,
  hover, show, lightbox, autoplay + size, motion, accent, background, heading). Attribute `look='{json}'` overrides
  (the Gallery page's live preview), `no-heading` (the website builder), `fresh`. Lightbox lives in its own shadow
  root on <body>. Gallery page: layout cards (`Items/LayoutCard`), chip options (`Items/OptionRow`), computer/phone
  preview, `RECOMMENDED` look per layout, drag-to-reorder photos (grip, `PP.sortable`).
- **Drag to reorder** = `PP.sortable(el, {item, handle, onEnd})` in pp-kit.js (pointer events + arrow keys on the
  grip). Website builder: the 8 page sections (`site_model.MOVABLE`) -> `content.order` -> `Site.Render.order()`
  (the "live" block = today + specials + events; the site's menu follows). Grips sit OUTSIDE <summary> (axe
  nested-interactive).
- **Email sender**: Admin -> Email -> Send from (`app_settings.email_from`, `Notify.from_address`). Needs the Anvil Email
  service on custom SMTP (MailerSend, planplate.com, as the old apps did); a failing send falls back to Anvil's
  address. `from_name` = "<restaurant> (PlanPlate)".

## No-show shield, waitlist, fill a quiet night (2026-11-20)

- **No-show shield** (`server_code/Remind.py`): reminders go from the restaurant's OWN phone/email, never from PlanPlate
  (no SMS/email sending was added). `get_reminders(rid, day)` (staff; default = tomorrow or the next open day) lists the
  confirmed bookings with a message in the guest's language (TEXT en/fr/lv: "see you tomorrow at 19:30 at ... Tap to
  confirm, or cancel: <#r link>") and `wa.me` / `sms:` / `mailto:` links (`wa_number` adds the country code from the
  restaurant's phone or time zone). Tapping one calls `mark_reminded` -> history line `kind: "remind"` + channel.
  Guests tap **Yes, we're coming** on `#r/<token>` (`Public.confirm_coming`, rate-limited; shown from 48 h before or
  once reminded: `Public._can_confirm`) -> `kind: "confirm"`. Both are read with `Booking.history_flags` (a
  `kind: "moved"` line resets them) and appear as `reminded` / `coming` in `reservation_view`: "✓ Coming" badge in
  `Items/ResRow`, `Items/Arrival` and the timeline (✓). UI: Today's card "Remind tomorrow's guests (N)"
  (`Board._today` -> `tomorrow` = `Remind.summary`), Reservations -> Remind (the day shown), `Dialogs/Reminders` +
  `Items/RemindRow`. **No schema change** for this part.
- **Repeat no-shows wait** (`restaurants.review_no_shows`, new column, read with `B.flag`): Settings -> Approvals ->
  "Guests who missed a booking before". `Public._book` asks `Guests.no_shows_of` (status no_show, same guest-book key or
  phone digits) and makes the booking pending with "Didn't come to 2 earlier bookings (last 3 Oct)."
- **Waitlist** (`server_code/Waitlist.py`, new table `waitlist`): `_table()` is None until the schema is accepted, so
  `get_booking_form` sends `waitlist: False` and nothing changes on live. `Public.get_slots` adds `alt_days` (3 nearest
  days with room, within 7 days) when no time is open; `Components/SlotPicker` shows them as chips, plus "None of these
  times? Join the waitlist" (event `waitlist`). `Pages/Book` step "wait" reuses the details card (Lunch / Dinner / Any
  time chips, no news tick, the same accept line) -> `join_waitlist` (honeypot, rate limit, open day in the window, one
  entry per email per day, entries 30+ days old are deleted). Reservations shows the day's entries (`get_day` ->
  `waitlist`, `Items/WaitRow`: "Table free at 19:30" = `Waitlist._fits`, Book / Call / Message / Remove); Book opens the
  editor with `waitlist_id` + `language`, `save_reservation` -> `Waitlist.mark_booked`. `_stamp` counts the waitlist, so
  a new entry reloads Reservations with a chime.
- **Fill a quiet night**: `Board._today` week rows carry `seats` + `quiet` (open, under 40% of the seats booked, still
  serving). `Items/WeekRow` shows Quiet + **Fill it** (managers) -> `Dialogs/FillNight` -> `Board.get_fill_kit`
  (managers: free times for 2 and 4, photo of the day or first gallery photo, image texts + captions per language,
  link `#book/<slug>/<lang>/<date>`). `PP.storyPng` (pp-kit.js) draws the 1080x1920 story on a canvas (photo skipped
  when it fails or taints the canvas), `PP.shareFile` = share sheet with the file, else download + copy.
  `Pages/Book` reads a YYYY-MM-DD in the address and opens that day.
- Demo: two of the next open day's bookings are reminded (one "coming"); two waitlist entries today (once the table exists).
- Not tested yet beyond the launch check (user's rule 2026-11-20): server tests and flow.js lines for these are still to write.

## Recipes

- **New restaurant page:** Pages/X with RestaurantNav, add to router (PAGES, RESTAURANT, _form), pp.TABS, flow.js + phone.js.
- **New guest text:** i18n.TEXTS en + fr + lv + ru; emails in Notify.TEXT.
- **New staff text:** write it in English in the form as usual, then see "Staff screens in four languages".
- **Times in forms:** a TextBox + `pp.time_input(box)` (Anvil's TextBox has no time type).
- **Photos:** `Components/PhotoField` (set `.rid`) or `pp.upload(rid, accept, multiple, meta, progress)`.
- **Website template:** server_code/Site.py (Render, CSS, LABELS, PALETTES); the builder's fields: site_model.sections.

## Gotchas

- anvil validate narrows dict literals: annotate `x: dict = ...`; DOM properties the stubs miss: `setattr/getattr(node, ...)`.
- CSS image URLs in app.css are relative (`url(photo-plate.webp)`), not `_/theme/...`.
- The template's landing CSS was removed: `.lp-hero` is PlanPlate's full-screen split hero.
- Heredocs with apostrophes fail in the Bash tool: write files with the Write tool.
- Test password and seeded admin exist only in the local Docker volume `restres-data`.
- An Anvil Label is `<div><span>`: page CSS must use child selectors (`.pp-stat > span`), or it restyles Labels too.
- Button icons are `::before` masks (icons.css): rotate the `::before` to flip one (`.anvil-role-pp-up`).

## Privacy & Terms (legal kit)

`APP_MAKER/legal-kit/apps/restres.json`; build + install there, then `python tools/assets.py`. The facts file has its own
`"version"` (2026-11-04, later than the kit's): bump it when PlanPlate's documents change in a way people must re-accept.

**The booking form: one line + one optional tick (user's decision 2026-11-19; was three ticks since 2026-11-04):**
1. **"By booking, you accept <restaurant>'s privacy notice and PlanPlate's Privacy Policy..."** above/below the Book
   button (`accept_label`, links `privacy_link` = the restaurant's notice shown inline, `pp_policy_link` = `legal.open("privacy")`).
   No tick boxes: a booking runs on the contract, it needs the guest informed, not consent. The browser always sends
   `consent` + `pp_consent` True; the server still stores the restaurant's notice (`consent_text`) and the exact line
   (`pp_consent_text` = `GuestNews.consent_text(lang, name)`), with times. The user asked to pre-tick boxes: required
   boxes became this line instead (a pre-ticked box carries no legal weight).
2. **PlanPlate news** (optional, NEVER pre-ticked: CJEU Planet49, GDPR Recital 32): "Yes, email me PlanPlate news and
   offers now and then. They may include discounts on future bookings (not this one)..." The discount wording is the
   user's incentive; it must say "future" and "not this one". Marketing consent stays optional (GDPR Art. 7(4)).
   Required fields (name, email, phone) carry a star (role `pp-req`, set in Book._a11y) and "* Required".
   Yes = a row in `pp_contacts` (one per lower-cased email: subscribed, consent_text, consent_at, stopped_at, token) +
   `reservations.pp_news`. Guests switch it on/off on `#r/<token>` (`set_guest_news`) or with the stop link
   `/_/api/news/stop/<token>` (GET shows a button, POST stops: mail scanners open links). Guest emails carry the stop link
   while the address is subscribed (`GuestNews.email_line`). Admin -> **News list**: counts + CSV with each person's stop
   link (put it in every news email). Stopped addresses keep their row so they are never emailed again.
All texts live in `server_code/GuestNews.py` (`TEXT`, en/fr/lv) and reach the browser through `get_booking_form` /
`get_reservation` (`pp`), so what's stored is exactly what the guest saw. Staff-made and imported bookings have no PlanPlate
tick (`pp_consent` empty): the guest never saw the form.

## Special menu days (2026-12-08)

Menu tab -> "Special menu days" (table `special_menus`: title, date_from/date_to, optional start_min/end_min, description,
price). A booking whose date and time fall in one needs the guest's "I understand" tick: SlotPicker shows the box (and a dot
on the calendar), Book/Manage send `special_ok`, and `Public.book` / `change_reservation` return error "special_menu"
without it (a change that stays on the same special menu doesn't ask again). The agreement is a history line ("Agreed to
the special menu: ..."); the guest email, the staff approval email, the done page, the guest page and the staff
BookingEditor all mention it. All reads go through `Booking.special_menus`, which returns [] until the owner accepts the
table. Don't confuse with `specials` (Board.py: the website's daily dishes).

## Gift cards (2026-12-07)

Restaurants sell gift cards online and at the till, and staff take them as payment (tab **Gift cards**, `#giftcards/<rid>`).
The design is in the header comment of `server_code/GiftCards.py`; the map's Notes list every file. Rules that matter:
- **The restaurant is the seller, never PlanPlate.** Each restaurant connects its own Stripe account (Connect Standard,
  OAuth button, owner only) and buyers pay by direct charge on that account. Never route gift card money through the
  platform account (that would make PlanPlate hold customer money: payments/e-money licensing). One card = one restaurant
  (closed loop); no cross-restaurant cards.
- Expiry is the restaurant's choice, default **no expiry** (Québec/Canada forbid expiry on paid cards; EU allows a printed
  date). Free bonus cards may expire. Tax is recorded by the restaurant (taxed on redemption in Canada; EU multi-purpose voucher).
- A card is made only after Stripe's API says the Checkout Session is paid (`settle`): the webhook body is never trusted.
- Every balance change is a `gift_ledger` row with who did it. Staff may sell at the till (cash/terminal) and redeem;
  "Gift from us" (free), settings, cancel and refund are managers only; Stripe connect/disconnect is owner only.
- At the table (2026-12-08): "Card now (Stripe)" in Dialogs/GiftSell -> `start_till_payment` (a Checkout on the connected
  account, `data.till`, expires in 30 min) -> QR for the customer's phone or "Pay on this device" (new tab) -> a Timer polls
  `till_payment_status`; `cancel_till_payment` expires the session. Same `_claim` (kind "till", waiter on the ledger, no bonus).
- Every paid sale calls `sale_emails`: the customer (email from the dialog or Stripe's customer_details) gets card + invoice,
  the restaurant gets a note + invoice (never the card code). Checkout has `invoice_creation` on, so Stripe numbers the
  invoice and its PDF link goes in both emails; cash/terminal sales get a PlanPlate number GC-<date>-<last4>.

## Menu designer (2026-12-07)

`#menudesign/<rid>` (managers; button "Design a printable menu" on the Menu page) lays the dishes out on a background
in 10 formats (A4, A5, Letter, DL, table card, A4 landscape, Instagram post, story, TV, square), without Canva.
- All drawing is in `theme/assets/pp-menucard.js` (`window.PPMenu`, loaded lazily): auto-fit text size + columns,
  the 10 suggested backgrounds drawn in code (no image licences), PNG, a one-page PDF writer (JPEG inside, 300 dpi), print.
- `server_code/MenuDesign.py` only stores the design (`restaurants.menu_design`, cleaned by `clean()`) and uploaded empty
  backgrounds (`menu_backgrounds`, served same-origin at `/_/api/menubg/<key>` so the canvas can export them).
  "Put it on the guest menu" saves the file through `Legacy.add_menu_file`.
- Keep the preview and the export the same drawing: change layout only inside pp-menucard.js.

## Review round (2026-12-11): what changed and the rules that came out of it
Six blocks were reviewed and fixed; tests for each are in `tools/testing/test_server.py` (search "2026-12-11").
- **Guest form (Public.py)**: every refusal is `Public.fail(code)` = `{ok: False, error, code}`; the form translates the
  code with `i18n.err(reply)` (texts `err_<code>` in en/fr/lv/ru). New refusals need a code + four texts. The form sends a
  `nonce` per filled-in form: the same form sent twice answers with the first booking (`_sent_twice`). `book` is limited
  to 10 an hour per browser session (the tests switch it off with `RATE["book"]`). A guest change uses the same
  seating as a new booking (`B.seat_party`, pushed-together tables wait for a manager) and clears a stale plan. A seated
  booking can't be changed or cancelled online. `cancel_review_party` 0 = off. No "24:00" start time.
- **Host stand (Portal.py)**: `set_status(rid, id, status, day, expect)`: `expect` = the status the screen showed; when
  it changed meanwhile the reply is `stale` and nothing happens. `day=False` = no day data. Undoing Finish/No-show emails
  nobody. `quick_walk_in` never moves another booking (`no_moves`). `save_reservation` takes `view_day` (the day on
  screen). `get_day` gives `clock`; the stamp gives `today` and `newest` (the screen moves on after midnight). A seated
  party holds its table until now (`busy_ids`). Bookings whose table was deleted show under "No table" (pp-timeline.js).
- **Set-up**: Publish first saves what was typed last (`x-flush` from RestaurantNav; pages handle `x-flush`/`x-drop`).
  Settings and website drafts keep ONLY the keys that differ from live. Deleting or switching off a table strips it
  from upcoming bookings (`Portal._unseat`, history line, count in the reply). `legacy_id` is admin-only.
- **Money**: billing matches by email only for verified accounts (else the checkout's `planplate_user` metadata).
  Ticket holds last 30 minutes and are counted in one transaction. A refund cancels the bonus card too. Deleting an
  event or restaurant is refused while money is in play (`delete_blocker`). `/stripe/connect` checks the signed-in user
  (`cross_site_session=True`): test one real Connect after any change there.
- **Accounts**: invites carry a signed link `#join/<member id>/<sig>` (`common.invite_sig`, `Accounts.claim_invite`,
  Pages/Join); the email match only claims an invite for verified accounts. A switched-off account is signed out at its
  next call (`common.signed_in`). `router.show` sends a refused page to the dashboard with a toast.
- **CSS rules learnt** (app.css, block "2026-12-11"): the local App Server wraps components in `<anvil-dropzone>`, hosted
  Anvil does not, so never write `parent > .anvil-role-x` alone; a Label ignores its parent's `text-align` (add the box
  to the centred-label rule); an inline `<svg class="ic">` needs the `svg.ic` reset; a phone override must come AFTER
  the desktop rule it overrides.

## Before going live (2026-12-23): what was added and where
Tests: `tools/testing/test_server.py`, block "2026-12-23: before going live"; flow.js (downloads, erase, Insights, landing).
- **No schema change.** New settings live in `restaurants.rules` (bounds in `Booking.RULES`): `dur_small` / `dur_large` (table
  time for 1-2 / 6+, 0 = the usual one; always ask `B.duration_for(r, party)`, never `duration_min`), `pace_guests` (guests
  arriving per start time, online form only), `remind_h`, `alert_all`, `keep_months`. New restaurants start with
  `remind_h` 24 and `alert_all` on; restaurants that existed before have both OFF until their manager switches them on.
- **Hourly job** `Auto.planplate_hourly` (scheduled task in anvil.yaml): `send_reminders` (9:00-20:00 in the restaurant's time
  zone, confirmed bookings, once, never the demo) and `erase_old` (guests not back for `keep_months` lose name, contact and
  notes). Erasing is irreversible, so it is **off until an admin switches it on** (Admin -> Photos & email); Settings shows
  "Erase guests' details after" only while it is on.
- **Emails** (`Notify.py`): confirmations carry an .ics file; `booking_alert` tells the restaurant about guest bookings, changes
  and cancellations (`by_guest=True`).
- **Limits**: one email address holds at most `Public.MAX_UPCOMING` (5) coming bookings per restaurant.
- **Insights** (`Insights.py`, `Pages/Insights`, `Items/ColBar`, `Items/BarRow`; managers): 30 / 91 / 365 days, one suggestion.
  91 and not 90 so the weekly columns add up to the total.
- **Guest data**: `Guests.export_data` (CSV), `Guests.erase_guest` (one guest, on the guest card).
- **Free trial**: app secret `stripe_trial_days` (e.g. 30); only for people who never had a plan. Unset = no trial.
- **Tabs** (`pp.TABS`): three groups (run / online / set). `RestaurantNav` scrolls the open tab into view on phones.
- **Landing**: opens on "Create account" unless this browser signed in before (`state.store_get("known")`).
- **UI tests**: `python -I tools/ui_test.py --all` runs all parts at once on three local servers (about 3 minutes); `UI_TEST_SLOT=2`
  picks a server, `--attach` uses the running one, `--stop` stops one (per slot).

## Texts, waitlist offers, languages (2026-12-23)

- **Text messages** (`server_code/Sms.py`, Twilio): the same moments as the guest emails (confirmed, changed, cancelled, reminder,
  waitlist offer). Off until the App Secrets `twilio_account_sid`, `twilio_auth_token` and `twilio_from` exist; until then Settings
  hides the choice. `twilio_from` = one number, a Messaging Service (`MG...`), or one per country code: `1:+18335550100, 371:PlanPlate`.
  Rule `sms`: 0 off, 1 only guests we can't email, 2 everyone. Limits: a country list (+1 premium islands blocked), 8 a day per
  number, 300 a month per restaurant (Admin -> Photos & email changes it). Texts are cut to the GSM alphabet (cheaper), Russian
  can't be. A text that fails is noted in the booking's history and never stops a booking. Tests mock Twilio: nothing real is sent.
- **Freed tables go to the waitlist by themselves** (`Waitlist.py`): a cancelled, moved or no-show booking calls `Waitlist.freed` ->
  background task `waitlist_offers` (and `Auto.py` every hour) -> email and/or text with `#offer/<token>` (`Pages/Offer`). Nothing is
  held: the first to tap gets it. At most 5 people at once, 3 offers each, 8:00-22:00 restaurant time. Rule `wait_auto`: new
  restaurants on, existing ones off (Settings -> Booking rules). Which entry was told: app_settings `wait_offers`.
- **Allergies**: no separate field; the hint under the comments box on `Pages/Book` (`notesHint`) asks guests to write them there.
- **Staff screens in four languages** (`theme/assets/pp-lang.js`): the forms stay in English; the script swaps every English text on
  a page for its translation (text, placeholders, tooltips, labels, dialogs, toasts, the server's messages, dates). Guest pages
  (`html.pp-public`) are left alone. Choice per browser (`uiLang`; first visit: the browser's language; `?lang=fr` in a link).
  Switch: account menu, footer, Profile (`<select data-ui-lang>`).
  1. `python -I tools/i18n/extract.py` lists texts without a translation; add them to `tools/i18n/fr.json`, `lv.json`, `ru.json`
     (`{0}` = a value; `{0|гость|гостя|гостей}` = the form for the number: fr and lv two, ru three).
  2. `python -I tools/i18n/build.py` checks and writes `theme/assets/lang-*.json`; `python tools/assets.py`.
  3. `node tools/i18n/try.cjs ru "3 guests"` shows one text; `node tools/i18n/check_values.cjs` proves that no value gets lost.
  4. `python -I tools/ui_test.py --only lang.js:ru:390 --missing` opens every page and lists what stayed English;
     `--shots DIR --set light_phone --lang ru` takes the pictures.
  Names people typed must not be translated: give their Label the role `pp-keep`. JS that compares a button's text must use
  `PPL.t("...")`.
