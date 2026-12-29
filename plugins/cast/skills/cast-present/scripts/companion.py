#!/usr/bin/env python3
"""cast-companion: serve a rich-html deck to a Cast TV and drive it from a phone.

    python3 companion.py <deck.html> [--port 8765] [--bind <lan-ip>] [--seconds 15] [--play]
                                     [--token T] [--no-static]

Pages:
  /tv       the deck, with tv-fit.js (959x539 DashCast window: no chrome, one grid row,
            scaled stage) and tv-client.js (follows the server's state) injected
  /remote   phone control page: prev/next, play/pause, seconds per slide, jump list, notes
  /r        302 to /remote?k=<token>: the short URL to type on a phone
API:
  GET  /api/deck     slide titles and notes, parsed from the deck on the server
  GET  /api/state    {"slide", "count", "playing", "seconds", "remaining", "rev", "tv_age", "tv_size"}
  GET  /api/events   Server-Sent Events: one "state" event per change (pages fall back to polling)
  POST /api/cmd      {"action": "next"|"prev"|"go"|"play"|"pause"|"toggle"|"speed", "n"?, "seconds"?}
                     needs the run's token: header X-Cast-Token or ?k=; otherwise 403
  GET  /size?...     the TV reports its window size here; logged, answers 204
Static files: only those the deck references (src / href / CSS url(), inside the deck's
folder). Everything else is 404. --no-static turns them all off.

The server owns the timer, so every page shows the same slide. The token keeps casual
visitors from driving the deck. It travels in clear text on the LAN, so it is not security:
use a trusted network and stop the server after the talk. Stdlib only.
"""
import argparse
import hmac
import json
import mimetypes
import os
import re
import secrets
import signal
import socket
import subprocess
import tempfile
import sys
import threading
import time
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
MIN_SECONDS, MAX_SECONDS = 2, 600
TITLE_MAX = 90
CSS_URL = re.compile(r"""url\(\s*(['"]?)([^'")]+)\1\s*\)""", re.I)


# ---------------------------------------------------------------- deck parsing

class DeckParser(HTMLParser):
    """Collects, per <section class="slide">: the .over kicker, the first h1/h2, the first .big,
    the first other paragraph, and the notes. Also every src/href/style attribute in the file."""
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
            "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.slides = []
        self.title = ""
        self.refs = []           # raw src/href values and CSS url() values, anywhere in the file
        self.stack = []          # (tag, role) for open elements inside a slide
        self.cur = None
        self.capture = None      # "over" | "heading" | "big" | "para" | "notes"
        self.in_title = False
        self.in_style = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for k in ("src", "href"):
            if a.get(k):
                self.refs.append(a[k])
        if a.get("style"):
            self.refs.extend(m.group(2) for m in CSS_URL.finditer(a["style"]))
        if tag == "style":
            self.in_style = True
        classes = (a.get("class") or "").split()
        if tag == "title" and not self.slides and self.cur is None:
            self.in_title = True
        if self.cur is None:
            if tag == "section" and "slide" in classes:
                self.cur = {"over": "", "heading": "", "big": "", "para": "", "notes": "",
                            "label": a.get("aria-label") or ""}
                self.stack = [("section", None)]
            return
        if tag in self.VOID:
            return
        role = None
        if self.capture is None:
            if "over" in classes and not self.cur["over"]:
                role = "over"
            elif tag in ("h1", "h2") and not self.cur["heading"]:
                role = "heading"
            elif tag == "aside" and "notes" in classes:
                role = "notes"
            elif "big" in classes and not self.cur["big"]:
                role = "big"
            elif tag == "p" and not self.cur["para"] and not {"over", "src", "big"} & set(classes):
                role = "para"
            if role:
                self.capture = role
        self.stack.append((tag, role))

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag == "style":
            self.in_style = False
        if self.cur is None:
            return
        # pop to the matching tag (tolerates unclosed <p>/<li>)
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                for _, role in self.stack[i:]:
                    if role and role == self.capture:
                        self.capture = None
                del self.stack[i:]
                break
        if not self.stack:
            self.slides.append(self.cur)
            self.cur = None
            self.capture = None

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        if self.in_style:
            self.refs.extend(m.group(2) for m in CSS_URL.finditer(data))
        if self.cur is not None and self.capture:
            self.cur[self.capture] += data


def squash(s):
    return " ".join(s.split())


