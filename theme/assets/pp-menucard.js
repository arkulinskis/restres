/* PlanPlate menu designer engine (window.PPMenu), used by Pages/MenuDesign (#menudesign/<rid>), 2026-12-07.
   Puts the restaurant's dishes onto a background (an uploaded empty picture, or one of 10 backgrounds drawn here in
   code, so there is nothing to license) in 10 formats, and makes the PNG / PDF / print. Everything is drawn on a
   canvas, so the preview and the exported file are the same picture.

   spec = {format, bg_kind: 'preset'|'image', bg: preset key, bg_url: picture address (same origin), font, align,
           columns: 'auto'|'1'|'2'|'3', fill: '1'|'0.85'|'0.7', panel: 'none'|'light'|'dark', color, accent ('' = auto),
           title, subtitle, footer, show_desc, show_tags, show_prices,
           sections: [{title, description, items: [{name, description, price, tags: ['V', ...]}]}],
           box: {t, r, b, l} percent of the page for the text area (null = the background's own)}
   PPMenu.render(canvas, spec, {width, guide}) -> Promise {fits, size, columns}
   PPMenu.grid(el, {format, kind, key, uploads: [{id, name, url}]}, onPick(kind, key), onDelete(id))
   PPMenu.file(spec, 'pdf'|'png'|'jpg', name) -> Promise File      PPMenu.download(file)      PPMenu.print(spec)
   PPMenu.emptyFile(spec, name) -> Promise File (the background alone, full size) */
