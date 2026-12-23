/* PlanPlate's staff screens in French, Latvian and Russian (2026-12-23).
   The app is written in English. This looks up every English text that appears on a page (text, placeholders, tooltips, labels)
   in the chosen language's list and shows the translation instead. So a new screen works at once, and a text that isn't in the
   list yet simply stays English (PPL.missing collects those; tools/ui/lang.js reports them).
     lists      theme/assets/lang-<fr|lv|ru>.json   {"English": "translation"}, built by tools/i18n/build.py
     {0}, {1}   a number, name or date inside a text: "{0} guests" -> "{0} {0|гость|гостя|гостей}" picks the form for the number
     never      guest pages (html.pp-public: they have their own dictionaries), what people typed, anything in translate="no"
   The choice is kept in this browser (uiLang); the first time it follows the browser's own language. */
(function () {
  const LANGS = { en: 'English', fr: 'Français', lv: 'Latviešu', ru: 'Русский' };
  const LOCALE = { en: /^en/i.test(navigator.language || 'en') ? undefined : 'en-GB', fr: 'fr-FR', lv: 'lv-LV', ru: 'ru-RU' };
  // names and texts people gave, not ours: a dish called "Today" stays "Today"
  const KEEP = 'script,style,textarea,noscript,[contenteditable],[translate=no],.lk,.lk-page,planplate-showcase,#pp-mc-print,'
    + '.anvil-role-pp-subnav-name,.anvil-role-pp-rc-name,.anvil-role-menu-name,.anvil-role-menu-email,.anvil-role-pp-ed-name,.anvil-role-pf-title,.anvil-role-pp-keep';
  const ATTRS = ['placeholder', 'title', 'aria-label', 'data-tip', 'alt'];
  const EN = { wd: ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'],
    mo: ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'] };

  const stored = () => { try { return JSON.parse(localStorage.getItem('uiLang') || 'null') || localStorage.getItem('uiLang'); } catch (e) { try { return localStorage.getItem('uiLang'); } catch (x) { return null; } } };
  function pick() {
    const q = (/[?&]lang=(\w\w)\b/.exec(location.search) || [])[1];  // planplate.../?lang=fr, for links we send
    if (LANGS[q]) { try { localStorage.setItem('uiLang', JSON.stringify(q)); } catch (e) { /* not kept, still used */ } return q; }
    const s = stored();
    if (LANGS[s]) return s;
    for (const l of navigator.languages || [navigator.language || 'en']) { const k = String(l).slice(0, 2).toLowerCase(); if (LANGS[k]) return k; }
    return 'en';
  }

  const PPL = window.PPL = { lang: pick(), names: LANGS, missing: new Set(), partial: new Set(), ready: false };
  let dict = null, patterns = [];
  const cache = new Map(), done = new WeakMap(), doneAttr = new WeakMap();

  PPL.form = function (n) {  // which of the forms goes with this number
    n = Math.abs(parseInt(n, 10)) || 0;
    if (PPL.lang === 'fr') return n < 2 ? 0 : 1;
    if (PPL.lang === 'lv') return n % 10 === 1 && n % 100 !== 11 ? 0 : 1;
    return n % 10 === 1 && n % 100 !== 11 ? 0 : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? 1 : 2;
  };
  function fill(t, args) {
    return t.replace(/\{(\d)\|([^}]*)\}/g, (m, i, forms) => forms.split('|')[PPL.form((/\d+/.exec(args[i] || '') || [0])[0])])
      .replace(/\{(\d)\}/g, (m, i) => (args[i] === undefined ? '' : args[i]));
  }
  function load(d) {
    dict = d; cache.clear(); memo.clear();
    patterns = Object.keys(d).filter((k) => /\{\d\}/.test(k)).map((k) => {
      const bits = k.split(/\{\d\}/), long = bits.reduce((a, b) => (b.length > a.length ? b : a), '');
      const order = (k.match(/\{(\d)\}/g) || []).map((x) => +x[1]);
      const re = new RegExp('^' + bits.map((b) => b.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('([\\s\\S]*?)') + '$');
      const counts = new Set((d[k].match(/\{\d\|/g) || []).map((x) => +x[1]));  // these must hold a number
      if (/^\{0\} [a-z ]+$/.test(k)) counts.add(0);
      const dropped = new Set(order.filter((n) => d[k].indexOf('{' + n) < 0));
      return { re, long, order, counts, dropped, dotted: k.indexOf(' · ') >= 0, out: d[k], weight: bits.join('').length };
    }).filter((p) => /[A-Za-z]{2}/.test(p.long)).sort((a, b) => b.weight - a.weight);
  }

  const dateRe = new RegExp('^(?:(' + EN.wd.map((w) => w + '|' + w.slice(0, 3)).join('|') + '),? )?(\\d{1,2}) (' + EN.mo.map((m) => m + '|' + m.slice(0, 3)).join('|') + ')\\.?(?: (\\d{4}))?$');
  const anvilDate = new RegExp('^(?:' + EN.wd.map((w) => w.slice(0, 3)).join('|') + ') (' + EN.mo.map((m) => m.slice(0, 3)).join('|') + ') (\\d\\d) (\\d{4})$'), monthYear = new RegExp('^(' + EN.mo.join('|') + ') (\\d{4})$');
  const month = (x) => EN.mo.findIndex((m) => m.slice(0, 3) === x.slice(0, 3));
  function date(s) {  // the server's "Thursday 24 December" and "Thu 24 Dec"
    const a = anvilDate.exec(s) || monthYear.exec(s);  // Anvil's calendar: "Sun Nov 29 2026"; "December 2026"
    if (a) return a.length === 4 ? new Date(+a[3], month(a[1]), +a[2], 12).toLocaleDateString(LOCALE[PPL.lang], { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })
      : new Date(+a[2], month(a[1]), 1, 12).toLocaleDateString(LOCALE[PPL.lang], { month: 'long', year: 'numeric' });
    const m = dateRe.exec(s); if (!m) return null;
    const mo = EN.mo.findIndex((x) => x.slice(0, 3) === m[3].slice(0, 3)), full = m[3].length > 3 || (m[1] || '').length > 3;
    let year = m[4] ? +m[4] : new Date().getFullYear(), d = new Date(year, mo, +m[2], 12);
    if (m[1] && !m[4]) for (const y of [0, 1, -1, 2, -2, 3, 4, 5]) { const x = new Date(year + y, mo, +m[2], 12); if (EN.wd[x.getDay()].slice(0, 3) === m[1].slice(0, 3)) { d = x; break; } }
    const o = { day: 'numeric', month: full ? 'long' : 'short' }; if (m[1]) o.weekday = full ? 'long' : 'short'; if (m[4]) o.year = 'numeric';
    return d.toLocaleDateString(LOCALE[PPL.lang], o);
  }

  /* find() returns [translation, letters left in English] or null. A text can match several patterns, or be several texts in
     a row ("Ana · 2 guests · T1"), so every reading is tried and the one that leaves the least English wins. */
  const letters = (x) => (x.match(/[A-Za-zÀ-ž]/g) || []).length;
  const memo = new Map();
  function find(s, depth) {
    const key = depth + s;
    if (memo.has(key)) return memo.get(key);
    const r = search(s, depth);
    if (memo.size > 20000) memo.clear();
    memo.set(key, r);
    return r;
  }
  function search(s, depth) {
    if (Object.prototype.hasOwnProperty.call(dict, s) && dict[s].indexOf('{') < 0) return [dict[s], 0];
    const d = date(s); if (d) return [d, 0];
    if (depth > 3) return null;
    let best = null;
    const offer = (t, bad) => { if (!best || bad < best[1]) best = [t, bad]; return bad === 0; };
    const piece = (x) => { if (!/[A-Za-z]{2}/.test(x)) return [x, 0]; return find(x, depth + 1) || [x, letters(x)]; };
    for (const p of patterns) {
      if (s.indexOf(p.long) < 0) continue;
      const m = p.re.exec(s); if (!m) continue;
      const args = []; let bad = 0, fits = true;
      p.order.forEach((n, i) => {
        const v = m[i + 1];
        if (p.counts.has(n) && !/\d/.test(v)) fits = false;  // "Regular hours" isn't "{0} hours"
        else if (p.dropped.has(n)) { if (!/^(s|es)?$/.test(v)) fits = false; }  // the English plural s, nothing else, may go
        else if (!p.dotted && v.indexOf(' · ') >= 0) fits = false;  // "3 guests · T4" is two texts
        else { const a = piece(v); args[n] = a[0]; bad += a[1]; return; }
        args[n] = v;
      });
      if (fits && offer(fill(p.out, args), bad)) return best;
    }
    const wd = /^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)( )(\d.*|Closed)$/.exec(s);  // "Mon Closed", "Tue 12:00-15:00"
    if (wd && dict[wd[1]]) { const r = piece(wd[3]); if (offer(dict[wd[1]] + ' ' + r[0], r[1])) return best; }
    const b = /^([\s\S]*\S)( \(| →$)(?:([^()]*)\))?$/.exec(s);  // "Table time (min)", "Opening hours →"
    if (b) {
      const x = piece(b[1]), y = b[3] ? piece(b[3]) : ['', 0];
      if ((x[0] !== b[1] || (b[3] && y[0] !== b[3])) && offer(x[0] + b[2] + (b[3] === undefined ? '' : y[0] + ')'), x[1] + y[1])) return best;
    }
    for (const sep of ['\n', ' · ', ' | ', '. ', '; ', ', ', ': ']) {  // several texts put together
      if (s.indexOf(sep) < 0) continue;
      let hit = false, bad = 0;
      const all = s.split(sep), parts = all.map((x, i) => {
        const body = x.trim(); if (!body) return x;
        if (sep === '. ' && i < all.length - 1) {  // a sentence keeps its full stop in the list
          const f = find(body + '.', 3); if (f && f[0].slice(-1) === '.') { hit = true; bad += f[1]; return x.replace(body, () => f[0].slice(0, -1)); }
        }
        const r = piece(body); bad += r[1]; if (r[0] !== body) hit = true;
        return x.replace(body, () => r[0]);
      });
      if (hit && offer(parts.join(sep), bad)) return best;
    }
    return best;
  }

  PPL.t = function (raw) {
    if (!dict || !raw || !/[A-Za-z]{2}/.test(raw) || /^\s*(<|https?:)/.test(raw)) return raw;  // code to paste stays as it is
    if (cache.has(raw)) return cache.get(raw);
    const m = /^(\s*)([\s\S]*?)(\s*)$/.exec(raw), s = m[2].replace(/[ \t\u00a0]*\n[ \t]*/g, '\n').replace(/[ \t]+/g, ' ');
    let r = find(s, 0);
    if (s.indexOf('\n') >= 0 && (!r || r[1])) { const one = find(s.replace(/\s+/g, ' '), 0); if (one && (!r || one[1] < r[1])) r = one; }  // a sentence wrapped in the template
    const t = r ? r[0] : null;
    if (!r) PPL.missing.add(s); else if (r[1]) PPL.partial.add(s);
    const out = t === null ? raw : m[1] + t + m[3];
    if (cache.size > 5000) cache.clear();
    cache.set(raw, out);
    return out;
  };

  const off = () => !dict || document.documentElement.classList.contains('pp-public');
  function text(node) {
    if (done.get(node) === node.data) return;
    const out = PPL.t(node.data);
    done.set(node, out);
    if (out !== node.data) node.data = out;
  }
  function attrs(el) {
    let seen = doneAttr.get(el);
    for (const a of ATTRS) {
      const v = el.getAttribute(a); if (!v || (seen && seen[a] === v)) continue;
      const out = PPL.t(v);
      if (!seen) doneAttr.set(el, seen = {});
      seen[a] = out;
      if (out !== v) el.setAttribute(a, out);
    }
  }
  function walk(root) {
    if (root.nodeType === 3) { if (root.parentElement && !root.parentElement.closest(KEEP)) text(root); return; }
    if (root.nodeType !== 1 || root.closest(KEEP)) { if (root.nodeType === 1 && root.tagName === 'TEXTAREA') attrs(root); return; }
    selects(root);
    attrs(root);
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, { acceptNode: (n) => {
      if (n.nodeType === 3) return NodeFilter.FILTER_ACCEPT;
      if (n.tagName === 'TEXTAREA') { attrs(n); return NodeFilter.FILTER_REJECT; }
      return n.matches(KEEP) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
    } });
    while (w.nextNode()) { const n = w.currentNode; if (n.nodeType === 3) text(n); else attrs(n); }
  }
  function selects(root) {  // <select data-ui-lang> anywhere is a language switch
    for (const s of (root.querySelectorAll ? root.querySelectorAll('select[data-ui-lang]') : [])) if (s.value !== PPL.lang) s.value = PPL.lang;
  }

  PPL.set = function (l) {
    if (!LANGS[l]) return;
    try { localStorage.setItem('uiLang', JSON.stringify(l)); } catch (e) { /* private window: the choice lasts until the page closes */ }
    if (l === PPL.lang) return;
    const u = new URL(location.href); u.searchParams.delete('lang'); history.replaceState(history.state, '', u);
    location.reload();
  };
  /* a staff page is about to open: dates and the page's language follow the staff's choice, not the last guest page's */
  PPL.page = function () {
    if (document.documentElement.classList.contains('pp-public')) return;
    document.documentElement.lang = PPL.lang;
    if (window.PP) window.PP.locale = LOCALE[PPL.lang];
  };

  document.addEventListener('change', (e) => { if (e.target.matches && e.target.matches('select[data-ui-lang]')) PPL.set(e.target.value); });
  const obs = new MutationObserver((list) => {
    if (off()) { for (const m of list) for (const n of m.addedNodes) selects(n); return; }
    for (const m of list) {
      if (m.type === 'childList') m.addedNodes.forEach(walk);
      else if (m.type === 'characterData') walk(m.target);
      else if (!m.target.closest(KEEP) || m.target.tagName === 'TEXTAREA') attrs(m.target);
    }
  });
  function start() {
    obs.observe(document.documentElement, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
    selects(document.documentElement);
    if (dict && !off()) walk(document.documentElement);
  }
  const url = (window.PP_LANG_FILES || {})[PPL.lang];
  if (url) {
    fetch(url).then((r) => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then((d) => { load(d); PPL.ready = true; PPL.page(); if (!off()) walk(document.documentElement); })
      .catch((e) => { console.error('The ' + PPL.lang + ' texts did not load, showing English:', e); });
  } else PPL.ready = true;
  if (document.body) start(); else document.addEventListener('DOMContentLoaded', start);
})();
