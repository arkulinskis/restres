"""tools/i18n/<lang>.json (the translations, edited by hand) -> theme/assets/lang-<lang>.json (what browsers load).

    python -I tools/i18n/extract.py     first: which English texts are new or gone
    python -I tools/i18n/build.py       check placeholders and plural forms, then write the files; then `python tools/assets.py`
"""
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
FORMS = {"fr": 2, "lv": 2, "ru": 3}
bad = 0
for lang, forms in FORMS.items():
    d = json.loads((HERE / (lang + ".json")).read_text(encoding="utf-8"))
    for en, t in d.items():
        plural_s = set(re.findall(r"(?<=[a-z])\{(\d)\}", en))  # "guest{1}": {1} is only the English plural s
        want, have = set(re.findall(r"\{(\d)\}", en)), set(re.findall(r"\{(\d)[}|]", t))
        if not t.strip() or want - have - plural_s or have - want or any(len(f.split("|")) != forms for f in re.findall(r"\{\d\|([^}]*)\}", t)):
            bad += 1
            print(lang, "WRONG:", repr(en), "->", repr(t))
    out = HERE.parents[1] / "theme" / "assets" / ("lang-%s.json" % lang)
    out.write_bytes(json.dumps(d, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    print(lang, len(d), "texts,", out.stat().st_size // 1024, "KB")
sys.exit(1 if bad else 0)