(function () {
  'use strict';
  var DPI = 300;
  var FORMATS = [
    { key: 'a4', name: 'A4 page', hint: '210 × 297 mm', w: 210, h: 297, unit: 'mm' },
    { key: 'a5', name: 'A5 page', hint: '148 × 210 mm, half of A4', w: 148, h: 210, unit: 'mm' },
    { key: 'letter', name: 'US Letter', hint: '8.5 × 11 in', w: 215.9, h: 279.4, unit: 'mm' },
    { key: 'dl', name: 'Tall slim', hint: '99 × 210 mm (DL): drinks, desserts, the bar', w: 99, h: 210, unit: 'mm' },
    { key: 'tent', name: 'Table card', hint: '4 × 6 in, for a stand on the table', w: 101.6, h: 152.4, unit: 'mm' },
    { key: 'a4l', name: 'A4 landscape', hint: '297 × 210 mm, in two or three columns', w: 297, h: 210, unit: 'mm' },
    { key: 'post', name: 'Instagram post', hint: '1080 × 1350 px', w: 1080, h: 1350, unit: 'px' },
    { key: 'story', name: 'Story / phone', hint: '1080 × 1920 px: Instagram, Facebook and WhatsApp stories', w: 1080, h: 1920, unit: 'px' },
    { key: 'tv', name: 'TV screen', hint: '1920 × 1080 px, for a screen in the window or at the bar', w: 1920, h: 1080, unit: 'px' },
    { key: 'square', name: 'Square', hint: '1080 × 1080 px: Facebook and Google Business posts', w: 1080, h: 1080, unit: 'px' }
  ];
  var FONTS = {
    classic: { name: 'Classic', head: 'Georgia, "Times New Roman", serif', body: 'Georgia, "Times New Roman", serif', titleW: '700', secCase: true },
    elegant: { name: 'Elegant', head: '"Palatino Linotype", Palatino, "Book Antiqua", Georgia, serif', body: '"Palatino Linotype", Palatino, "Book Antiqua", Georgia, serif', titleW: '400', secCase: true, italicTitle: true },
    modern: { name: 'Modern', head: '"Segoe UI", "Helvetica Neue", Arial, sans-serif', body: '"Segoe UI", "Helvetica Neue", Arial, sans-serif', titleW: '800', secCase: true },
    bistro: { name: 'Bistro', head: '"Brush Script MT", "Segoe Script", "Lucida Handwriting", cursive', body: 'Georgia, "Times New Roman", serif', titleW: '400', secCase: false, script: true },
    typewriter: { name: 'Typewriter', head: '"Courier New", Courier, monospace', body: '"Courier New", Courier, monospace', titleW: '700', secCase: true },
    clean: { name: 'Clean', head: '"Trebuchet MS", "Gill Sans", "Gill Sans MT", sans-serif', body: '"Trebuchet MS", "Gill Sans", "Gill Sans MT", sans-serif', titleW: '700', secCase: true }
  };
  // The 10 suggested backgrounds: key, name, what it suits, text colour, accent colour, its own text area (t r b l, %).
  var PRESETS = [
    { key: 'paper', name: 'Cream paper', mood: 'Classic bistro, brasserie', ink: '#2a2420', accent: '#8a5a2b', box: [9, 10, 9, 10] },
    { key: 'chalk', name: 'Chalkboard', mood: 'Daily specials, wine bar, café', ink: '#f3f1ea', accent: '#e9c46a', box: [9, 10, 9, 10] },
    { key: 'kraft', name: 'Kraft paper', mood: 'Bakery, burgers, street food', ink: '#2d2118', accent: '#7a2e1f', box: [8, 9, 8, 9] },
    { key: 'botanical', name: 'Botanical', mood: 'Brunch, vegetarian, garden terrace', ink: '#26332a', accent: '#4f7350', box: [13, 14, 13, 14] },
    { key: 'deco', name: 'Art deco', mood: 'Cocktail bar, fine dining, New Year', ink: '#f1e6c8', accent: '#c9a54a', box: [15, 13, 11, 13] },
    { key: 'wash', name: 'Watercolour', mood: 'Desserts, tea room, spring and summer', ink: '#3a2d2a', accent: '#b5523b', box: [11, 13, 11, 13] },
    { key: 'terracotta', name: 'Mediterranean tiles', mood: 'Italian, Greek, Spanish, seafood', ink: '#3b2a20', accent: '#2f5d8a', box: [14, 14, 14, 14] },
    { key: 'bands', name: 'Modern bands', mood: 'Lunch menu, office catering, screens', ink: '#1c2433', accent: '#d1495b', box: [18, 9, 10, 9] },
    { key: 'forest', name: 'Winter forest', mood: 'Christmas, Nordic and Baltic food, winter', ink: '#f2efe6', accent: '#d8b26e', box: [9, 10, 25, 10] },
    { key: 'wood', name: 'Wood planks', mood: 'Grill, steakhouse, pub, farm to table', ink: '#fbf3e4', accent: '#f2c48d', box: [8, 9, 8, 9] }
  ];
  var BYKEY = {};
  PRESETS.forEach(function (p) { BYKEY[p.key] = p; });

  function fmt(key) { for (var i = 0; i < FORMATS.length; i++) if (FORMATS[i].key === key) return FORMATS[i]; return FORMATS[0]; }
  function fullSize(key) {
    var f = fmt(key);
    return f.unit === 'mm' ? { w: Math.round(f.w / 25.4 * DPI), h: Math.round(f.h / 25.4 * DPI) } : { w: f.w, h: f.h };
  }
  function pagePt(key) { var f = fmt(key); return f.unit === 'mm' ? { w: f.w * 72 / 25.4, h: f.h * 72 / 25.4 } : { w: f.w * 0.75, h: f.h * 0.75 }; }

  function rng(seed) { // mulberry32: the same "random" texture in the preview and the export
    var a = seed >>> 0;
    return function () { a = (a + 0x6D2B79F5) >>> 0; var t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  var IMGS = {};
  function loadImage(url) {
    if (!IMGS[url]) IMGS[url] = new Promise(function (ok, bad) { var im = new Image(); im.onload = function () { ok(im); }; im.onerror = function () { delete IMGS[url]; bad(new Error('The background picture could not be loaded.')); }; im.src = url; });
    return IMGS[url];
  }

  // ------------------------------------------------------------------ the 10 backgrounds
  function noise(c, W, H, R, n, color, size) {
    c.fillStyle = color;
    for (var i = 0; i < n; i++) { var s = size * (0.4 + R()); c.fillRect(R() * W, R() * H, s, s); }
  }
  function vignette(c, W, H, color, inner) {
    var g = c.createRadialGradient(W / 2, H / 2, Math.min(W, H) * (inner || 0.35), W / 2, H / 2, Math.hypot(W, H) / 2);
    g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, color);
    c.fillStyle = g; c.fillRect(0, 0, W, H);
  }
  function frame(c, x, y, w, h, color, lw) { c.strokeStyle = color; c.lineWidth = lw; c.strokeRect(x + lw / 2, y + lw / 2, w - lw, h - lw); }
  function diamond(c, x, y, r, color) { c.fillStyle = color; c.beginPath(); c.moveTo(x, y - r); c.lineTo(x + r, y); c.lineTo(x, y + r); c.lineTo(x - r, y); c.closePath(); c.fill(); }
  function leaf(c, x, y, ang, l, w, color) {
    c.save(); c.translate(x, y); c.rotate(ang); c.fillStyle = color; c.beginPath(); c.moveTo(0, 0);
    c.quadraticCurveTo(l * 0.5, -w, l, 0); c.quadraticCurveTo(l * 0.5, w, 0, 0); c.fill();
    c.strokeStyle = 'rgba(255,255,255,0.35)'; c.lineWidth = Math.max(1, w * 0.08); c.beginPath(); c.moveTo(l * 0.08, 0); c.lineTo(l * 0.85, 0); c.stroke(); c.restore();
  }
  function branch(c, x, y, ang, len, m, R, cols) {
    var ex = x + Math.cos(ang) * len, ey = y + Math.sin(ang) * len, bend = len * 0.18;
    var cx = (x + ex) / 2 + Math.cos(ang + Math.PI / 2) * bend, cy = (y + ey) / 2 + Math.sin(ang + Math.PI / 2) * bend;
    c.strokeStyle = cols[1]; c.lineWidth = m * 0.0035; c.lineCap = 'round';
    c.beginPath(); c.moveTo(x, y); c.quadraticCurveTo(cx, cy, ex, ey); c.stroke();
    var n = 9;
    for (var i = 1; i <= n; i++) {
      var t = i / (n + 1), px = (1 - t) * (1 - t) * x + 2 * (1 - t) * t * cx + t * t * ex, py = (1 - t) * (1 - t) * y + 2 * (1 - t) * t * cy + t * t * ey;
      var l = m * (0.075 - t * 0.035) * (0.85 + R() * 0.3), side = i % 2 ? 1 : -1;
      leaf(c, px, py, ang + side * (0.75 + R() * 0.3), l, l * 0.32, cols[i % 3 === 0 ? 1 : 0]);
    }
    leaf(c, ex, ey, ang, m * 0.05, m * 0.016, cols[0]);
  }
  function fir(c, x, base, h, color) {
    c.fillStyle = color; c.beginPath();
    for (var k = 0; k < 3; k++) {
      var top = base - h * (0.35 + k * 0.3), wid = h * (0.42 - k * 0.1), bot = base - h * k * 0.28;
      c.moveTo(x, top - h * 0.12); c.lineTo(x + wid, bot); c.lineTo(x - wid, bot); c.closePath();
    }
    c.fill(); c.fillRect(x - h * 0.03, base - h * 0.02, h * 0.06, h * 0.08);
  }
  var DRAW = {
    paper: function (c, W, H, m, R) {
      c.fillStyle = '#f5eddc'; c.fillRect(0, 0, W, H);
      noise(c, W, H, R, 9000, 'rgba(110,80,40,0.06)', m * 0.0022);
      vignette(c, W, H, 'rgba(120,85,40,0.16)');
      var i1 = m * 0.035, i2 = m * 0.05;
      frame(c, i1, i1, W - 2 * i1, H - 2 * i1, '#8a5a2b', m * 0.0035);
      frame(c, i2, i2, W - 2 * i2, H - 2 * i2, '#8a5a2b', m * 0.0012);
      [[i2, i2], [W - i2, i2], [i2, H - i2], [W - i2, H - i2]].forEach(function (p) { diamond(c, p[0], p[1], m * 0.009, '#8a5a2b'); });
    },
    chalk: function (c, W, H, m, R) {
      c.fillStyle = '#2a2e2b'; c.fillRect(0, 0, W, H);
      for (var i = 0; i < 36; i++) {
        var x = R() * W, y = R() * H, r = m * (0.1 + R() * 0.3), g = c.createRadialGradient(x, y, 0, x, y, r);
        g.addColorStop(0, 'rgba(255,255,255,' + (0.025 + R() * 0.03) + ')'); g.addColorStop(1, 'rgba(255,255,255,0)');
        c.fillStyle = g; c.fillRect(x - r, y - r, 2 * r, 2 * r);
      }
      noise(c, W, H, R, 7000, 'rgba(255,255,255,0.05)', m * 0.0018);
      var b = m * 0.04, g2 = c.createLinearGradient(0, 0, W, H);
      g2.addColorStop(0, '#8a6239'); g2.addColorStop(0.5, '#6b4a2b'); g2.addColorStop(1, '#7d5632');
      c.fillStyle = g2; c.fillRect(0, 0, W, b); c.fillRect(0, H - b, W, b); c.fillRect(0, 0, b, H); c.fillRect(W - b, 0, b, H);
      c.strokeStyle = 'rgba(40,25,10,0.35)'; c.lineWidth = m * 0.0012;
      for (var k = 0; k < 14; k++) { var o = b * (k + 0.5) / 14; c.beginPath(); c.moveTo(o, o); c.lineTo(W - o, o); c.moveTo(o, H - o); c.lineTo(W - o, H - o); c.stroke(); }
      frame(c, b, b, W - 2 * b, H - 2 * b, 'rgba(0,0,0,0.45)', m * 0.004);
    },
    kraft: function (c, W, H, m, R) {
      c.fillStyle = '#c8a273'; c.fillRect(0, 0, W, H);
      c.lineWidth = m * 0.0012;
      for (var i = 0; i < 4200; i++) {
        var x = R() * W, y = R() * H, a = R() * Math.PI, l = m * (0.004 + R() * 0.012);
        c.strokeStyle = R() < 0.5 ? 'rgba(90,55,20,0.13)' : 'rgba(255,240,210,0.12)';
        c.beginPath(); c.moveTo(x, y); c.lineTo(x + Math.cos(a) * l, y + Math.sin(a) * l); c.stroke();
      }
      noise(c, W, H, R, 1600, 'rgba(60,35,15,0.25)', m * 0.0022);
      vignette(c, W, H, 'rgba(70,40,15,0.28)', 0.3);
    },
    botanical: function (c, W, H, m, R) {
      c.fillStyle = '#fbfaf6'; c.fillRect(0, 0, W, H);
      noise(c, W, H, R, 3000, 'rgba(90,110,80,0.035)', m * 0.002);
      var cols = ['#8fae8a', '#5b7f5a'];
      branch(c, -m * 0.02, m * 0.22, -0.55, m * 0.42, m, R, cols);
      branch(c, m * 0.2, -m * 0.02, 0.95, m * 0.3, m, R, ['#a9c2a3', '#5b7f5a']);
      branch(c, W + m * 0.02, H - m * 0.22, Math.PI - 0.55, m * 0.42, m, R, cols);
      branch(c, W - m * 0.2, H + m * 0.02, Math.PI + 0.95, m * 0.3, m, R, ['#a9c2a3', '#5b7f5a']);
      frame(c, m * 0.04, m * 0.04, W - m * 0.08, H - m * 0.08, 'rgba(91,127,90,0.35)', m * 0.0015);
    },
    deco: function (c, W, H, m, R) {
      var g = c.createRadialGradient(W / 2, H / 2, 0, W / 2, H / 2, Math.hypot(W, H) / 2);
      g.addColorStop(0, '#1d1d1f'); g.addColorStop(1, '#0b0b0c'); c.fillStyle = g; c.fillRect(0, 0, W, H);
      var gold = '#c9a54a', i1 = m * 0.04, i2 = m * 0.058;
      frame(c, i1, i1, W - 2 * i1, H - 2 * i1, gold, m * 0.004);
      frame(c, i2, i2, W - 2 * i2, H - 2 * i2, gold, m * 0.0015);
      c.strokeStyle = gold; c.lineWidth = m * 0.0018;
      [[i2, i2, 0], [W - i2, i2, Math.PI / 2], [W - i2, H - i2, Math.PI], [i2, H - i2, -Math.PI / 2]].forEach(function (p) {
        for (var k = 1; k <= 3; k++) { c.beginPath(); c.arc(p[0], p[1], m * 0.03 * k, p[2], p[2] + Math.PI / 2); c.stroke(); }
        for (var a = 0; a <= 4; a++) { var an = p[2] + a * Math.PI / 8; c.beginPath(); c.moveTo(p[0], p[1]); c.lineTo(p[0] + Math.cos(an) * m * 0.09, p[1] + Math.sin(an) * m * 0.09); c.stroke(); }
      });
      var cx = W / 2, cy = i2;
      for (var r = 0; r < 19; r++) { var an2 = Math.PI * r / 18; c.beginPath(); c.moveTo(cx + Math.cos(an2) * m * 0.025, cy + Math.sin(an2) * m * 0.025); c.lineTo(cx + Math.cos(an2) * m * (r % 2 ? 0.07 : 0.1), cy + Math.sin(an2) * m * (r % 2 ? 0.07 : 0.1)); c.stroke(); }
      c.beginPath(); c.arc(cx, cy, m * 0.025, 0, Math.PI); c.stroke();
      for (var d = -2; d <= 2; d++) diamond(c, W / 2 + d * m * 0.03, H - i2 - m * 0.022, m * (d === 0 ? 0.01 : 0.006), gold);
    },
    wash: function (c, W, H, m, R) {
      c.fillStyle = '#fbf7f2'; c.fillRect(0, 0, W, H);
      var cols = ['242,170,150', '247,210,160', '190,215,190', '232,185,208', '180,205,230'];
      for (var i = 0; i < 26; i++) {
        var side = Math.floor(R() * 4), x = side === 0 ? R() * W * 0.18 : side === 1 ? W - R() * W * 0.18 : R() * W, y = side === 2 ? R() * H * 0.15 : side === 3 ? H - R() * H * 0.15 : R() * H;
        if (side < 2) y = R() * H; else x = R() * W;
        var r = m * (0.12 + R() * 0.25), col = cols[Math.floor(R() * cols.length)];
        var g = c.createRadialGradient(x, y, 0, x, y, r); g.addColorStop(0, 'rgba(' + col + ',0.42)'); g.addColorStop(0.7, 'rgba(' + col + ',0.18)'); g.addColorStop(1, 'rgba(' + col + ',0)');
        c.fillStyle = g; c.beginPath();
        for (var k = 0; k <= 24; k++) { var a = k / 24 * Math.PI * 2, rr = r * (0.8 + R() * 0.25); if (k === 0) c.moveTo(x + Math.cos(a) * rr, y + Math.sin(a) * rr); else c.lineTo(x + Math.cos(a) * rr, y + Math.sin(a) * rr); }
        c.fill();
      }
      noise(c, W, H, R, 4000, 'rgba(120,90,70,0.04)', m * 0.002);
    },
    terracotta: function (c, W, H, m, R) {
      c.fillStyle = '#f7efe4'; c.fillRect(0, 0, W, H);
      noise(c, W, H, R, 4000, 'rgba(150,90,50,0.05)', m * 0.002);
      var t = m * 0.075, blue = '#2f5d8a', terra = '#b4532a';
      function tile(x, y, k) {
        c.fillStyle = '#fffaf2'; c.fillRect(x, y, t, t);
        c.strokeStyle = blue; c.lineWidth = t * 0.04; c.strokeRect(x, y, t, t);
        diamond(c, x + t / 2, y + t / 2, t * 0.42, k % 2 ? blue : terra);
        c.fillStyle = '#fffaf2'; c.beginPath(); c.arc(x + t / 2, y + t / 2, t * 0.17, 0, Math.PI * 2); c.fill();
        c.fillStyle = k % 2 ? terra : blue; c.beginPath(); c.arc(x + t / 2, y + t / 2, t * 0.09, 0, Math.PI * 2); c.fill();
        [[x, y], [x + t, y], [x, y + t], [x + t, y + t]].forEach(function (p) { c.fillStyle = blue; c.beginPath(); c.arc(p[0], p[1], t * 0.12, 0, Math.PI * 2); c.fill(); });
      }
      var nx = Math.ceil(W / t), ny = Math.ceil(H / t), k = 0, ox = (W - nx * t) / 2, oy = (H - ny * t) / 2;
      for (var i = 0; i < nx; i++) { tile(ox + i * t, 0, k++); tile(ox + i * t, H - t, k++); }
      for (var j = 1; j < ny - 1; j++) { tile(0, oy + j * t, k++); tile(W - t, oy + j * t, k++); }
      frame(c, t + m * 0.015, t + m * 0.015, W - 2 * (t + m * 0.015), H - 2 * (t + m * 0.015), terra, m * 0.002);
    },
    bands: function (c, W, H, m, R) {
      c.fillStyle = '#ffffff'; c.fillRect(0, 0, W, H);
      var navy = '#1c2a44', red = '#d1495b', top = H * 0.13;
      c.fillStyle = navy; c.fillRect(0, 0, W, top); c.fillRect(0, H - H * 0.035, W, H * 0.035);
      c.fillStyle = red; c.fillRect(0, top, W, H * 0.008); c.fillRect(0, H - H * 0.035 - H * 0.004, W * 0.35, H * 0.004);
      c.fillStyle = 'rgba(255,255,255,0.08)';
      for (var i = 0; i < 6; i++) { c.beginPath(); c.arc(W * (0.12 + i * 0.16), top * 0.5, top * 0.18, 0, Math.PI * 2); c.fill(); }
    },
    forest: function (c, W, H, m, R) {
      var g = c.createLinearGradient(0, 0, 0, H); g.addColorStop(0, '#21423a'); g.addColorStop(1, '#122822');
      c.fillStyle = g; c.fillRect(0, 0, W, H);
      for (var i = 0; i < 260; i++) { c.fillStyle = 'rgba(250,245,230,' + (0.15 + R() * 0.35) + ')'; c.beginPath(); c.arc(R() * W, R() * H * 0.8, m * (0.0015 + R() * 0.003), 0, Math.PI * 2); c.fill(); }
      [['#183530', 0.2, 0.86], ['#10251f', 0.15, 0.93], ['#0b1b17', 0.11, 1.0]].forEach(function (row, n) {
        var h = m * row[1], base = H * row[2], step = h * 0.55, x = -R() * step;
        while (x < W + step) { fir(c, x, base, h * (0.75 + R() * 0.5), row[0]); x += step * (0.7 + R() * 0.6); }
        c.fillStyle = row[0]; c.fillRect(0, base, W, H - base);
      });
      frame(c, m * 0.03, m * 0.03, W - m * 0.06, H - m * 0.06, 'rgba(242,239,230,0.45)', m * 0.0018);
    },
    wood: function (c, W, H, m, R) {
      var ph = m * 0.14, cols = ['#7a5233', '#84593a', '#6f4a2e', '#7f5636'];
      for (var y = 0, n = 0; y < H; y += ph, n++) {
        c.fillStyle = cols[n % cols.length]; c.fillRect(0, y, W, ph);
        c.lineWidth = m * 0.0012;
        for (var k = 0; k < 18; k++) {
          var yy = y + ph * R(), amp = ph * 0.04 * R(), f = 2 + R() * 4, ph0 = R() * 6;
          c.strokeStyle = R() < 0.6 ? 'rgba(40,22,10,0.16)' : 'rgba(255,220,180,0.07)';
          c.beginPath();
          for (var x = 0; x <= W; x += W / 60) { var v = yy + Math.sin(x / W * f * Math.PI + ph0) * amp; if (x === 0) c.moveTo(x, v); else c.lineTo(x, v); }
          c.stroke();
        }
        if (R() < 0.6) {
          var kx = R() * W, ky = y + ph * (0.3 + R() * 0.4);
          for (var r = 1; r <= 4; r++) { c.strokeStyle = 'rgba(40,22,10,' + (0.25 - r * 0.04) + ')'; c.beginPath(); c.ellipse(kx, ky, ph * 0.08 * r, ph * 0.03 * r, 0, 0, Math.PI * 2); c.stroke(); }
        }
        c.fillStyle = 'rgba(25,14,6,0.55)'; c.fillRect(0, y, W, m * 0.003);
      }
      vignette(c, W, H, 'rgba(15,8,3,0.45)', 0.3);
    }
  };

  function drawCover(c, im, W, H) {
    var s = Math.max(W / im.naturalWidth, H / im.naturalHeight), w = im.naturalWidth * s, h = im.naturalHeight * s;
    c.drawImage(im, (W - w) / 2, (H - h) / 2, w, h);
  }
  function background(c, spec, W, H) {
    if (spec.bg_kind === 'image' && spec.bg_url) return loadImage(spec.bg_url).then(function (im) { drawCover(c, im, W, H); return im; });
    (DRAW[spec.bg] || DRAW.paper)(c, W, H, Math.min(W, H), rng(7 + (spec.bg || '').length * 131));
    return Promise.resolve(null);
  }

  // ------------------------------------------------------------------ colours
  function lum(hex) {
    var n = parseInt(hex.slice(1), 16), r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
  }
  function boxLum(c, x, y, w, h) {
    try {
      var k = c.getTransform ? c.getTransform().a : 1; x *= k; y *= k; w *= k; h *= k; // getImageData works in canvas pixels
      var d = c.getImageData(Math.round(x), Math.round(y), Math.max(1, Math.round(w)), Math.max(1, Math.round(h))).data, t = 0, n = 0, step = Math.max(4, Math.floor(d.length / 4 / 4000)) * 4;
      for (var i = 0; i < d.length; i += step) { t += (0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2]) / 255; n++; }
      return n ? t / n : 0.8;
    } catch (e) { return 0.8; }
  }
  function inks(spec, c, box) {
    var p = BYKEY[spec.bg] || PRESETS[0], ink, accent;
    if (spec.panel === 'light') { ink = '#231e1a'; accent = spec.bg_kind === 'preset' && lum(p.accent) < 0.6 ? p.accent : '#8a4b2a'; }
    else if (spec.panel === 'dark') { ink = '#faf6ee'; accent = spec.bg_kind === 'preset' && lum(p.accent) > 0.45 ? p.accent : '#f0c987'; }
    else if (spec.bg_kind === 'preset') { ink = p.ink; accent = p.accent; }
    else { var light = boxLum(c, box.x, box.y, box.w, box.h) > 0.55; ink = light ? '#1f1a17' : '#faf6ee'; accent = light ? '#8a4b2a' : '#f0c987'; }
    return { ink: spec.color || ink, accent: spec.accent || accent };
  }

  // ------------------------------------------------------------------ text layout
  function setFont(c, style, weight, size, family) { c.font = (style || 'normal') + ' ' + (weight || '400') + ' ' + size.toFixed(2) + 'px ' + family; }
  function spacing(c, px) { if ('letterSpacing' in c) c.letterSpacing = (px || 0).toFixed(2) + 'px'; }
  function wrap(c, text, maxW) {
    var words = String(text || '').split(/\s+/).filter(Boolean), lines = [], cur = '';
    words.forEach(function (w) {
      var t = cur ? cur + ' ' + w : w;
      if (c.measureText(t).width <= maxW || !cur) cur = t; else { lines.push(cur); cur = w; }
    });
    if (cur) lines.push(cur);
    return lines;
  }
  function tagText(spec, it) { return spec.show_tags && it.tags && it.tags.length ? it.tags.join(' · ') : ''; }

  // Each piece knows its height for a width, and draws itself at (x, y, w).
  function sectionHead(c, spec, F, s, w, sec) {
    var size = s * 1.32, desc = [];
    setFont(c, F.script ? 'normal' : 'normal', F.script ? '400' : '700', F.script ? size * 1.3 : size, F.head); spacing(c, F.secCase ? s * 0.18 : 0);
    var title = F.secCase ? String(sec.title || '').toUpperCase() : String(sec.title || ''), tl = wrap(c, title, w); spacing(c, 0);
    if (spec.show_desc && sec.description) { setFont(c, 'italic', '400', s * 0.8, F.body); desc = wrap(c, sec.description, w); }
    var lh = (F.script ? size * 1.3 : size) * 1.25, h = tl.length * lh + s * 0.35 + desc.length * s * 1.1 + s * 0.45;
    return { h: h, before: s * 1.05, keep: true, draw: function (x, y, w2, ink) {
      var cx = spec.align === 'center' ? x + w2 / 2 : x;
      c.textAlign = spec.align === 'center' ? 'center' : 'left'; c.textBaseline = 'alphabetic'; c.fillStyle = ink.accent;
      setFont(c, 'normal', F.script ? '400' : '700', F.script ? size * 1.3 : size, F.head); spacing(c, F.secCase ? s * 0.18 : 0);
      tl.forEach(function (l, i) { c.fillText(l, cx, y + lh * (i + 0.85)); }); spacing(c, 0);
      var yy = y + tl.length * lh + s * 0.15;
      c.strokeStyle = ink.accent; c.globalAlpha = 0.6; c.lineWidth = Math.max(1, s * 0.06); c.beginPath();
      if (spec.align === 'center') { c.moveTo(cx - s * 1.6, yy); c.lineTo(cx + s * 1.6, yy); } else { c.moveTo(x, yy); c.lineTo(x + s * 2.6, yy); }
      c.stroke(); c.globalAlpha = 1;
      if (desc.length) { c.fillStyle = ink.ink; setFont(c, 'italic', '400', s * 0.8, F.body); desc.forEach(function (l, i) { c.fillText(l, cx, yy + s * 0.2 + s * 1.1 * (i + 0.8)); }); }
    } };
  }
  function dish(c, spec, F, s, w, it) {
    var price = spec.show_prices && it.price ? String(it.price) : '', tags = tagText(spec, it), center = spec.align === 'center';
    setFont(c, 'normal', '700', s, F.body); var pw = price ? c.measureText(price).width : 0;
    var nameW = center ? w : Math.max(w * 0.4, w - pw - s * 1.2), names = wrap(c, it.name, nameW), priceLine = false;
    if (center && price) {
      var last = names[names.length - 1] + '   ' + price;
      if (c.measureText(last).width <= w) names[names.length - 1] = last; else priceLine = true;
    }
    var desc = [];
    if (spec.show_desc && it.description) { setFont(c, 'italic', '400', s * 0.8, F.body); desc = wrap(c, it.description, w * (center ? 0.92 : 0.95)); }
    var lh = s * 1.28, dl = s * 1.06, th = tags ? s * 0.95 : 0;
    var h = names.length * lh + (priceLine ? lh : 0) + desc.length * dl + th + s * 0.55;
    return { h: h, before: 0, draw: function (x, y, w2, ink) {
      var cx = center ? x + w2 / 2 : x;
      c.textBaseline = 'alphabetic'; c.fillStyle = ink.ink; setFont(c, 'normal', '700', s, F.body);
      names.forEach(function (l, i) {
        var by = y + lh * (i + 0.8);
        if (center) {
          c.textAlign = 'center';
          if (price && !priceLine && i === names.length - 1) {
            var tw = c.measureText(l).width, base = l.slice(0, l.length - price.length), bw = c.measureText(base).width;
            c.textAlign = 'left'; c.fillText(base, cx - tw / 2, by); c.fillStyle = ink.accent; c.fillText(price, cx - tw / 2 + bw, by); c.fillStyle = ink.ink;
          } else c.fillText(l, cx, by);
        } else {
          c.textAlign = 'left'; c.fillText(l, x, by);
          if (price && i === 0) {
            var nw = c.measureText(l).width; c.textAlign = 'right'; c.fillStyle = ink.accent; c.fillText(price, x + w2, by);
            var dot = s * 0.42, from = x + nw + s * 0.5, to = x + w2 - pw - s * 0.5; c.globalAlpha = 0.45;
            for (var d = from; d < to; d += dot) c.fillRect(d, by - s * 0.08, Math.max(1, s * 0.07), Math.max(1, s * 0.07));
            c.globalAlpha = 1; c.fillStyle = ink.ink;
          }
        }
      });
      var yy = y + names.length * lh;
      if (priceLine) { c.textAlign = 'center'; c.fillStyle = ink.accent; c.fillText(price, cx, yy + lh * 0.8); c.fillStyle = ink.ink; yy += lh; }
      if (tags) { c.textAlign = center ? 'center' : 'left'; c.fillStyle = ink.accent; setFont(c, 'normal', '700', s * 0.62, F.body); spacing(c, s * 0.08); c.fillText(tags, cx, yy + s * 0.68); spacing(c, 0); yy += th; }
      if (desc.length) { c.textAlign = center ? 'center' : 'left'; c.fillStyle = ink.ink; c.globalAlpha = 0.86; setFont(c, 'italic', '400', s * 0.8, F.body); desc.forEach(function (l, i) { c.fillText(l, cx, yy + dl * (i + 0.78)); }); c.globalAlpha = 1; }
    } };
  }
  function header(c, spec, F, s, w) {
    var ts = s * (F.script ? 3.1 : 2.3), tl = [], sub = [];
    if (spec.title) {
      setFont(c, F.italicTitle ? 'italic' : 'normal', F.titleW, ts, F.head); spacing(c, F.script ? 0 : s * 0.08);
      var tw = c.measureText(spec.title).width; if (tw > w) { ts *= w / tw; setFont(c, F.italicTitle ? 'italic' : 'normal', F.titleW, ts, F.head); }
      tl = wrap(c, spec.title, w); spacing(c, 0);
    }
    if (spec.subtitle) { setFont(c, 'italic', '400', s * 0.95, F.body); sub = wrap(c, spec.subtitle, w); }
    if (!tl.length && !sub.length) return { h: 0, draw: function () {} };
    var tlh = ts * 1.12, h = tl.length * tlh + sub.length * s * 1.25 + s * 1.9;
    return { h: h, draw: function (x, y, w2, ink) {
      var cx = spec.align === 'center' ? x + w2 / 2 : x; c.textAlign = spec.align === 'center' ? 'center' : 'left'; c.textBaseline = 'alphabetic';
      c.fillStyle = ink.ink; setFont(c, F.italicTitle ? 'italic' : 'normal', F.titleW, ts, F.head); spacing(c, F.script ? 0 : s * 0.08);
      tl.forEach(function (l, i) { c.fillText(l, cx, y + tlh * (i + 0.82)); }); spacing(c, 0);
      var yy = y + tl.length * tlh;
      if (sub.length) { c.fillStyle = ink.accent; setFont(c, 'italic', '400', s * 0.95, F.body); sub.forEach(function (l, i) { c.fillText(l, cx, yy + s * 1.25 * (i + 0.85)); }); yy += sub.length * s * 1.25; }
      var my = yy + s * 0.85, ax = spec.align === 'center' ? cx : x + s * 2.4;
      c.strokeStyle = ink.accent; c.lineWidth = Math.max(1, s * 0.06); c.beginPath(); c.moveTo(ax - s * 2.4, my); c.lineTo(ax - s * 0.5, my); c.moveTo(ax + s * 0.5, my); c.lineTo(ax + s * 2.4, my); c.stroke();
      diamond(c, ax, my, s * 0.22, ink.accent);
    } };
  }
  function footer(c, spec, F, s, w) {
    if (!spec.footer) return { h: 0, draw: function () {} };
    setFont(c, 'normal', '400', s * 0.72, F.body); var l = wrap(c, spec.footer, w);
    return { h: l.length * s * 1.05 + s * 0.9, draw: function (x, y, w2, ink) {
      c.textAlign = 'center'; c.fillStyle = ink.ink; c.globalAlpha = 0.8; setFont(c, 'normal', '400', s * 0.72, F.body);
      l.forEach(function (t, i) { c.fillText(t, x + w2 / 2, y + s * 0.9 + s * 1.05 * (i + 0.8)); }); c.globalAlpha = 1;
    } };
  }
  // Flow the pieces into n columns of height colH. Returns the columns, or null if they don't fit.
  function flow(pieces, n, colH) {
    var cols = [[]], used = [0];
    for (var i = 0; i < pieces.length; i++) {
      var p = pieces[i], col = cols.length - 1, need = (used[col] ? p.before : 0) + p.h;
      if (p.keep && pieces[i + 1] && !pieces[i + 1].keep) need += pieces[i + 1].h;
      if (used[col] + need > colH + 0.01 && used[col] > 0) { cols.push([]); used.push(0); col++; }
      if (col >= n) return null;
      var add = (used[col] ? p.before : 0) + p.h;
      if (used[col] + add > colH + 0.01) return null;
      cols[col].push({ p: p, y: used[col] + (used[col] ? p.before : 0) }); used[col] += add;
    }
    return { cols: cols, used: used };
  }
  function layout(c, spec, F, s, n, area) {
    var hd = header(c, spec, F, s, area.w), ft = footer(c, spec, F, s, area.w), gap = s * 1.7;
    var cw = (area.w - gap * (n - 1)) / n;
    if (n > 1 && cw < s * 10.5) return null;
    var pieces = [];
    (spec.sections || []).forEach(function (sec) {
      pieces.push(sectionHead(c, spec, F, s, cw, sec));
      (sec.items || []).forEach(function (it) { pieces.push(dish(c, spec, F, s, cw, it)); });
    });
    var avail = area.h - hd.h - ft.h;
    if (avail <= 0) return null;
    var total = pieces.reduce(function (t, p) { return t + p.h + p.before; }, 0), lo = n > 1 ? total / n * 0.9 : avail, hi = avail, best = flow(pieces, n, avail);
    if (!best) return null;
    if (n > 1) { // balance the columns: the shortest height they still fit in
      for (var k = 0; k < 12; k++) { var mid = (lo + hi) / 2, f = flow(pieces, n, mid); if (f) { best = f; hi = mid; } else lo = mid; }
    }
    return { hd: hd, ft: ft, cols: best.cols, used: best.used, cw: cw, gap: gap, avail: avail, n: n, s: s };
  }
  function bestFit(c, spec, F, area, W, H) {
    var counts = spec.columns === 'auto' ? [1, 2, 3] : [parseInt(spec.columns, 10) || 1], m = Math.min(W, H), best = null;
    counts.forEach(function (n) {
      var lo = m * 0.0045, hi = Math.min(area.w / (n === 1 ? 11 : 7 * n), m * 0.06), got = null;
      if (layout(c, spec, F, lo, n, area)) {
        for (var i = 0; i < 16; i++) { var mid = (lo + hi) / 2, L = layout(c, spec, F, mid, n, area); if (L) { got = mid; lo = mid; } else hi = mid; }
        if (got === null) got = lo;
        var score = got * (n === 1 ? 1 : n === 2 ? 0.93 : 0.86);
        if (!best || score > best.score) best = { n: n, s: got, score: score };
      }
    });
    return best;
  }

  // ------------------------------------------------------------------ the picture
  function boxOf(spec, W, H) {
    var b = spec.box, p = BYKEY[spec.bg] || PRESETS[0];
    var d = b ? [b.t, b.r, b.b, b.l] : spec.bg_kind === 'image' ? [12, 12, 12, 12] : p.box;
    return { x: W * d[3] / 100, y: H * d[0] / 100, w: W * (1 - (d[1] + d[3]) / 100), h: H * (1 - (d[0] + d[2]) / 100) };
  }
  function draw(c, spec, W, H, guide) {
    return background(c, spec, W, H).then(function () {
      var box = boxOf(spec, W, H), F = FONTS[spec.font] || FONTS.classic, m = Math.min(W, H), pad = 0;
      if (spec.panel === 'light' || spec.panel === 'dark') {
        c.fillStyle = spec.panel === 'light' ? 'rgba(255,252,246,0.88)' : 'rgba(18,16,14,0.72)';
        var r = m * 0.012; c.beginPath();
        if (c.roundRect) c.roundRect(box.x, box.y, box.w, box.h, r); else c.rect(box.x, box.y, box.w, box.h);
        c.fill(); pad = m * 0.03;
      }
      var ink = inks(spec, c, box), area = { x: box.x + pad, y: box.y + pad, w: box.w - 2 * pad, h: box.h - 2 * pad };
      var fit = bestFit(c, spec, F, area, W, H), fits = !!fit, L;
      if (fit) L = layout(c, spec, F, fit.s * Math.min(1, parseFloat(spec.fill) || 1), fit.n, area) || layout(c, spec, F, fit.s, fit.n, area);
      if (!L) { // too much text for this page: draw it small and say so
        var n = spec.columns === 'auto' ? (W > H ? 3 : 2) : parseInt(spec.columns, 10) || 1;
        L = layout(c, spec, F, m * 0.0045, n, { x: area.x, y: area.y, w: area.w, h: 1e7 }) || layout(c, spec, F, m * 0.0045, 1, { x: area.x, y: area.y, w: area.w, h: 1e7 });
        fits = false;
      }
      if (ink.ink && lum(ink.ink) > 0.6 && spec.panel !== 'dark') { c.shadowColor = 'rgba(0,0,0,0.45)'; c.shadowBlur = L.s * 0.25; c.shadowOffsetY = L.s * 0.04; }
      var usedH = Math.max.apply(null, L.used), space = fits ? Math.max(0, L.avail - usedH) : 0, top;
      L.hd.draw(area.x, area.y + (fits ? space * 0.25 : 0), area.w, ink);
      top = area.y + L.hd.h + space * (fits ? 0.5 : 0);
      var colsW = L.cw * L.cols.length + L.gap * (L.cols.length - 1), x0 = area.x + (area.w - colsW) / 2;
      if (L.cols.length > 1 && spec.align === 'center') {
        c.save(); c.shadowColor = 'transparent'; c.strokeStyle = ink.accent; c.globalAlpha = 0.25; c.lineWidth = Math.max(1, L.s * 0.05);
        for (var k = 1; k < L.cols.length; k++) { var lx = x0 + k * (L.cw + L.gap) - L.gap / 2; c.beginPath(); c.moveTo(lx, top + L.s); c.lineTo(lx, top + usedH - L.s); c.stroke(); }
        c.restore();
      }
      L.cols.forEach(function (col, i) { col.forEach(function (e) { e.p.draw(x0 + i * (L.cw + L.gap), top + e.y, L.cw, ink); }); });
      L.ft.draw(area.x, area.y + area.h - L.ft.h - (fits ? space * 0.25 : 0), area.w, ink);
      c.shadowColor = 'transparent'; c.shadowBlur = 0; c.shadowOffsetY = 0;
      if (guide) { c.save(); c.setLineDash([m * 0.012, m * 0.008]); c.strokeStyle = 'rgba(214,40,90,0.9)'; c.lineWidth = Math.max(1.5, m * 0.0025); c.strokeRect(box.x, box.y, box.w, box.h); c.restore(); }
      return { fits: fits, size: L.s, columns: L.cols.length };
    });
  }

  var PPMenu = {
    FORMATS: FORMATS, PRESETS: PRESETS, FONTS: FONTS, fullSize: fullSize,
    presetBox: function (key) { var p = BYKEY[key] || PRESETS[0]; return { t: p.box[0], r: p.box[1], b: p.box[2], l: p.box[3] }; },
    render: function (canvas, spec, opt) {
      opt = opt || {};
      var full = fullSize(spec.format), scale = (opt.width || full.w) / full.w;
      canvas.width = Math.round(full.w * scale); canvas.height = Math.round(full.h * scale);
      var c = canvas.getContext('2d'); c.setTransform(scale, 0, 0, scale, 0, 0);
      return draw(c, spec, full.w, full.h, !!opt.guide);
    },
    grid: function (el, o, onPick, onDelete) {
      var full = fullSize(o.format), tw = 112, th = Math.round(tw * full.h / full.w);
      if (th > 150) { th = 150; tw = Math.round(th * full.w / full.h); }
      el.innerHTML = '';
      function card(kind, key, name, note, paint) {
        var b = document.createElement('button'); b.type = 'button'; b.className = 'pp-mc-bg' + (o.kind === kind && o.key === key ? ' on' : '');
        b.setAttribute('aria-pressed', o.kind === kind && o.key === key ? 'true' : 'false');
        b.setAttribute('aria-label', name + (note ? ': ' + note : ''));
        var frame = document.createElement('span'); frame.className = 'pp-mc-thumb'; frame.style.width = tw + 'px'; frame.style.height = th + 'px';
        paint(frame); b.appendChild(frame);
        var t = document.createElement('span'); t.className = 'pp-mc-bgname'; t.textContent = name; b.appendChild(t);
        if (note) { var nt = document.createElement('span'); nt.className = 'pp-mc-bgnote'; nt.textContent = note; b.appendChild(nt); }
        b.onclick = function () { onPick(kind, key); };
        var wrapEl = document.createElement('div'); wrapEl.className = 'pp-mc-bgwrap'; wrapEl.appendChild(b);
        el.appendChild(wrapEl);
        return wrapEl;
      }
      (o.uploads || []).forEach(function (u) {
        var w = card('image', u.id, u.name, 'Your picture', function (f) { var im = document.createElement('img'); im.alt = ''; im.src = u.url; f.appendChild(im); });
        var del = document.createElement('button'); del.type = 'button'; del.className = 'pp-mc-del'; del.setAttribute('aria-label', 'Delete ' + u.name); del.innerHTML = '&times;';
        del.onclick = function (e) { e.stopPropagation(); onDelete(u.id); }; w.appendChild(del);
      });
      PRESETS.forEach(function (p) {
        card('preset', p.key, p.name, p.mood, function (f) {
          var cv = document.createElement('canvas'), r = Math.min(2, window.devicePixelRatio || 1); cv.width = tw * r; cv.height = th * r;
          var c = cv.getContext('2d'), sc = cv.width / full.w; c.setTransform(sc, 0, 0, sc, 0, 0);
          DRAW[p.key](c, full.w, full.h, Math.min(full.w, full.h), rng(7 + p.key.length * 131)); f.appendChild(cv);
        });
      });
    },
    file: function (spec, kind, name) {
      var full = fullSize(spec.format), cv = document.createElement('canvas');
      cv.width = full.w; cv.height = full.h;
      return draw(cv.getContext('2d'), spec, full.w, full.h, false).then(function () { return toFile(cv, spec, kind, name); });
    },
    emptyFile: function (spec, name) {
      var full = fullSize(spec.format), cv = document.createElement('canvas'); cv.width = full.w; cv.height = full.h;
      return background(cv.getContext('2d'), spec, full.w, full.h).then(function () { return toFile(cv, spec, 'png', name); });
    },
    download: function (file) {
      var a = document.createElement('a'), u = URL.createObjectURL(file); a.href = u; a.download = file.name; document.body.appendChild(a); a.click();
      setTimeout(function () { URL.revokeObjectURL(u); a.remove(); }, 4000);
    },
    print: function (spec) {
      return PPMenu.file(spec, 'png', 'menu.png').then(function (f) {
        var f0 = fmt(spec.format), node = document.getElementById('pp-mc-print');
        if (!node) { node = document.createElement('div'); node.id = 'pp-mc-print'; document.body.appendChild(node); }
        var st = document.getElementById('pp-mc-page'); if (!st) { st = document.createElement('style'); st.id = 'pp-mc-page'; document.head.appendChild(st); }
        st.textContent = '@page { size: ' + (f0.unit === 'mm' ? f0.w + 'mm ' + f0.h + 'mm' : (f0.w > f0.h ? 'landscape' : 'portrait')) + '; margin: 0; }';
        var u = URL.createObjectURL(f);
        return new Promise(function (ok) {
          var im = new Image(); im.alt = ''; im.onload = function () {
            document.documentElement.classList.add('pp-print-menu'); window.print();
            document.documentElement.classList.remove('pp-print-menu'); node.innerHTML = ''; st.textContent = ''; URL.revokeObjectURL(u); ok(true);
          }; im.src = u; node.innerHTML = ''; node.appendChild(im);
        });
      });
    }
  };

  function blobOf(cv, type, q) { return new Promise(function (ok) { cv.toBlob(function (b) { ok(b); }, type, q); }); }
  function toFile(cv, spec, kind, name) {
    if (kind === 'png') return blobOf(cv, 'image/png').then(function (b) { return new File([b], name, { type: 'image/png' }); });
    return blobOf(cv, 'image/jpeg', 0.92).then(function (b) { return b.arrayBuffer(); }).then(function (buf) {
      if (kind === 'jpg') return new File([buf], name, { type: 'image/jpeg' });
      return new File([pdf(new Uint8Array(buf), cv.width, cv.height, pagePt(spec.format))], name, { type: 'application/pdf' });
    });
  }
  // A one-page PDF holding the JPEG at the page's real size (no library needed).
  function pdf(jpg, iw, ih, page) {
    var enc = new TextEncoder(), parts = [], len = 0, offs = [];
    function add(x) { var b = typeof x === 'string' ? enc.encode(x) : x; parts.push(b); len += b.length; }
    function obj(n, body) { offs[n] = len; add(n + ' 0 obj\n' + body + '\nendobj\n'); }
    var W = page.w.toFixed(2), H = page.h.toFixed(2), content = 'q ' + W + ' 0 0 ' + H + ' 0 0 cm /Im0 Do Q';
    add('%PDF-1.4\n%\xE2\xE3\xCF\xD3\n');
    obj(1, '<< /Type /Catalog /Pages 2 0 R >>');
    obj(2, '<< /Type /Pages /Kids [3 0 R] /Count 1 >>');
    obj(3, '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ' + W + ' ' + H + '] /Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>');
    offs[4] = len;
    add('4 0 obj\n<< /Type /XObject /Subtype /Image /Width ' + iw + ' /Height ' + ih + ' /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ' + jpg.length + ' >>\nstream\n');
    add(jpg); add('\nendstream\nendobj\n');
    obj(5, '<< /Length ' + content.length + ' >>\nstream\n' + content + '\nendstream');
    var x = len, xref = 'xref\n0 6\n0000000000 65535 f \n';
    for (var i = 1; i <= 5; i++) xref += String(offs[i]).padStart(10, '0') + ' 00000 n \n';
    add(xref + 'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n' + x + '\n%%EOF\n');
    var out = new Uint8Array(len), o = 0; parts.forEach(function (p) { out.set(p, o); o += p.length; });
    return out;
  }
  window.PPMenu = PPMenu;
})();
