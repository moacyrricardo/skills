#!/usr/bin/env python3
"""castctl: show a page or media on a Google Cast screen on the LAN, through catt.

    python3 castctl.py ensure
    python3 castctl.py devices [--json]
    python3 castctl.py lan-ip [--for <device-ip>]
    python3 castctl.py serve <file> [--for DEVICE_IP] [--port N] [--bind IP] [--inject-fit]
    python3 castctl.py serve <dir> --share-dir [...]
    python3 castctl.py cast -d <device> <url> [--media] [--bust]
    python3 castctl.py info -d <device>
    python3 castctl.py status -d <device>
    python3 castctl.py stop [-d <device>] [--server PORT]

`serve <file>` shares that file and the local files it references, nothing else. Sharing a
whole folder needs --share-dir, which the agent uses only after the user agrees.

Every server this skill (or cast-present's companion) starts writes an ownership record,
<state dir>/<port>.json. `stop --server` signals a process only when that record matches the
live process (PID, start time, listening socket); otherwise it refuses and signals nothing.

Every subcommand prints what it did, and on failure exits non-zero with a one-line reason.
Stdlib only. The one external tool is catt, kept in its own venv (see `ensure`).

Environment:
  CAST_VENV       where `ensure` puts catt (default ${XDG_CACHE_HOME:-~/.cache}/lan-cast/venv)
  CAST_STOP_WAIT  seconds `cast` waits between stop and cast_site (default 2)
"""
import argparse
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PORT = 8765

# Models that catt lists but that have no screen (Chromecast Audio, Nest Audio, Nest Mini,
# Google Home / Mini / Max, speaker groups). A "hub" is always a screen: "Google Home Hub"
# is the old name of the Nest Hub. Anything unknown is assumed to be a screen.
AUDIO_HINTS = ("audio", "mini", "google home", "home max", "group", "speaker")
SCREEN_HINTS = ("hub",)


class Fail(Exception):
    """A one-line reason; main() prints it and exits 1."""


def say(*parts):
    print(*parts)
    sys.stdout.flush()


# ---------------------------------------------------------------- catt

def venv_dir():
    if os.environ.get("CAST_VENV"):
        return os.path.expanduser(os.environ["CAST_VENV"])
    cache = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(cache, "lan-cast", "venv")


def venv_catt():
    sub = "Scripts" if os.name == "nt" else "bin"
    return os.path.join(venv_dir(), sub, "catt")


def find_catt():
    """catt on PATH, else in the venv. None if neither has it."""
    p = shutil.which("catt")
    if p:
        return p
    v = venv_catt()
    return v if os.access(v, os.X_OK) else None


def need_catt():
    p = find_catt()
    if not p:
        raise Fail("catt not found: run `castctl.py ensure` first")
    return p


def run_catt(args, capture=True):
    """Runs catt; returns (exit code, combined output). With capture=False the output is echoed too."""
    cmd = [need_catt()] + args
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    out = r.stdout or ""
    if out and not capture:
        sys.stdout.write(out)
        sys.stdout.flush()
    return r.returncode, out


def cmd_ensure(a):
    p = find_catt()
    if p:
        say("catt: %s" % p)
        return 0
    v = venv_dir()
    say("catt not found; installing it into %s" % v)
    try:
        subprocess.run([sys.executable, "-m", "venv", v], check=True)
        pip = os.path.join(v, "Scripts" if os.name == "nt" else "bin", "pip")
        subprocess.run([pip, "install", "--quiet", "catt"], check=True)
    except (OSError, subprocess.CalledProcessError) as e:
        raise Fail("could not install catt into %s: %s" % (v, e))
    if not os.access(venv_catt(), os.X_OK):
        raise Fail("pip finished but %s is missing" % venv_catt())
    say("catt: %s" % venv_catt())
    return 0


# ---------------------------------------------------------------- devices

def is_screen(model):
    m = model.lower()
    if any(h in m for h in SCREEN_HINTS):
        return True
    return not any(h in m for h in AUDIO_HINTS)


def parse_scan(text):
    """`catt scan` lines look like "<ip> - <name> - <manufacturer model>"."""
    devices = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(" - ")]
        if len(parts) < 3 or not re.match(r"^[0-9a-fA-F:.]+$", parts[0]):
            continue
        ip, model, name = parts[0], parts[-1], " - ".join(parts[1:-1])
        devices.append({"ip": ip, "name": name, "model": model, "screen": is_screen(model)})
    return devices