def clip(s):
    return s if len(s) <= TITLE_MAX else s[:TITLE_MAX - 1].rstrip() + "…"


def static_allowlist(refs, root):
    """Real paths of the files the deck references, kept only if they sit inside `root`."""
    allowed = set()
    for ref in refs:
        ref = ref.strip()
        if not ref or ref.startswith(("#", "//")):
            continue
        u = urlsplit(ref)
        if u.scheme or u.netloc or not u.path:
            continue                                   # absolute URL, data:, mailto:, javascript:
        full = os.path.realpath(os.path.join(root, unquote(u.path).lstrip("/")))
        if full.startswith(root + os.sep) and os.path.isfile(full):
            allowed.add(full)
    return allowed


def parse_deck(path):
    p = DeckParser()
    with open(path, encoding="utf-8") as f:
        p.feed(f.read())
    p.close()
    slides = []
    for i, s in enumerate(p.slides):
        over, heading = squash(s["over"]), squash(s["heading"])
        # title fallback: heading -> aria-label -> .big / first paragraph -> .over -> "Slide N"
        title = (heading or squash(s["label"]) or squash(s["big"]) or squash(s["para"])
                 or over or "Slide %d" % (i + 1))
        slides.append({"n": i + 1, "over": over, "title": clip(title), "notes": squash(s["notes"])})
    root = os.path.realpath(os.path.dirname(os.path.abspath(path)))
    return {"title": squash(p.title), "slides": slides, "static": static_allowlist(p.refs, root)}


# ---------------------------------------------------------------- shared state

class State:
    """Current slide, auto-advance and its timer. The timer thread is the only clock."""

    def __init__(self, count, seconds, playing):
        self.cond = threading.Condition()
        self.count = max(1, count)
        self.slide = 0
        self.seconds = seconds
        self.playing = playing
        self.deadline = time.monotonic() + seconds
        self.rev = 0
        self.tv_seen = 0.0       # monotonic time of the last /tv state read
        self.tv_size = ""
        threading.Thread(target=self._tick, daemon=True).start()

    def snapshot(self):
        with self.cond:
            return self._snap()

    def _snap(self):
        rem = max(0.0, self.deadline - time.monotonic()) if self.playing else None
        tv_age = (time.monotonic() - self.tv_seen) if self.tv_seen else None
        return {"slide": self.slide, "count": self.count, "playing": self.playing,
                "seconds": self.seconds, "remaining": None if rem is None else round(rem, 2),
                "rev": self.rev, "tv_age": None if tv_age is None else round(tv_age, 1),
                "tv_size": self.tv_size}

    def _changed(self, restart=True):
        if restart:
            self.deadline = time.monotonic() + self.seconds
        self.rev += 1
        self.cond.notify_all()

    def command(self, cmd):
        if not isinstance(cmd, dict):
            raise ValueError("expected a JSON object")
        action = cmd.get("action")
        with self.cond:
            if action == "next":
                self.slide = min(self.count - 1, self.slide + 1)   # a manual Next stops at the end
            elif action == "prev":
                self.slide = max(0, self.slide - 1)
            elif action == "go":
                self.slide = min(self.count - 1, max(0, int(cmd.get("n", 1)) - 1))
            elif action == "play":
                self.playing = True
            elif action == "pause":
                self.playing = False
            elif action == "toggle":
                self.playing = not self.playing
            elif action == "speed":
                self.seconds = min(MAX_SECONDS, max(MIN_SECONDS, int(float(cmd.get("seconds", self.seconds)))))
            else:
                raise ValueError("unknown action %r" % action)
            self._changed()
            return self._snap()

    def wait_change(self, rev, timeout):
        with self.cond:
            self.cond.wait_for(lambda: self.rev != rev, timeout)
            return self._snap()

    def _tick(self):
        with self.cond:
            while True:
                if self.playing:
                    left = self.deadline - time.monotonic()
                    if left <= 0:
                        self.slide = (self.slide + 1) % self.count   # auto-advance loops at the end
                        self._changed()
                        continue
                    self.cond.wait(left)
                else:
                    self.cond.wait()


# ---------------------------------------------------------------- TV injection

def _script(name, element_id):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return '<script id="%s">\n%s</script>\n' % (element_id, f.read())


