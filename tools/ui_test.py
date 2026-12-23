"""Run the app for real in the open-source Anvil App Server (Docker) and drive it with headless Chrome.

    python -I tools/ui_test.py                 the user journey (tools/ui/flow.js), the phone-width check (phone.js), admin (admin.js),
                                               accessibility (a11y.js: axe-core WCAG 2.2 AA on every page + keyboard checks)
    python -I tools/ui_test.py --shots DIR     also screenshots of every page (desktop + phone, light + dark) into DIR
    python -I tools/ui_test.py --stop          stop the local server afterwards

The server runs this folder's app files (no build step): container "<key>-dev" on http://localhost:<PORT>, data in the
Docker volume "<key>-data" (accounts made by tests stay there; `docker volume rm <key>-data` to start clean).
The app files are COPIED into the Docker volume "<key>-app" on every run (a Windows folder mounted into Docker made
each request take 15-60 s when Docker's file sharing was busy). Client edits apply on the next run; server-code edits
need the container restarted (--restart). --only flow.js|phone.js|admin.js|a11y.js|design.js runs one script
(design.js = the rendered design check from APP_MAKER/design, at desktop and phone width).
--attach = don't copy the app or start the server: use the one already running. That makes it safe to run several parts at the
same time (a second copy would reload the app under the first): start once with --start, then e.g.
    ui_test.py --attach --only flow.js  &  ui_test.py --attach --only a11y.js  &  ui_test.py --attach --only design.js:390  & ...
--only design.js:390 = one script at one width; --shots DIR --set light_phone = one of light, dark, light_phone, dark_phone.
flow.js reloads the demo restaurant, so it needs a server of its own when others run beside it: UI_TEST_SLOT=2 in the
environment = a second server (own container, port and data volume). `--all` does all of this in one go.
Needs Docker Desktop running and Chrome installed.
"""
import json
import os
import pathlib
import io
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
KEY = "restres"
SLOT = os.environ.get("UI_TEST_SLOT", "")  # "2" = a second server beside the first (own container, port, data)
NAME, IMAGE = KEY + "-dev" + SLOT, "anvilworks/anvil-app-server:1.18.0"
PORT = 3100 + sum(map(ord, KEY)) % 800 + (1000 * int(SLOT) if SLOT else 0)  # one port per app, so several apps can run side by side
URL = "http://localhost:%d" % PORT
AXE = pathlib.Path("C:/Users/arkvi/Documents/CLAUDE/APP_MAKER/vendor/axe-core/axe.min.js")  # a11y.js's checker


def sh(*args, check=True):
    return subprocess.run(list(args), capture_output=True, text=True, encoding="utf-8", errors="replace", check=check)


def running():
    r = sh("docker", "ps", "--filter", "name=^/%s$" % NAME, "--format", "{{.Status}}", check=False)
    return r.stdout.strip().startswith("Up")


APP_PARTS = ("anvil.yaml", ".anvil_editor.yaml", "__init__.py", "client_code", "server_code", "theme")