def cmd_devices(a):
    code, out = run_catt(["scan"])
    if code != 0:
        raise Fail("catt scan failed: %s" % (out.strip().splitlines() or ["no output"])[-1])
    devs = parse_scan(out)
    if a.json:
        print(json.dumps(devs, indent=2))
        return 0
    if not devs:
        say("No Cast devices found. Check that this machine is on the same network as the screen.")
        return 0
    for d in devs:
        say("%-16s %-32s %-28s %s" % (d["ip"], d["name"], d["model"], "screen" if d["screen"] else "audio only"))
    return 0


# ---------------------------------------------------------------- network

def lan_ip(target=None):
    """The address on the route to `target` (or the default route). A UDP connect sends no packet."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((target or "1.1.1.1", 9))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def cmd_lan_ip(a):
    say(lan_ip(a.for_ip))
    return 0


def port_free(bind, port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind((bind, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def port_listening(host, port, timeout=0.3):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


# ---------------------------------------------------------------- ownership records

def state_dir():
    base = os.environ.get("XDG_RUNTIME_DIR") or os.path.join(tempfile.gettempdir(), "lan-cast-%d" % os.getuid())
    d = os.path.join(base, "lan-cast")
    os.makedirs(d, exist_ok=True)
    return d


def record_path(port):
    return os.path.join(state_dir(), "%d.json" % port)


def proc_start_time(pid):
    """The OS's start time for `pid` as an opaque string, or None if the process is gone."""
    try:
        with open("/proc/%d/stat" % pid) as f:
            return "proc:" + f.read().rsplit(")", 1)[1].split()[19]   # field 22: starttime
    except (OSError, IndexError):
        pass
    if sys.platform.startswith("linux"):
        return None
    r = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)],
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    out = r.stdout.strip()
    return "ps:" + out if r.returncode == 0 and out else None


