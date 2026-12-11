"""`pos host`: many practices on one server, for a hosted practiceOS. Each practice is its own home, its own
process and its own port; the host routes https://<domain>/p/<slug>/ to it and runs its calendar each minute.

    pos host create <slug> "<Practice>" "<Physician>" [--demo]   a new practice; prints the physician's login link
    pos host list
    pos host serve [port]                                        run every practice behind one port

POS_TENANTS (default /srv/practiceos/tenants) holds the homes. POS_PUBLIC_URL is the address people use
(e.g. https://app.example.com). Put TLS in front (Caddy, nginx) and give each practice its own disk
encryption key or volume. For stronger isolation, run each practice's process as its own OS user.
"""
import http.client
import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.abspath(os.path.expanduser(os.environ.get("POS_TENANTS", "/srv/practiceos/tenants")))
REG = os.path.join(ROOT, "tenants.json")
BASE_PORT = 9100
_procs = {}


def registry():
    try:
        with open(REG) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def _save(reg):
    os.makedirs(ROOT, mode=0o700, exist_ok=True)
    with open(REG, "w") as f:
        json.dump(reg, f, indent=1)


def env_for(slug):
    src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    public = os.environ.get("POS_PUBLIC_URL", "http://localhost:8700").rstrip("/")
    return {**os.environ, "POS_HOME": os.path.join(ROOT, slug), "POS_PUBLIC_URL": f"{public}/p/{slug}/",
            "PYTHONPATH": os.pathsep.join(filter(None, [src, os.environ.get("PYTHONPATH")]))}


def pos(slug, *args, **kw):
    return subprocess.run([sys.executable, "-m", "practiceos", *args], env=env_for(slug), capture_output=True,
                          text=True, **kw)


def create(slug, practice, physician, demo=False, pack="clinic"):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,40}", slug):
        raise SystemExit("a slug is lowercase letters, digits and -, like smith-eye")
    reg = registry()
    if slug in reg:
        raise SystemExit(f"{slug} exists")
    port = max([BASE_PORT - 1] + [t["port"] for t in reg.values()]) + 1
    os.makedirs(os.path.join(ROOT, slug), mode=0o700)
    code = ("from practiceos import home; home.init(%r, %r, pack=%r)" % (practice, physician, pack))
    subprocess.run([sys.executable, "-c", code], env=env_for(slug), check=True, capture_output=True)
    if demo:
        pos(slug, "demo", check=True)
    pos(slug, "git", check=True)
    code = "from practiceos import staff; print(staff.link(staff.add('physician', %r, 'physician')))" % physician
    link = subprocess.run([sys.executable, "-c", code], env=env_for(slug), check=True, capture_output=True,
                          text=True).stdout.strip()
    reg[slug] = {"port": port, "practice": practice, "created": time.strftime("%Y-%m-%d")}
    _save(reg)
    return link


def start(slug, port):
    p = _procs.get(slug)
    if p and p.poll() is None:
        return
    _procs[slug] = subprocess.Popen([sys.executable, "-m", "practiceos", "serve", str(port)], env=env_for(slug),
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def supervise():
    """Keep every practice's server up, and run each practice's calendar once a minute."""
    while True:
        reg = registry()
        for slug, t in reg.items():
            start(slug, t["port"])
        for slug in reg:
            threading.Thread(target=pos, args=(slug, "calendar", "run"), kwargs={"timeout": 3000}, daemon=True).start()
        time.sleep(60 - time.time() % 60)


class Proxy(BaseHTTPRequestHandler):
    def _forward(self):
        m = re.match(r"^/p/([a-z0-9-]+)(/.*)?$", self.path)
        t = registry().get(m.group(1)) if m else None
        if not t:
            body = b"practiceOS: no such practice"
            self.send_response(404)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if not m.group(2):  # /p/slug -> /p/slug/ so the app's relative URLs resolve
            self.send_response(301)
            self.send_header("location", self.path + "/")
            self.send_header("content-length", "0")
            return self.end_headers()
        n = int(self.headers.get("content-length", 0))
        data = self.rfile.read(n) if n else None
        conn = http.client.HTTPConnection("127.0.0.1", t["port"], timeout=600)
        headers = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "connection")}
        try:
            conn.request(self.command, m.group(2), data, headers)
            r = conn.getresponse()
            body = r.read()
        except OSError:
            body = b'{"error": {"message": "this practice is starting; try again in a moment"}}'
            self.send_response(503)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                self.send_header(k, v)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _forward

    def log_message(self, fmt, *args):
        pass


def serve(port=8700, host="127.0.0.1"):
    threading.Thread(target=supervise, daemon=True).start()
    print(f"practiceOS host on http://{host}:{port}/p/<slug>/ ({len(registry())} practices in {ROOT})")
    try:
        ThreadingHTTPServer((host, port), Proxy).serve_forever()
    finally:
        for p in _procs.values():
            p.terminate()


def main(args):
    if not args or args[0] == "list":
        reg = registry()
        return print("\n".join(f"{s:24} :{t['port']}  {t['practice']}  since {t['created']}" for s, t in reg.items())
                     or f"no practices in {ROOT}")
    if args[0] == "create":
        demo = "--demo" in args
        a = [x for x in args if x != "--demo"]
        return print(f"{a[1]} ready. Physician's login (send privately, shown once):\n{create(a[1], a[2], a[3], demo)}")
    if args[0] == "serve":
        host = args[args.index("--host") + 1] if "--host" in args else "127.0.0.1"
        nums = [x for x in args[1:] if x.isdigit()]
        return serve(int(nums[0]) if nums else 8700, host)
    raise SystemExit(__doc__)
