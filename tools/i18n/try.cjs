// node tools/i18n/try.cjs ru "3 guests · T4" ...   what the staff screens show for a text (no browser needed)
const fs = require('fs'), path = require('path'), lang = process.argv[2], root = path.join(__dirname, '../../theme/assets/');
const el = { classList: { contains: () => false }, closest: () => true, nodeType: 0 };
globalThis.window = globalThis; globalThis.localStorage = { getItem: () => JSON.stringify(lang), setItem() {} };
globalThis.location = { search: '' }; globalThis.document = { documentElement: el, body: el, addEventListener() {} };
globalThis.MutationObserver = class { observe() {} }; el.querySelectorAll = () => [];
window.PP_LANG_FILES = { [lang]: 'x' };
globalThis.fetch = async () => ({ ok: true, json: async () => JSON.parse(fs.readFileSync(root + 'lang-' + lang + '.json', 'utf8')) });
require(root + 'pp-lang.js');
setTimeout(() => { for (const s of process.argv.slice(3)) console.log(s, ' => ', PPL.t(s)); }, 50);