def tv_page(deck_path):
    """The deck with tv-fit.js and tv-client.js inserted before </body>. The file isn't changed."""
    with open(deck_path, encoding="utf-8") as f:
        html = f.read()
    inject = "\n" + _script("tv-fit.js", "companion-tv-fit") + _script("tv-client.js", "companion-tv-client")
    i = html.lower().rfind("</body>")
    return html[:i] + inject + html[i:] if i >= 0 else html + inject


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "cast-companion/1"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - [%s] %s\n" % (self.client_address[0], time.strftime("%H:%M:%S"), fmt % args))
        sys.stderr.flush()

    def send_body(self, code, body, ctype, extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, obj, code=200):
        self.send_body(code, json.dumps(obj), "application/json; charset=utf-8")

    def not_found(self):
        return self.send_body(404, "not found\n", "text/plain")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        app = self.server.app
        u = urlsplit(self.path)
        q = parse_qs(u.query)
        path = u.path
        if path in ("/", ""):
            return self.send_body(302, "", "text/plain", {"Location": "/remote"})
        if path == "/r":
            return self.send_body(302, "", "text/plain", {"Location": "/remote?k=" + app.token})
        if path == "/tv":
            return self.send_body(200, tv_page(app.deck_path), "text/html; charset=utf-8")
        if path == "/remote":
            with open(os.path.join(HERE, "remote.html"), encoding="utf-8") as f:
                return self.send_body(200, f.read(), "text/html; charset=utf-8")
        if path == "/api/deck":
            d = app.deck()
            return self.send_json({"title": d["title"], "slides": d["slides"]})
        if path == "/api/state":
            if "tv" in q:
                app.state.tv_seen = time.monotonic()
            return self.send_json(app.state.snapshot())
        if path == "/api/events":
            return self.sse("tv" in q)
        if path == "/size":
            app.state.tv_size = "%sx%s dpr %s, stage k=%s" % (
                q.get("w", ["?"])[0], q.get("h", ["?"])[0], q.get("dpr", ["?"])[0], q.get("k", ["?"])[0])
            return self.send_body(204, b"", "text/plain")
        if path == "/favicon.ico":
            return self.send_body(204, b"", "text/plain")
        return self.static(path)

    def static(self, path):
        """Only files the deck references. No listing, no escaping the folder."""
        app = self.server.app
        if not app.serve_static:
            return self.not_found()
        root = os.path.realpath(os.path.dirname(app.deck_path))
        full = os.path.realpath(os.path.join(root, unquote(path).lstrip("/")))
        if full not in app.deck()["static"] or not os.path.isfile(full):
            return self.not_found()
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        with open(full, "rb") as f:
            return self.send_body(200, f.read(), ctype)

    def sse(self, is_tv):
        st = self.server.app.state
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.close_connection = True
        rev = None
        try:
            self.wfile.write(b"retry: 1000\n\n")
            while not self.server.app.stopping:
                snap = st.snapshot() if rev is None else st.wait_change(rev, 15)
                if is_tv:
                    st.tv_seen = time.monotonic()
                if snap["rev"] != rev:
                    rev = snap["rev"]
                    self.wfile.write(("event: state\ndata: %s\n\n" % json.dumps(snap)).encode())
                else:
                    self.wfile.write(b": keepalive\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def authorized(self):
        given = self.headers.get("X-Cast-Token") or parse_qs(urlsplit(self.path).query).get("k", [""])[0]
        return hmac.compare_digest(given.encode(), self.server.app.token.encode())

    def do_POST(self):
        if urlsplit(self.path).path != "/api/cmd":
            return self.not_found()
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        if not self.authorized():
            self.log_message("cmd refused: missing or wrong token")
            return self.send_json({"error": "missing or wrong token: open the remote URL the server printed"}, 403)
        try:
            cmd = json.loads(raw or b"{}")
            snap = self.server.app.state.command(cmd)
        except (ValueError, TypeError) as e:
            return self.send_json({"error": str(e)}, 400)
        self.log_message("cmd %s -> slide %d, %s, %ds", json.dumps(cmd), snap["slide"] + 1,
                         "playing" if snap["playing"] else "paused", snap["seconds"])
        return self.send_json(snap)


class App:
    def __init__(self, deck_path, seconds, playing, token=None, serve_static=True):
        self.deck_path = os.path.abspath(deck_path)
        self.token = token or secrets.token_urlsafe(16)
        self.serve_static = serve_static
        self.stopping = False
        self._lock = threading.Lock()
        self._deck, self._mtime = None, None
        self.state = State(len(self.deck()["slides"]), seconds, playing)

    def deck(self):
        """Re-parsed when the file changes, so an edited deck (and its allowlist) shows up on reload."""
        with self._lock:
            m = os.path.getmtime(self.deck_path)
            if m != self._mtime:
                self._deck, self._mtime = parse_deck(self.deck_path), m
                st = getattr(self, "state", None)
                if st:
                    with st.cond:
                        st.count = max(1, len(self._deck["slides"]))
                        st.slide = min(st.slide, st.count - 1)
                        st._changed(restart=False)
            return self._deck


def make_server(deck_path, bind, port, seconds=15, playing=False, token=None, serve_static=True):
    """Builds the HTTP server (not started). Raises OSError if it can't listen."""
    app = App(deck_path, min(MAX_SECONDS, max(MIN_SECONDS, seconds)), playing, token, serve_static)
    httpd = ThreadingHTTPServer((bind, port), Handler)
    httpd.daemon_threads = True
    httpd.app = app
    return httpd


# ---------------------------------------------------------------- ownership record
# The same file format as lan-cast's castctl.py (the skills share no code, the format is the
# contract): `castctl.py stop --server <port>` stops this server only if the record verifies.

def record_path(port):
    base = os.environ.get("XDG_RUNTIME_DIR") or os.path.join(tempfile.gettempdir(), "lan-cast-%d" % os.getuid())
    d = os.path.join(base, "lan-cast")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "%d.json" % port)