def copy_app():
    """Copy the files the App Server needs into the container's /apps/MainApp (the "<key>-app" volume)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for part in APP_PARTS:
            if (ROOT / part).exists():
                tar.add(str(ROOT / part), arcname=part, filter=lambda t: None if "__pycache__" in t.name else t)
    subprocess.run(["docker", "cp", "-", NAME + ":/apps/MainApp/"], input=buf.getvalue(), capture_output=True, check=True)


def start(restart=False):
    if restart:
        sh("docker", "rm", "-f", NAME, check=False)
    if not running():
        sh("docker", "rm", "-f", NAME, check=False)
        sh("docker", "volume", "rm", KEY + "-app" + SLOT, check=False)  # fresh copy: no files left over from old versions
        # A rehearsal can use its own database and extra app secrets (tools/rehearsal.py): env UI_TEST_DATA=<name> and
        # UI_TEST_SECRETS="name=value;name=value". Without them: the normal local test database.

        data = KEY + "-data" + SLOT + ("-" + os.environ["UI_TEST_DATA"] if os.environ.get("UI_TEST_DATA") else "")
        extra = [x for s in (os.environ.get("UI_TEST_SECRETS") or "").split(";") if "=" in s for x in ("--secret", s.strip())]
        sh("docker", "create", "--name", NAME, "-p", "%d:%d" % (PORT, PORT), "-v", KEY + "-app" + SLOT + ":/apps/MainApp",
           "-v", data + ":/anvil-data", IMAGE, "--app", "MainApp", "--origin", URL,
           "--auto-migrate", "--secret", "admin_emails=admin@example.com", *extra)  # new tables/columns apply to the local database (--ignore-invalid-schema would block that)
        copy_app()
        sh("docker", "start", NAME)
        print("starting the App Server ...")
    else:
        copy_app()  # client edits since the last run
    for _ in range(300):
        logs = sh("docker", "logs", NAME, check=False)
        if "Downlink client connected" in logs.stdout + logs.stderr:
            try:
                urllib.request.urlopen(URL, timeout=5).read(100)
                return
            except Exception:
                pass
        time.sleep(2)
    sys.exit("The App Server didn't start. `docker logs %s` says why." % NAME)


def drive(script, window, out, shots=(), seed=False, lang=""):
    """Run a page script and/or take screenshots. shots = [(name, hash or JS expression, js to run first)]."""
    steps = [{"waitFor": "window.UI_READY === true", "timeout": 90000}]
    if script:
        code = (ROOT / "tools" / "ui" / script).read_text(encoding="utf-8")
        seed_js = (ROOT / "tools" / "ui" / "seed.js").read_text(encoding="utf-8").strip().rstrip(";")
        code = code.replace("(async () => { /*SEED*/ })()", seed_js)  # flow/phone sign in the same way seed.js does
        if "/*AXE*/" in code:
            code = code.replace("/*AXE*/", "window.__AXE_SRC = %s;" % json.dumps(AXE.read_text(encoding="utf-8")), 1)
        steps.append({"eval": code})
    if seed:
        steps.append({"eval": (ROOT / "tools" / "ui" / "seed.js").read_text(encoding="utf-8")})
    for name, where, js in shots:
        target = where if not where.startswith("#") else json.dumps(where)
        steps += [{"eval": "%s; window.__to = %s; if (location.hash !== window.__to) window.UI_READY = false; location.hash = window.__to; 1"
                           % (js or "0", target)},
                  {"waitFor": "window.UI_READY === true && location.hash === window.__to", "timeout": 30000},
                  {"wait": 1200}, {"shot": name, "full": True}]
    f = pathlib.Path(out) / ("steps-%s.json" % (script or "shots").replace(".js", ""))
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(steps), encoding="utf-8")
    env = dict(__import__("os").environ, WINDOW="1280,1000")
    if window != "1280,1000":
        env["MOBILE"] = window
    r = subprocess.run(["node", str(ROOT / "tools" / "live" / "drive.mjs"), URL + "/" + ("?lang=" + lang if lang else "") + "#landing", str(f), str(out)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=900)
    return r.stdout + r.stderr


def result(text):
    """The {ok, log} the page script returned (drive.mjs prints it after [eval])."""
    for line in text.splitlines():
        if line.startswith("[eval] {"):
            return json.loads(line[len("[eval] "):])
    return None


def run_all():
    """Every script at once, on three servers: flow.js has its own (it reloads the demo restaurant), the others share two.
    Each server is warmed up first: six browsers on a cold server made pages time out that pass on their own.
    admin.js needs a second account in the database, which only the first server's (older) data has.
    Same scripts and checks as the plain run, in about the time of the longest one."""
    me = [sys.executable, "-I", str(pathlib.Path(__file__).resolve())]
    envs = [dict(os.environ, UI_TEST_SLOT=n) for n in ("", "2", "3")]
    starts = [subprocess.Popen(me + ["--restart", "--start", "--warm"], env=e) for e in envs]
    if any(p.wait() for p in starts):
        sys.exit("a server didn't start")
    jobs = [("flow.js", envs[1]), ("a11y.js", envs[2]), ("design.js:1280", envs[2]),
            ("phone.js", envs[0]), ("admin.js", envs[0]), ("design.js:390", envs[0]),
            ("lang.js:fr", envs[1]), ("lang.js:lv", envs[2]), ("lang.js:ru", envs[0])]
    procs = [(s, subprocess.Popen(me + ["--attach", "--only", s], env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  encoding="utf-8", errors="replace")) for s, e in jobs]
    bad, t0 = [], time.time()
    for s, p in procs:
        out = p.communicate()[0]
        print(out + "(%s: done by %d s)" % (s, time.time() - t0))
        if p.returncode:
            bad.append(s)
    print("UI TESTS FAILED: " + ", ".join(bad) if bad else "ALL UI TESTS PASSED (all parts)")
    sys.exit(1 if bad else 0)


def main():
    args = sys.argv[1:]
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--all" in args:
        return run_all()
    if "--stop" in args and len(args) == 1:
        sh("docker", "rm", "-f", NAME, check=False)
        return
    if "--attach" not in args:
        start(restart="--restart" in args)
    if "--warm" in args:
        drive(None, "1280,1000", pathlib.Path(tempfile.gettempdir()) / (NAME + "-warm"), seed=True)
    if "--start" in args:
        print("ready: " + URL)
        return
    out = pathlib.Path(tempfile.mkdtemp(prefix=KEY + "-ui-"))
    failed = False
    only = args[args.index("--only") + 1] if "--only" in args else None  # e.g. --only admin.js
    for script, window in (("flow.js", "1280,1000"), ("phone.js", "390,844"), ("admin.js", "1280,1000"), ("a11y.js", "1280,1000"),
                           ("design.js", "1280,1000"), ("design.js", "390,844")):
        if only and only not in (script, "%s:%s" % (script, window.split(",")[0])) or (not only and "--set" in args):
            continue
        text = drive(script, window, out / (script.replace(".js", "") + ("-phone" if window.startswith("390") else "")))
        res = result(text)
        errors = [l for l in text.splitlines() if "[EXCEPTION]" in l or "Python exception" in l or "Error report" in l]
        print("==== %s (%s)" % (script, window))
        for line in (res or {}).get("log", []) or text.splitlines()[-25:]:
            print("  " + line)
        for e in errors:
            print("  " + e)
        if not res or not res.get("ok") or errors:
            failed = True
    for lang in ("fr", "lv", "ru"):  # the staff screens in the other languages: --only lang.js, lang.js:ru or lang.js:ru:390
        for window in ("1280,1000", "390,844"):
            tag = "lang.js:%s:%s" % (lang, window.split(",")[0])
            if (only and not tag.startswith(only)) or (not only and "--set" in args):
                continue
            text = drive("lang.js", window, out / tag.replace(":", "-"), lang=lang)
            res = result(text)
            errors = [l for l in text.splitlines() if "[EXCEPTION]" in l or "Python exception" in l or "Error report" in l]
            print("==== " + tag)
            for line in ([l for l in res["log"] if not l.startswith("ok")] if res else text.splitlines()[-25:]) + errors:
                print("  " + line)
            missing = (res or {}).get("missing") or {}
            print("  %d checks, %d texts without a translation%s" % (len((res or {}).get("log", [])), len(missing), ":" if "--missing" in args else " (--missing lists them)"))
            if "--missing" in args:
                print("\n".join("    %s  %r" % (w, t[:300]) for t, w in missing.items()))
            failed = failed or not res or not res.get("ok") or bool(errors)
    if "--shots" in args:
        dest = pathlib.Path(args[args.index("--shots") + 1])
        guest = [("landing", "#landing"), ("auth", "#auth/signup"), ("howto", "#howto"), ("book", "#book/maison-lumiere"),
                 ("menu", "#menu/maison-lumiere"), ("giftcard", "#giftcard/maison-lumiere")]
        member = [("dashboard", "#dashboard")] + [(p, "'#%s/' + encodeURIComponent(window.SEED.rid)" % p) for p in
                                                  ("today", "reservations", "guests", "giftcards", "insights", "hours", "special", "tables", "events",
                                                   "dishes", "menudesign", "gallery", "website", "elements", "share", "settings")]
        for window, tag in (("1280,1000", ""), ("390,844", "_phone")):
            for theme in ("light", "dark"):
                if "--set" in args and args[args.index("--set") + 1] != theme + tag:
                    continue
                js = "UI.setTheme(%s)" % json.dumps(theme)
                lang = args[args.index("--lang") + 1] if "--lang" in args else ""  # --lang ru = the pictures in Russian
                drive(None, window, dest / (theme + tag), [(n + tag + "_" + theme, h, js) for n, h in guest], lang=lang)
                log = drive(None, window, dest / (theme + tag + "_in"), [(n + tag + "_" + theme, h, js) for n, h in member], seed=True, lang=lang)
                problems = [l for l in log.splitlines() if "TIMEOUT" in l or "EXCEPTION" in l or "error" in l.lower()]
                for p_ in problems[:5]:
                    print("  shots: " + p_[:300])
        print("screenshots in", dest)
    if "--stop" in args:
        sh("docker", "rm", "-f", NAME, check=False)
    print("ALL UI TESTS PASSED" if not failed else "UI TESTS FAILED")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
