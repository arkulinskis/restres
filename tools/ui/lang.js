/* The staff screens in another language (tools/ui_test.py --only lang.js runs it in French, Latvian and Russian, desktop and
   phone; the page is opened with ?lang=). Fails: a screen that stayed English, sideways scroll, a control whose label is cut
   off. Notes: every text that has no translation (names people typed are in there too: read it, don't expect zero).
   Resolves to {ok, log, missing}. */
(async function () {
  const log = [], bad = [];
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  async function until(fn, what, ms) {
    const end = Date.now() + (ms || 30000);
    while (Date.now() < end) { try { const v = fn(); if (v) return v; } catch (e) {} await sleep(150); }
    throw new Error('timed out waiting for: ' + what);
  }
  const ok = (c, m) => { if (c) log.push('ok   ' + m); else { bad.push(m); log.push('FAIL ' + m); } };
  const shown = (e) => e.offsetParent && e.getBoundingClientRect().width > 0;
  const missing = {};
  function look(where) {
    for (const s of window.PPL.missing) if (!(s in missing)) missing[s] = where;
    for (const s of window.PPL.partial) if (!(s in missing)) missing[s] = where + ' PARTLY';
    const over = document.documentElement.scrollWidth - document.documentElement.clientWidth;
    ok(over <= 1, where + ' no sideways scroll' + (over > 1 ? ' (' + over + 'px)' : ''));
    const cut = [...document.querySelectorAll('button, .ui-btn, .btn, h1, h2, h3, label, .ui-seg button')].filter(shown).filter((e) => {
      const c = getComputedStyle(e); return e.scrollWidth > e.clientWidth + 2 && e.clientWidth > 0 && c.overflowX !== 'visible' && c.display !== 'inline' && c.textOverflow !== 'ellipsis' && c.position !== 'absolute'; });
    if (cut.length) { bad.push(where + ' cut'); log.push('FAIL ' + where + ' cut off: ' + cut.slice(0, 4).map((e) => e.textContent.trim().slice(0, 40)).join(' | ')); }
  }
  async function page(hash) {
    if (location.hash !== hash) window.UI_READY = false;
    location.hash = hash;
    await until(() => window.UI_READY && location.hash === hash, hash, 60000);
    await sleep(900);
    look(hash.split('/')[0]);
  }
  try {
    const l = window.PPL.lang;
    ok(l !== 'en', 'language ' + l);
    await until(() => window.PPL.ready, 'dictionary');
    await page('#landing');
    ok(document.documentElement.lang === l, 'html lang ' + document.documentElement.lang);
    ok(!/Create your account/.test(document.body.innerText), 'landing is translated');
    await page('#auth/signup');
    await (async () => { /*SEED*/ })();
    const rid = encodeURIComponent(window.SEED.rid);
    await page('#dashboard'); await page('#profile');
    for (const p of ['today', 'reservations', 'guests', 'giftcards', 'insights', 'hours', 'special', 'tables', 'events', 'dishes', 'menudesign', 'gallery', 'website', 'elements', 'share', 'settings']) await page('#' + p + '/' + rid);
    ok(!/Text messages \(SMS\)|Languages|Emails and texts/.test(document.body.innerText), 'settings are translated');
    const sel = document.querySelector('.ui-footer select[data-ui-lang]');
    ok(sel && sel.value === l, 'the language switch shows ' + (sel && sel.value));
    await page('#reservations/' + rid);
    for (const b of ['.pp-day-add, [class*=ic-plus]']) { const e = [...document.querySelectorAll(b)].filter(shown)[0]; if (e) { e.click(); await sleep(1500); look('#reservations + dialog'); } }
  } catch (e) { bad.push(String(e)); log.push('FAIL ' + e); }
  return { ok: !bad.length, log, missing };
})()
