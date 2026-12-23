// node tools/i18n/check_values.cjs   every text with sample values put in: no value may get lost in any language, and it stays quick
const fs = require('fs'), path = require('path'), { execFileSync } = require('child_process');
if (!process.argv[2]) { let bad = 0; for (const l of ['fr', 'lv', 'ru']) { try { process.stdout.write(execFileSync(process.execPath, [__filename, l])); } catch (e) { bad = 1; process.stdout.write(e.stdout || String(e)); } } process.exit(bad); }
const lang = process.argv[2]; process.argv.length = 2; process.argv.push(lang); require('./try.cjs');
setTimeout(() => {
  const d = JSON.parse(fs.readFileSync(path.join(__dirname, lang + '.json'), 'utf8')); let lost = 0, n = 0; const t0 = Date.now();
  for (const k of Object.keys(d)) { if (!/\{\d\}/.test(k)) continue; n++;
    const plural = new Set((k.match(/[a-z]\{\d\}/g) || []).map((x) => x.slice(1)));
    const vals = [], s = k.replace(/\{(\d)\}/g, (m, i) => { if (plural.has(m) && d[k].indexOf('{' + i) < 0) return 's'; const v = String(37 + 111 * +i); vals.push(v); return v; });
    const out = PPL.t(s), gone = vals.filter((v) => out.indexOf(v) < 0);
    if (gone.length) { lost++; console.log('LOST', lang, s, ' => ', out); } }
  console.log(lang + ': ' + n + ' texts with values, ' + lost + ' lose one, ' + (Date.now() - t0) + ' ms'); process.exit(lost ? 1 : 0);
}, 80);