def write_record(kind, bind, port, **extra):
    """Called by the server process itself, so the PID and start time are its own."""
    rec = {"kind": kind, "pid": os.getpid(), "start_time": proc_start_time(os.getpid()),
           "bind": bind, "port": port, "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    rec.update(extra)
    tmp = record_path(port) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(rec, f)
    os.replace(tmp, record_path(port))
    return rec


def remove_own_record(port):
    """Removes the record only if it is this process's."""
    try:
        with open(record_path(port)) as f:
            if json.load(f).get("pid") == os.getpid():
                os.remove(record_path(port))
    except (OSError, ValueError):
        pass


def read_record(port):
    try:
        with open(record_path(port)) as f:
            return json.load(f)
    except OSError:
        return None
    except ValueError:
        return {}


def verify_record(port):
    """(record, None) when the record matches the live process listening on its port,
    else (record or None, reason). Never signals anything."""
    rec = read_record(port)
    if rec is None:
        return None, "no ownership record for port %d: this skill didn't start that server" % port
    try:
        pid, start = int(rec["pid"]), rec["start_time"]
    except (KeyError, TypeError, ValueError):
        return rec, "the ownership record for port %d is unreadable" % port
    if not start:
        return rec, "the ownership record for port %d has no start time" % port
    now = proc_start_time(pid)
    if now is None:
        return rec, "stale record: pid %d is gone" % pid
    if now != start:
        return rec, "stale record: pid %d is now a different process" % pid
    listeners = listening_pids(port)
    if listeners is None:
        return rec, "can't tell which process listens on port %d (no lsof, no /proc)" % port
    if pid not in listeners:
        return rec, "pid %d is not the process listening on port %d" % (pid, port)
    others = listeners - {pid}
    if others:
        return rec, "ambiguous: port %d also has listener(s) %s" % (port, sorted(others))
    return rec, None


def served_by_us(url):
    """True when `url` points at a server with a verified ownership record."""
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.port:
        return False
    rec, problem = verify_record(u.port)
    return problem is None and rec.get("bind") in (u.hostname, "0.0.0.0")


# ---------------------------------------------------------------- serve

def refused_roots():
    roots = {"/", os.path.expanduser("~"), "/tmp", tempfile.gettempdir()}
    return {os.path.realpath(r) for r in roots}


CSS_URL = re.compile(r"""url\(\s*(['"]?)([^'")]+)\1\s*\)""", re.I)


class RefParser(HTMLParser):
    """Collects src / href / srcset / inline-CSS url() references of an HTML page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.refs, self.in_style = [], False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for k in ("src", "href", "poster", "data"):
            if a.get(k):
                self.refs.append(a[k])
        if a.get("srcset"):
            self.refs.extend(c.strip().split()[0] for c in a["srcset"].split(",") if c.strip())
        if a.get("style"):
            self.refs.extend(m.group(2) for m in CSS_URL.finditer(a["style"]))
        self.in_style = tag == "style" or self.in_style

    def handle_endtag(self, tag):
        if tag == "style":
            self.in_style = False

    def handle_data(self, data):
        if self.in_style:
            self.refs.extend(m.group(2) for m in CSS_URL.finditer(data))


def resolve_refs(refs, base_dir, root):
    out = set()
    for ref in refs:
        ref = ref.strip()
        if not ref or ref.startswith(("#", "//")):
            continue
        u = urlsplit(ref)
        if u.scheme or u.netloc or not u.path:
            continue                                   # absolute URL, data:, mailto:, javascript:
        rel = unquote(u.path)
        full = os.path.realpath(os.path.join(root, rel.lstrip("/")) if rel.startswith("/")
                                else os.path.join(base_dir, rel))
        if full.startswith(root + os.sep) and os.path.isfile(full):
            out.add(full)
    return out


def file_allowlist(page):
    """The page plus the local files it references (and what referenced CSS files reference),
    all inside the page's folder."""
    page = os.path.realpath(page)
    root = os.path.dirname(page)
    allowed, todo = {page}, [page]
    while todo:
        f = todo.pop()
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        if f.lower().endswith((".html", ".htm")):
            p = RefParser()
            p.feed(text)
            p.close()
            refs = p.refs
        elif f.lower().endswith(".css"):
            refs = [m.group(2) for m in CSS_URL.finditer(text)]
        else:
            continue
        for new in resolve_refs(refs, os.path.dirname(f), root) - allowed:
            allowed.add(new)
            todo.append(new)
    return allowed


def cmd_serve(a):
    target = os.path.realpath(a.path)
    if os.path.isdir(target):
        if not a.share_dir:
            raise Fail("%s is a folder: serve one file, or pass --share-dir once the user has agreed "
                       "to share everything in it" % a.path)
        root, page = target, None
    elif os.path.isfile(target):
        if a.share_dir:
            raise Fail("--share-dir takes a folder, not a file")
        root, page = os.path.dirname(target), target
    else:
        raise Fail("no such file or folder: %s" % a.path)
    if a.share_dir and root in refused_roots():
        raise Fail("refusing to share %s itself: put the files in their own folder" % root)

    bind = a.bind or lan_ip(a.for_ip)
    port = a.port
    if port is None:
        port = next((p for p in range(DEFAULT_PORT, DEFAULT_PORT + 50) if port_free(bind, p)), None)
        if port is None:
            raise Fail("no free port in %d-%d" % (DEFAULT_PORT, DEFAULT_PORT + 49))
    elif not port_free(bind, port):
        raise Fail("port %d is already in use on %s" % (port, bind))

    log = os.path.join(state_dir(), "%d.log" % port)
    args = [sys.executable, os.path.abspath(__file__), "_serve", root, "--port", str(port), "--bind", bind]
    if page:
        args += ["--page", page]
    if a.inject_fit:
        args.append("--inject-fit")
    with open(log, "ab") as lf:
        proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=lf, stderr=lf, start_new_session=True)
    for _ in range(50):
        rec = read_record(port)
        if rec and rec.get("pid") == proc.pid and port_listening(bind, port):
            break
        if proc.poll() is not None:
            raise Fail("server exited at once; see %s" % log)
        time.sleep(0.1)
    else:
        proc.terminate()
        raise Fail("server did not start listening on %s:%d; see %s" % (bind, port, log))

    url = "http://%s:%d/" % (bind, port)
    if page:
        from urllib.parse import quote
        n = len(file_allowlist(page)) - 1
        say("Sharing %s and %d file(s) it references; everything else in %s is 404"
            % (os.path.basename(page), n, root))
        say("URL:  %s%s" % (url, quote(os.path.basename(page))))
    else:
        say("Sharing everything in %s (--share-dir)" % root)
        say("URL:  %s<file>" % url)
    say("Log:  %s   (a GET from the device's IP there proves the cast loaded)" % log)
    say("PID:  %d   (stop it with: castctl.py stop --server %d)" % (proc.pid, port))
    return 0