def proc_start_time(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return "proc:" + f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        pass
    if sys.platform.startswith("linux"):
        return None
    r = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)],
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    out = r.stdout.strip()
    return "ps:" + out if r.returncode == 0 and out else None


def write_record(bind, port, deck):
    rec = {"kind": "cast-present", "pid": os.getpid(), "start_time": proc_start_time(os.getpid()),
           "bind": bind, "port": port, "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
           "deck": os.path.abspath(deck)}
    path = record_path(port)
    with open(path + ".tmp", "w") as f:
        json.dump(rec, f)
    os.replace(path + ".tmp", path)
    return path


def remove_own_record(port):
    try:
        with open(record_path(port)) as f:
            if json.load(f).get("pid") == os.getpid():
                os.remove(record_path(port))
    except (OSError, ValueError):
        pass


def lan_ip():
    """The address on the default route (a UDP connect sends no packet)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("1.1.1.1", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser(description="Serve a rich-html deck to a Cast TV, driven from a phone.")
    ap.add_argument("deck", help="the deck's .html file")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--bind", default=None, help="address to listen on (default: this machine's LAN IP)")
    ap.add_argument("--seconds", type=int, default=15, help="seconds per slide when playing (default 15)")
    ap.add_argument("--play", action="store_true", help="start with auto-advance on")
    ap.add_argument("--token", default=None, help="token the remote must send (default: random per run)")
    ap.add_argument("--no-static", action="store_true", help="serve no files from the deck's folder")
    a = ap.parse_args()

    if not os.path.isfile(a.deck):
        sys.exit("no such deck: %s" % a.deck)
    bind = a.bind or lan_ip()
    try:
        httpd = make_server(a.deck, bind, a.port, a.seconds, a.play, a.token, not a.no_static)
    except OSError as e:
        sys.exit("cannot listen on %s:%d: %s" % (bind, a.port, e))
    app = httpd.app
    d = app.deck()
    if not d["slides"]:
        httpd.server_close()
        sys.exit("no <section class=\"slide\"> found in %s" % a.deck)

    host = bind if bind not in ("0.0.0.0", "") else lan_ip()
    base = "http://%s:%d" % (host, a.port)
    print("Deck:   %s (%d slides)" % (d["title"] or os.path.basename(a.deck), len(d["slides"])))
    print("TV:     %s/tv?v=%d     <- cast this (lan-cast)" % (base, int(time.time())))
    print("Remote: %s/remote?k=%s     <- open on a phone" % (base, app.token))
    print("Short:  %s/r     (redirects to the remote with its token)" % base)
    print("Static: %s" % ("off" if a.no_static else "%d file(s) the deck references" % len(d["static"])))
    rec = write_record(bind, a.port, a.deck)
    print("Owner:  %s   (stop with: castctl.py stop -d <device> --server %d)" % (rec, a.port))
    print("The token keeps casual visitors out; it is not security. Use a trusted network. Ctrl-C to stop.")
    sys.stdout.flush()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.stopping = True
        httpd.server_close()
        remove_own_record(a.port)


if __name__ == "__main__":
    main()
