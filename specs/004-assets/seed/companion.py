#!/usr/bin/env python3
"""cast-companion: serve a rich-html deck to a Cast TV and drive it from a phone.

    python3 companion.py <deck.html> [--port 8765] [--bind <lan-ip>] [--seconds 15] [--play]

Pages:
  /tv       the deck, with a client that follows the server's state and the TV fit
            (959x539 CSS-px DashCast window: no chrome, single grid row, scaled stage)
  /remote   phone control page: prev/next, play/pause, seconds per slide, jump list, notes
API:
  GET  /api/deck     slide titles and notes, parsed from the deck on the server
  GET  /api/state    {"slide", "count", "playing", "seconds", "remaining", "rev"}
  GET  /api/events   Server-Sent Events: one "state" event per change (pages fall back to polling)
  POST /api/cmd      {"action": "next"|"prev"|"go"|"play"|"pause"|"toggle"|"speed", "n"?, "seconds"?}
  GET  /size?...     the TV reports its window size here; logged, answers 204

The server owns the timer, so every page shows the same slide. No auth: anyone on the
LAN who can reach the port can drive the deck. Stdlib only.
"""
import argparse
import json
import os
import socket
import sys
import threading
import time
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
MIN_SECONDS, MAX_SECONDS = 2, 600


# ---------------------------------------------------------------- deck parsing

class DeckParser(HTMLParser):
    """Collects, per <section class="slide">: the .over kicker, the first h1/h2, the notes."""
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
            "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.slides = []
        self.title = ""
        self.stack = []          # (tag, role) for open elements inside a slide
        self.cur = None
        self.capture = None      # "over" | "heading" | "notes"
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "title" and not self.slides and self.cur is None:
            self.in_title = True
        if self.cur is None:
            if tag == "section" and "slide" in classes:
                self.cur = {"over": "", "heading": "", "notes": "", "label": a.get("aria-label") or ""}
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
            if role:
                self.capture = role
        self.stack.append((tag, role))

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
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
        if self.cur is not None and self.capture:
            self.cur[self.capture] += data


def squash(s):
    return " ".join(s.split())


def parse_deck(path):
    p = DeckParser()
    with open(path, encoding="utf-8") as f:
        p.feed(f.read())
    p.close()
    slides = []
    for i, s in enumerate(p.slides):
        over, heading = squash(s["over"]), squash(s["heading"])
        slides.append({
            "n": i + 1,
            "over": over,
            "title": heading or squash(s["label"]) or over or "Slide %d" % (i + 1),
            "notes": squash(s["notes"]),
        })
    return {"title": squash(p.title), "slides": slides}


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
        action = cmd.get("action")
        with self.cond:
            if action == "next":
                self.slide = (self.slide + 1) % self.count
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
                        self.slide = (self.slide + 1) % self.count   # loop at the end
                        self._changed()
                        continue
                    self.cond.wait(left)
                else:
                    self.cond.wait()


# ---------------------------------------------------------------- TV injection

TV_INJECT = """
<style id="companion-tv">
html.tv .deck-bar, html.tv .deck-nav, html.tv #notes-panel { display:none !important; }
html.tv body { grid-template-rows:1fr !important; }
</style>
<script id="companion-tv-client">
(function () {
  document.documentElement.classList.add('tv');
  var stage = document.querySelector('.stage'), vp = document.querySelector('.viewport');
  function force() {                       /* after the shell's own fit(): no reflow, scaled stage */
    if (!stage || !vp) return;
    stage.classList.remove('reflow');
    stage.style.setProperty('--k', Math.min(vp.clientWidth / 1280, vp.clientHeight / 720));
  }
  window.addEventListener('resize', function () { setTimeout(force, 0); });
  force(); setTimeout(force, 100);
  setTimeout(function () {                 /* report the real window to the server log */
    new Image().src = '/size?w=' + innerWidth + '&h=' + innerHeight + '&dpr=' + devicePixelRatio +
      '&vw=' + (vp ? vp.clientWidth : 0) + '&vh=' + (vp ? vp.clientHeight : 0) +
      '&reflow=' + (stage && stage.classList.contains('reflow') ? 1 : 0) +
      '&k=' + (stage ? stage.style.getPropertyValue('--k') : '');
  }, 500);

  var shown = -1;
  function apply(s) {
    if (s.slide === shown) return;
    shown = s.slide;
    var h = '#' + (s.slide + 1);
    if (location.hash !== h) location.hash = h;   /* the shell's hashchange handler animates */
    setTimeout(force, 0);
  }
  function poll() {
    var x = new XMLHttpRequest();
    x.open('GET', '/api/state?tv=1&t=' + Date.now());
    x.onload = function () { try { apply(JSON.parse(x.responseText)); } catch (e) {} };
    x.onloadend = function () { setTimeout(poll, 500); };
    x.send();
  }
  var forcePoll = /[?&]poll=1/.test(location.search);
  if (!forcePoll && window.EventSource) {
    var es = new EventSource('/api/events?tv=1'), got = false;
    es.addEventListener('state', function (e) { got = true; apply(JSON.parse(e.data)); });
    var fallback = function () { es.close(); poll(); };
    es.onerror = function () { if (es.readyState === 2) fallback(); };
    setTimeout(function () { if (!got) fallback(); }, 4000);  /* SSE silent: poll instead */
  } else poll();
})();
</script>
"""


