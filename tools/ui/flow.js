/* PlanPlate's main journeys, run inside the real app (Anvil App Server) by tools/ui_test.py through tools/live/drive.mjs.
   Resolves to {ok, log}. Keep log lines ASCII (the Windows console).
   1. a visitor: the landing page fills the screen, the guest booking form books a table, the guest page shows it,
      the menu (what the QR code opens) lists dishes;
   2. the admin (a manager of the demo restaurant Maison Lumiere): dashboard, Today, Reservations (approve a request,
      add a booking in the editor), Guests, Opening hours, Tables, Events, Menu, Gallery, Website, Share & QR, Settings. */
(async function () {
  const log = [], t0 = Date.now();
  const say = (m) => log.push(((Date.now() - t0) / 1000).toFixed(1) + 's ' + m);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  async function until(fn, what, ms) {
    const end = Date.now() + (ms || 30000);
    while (Date.now() < end) { try { const v = fn(); if (v) return v; } catch (e) {} await sleep(150); }
    throw new Error('timed out waiting for: ' + what);
  }
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));
  const vis = (e) => e && e.getBoundingClientRect().width > 0;
  const ascii = (s) => String(s).normalize('NFD').replace(/[^ -~]/g, '');
  const btn = (scope, text) => $$(scope + ' button').find((b) => vis(b) && b.textContent.trim().replace(/\s+/g, ' ') === text);
  function type(input, value) {
    input.focus(); input.value = value;
    input.dispatchEvent(new Event('input', { bubbles: true })); input.dispatchEvent(new Event('change', { bubbles: true }));
    input.dispatchEvent(new Event('blur', { bubbles: true }));
  }
  async function page(hash, ready, what) {
    if (location.hash !== hash) window.UI_READY = false;
    location.hash = hash;
    await until(() => window.UI_READY && location.hash === hash && ready(), what || hash, 60000);
    await sleep(400);
  }
  const ok = (cond, msg) => { if (!cond) throw new Error('FAILED: ' + msg); say('ok   ' + msg); };
  const dialog = () => $$('.anvil-modal-content').filter(vis).pop();

  try {
    // ---------------------------------------------------------------- visitors
    await page('#landing', () => $('.lp-hero'), 'landing');
    const hero = $('.lp-hero').getBoundingClientRect();
    ok(hero.top < 2 && hero.height >= Math.min(window.innerHeight, 640) - 2, 'landing: the hero fills the screen (no band above or below)');
    ok(/Open your account|Create/.test($('.lp-hero .pp-authbox').textContent) && $$('.lp-go').filter(vis).length === 1, 'landing: a first visit offers a new account');
    ok($$('.lp-faq details').length === 5, 'landing: the questions');
    ok($('.lp-hero .pp-authbox') && $$('.lp-hero input').length >= 2, 'landing: the sign-in box sits in the hero');

    await page('#book/maison-lumiere', () => $$('.anvil-role-pp-times .anvil-role-chip button').length || $('.anvil-role-pp-times') , 'booking form');
    ok(/Maison Lumi/.test($('.anvil-role-pp-bhead-name').textContent), 'booking form: the demo restaurant');
    ok($('.pp-bhead').getBoundingClientRect().height < 110, 'booking form: a thin header (' + Math.round($('.pp-bhead').getBoundingClientRect().height) + 'px)');
    ok(!$$('.pp-bfoot a').some((a) => /#menu\//.test(a.getAttribute('href') || '')) && !$$('.pp-book button').some((b) => b.textContent.trim() === 'Close'), 'booking form: no menu link and no Close button of its own');
    const day = await until(() => $$('.pp-pd').find((d) => !d.disabled && !d.classList.contains('wd') && !d.classList.contains('out')), 'an open day');
    const firstTime = await until(() => $$('.anvil-role-pp-times .anvil-role-chip button').find((b) => !b.disabled), 'a free time', 40000);
    firstTime.click();
    await until(() => !$('.pp-panel .anvil-role-btn-lg button').disabled, 'Continue enabled');
    $('.pp-panel .anvil-role-btn-lg button').click();
    await until(() => vis($('.pp-summary')), 'details step');
    ok($$('.pp-panel, .pp-details, .pp-book').some((e) => /allerg/i.test(e.textContent)), 'booking form: guests are asked to mention allergies in the comments');
    const f = $$('.pp-panel input').filter(vis);
    type(f[0], 'Flow Tester'); type(f[1], 'flow.tester@example.com'); type(f[2], '+1 514 555 0199');
    const ticks = $$('.pp-consent input[type=checkbox]').filter(vis);
    ok(ticks.length === 1 && !ticks[0].checked, 'booking form: one tick box, the optional news, not pre-ticked');
    ok(/future bookings/.test($('.pp-consent-opt').textContent) && /Optional/.test($('.pp-consent-opt').textContent), 'booking form: the news box says discounts are for future bookings');
    ok(/By booking/.test($('.anvil-role-pp-accept-text').textContent) && $$('.pp-accept-links a').length === 2, 'booking form: the "By booking you accept" line with both privacy links');
    ok($$('.anvil-role-pp-req').filter(vis).length === 3 && /Required/.test($('.anvil-role-pp-req-note').textContent), 'booking form: the three required fields carry a star');
    const submit = () => (btn('.pp-panel', 'Book table') || btn('.pp-panel', 'Send request')).click();
    ticks[0].click();
    submit();
    await until(() => vis($('.pp-done')), 'booked', 40000);
    ok(/booked|received/i.test($('.pp-done').textContent), 'booking form: a guest books a table');
    const manage = $('.pp-done a.ui-btn.primary').getAttribute('href');
    ok(/#r\/[0-9a-f]{32}/.test(manage), 'booking form: the guest gets their private link');
    await page('#r/' + manage.split('#r/')[1], () => $('.pp-status'), 'guest page');
    ok(/Flow Tester/.test($('.pp-status').textContent), 'guest page: shows the booking');
    const news = $('.pp-news-row input[type=checkbox]');
    ok(news && news.checked, 'guest page: PlanPlate news is on (ticked on the form)');
    news.click();
    await until(() => /Saved/.test(document.body.textContent), 'news stopped');
    const gp = location.hash;
    await page('#menu/maison-lumiere', () => $$('.pp-dish').length > 3, 'menu');
    await page(gp, () => $('.pp-news-row input[type=checkbox]'), 'guest page again');
    ok(!$('.pp-news-row input[type=checkbox]').checked, 'guest page: stopping PlanPlate news is saved');
    await page('#menu/maison-lumiere', () => $$('.pp-dish').length > 3, 'menu');
    ok(/Confit de canard/.test(document.body.textContent), 'menu: the dishes (what the QR code opens)');

    // ---------------------------------------------------------------- the manager
    const seed = await (async () => { /*SEED*/ })();
    ok(seed && seed.rid, 'signed in; the demo restaurant is on the dashboard');
    // Admin -> Demo data -> Reload: every run starts from the same demo (fresh bookings, two requests to approve)
    await page('#admin/demo', () => $('.ad-demo') && btn('.ad-demo', 'Reload demo data'), 'admin demo');
    btn('.ad-demo', 'Reload demo data').click();
    const load = await until(() => dialog() && Array.from(dialog().querySelectorAll('button')).find((b) => b.textContent.trim() === 'Load'), 'reload confirm');
    load.click();
    await until(() => !dialog(), 'confirm closed');
    // the rebuilt demo is a new restaurant row: wait until the dashboard links to a new id
    const demoId = () => { const c = $$('.pp-rc').find((x) => /Maison Lumi/.test(x.textContent));
                           return c && decodeURIComponent(c.querySelector('a.ui-btn.primary').getAttribute('href').split('/')[1]); };
    let fresh = null;
    for (let i = 0; i < 12 && !fresh; i++) {
      await sleep(5000);
      await page(i % 2 ? '#dashboard' : '#profile', () => true);
      if (location.hash === '#dashboard') { await until(() => $('.pp-rc'), 'dashboard cards'); const id = demoId(); if (id && id !== seed.rid) fresh = id; }
    }
    ok(fresh, 'admin: demo restaurant reloaded');
    const rid = encodeURIComponent(fresh);
    await page('#today/' + rid, () => $('.pp-status-card'));
    ok(/Open now|Closed/.test($('.anvil-role-pp-big-t').textContent), 'today: open or closed right now');
    ok($$('.pp-stat').length === 4, 'today: the four numbers');

    await page('#reservations/' + rid, () => $('.pp-daybar'));
    ok($$('.pp-ap').length >= 1, 'reservations: requests waiting for approval');
    const before = $$('.pp-ap').length;
    btn('.pp-ap', 'Approve').click();
    await until(() => $$('.pp-ap').length === before - 1 || !vis($('.pp-approvals')), 'approved', 40000);
    ok(true, 'reservations: approve a request');
    ok($('.pp-tl-host .tl') || $('.pp-tl-host .ui-empty'), 'reservations: the timeline draws');
    btn('.pp-res-tools', 'New booking').click();
    await until(() => dialog() && /Add a booking/.test(dialog().textContent), 'booking editor');
    const d = dialog();
    const inputs = Array.from(d.querySelectorAll('input')).filter(vis);
    const nameBox = inputs.find((i) => i.closest('label') && /Guest name/.test(i.closest('label').textContent));
    type(nameBox, 'Phone Booking Test');
    const timeBox = inputs.find((i) => i.type === 'time');
    await until(() => !/Checking the tables/.test(d.textContent), 'the table check (runs after the editor opens)', 30000);
    ok(/Best fit|No single table|No free table|passed/.test(d.textContent), 'booking editor: opens at once, then says which table fits');
    const chip = await until(() => Array.from(d.querySelectorAll('.anvil-role-pp-ed-tchips button')).find((b) => vis(b) && !b.disabled), 'a free time chip', 20000).catch(() => null);
    if (chip) { chip.click(); await sleep(800); ok(timeBox.value === chip.textContent.trim().replace(' +', ''), 'booking editor: tapping a free time fills it in'); }
    else type(timeBox, '23:45');
    Array.from(d.querySelectorAll('button')).find((b) => b.textContent.trim() === 'Add booking').click();
    await until(() => !dialog() || /could not|anyway|passed/i.test(dialog().textContent), 'saved', 40000);
    if (dialog() && /passed/.test(dialog().textContent)) {
      ok(true, 'booking editor: a time that has passed is refused');
      Array.from(dialog().querySelectorAll('button')).find((b) => b.textContent.trim() === 'Close').click();
    }
    if (dialog()) { const force = Array.from(dialog().querySelectorAll('button')).find((b) => /Save anyway/.test(b.textContent)); if (force) force.click(); }
    await until(() => !dialog(), 'editor closed', 40000);
    ok(true, 'reservations: a staff booking is added in the editor');
    btn('.pp-res-tools', 'Refresh').click();
    await until(() => /Updated \d\d:\d\d/.test($('.anvil-role-pp-updated').textContent), 'refreshed', 30000);
    ok(true, 'reservations: the Refresh button reloads the day');
    $$('.ui-seg button').find((b) => b.textContent.trim() === 'List').click();
    await until(() => vis($('.pp-res-list')) || vis($$('.ui-empty').find(vis)), 'list view');
    ok(true, 'reservations: list view');
    // the host stand: one-tap Seat / Finish on a row, a one-tap walk-in, the Upcoming list, the chime, the live check
    const acts = (label) => $$('.pp-res-list .pp-res-act button').filter((b) => vis(b) && b.textContent.trim() === label);
    const seat = await until(() => acts('Seat')[0], 'a Seat button on a confirmed booking of today');
    const finishes = acts('Finish').length;
    seat.click();
    await until(() => acts('Finish').length === finishes + 1, 'seated', 40000);
    ok(true, 'reservations: one tap seats a guest (the row then offers Finish)');
    acts('Finish')[0].click();
    await until(() => acts('Finish').length === finishes, 'finished', 40000);
    ok(true, 'reservations: one tap finishes a table');
    btn('.pp-res-tools', 'Walk-in').click();
    await until(() => dialog() && /How many walked in/.test(dialog().textContent), 'walk-in dialog');
    ok($$('.pp-walkin-grid button').filter(vis).length === 12, 'walk-in: twelve party sizes to tap');
    $$('.pp-walkin-grid button').find((b) => b.textContent.trim() === '3').click();
    await until(() => !dialog(), 'walk-in saved', 40000);
    await until(() => $$('.pp-res-list .pp-res-row').some((r) => /Walk-in/.test(r.textContent) && /Finish/.test(r.textContent)), 'the walk-in is in the list, seated');
    ok(true, 'walk-in: one tap on the party size seats them now');
    const chimes = window.PP.chimes;
    btn('.pp-res-tools', 'Chime on').click();
    await until(() => btn('.pp-res-tools', 'Chime off'), 'chime off');
    btn('.pp-res-tools', 'Chime off').click();
    await until(() => btn('.pp-res-tools', 'Chime on') && window.PP.chimes === chimes + 1, 'chime back on (it plays once so they hear it)');
    ok(btn('.pp-res-tools', 'Chime on').getAttribute('aria-pressed') === 'true', 'reservations: the chime can be switched off and on');
    $$('.ui-seg button').find((b) => b.textContent.trim() === 'Upcoming').click();
    await until(() => $$('.pp-res-dated .pp-res-row:not(.pp-res-head)').filter(vis).length >= 3, 'upcoming list', 40000);
    ok(!vis($('.pp-daybar .anvil-role-pp-date')) && /booking/.test($('.pp-res').textContent), 'reservations: Upcoming lists every booking still to come');
    $$('.ui-seg button').find((b) => b.textContent.trim() === 'List').click();
    await until(() => vis($('.pp-res-list')), 'back to the list');
    // someone else approves the last request (here: the same page in a frame); this screen notices by itself
    const left = $$('.pp-ap').filter(vis).length;
    ok(left >= 1, 'reservations: a request is still waiting (for the live check)');
    const fr = document.createElement('iframe');
    fr.style.cssText = 'position:fixed;left:0;top:0;width:1000px;height:700px;opacity:.01;pointer-events:none';
    fr.src = location.href;
    document.body.appendChild(fr);
    const inner = () => Array.from(fr.contentDocument.querySelectorAll('.pp-ap button')).find((b) => b.textContent.trim() === 'Approve');
    (await until(() => fr.contentWindow.UI_READY && inner(), 'the second screen', 90000)).click();
    await until(() => fr.contentDocument.querySelectorAll('.pp-ap').length === left - 1, 'approved on the second screen', 40000);
    fr.remove();
    document.dispatchEvent(new Event('visibilitychange'));
    await until(() => $$('.pp-ap').filter(vis).length === left - 1, 'this screen caught up', 40000);
    ok(true, 'reservations: the page notices a change made elsewhere, without a reload');

    await page('#guests/' + rid, () => $$('.pp-grow-row').length > 1);
    ok(/lise Martin/.test($('.pp-glist').textContent), 'guests: the guest book lists regulars');
    $$('button.pp-grow-row').find((r) => /lise Martin/.test(r.textContent)).click();
    await until(() => dialog() && /Visits and bookings/.test(dialog().textContent), 'guest card');
    ok(/VIP|Regular/.test(dialog().textContent), 'guests: a guest card with tags and visits');
    Array.from(dialog().querySelectorAll('button')).find((b) => b.textContent.trim() === 'Close').click();
    await until(() => !dialog(), 'closed');

    // 2026-12-23: downloads, erasing one guest, Insights
    ok(btn('.pp-export', 'Download guests (CSV)') && btn('.pp-export', 'Download all bookings (CSV)'), 'guests: the two downloads');
    const gone = $$('button.pp-grow-row').filter(vis).pop();
    const rows = $$('button.pp-grow-row').length, goneText = gone.textContent;
    gone.click();
    const inDialog = (label) => dialog() && Array.from(dialog().querySelectorAll('button')).find((b) => b.textContent.trim() === label);
    (await until(() => inDialog('Erase details'), 'guest card with Erase')).click();
    (await until(() => inDialog('Erase for good'), 'erase: asks first')).click();
    await until(() => !dialog() && $$('button.pp-grow-row').length === rows - 1, 'the guest left the list', 40000);
    ok(!$$('button.pp-grow-row').some((r) => r.textContent === goneText), 'guests: erasing a guest asks first, then the guest is gone');
    await page('#insights/' + rid, () => $$('.pp-stat').filter(vis).length === 4);
    ok($$('.pp-col-bar').length === 30 && $$('.pp-bar-row').length >= 5, 'insights: 30 columns and the bars');
    ok(/guest/.test($('.pp-col-bar').getAttribute('aria-label')), 'insights: a column says its number');
    $$('.ui-seg button').find((b) => b.textContent.trim() === '3 months').click();
    await until(() => $$('.pp-col-bar').length === 13, '13 weeks', 40000);
    ok(true, 'insights: 3 months = 13 weeks');

    await page('#hours/' + rid, () => $$('.pp-day').length > 20);
    ok($$('.pp-pc').length >= 1 && vis($('.pp-spnote')), 'hours: regular hours, the month calendar, and the way to special days');
    await page('#tables/' + rid, () => $$('.pp-floor .tb').length >= 9);
    ok(true, 'tables: the floor plan draws every table');
    $$('.pp-floor .tb')[0].dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, clientX: 10, clientY: 10, pointerId: 1 }));
    $$('.pp-floor .tb')[0].dispatchEvent(new PointerEvent('pointerup', { bubbles: true, clientX: 10, clientY: 10, pointerId: 1 }));
    await until(() => vis($$('.pp-side input').find(vis)), 'table form');
    ok(/T\d/.test($$('.pp-side input').find(vis).value), 'tables: tap a table to edit it');
    ok($$('.pp-joinable input[type=checkbox]').filter(vis).length === 1, 'tables: a table has the joinable tick');
    btn('.pp-side', 'Close').click();
    await until(() => btn('.pp-side', 'Try a big party'), 'the big-party tester');
    btn('.pp-side', 'Try a big party').click();
    await until(() => vis($('.pp-bigparty .anvil-role-msg-note')) || vis($('.pp-bigparty .anvil-role-msg-error')), 'the answer', 40000);
    ok(/fits|Push|Move|No room|Closed/.test($('.pp-bigparty').textContent), 'tables: "Try a big party" says how PlanPlate would seat 8');
    await page('#events/' + rid, () => $$('.pp-ec').length >= 1);
    btn('.pp-ec', 'Set up the room') ? btn('.pp-ec', 'Set up the room').click() : btn('.pp-ec', 'Room').click();
    await until(() => $$('.pp-room .pp-floor .tb').length >= 9, 'room set-up');
    ok(true, 'events: an event room set-up opens on the floor plan');
    await page('#dishes/' + rid, () => $$('.pp-eddish').length > 5);
    ok(true, 'menu editor: sections and dishes');
    ok($$('.pp-menued a').some((x) => /Design a printable menu/.test(x.textContent)), 'menu editor: a link to the menu designer');
    // menu designer: 10 suggested backgrounds, formats, the live preview, and the finished menu onto the guest menu
    await page('#menudesign/' + rid, () => $$('.pp-mc-bg').length >= 10 && $('.pp-mc-prev canvas').width > 100);
    ok(/Everything fits/.test(document.body.textContent), 'menu designer: the dishes fit an A4 page');
    $$('.pp-mc-bg').find((b) => /Chalkboard/.test(b.textContent)).click();
    await until(() => $('.pp-mc-bg.on') && /Chalkboard/.test($('.pp-mc-bg.on').textContent), 'chalkboard chosen');
    btn('.pp-mc', 'TV screen').click();
    await until(() => { const c = $('.pp-mc-prev canvas'); return c.width > c.height * 1.6; }, 'the preview turns into a TV screen');
    ok(true, 'menu designer: a background and a format change the preview');
    btn('.pp-mc', 'Put it on the guest menu').click();
    await until(() => /Added to the guest menu/.test(document.body.textContent), 'added to the guest menu', 60000);
    ok(true, 'menu designer: the made menu goes onto the guest menu as a menu file');
    btn('.pp-mc', 'A4 page').click();
    await until(() => { const c = $('.pp-mc-prev canvas'); return c.height > c.width; }, 'back to A4');
    // special days & periods (the setting above the tabs): a special day with a set menu, its room, then the booking form
    await page('#special/' + rid, () => $('.pp-special') && $$('.pp-day').length > 20);
    ok(vis($('.pp-specbar')) && $('.pp-specbar-link').classList.contains('on'), 'special days: the bar above the tabs leads here');
    btn('.pp-special', 'Add a special day').click();
    await until(() => dialog() && /Add a special day/.test(dialog().textContent), 'the special day dialog');
    const spd = new Date(); spd.setDate(spd.getDate() + 9);
    while (spd.getDay() !== 5) spd.setDate(spd.getDate() + 1);  // a Friday (the demo is open), 9+ days out
    const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const spIso = spd.getFullYear() + '-' + String(spd.getMonth() + 1).padStart(2, '0') + '-' + String(spd.getDate()).padStart(2, '0');
    const din = $$('.anvil-modal-content input').filter((x) => vis(x) && x.type !== 'checkbox');
    type(din[0], spd.getDate() + ' ' + MON[spd.getMonth()] + ' ' + spd.getFullYear());
    type(din[2], 'Flow tasting night');
    $$('.anvil-modal-content .pp-menufields input[type=checkbox]').find(vis).click();
    await until(() => $$('.anvil-modal-content .pp-menufields textarea').some(vis), 'the set menu fields');
    const mf = $$('.anvil-modal-content .pp-menufields input').filter((x) => vis(x) && x.type !== 'checkbox' && x.type !== 'time');
    type(mf[0], 'Flow tasting night');
    type($$('.anvil-modal-content .pp-menufields textarea').filter(vis)[0], 'Five courses, set menu only.');
    btn('.anvil-modal-content', 'Save').click();
    await until(() => !dialog() && $$('.pp-spi').some((x) => /Flow tasting night/.test(x.textContent)), 'the special day is listed');
    const spRow = () => $$('.pp-spi').find((x) => /Flow tasting night/.test(x.textContent));
    ok(/Set menu: Flow tasting night/.test(spRow().textContent) && /Usual hours/.test(spRow().textContent), 'special days: a day with a set menu and the usual hours is added');
    Array.from(spRow().querySelectorAll('button')).find((x) => vis(x) && x.textContent.trim() === 'Room').click();
    await until(() => $$('.pp-room .pp-floor .tb').length >= 9, 'the special day room editor');
    ok(/What the waiters change/.test($('.pp-room').textContent), 'special days: the room editor shows what the waiters change');
    btn('.pp-special', 'Special days & periods').click();
    await until(() => spRow(), 'back to the list');
    await page('#dishes/' + rid, () => $$('.pp-eddish').length > 5);
    ok(/Flow tasting night/.test($('#special-menus').parentElement.textContent), 'menu tab: the set menu shows in the read-only list of coming set menus');
    await page('#book/maison-lumiere', () => $$('.pp-pd').length > 20, 'booking form (special menu)');
    const spDay = await until(() => {
      const d = $('.pp-pd[data-key="' + spIso + '"]');
      if (d) return d;
      const nx = btn('.pp-pick', 'Next month');
      if (nx && !nx.disabled) nx.click();
      return null;
    }, 'the special day in the calendar');
    ok(spDay.classList.contains('sp') && /Special menu/.test(spDay.getAttribute('aria-label')), 'booking form: the special menu day has a dot');
    spDay.click();
    await until(() => vis($('.pp-spm')) && /Flow tasting night/.test($('.pp-spm').textContent), 'the day shows its special menu');
    const spTime = await until(() => $$('.anvil-role-pp-times .anvil-role-chip button').find((b) => !b.disabled), 'a free time on the special day', 40000);
    spTime.click();
    const spTick = await until(() => $$('.anvil-role-pp-spm-ok input[type=checkbox]').find(vis), 'the I-understand tick');
    ok(/Five courses/.test($('.pp-spm').textContent) && !spTick.checked, 'booking form: the chosen time shows the special menu and an unticked "I understand"');
    $('.pp-panel .anvil-role-btn-lg button').click();
    await until(() => /tick that you understand/.test(document.body.textContent), 'asks for the tick');
    ok(!vis($('.pp-summary')), 'booking form: no tick, no next step');
    spTick.click();
    await sleep(300);
    $('.pp-panel .anvil-role-btn-lg button').click();
    await until(() => vis($('.pp-summary')), 'details step after the tick');
    const sf = $$('.pp-panel input').filter(vis);
    type(sf[0], 'Special Tester'); type(sf[1], 'special.tester@example.com'); type(sf[2], '+1 514 555 0177');
    (btn('.pp-panel', 'Book table') || btn('.pp-panel', 'Send request')).click();
    await until(() => vis($('.pp-done')), 'booked on the special day', 40000);
    ok(/Special menu: Flow tasting night/.test($('.pp-done').textContent), 'booking form: booked, and the done page repeats the special menu');
    await page('#special/' + rid, () => $$('.pp-spi').length);
    Array.from($$('.pp-spi').find((x) => /Flow tasting night/.test(x.textContent)).querySelectorAll('button')).filter(vis).pop().click();
    await until(() => dialog() && btn('.anvil-modal-content', 'Remove'), 'remove confirm');
    btn('.anvil-modal-content', 'Remove').click();
    await until(() => !$$('.pp-spi').some((x) => /Flow tasting night/.test(x.textContent)), 'special day removed');
    ok(true, 'special days: the special day is removed');
    await page('#gallery/' + rid, () => $('.pp-gallery') && $$('.pp-lay').length);
    ok(/Stored/.test(document.body.textContent), 'gallery: the photo storage is shown');
    ok($$('.pp-lay').length === 8, 'gallery: eight layouts to choose from');
    $$('.pp-lay').find((b) => /Spotlight/.test(b.textContent)).click();
    await until(() => $('.pp-lay.on') && /Spotlight/.test($('.pp-lay.on').textContent), 'spotlight chosen');
    const sc = $('.pp-gpreview planplate-showcase');
    if (sc) {
      await until(() => sc.shadowRoot && sc.shadowRoot.querySelector('.l-spotlight .ps-stage'), 'the preview redraws as Spotlight', 30000);
      ok(true, 'gallery: the live preview shows the chosen layout');
    }
    $$('.pp-lay').find((b) => /Mosaic/.test(b.textContent)).click();
    await until(() => /Mosaic/.test($('.pp-lay.on').textContent), 'back to mosaic');
    ok($$('.pp-ggrid .pp-drag').filter(vis).length >= 1 || !$$('.pp-gph').length, 'gallery: photos have a drag grip');
    await page('#website/' + rid, () => $('.pp-sbar'));
    ok(vis($('.pp-site-layout')) || vis($('.pp-welcome')), 'website: the builder');
    if (vis($('.pp-site-layout'))) ok($$('.pp-ssec-grip').filter(vis).length === 8, 'website: the eight page sections can be dragged');
    await page('#elements/' + rid, () => $('.pp-elements') && $('.pp-rb-prev .pp-reserve'));
    ok(/menu\.js/.test(document.body.textContent) && /pp-showcase\.js/.test(document.body.textContent) && /hours\.js/.test(document.body.textContent), 'elements: menu, hours and gallery codes');
    ok($('.pp-el-more') && !$('.pp-el-more').open, 'elements: the own-button code is tucked away (advanced)');
    $$('.pp-rb-opts button').find((b) => b.textContent.trim() === 'Brass').click();
    await until(() => $('.pp-rb-prev .pp-reserve.pp-brass') && /style=brass/.test($('.pp-el-hero .anvil-role-pp-pre-code').textContent), 'brass button');
    ok(true, 'elements: the Reserve button style picker updates the preview and the code');
    await until(() => $('#el-gift .pp-rb-prev .pp-reserve'), 'the gift card button preview', 20000);
    ok($('#el-gift .pp-rb-prev .pp-reserve') && /kind=gift/.test($('#el-gift .anvil-role-pp-pre-code').textContent), 'elements: the gift card button and its code');
    // gift cards: sell one at the till, find it by its code, take 10 off, then open its public page
    await page('#giftcards/' + rid, () => $('.pp-gift-take'));
    ok(/Connect Stripe|switched on for PlanPlate/.test(document.body.textContent), 'gift cards: the online step (connect Stripe)');
    btn('.pp-gift', 'Sell a card at the till').click();
    await until(() => dialog() && dialog().querySelector('.pp-giftsell'), 'the sell dialog');
    $$('.pp-giftsell button').find((b) => vis(b) && /^\D?50$/.test(b.textContent.trim())).click();
    btn('.pp-giftsell', 'Cash').click();
    btn('.pp-giftsell', 'Make the card').click();
    const codeEl = await until(() => $('.pp-giftsell .pp-gc-code'), 'the new card');
    const code = codeEl.textContent.trim();
    ok(/^[A-Z2-9]{4}(-[A-Z2-9]{4}){3}$/.test(code), 'gift cards: a card sold at the till has a code ' + code);
    btn('.pp-giftsell', 'Done').click();
    await until(() => !dialog(), 'dialog closed');
    type($('.pp-gift-find input'), code.toLowerCase());
    btn('.pp-gift', 'Find').click();
    await until(() => vis($('.pp-gift-found .pp-gc')), 'the card is found');
    type($('.pp-gift-use input'), '10');
    btn('.pp-gift', 'Use').click();
    await until(() => /taken off/.test(($('.pp-gift-found .anvil-role-msg-ok') || {}).textContent || ''), 'taken off');
    ok(/40 left/.test($('.pp-gift-found').textContent), 'gift cards: 10 taken off a 50 card, 40 left');
    ok($$('.pp-giftrow').length >= 1, 'gift cards: the card is in the list');
    await page('#gift/' + code.replace(/-/g, ''), () => $('.pp-giftview .pp-gc .pp-gc-qr svg'));
    ok(vis($('.pp-gv-staff')), 'gift card page: the QR code, and staff can take money off it');
    await page('#giftcard/maison-lumiere', () => $('.pp-giftshop'));
    ok(/on sale online|Amount/.test(document.body.textContent), 'gift card shop opens');
    await page('#tickets/maison-lumiere/nope', () => $('.pp-eventshop') && /Event not found/.test(document.body.textContent));
    ok(true, 'event ticket shop: opens, and says when the event does not exist');
    await page('#ticket/NOPE', () => $('.pp-ticketview') && /Ticket not found/.test(document.body.textContent));
    ok(true, 'ticket page: opens, and says when the code is wrong');
    await page('#offer/' + '0'.repeat(32), () => $('.pp-manage .pp-status') && $('.pp-manage .pp-status').textContent.trim());
    ok(!vis(btn('.pp-manage', 'Take this table')), 'waitlist offer page: a wrong link says so and offers nothing: ' + ascii($('.pp-status').textContent.trim()).slice(0, 60));
    await page('#share/' + rid, () => $$('.pp-qr svg').length >= 2);
    const shareText = ($('.pp-share') || document.body).textContent;
    ok(/Links to share/.test(shareText) && !/embed\.js/.test(shareText), 'share: QR codes and links (codes moved to Elements): ' + ascii(shareText.replace(/\s+/g, ' ')).slice(0, 160));
    await page('#settings/' + rid, () => $('.pp-set'));
    ok($$('.pp-rule').length >= 9 && /Cancellations/.test($('#st-cancel').textContent) && /seats taken/.test($('#st-approval').textContent), 'settings: booking rules, auto-confirm in seats, cancellations');
    ok(!vis($$('#st-emails label').find((l) => /Text messages/.test(l.textContent))) && /waitlist/i.test($('.pp-set').textContent), 'settings: no text-message choice until Twilio is set up; the waitlist offers can be switched on');
    // Publish right after typing: the change still waiting for its autosave is published too (and put back after)
    const descWas = $('#st-details textarea').value;
    const publish = async (text, what) => {
      type($('#st-details textarea'), text);
      await until(() => btn('.pp-draftbox', 'Publish changes'), 'the Publish bar after a typed change (' + what + ')');
    };
    await publish(descWas + ' Draft.', 'first');
    type($('#st-details textarea'), descWas + ' Typed last.');
    btn('.pp-draftbox', 'Publish changes').click();  // at once: no wait for the autosave
    await until(() => !vis($('.pp-draftbox')), 'published');
    await page('#book/maison-lumiere', () => $('.pp-bhead'), 'booking form after the publish');
    ok(/Typed last\./.test(document.body.textContent) && !/Draft\./.test($('.pp-bhead').textContent), 'settings: Publish takes the change typed a moment before with it');
    await page('#settings/' + rid, () => $('.pp-set') && $('#st-details textarea'));
    await publish(descWas, 'putting it back');
    btn('.pp-draftbox', 'Publish changes').click();
    await until(() => !vis($('.pp-draftbox')), 'published back');
    await page('#book/maison-lumiere', () => $('.pp-bhead'), 'booking form after putting it back');
    ok(!/Typed last\./.test(document.body.textContent), 'settings: the description is back as it was');
    say('PASSED');
    return { ok: true, log: log };
  } catch (e) {
    say(String(e && e.message || e));
    return { ok: false, log: log };
  }
})();