def cmd_serve_child(a):
    """Runs in the background process started by `serve`."""
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    root = os.path.realpath(a.dir)
    page = os.path.realpath(a.page) if a.page else None
    fit = ""
    if a.inject_fit:
        with open(os.path.join(HERE, "tv-fit.js"), encoding="utf-8") as f:
            fit = '\n<script id="lan-cast-tv-fit">\n%s</script>\n' % f.read()

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kw):
            super().__init__(*args, directory=a.dir, **kw)

        def log_message(self, fmt, *args):
            sys.stderr.write("%s - [%s] %s\n" % (self.client_address[0], time.strftime("%H:%M:%S"), fmt % args))
            sys.stderr.flush()

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def allowed(self, path):
            full = os.path.realpath(self.translate_path(path))
            if page:
                # single-file mode: the page and what it references, re-read so edits show up
                return path != "/" and full in file_allowlist(page)
            return full == root or full.startswith(root + os.sep)

        def do_HEAD(self):
            if not self.allowed(urlsplit(self.path).path):
                self.send_error(404)
                return
            super().do_HEAD()

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/size":                       # the tv-fit beacon: logged, nothing to serve
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if not self.allowed(path):
                self.send_error(404)
                return
            if fit and path.lower().endswith((".html", ".htm")):
                full = self.translate_path(path)
                if os.path.isfile(full):
                    with open(full, encoding="utf-8", errors="replace") as f:
                        html = f.read()
                    i = html.lower().rfind("</body>")
                    html = html[:i] + fit + html[i:] if i >= 0 else html + fit
                    body = html.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
            super().do_GET()

    httpd = ThreadingHTTPServer((a.bind, a.port), Handler)
    httpd.daemon_threads = True
    write_record("lan-cast", a.bind, a.port, dir=root, page=page)
    sys.stderr.write("serving %s on http://%s:%d/%s\n" % (page or root, a.bind, a.port, " (tv-fit injected)" if fit else ""))
    sys.stderr.flush()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        remove_own_record(a.port)
    return 0


# ---------------------------------------------------------------- cast

def with_cache_bust(url, n=None):
    """Appends _cast=<n> to the query string as it is, keeping everything else (and the
    #fragment) byte for byte."""
    base, hash_, frag = url.partition("#")
    sep = "" if base.endswith(("?", "&")) else ("&" if "?" in base else "?")
    return "%s%s_cast=%d%s%s" % (base, sep, n if n is not None else int(time.time()), hash_, frag)


def cmd_cast(a):
    ours = served_by_us(a.url)
    url = with_cache_bust(a.url) if (ours or a.bust) else a.url
    verb = "cast" if a.media else "cast_site"
    wait = float(os.environ.get("CAST_STOP_WAIT", "2"))
    say("Stopping whatever session is running on %s" % a.device)
    run_catt(["-d", a.device, "stop"])            # a failed stop (nothing running) is fine
    time.sleep(wait)
    for attempt in (1, 2):
        say("Casting %s to %s with %s (attempt %d)" % (url, a.device, verb, attempt))
        code, out = run_catt(["-d", a.device, verb, url], capture=False)
        if code == 0:
            if ours:
                say("Accepted by the device. Verify in the server log: a GET from the device's IP "
                    "within a few seconds.")
            else:
                say("Accepted by the device; not verified. This URL isn't served here, so there is "
                    "no log: ask the viewer whether it shows%s." % (" and plays" if a.media else ""))
            return 0
        if attempt == 1 and "RequestTimeout" in out:
            say("The first cast timed out (common on a first cast); retrying once")
            continue
        last = (out.strip().splitlines() or ["no output"])[-1]
        raise Fail("%s failed: %s" % (verb, last))
    return 1


def cmd_passthrough(a):
    code, _ = run_catt(["-d", a.device, a.cmd], capture=False)
    if code != 0:
        raise Fail("catt %s exited %d" % (a.cmd, code))
    return 0


# ---------------------------------------------------------------- stop

def _listening_pids_proc(port):
    """Linux fallback without lsof: socket inodes in LISTEN state on `port`, mapped to PIDs."""
    inodes = set()
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(table) as f:
                next(f)
                for line in f:
                    cols = line.split()
                    if cols[3] == "0A" and int(cols[1].rsplit(":", 1)[1], 16) == port:
                        inodes.add(cols[9])
        except OSError:
            continue
    pids = set()
    for pid in filter(str.isdigit, os.listdir("/proc") if inodes else []):
        try:
            for fd in os.listdir("/proc/%s/fd" % pid):
                link = os.readlink("/proc/%s/fd/%s" % (pid, fd))
                if link.startswith("socket:[") and link[8:-1] in inodes:
                    pids.add(int(pid))
                    break
        except OSError:
            continue
    return pids