def tv_page(deck_path):
    with open(deck_path, encoding="utf-8") as f:
        html = f.read()
    i = html.lower().rfind("</body>")
    return html[:i] + TV_INJECT + html[i:] if i >= 0 else html + TV_INJECT


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "cast-companion/1"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.client_address[0], fmt % args))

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

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        app = self.server.app
        u = urlsplit(self.path)
        q = parse_qs(u.query)
        path = u.path
        if path in ("/", ""):
            return self.send_body(302, "", "text/plain", {"Location": "/remote"})
        if path == "/tv":
            return self.send_body(200, tv_page(app.deck_path), "text/html; charset=utf-8")
        if path == "/remote":
            with open(os.path.join(HERE, "remote.html"), encoding="utf-8") as f:
                return self.send_body(200, f.read(), "text/html; charset=utf-8")
        if path == "/api/deck":
            return self.send_json(app.deck())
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
        """Files next to the deck (images it references). No listing, no escaping the folder."""
        root = os.path.dirname(os.path.abspath(self.server.app.deck_path))
        full = os.path.realpath(os.path.join(root, unquote(path).lstrip("/")))
        if not full.startswith(root + os.sep) or not os.path.isfile(full):
            return self.send_body(404, "not found\n", "text/plain")
        import mimetypes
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

    def do_POST(self):
        if urlsplit(self.path).path != "/api/cmd":
            return self.send_body(404, "not found\n", "text/plain")
        try:
            n = int(self.headers.get("Content-Length") or 0)
            cmd = json.loads(self.rfile.read(n) or b"{}")
            snap = self.server.app.state.command(cmd)
        except (ValueError, TypeError) as e:
            return self.send_json({"error": str(e)}, 400)
        self.log_message("cmd %s -> slide %d, %s, %ds", json.dumps(cmd), snap["slide"] + 1,
                         "playing" if snap["playing"] else "paused", snap["seconds"])
        return self.send_json(snap)


class App:
    def __init__(self, deck_path, seconds, playing):
        self.deck_path = deck_path
        self.stopping = False
        self._deck, self._mtime = None, None
        self.state = State(len(self.deck()["slides"]), seconds, playing)

    def deck(self):
        """Re-parsed when the file changes, so an edited deck shows up on reload."""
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
    a = ap.parse_args()

    if not os.path.isfile(a.deck):
        sys.exit("no such deck: %s" % a.deck)
    app = App(os.path.abspath(a.deck), min(MAX_SECONDS, max(MIN_SECONDS, a.seconds)), a.play)
    n = len(app.deck()["slides"])
    if n == 0:
        sys.exit("no <section class=\"slide\"> found in %s" % a.deck)

    bind = a.bind or lan_ip()
    try:
        httpd = ThreadingHTTPServer((bind, a.port), Handler)
    except OSError as e:
        sys.exit("cannot listen on %s:%d: %s" % (bind, a.port, e))
    httpd.daemon_threads = True
    httpd.app = app

    host = bind if bind not in ("0.0.0.0", "") else lan_ip()
    base = "http://%s:%d" % (host, a.port)
    print("Deck:   %s (%d slides)" % (app.deck()["title"] or os.path.basename(a.deck), n))
    print("TV:     %s/tv?v=%d     <- cast this" % (base, int(time.time())))
    print("Remote: %s/remote        <- open on a phone" % base)
    print("Anyone on the LAN who can reach this port can drive the deck. Ctrl-C to stop.")
    sys.stdout.flush()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.stopping = True
        httpd.server_close()


if __name__ == "__main__":
    main()