def listening_pids(port):
    """PIDs with a TCP socket LISTENing on `port`, or None if this can't be determined.
    Never matches on command lines."""
    if os.path.isdir("/proc/self/fd"):
        return _listening_pids_proc(port)
    if shutil.which("lsof"):
        r = subprocess.run(["lsof", "-nP", "-t", "-iTCP:%d" % port, "-sTCP:LISTEN"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        return {int(x) for x in r.stdout.split() if x.isdigit()}
    return None


def stop_server(port):
    """Stops the server on `port` only if its ownership record verifies. Raises Fail otherwise."""
    rec, problem = verify_record(port)
    if problem:
        if rec is not None and problem.startswith("stale"):
            try:
                os.remove(record_path(port))
            except OSError:
                pass
            problem += " (record removed)"
        raise Fail("not stopping anything on port %d: %s" % (port, problem))
    pid = int(rec["pid"])
    os.kill(pid, signal.SIGTERM)
    for _ in range(30):
        # gone, replaced, or no longer listening (an exited child its parent hasn't reaped yet)
        if proc_start_time(pid) != rec["start_time"] or pid not in (listening_pids(port) or set()):
            break
        time.sleep(0.1)
    else:
        raise Fail("pid %d is still listening on port %d after SIGTERM" % (pid, port))
    try:
        os.remove(record_path(port))
    except OSError:
        pass
    say("Stopped the %s server on port %d (pid %d)" % (rec.get("kind", "?"), port, pid))


def cmd_stop(a):
    if not a.device and a.server is None:
        raise Fail("give -d <device>, --server PORT, or both")
    failures = []
    if a.device:
        try:
            code, _ = run_catt(["-d", a.device, "stop"], capture=False)
            if code == 0:
                say("Stopped the cast on %s" % a.device)
            else:
                failures.append("catt stop exited %d" % code)
        except Fail as e:                          # e.g. catt missing: still stop the server
            failures.append(str(e))
    if a.server is not None:
        try:
            stop_server(a.server)
        except Fail as e:
            failures.append(str(e))
    if failures:
        raise Fail("; ".join(failures))
    return 0


# ---------------------------------------------------------------- main

def build_parser():
    ap = argparse.ArgumentParser(prog="castctl.py", description="Show a page or media on a Cast screen on the LAN.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("ensure", help="find catt, or install it into its own venv").set_defaults(fn=cmd_ensure)

    p = sub.add_parser("devices", help="scan for Cast devices")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_devices)

    p = sub.add_parser("lan-ip", help="this machine's address on the route to a device")
    p.add_argument("--for", dest="for_ip", metavar="DEVICE_IP")
    p.set_defaults(fn=cmd_lan_ip)

    p = sub.add_parser("serve", help="share one file (and what it references) on the LAN, in the background")
    p.add_argument("path", help="the file to share, or a folder with --share-dir")
    p.add_argument("--share-dir", action="store_true", help="share the whole folder (only after the user agrees)")
    p.add_argument("--for", dest="for_ip", metavar="DEVICE_IP", help="bind to the address on the route to this device")
    p.add_argument("--port", type=int)
    p.add_argument("--bind", help="address to listen on (default: the LAN IP)")
    p.add_argument("--inject-fit", action="store_true", help="insert tv-fit.js into served .html files")
    p.set_defaults(fn=cmd_serve)

    p = sub.add_parser("_serve")                  # internal: the background server itself
    p.add_argument("dir")
    p.add_argument("--page")
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--bind", required=True)
    p.add_argument("--inject-fit", action="store_true")
    p.set_defaults(fn=cmd_serve_child)

    p = sub.add_parser("cast", help="stop, wait, cast, retry once on timeout")
    p.add_argument("-d", "--device", required=True)
    p.add_argument("url")
    p.add_argument("--media", action="store_true", help="a video/audio/image URL: catt cast, not cast_site")
    p.add_argument("--bust", action="store_true", help="add _cast=<n> even though this URL isn't served here")
    p.set_defaults(fn=cmd_cast)

    for name in ("info", "status"):
        p = sub.add_parser(name, help="catt %s" % name)
        p.add_argument("-d", "--device", required=True)
        p.set_defaults(fn=cmd_passthrough)

    p = sub.add_parser("stop", help="stop the cast and/or a server this skill started")
    p.add_argument("-d", "--device")
    p.add_argument("--server", type=int, metavar="PORT", help="stop the server on PORT if its ownership record verifies")
    p.set_defaults(fn=cmd_stop)
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    try:
        return a.fn(a)
    except Fail as e:
        sys.stderr.write("castctl: %s\n" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
