#!/usr/bin/env python3
"""castctl: show a page or media on a Google Cast screen on the LAN, through catt.

    python3 castctl.py ensure
    python3 castctl.py devices [--json]
    python3 castctl.py lan-ip [--for <device-ip>]
    python3 castctl.py serve <dir> [--port N] [--bind IP] [--inject-fit]
    python3 castctl.py cast -d <device> <url>
    python3 castctl.py info -d <device>
    python3 castctl.py status -d <device>
    python3 castctl.py stop [-d <device>] [--port N]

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
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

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


# ---------------------------------------------------------------- serve

def state_dir():
    base = os.environ.get("XDG_RUNTIME_DIR") or os.path.join(tempfile.gettempdir(), "lan-cast-%d" % os.getuid())
    d = os.path.join(base, "lan-cast")
    os.makedirs(d, exist_ok=True)
    return d


def refused_roots():
    roots = {"/", os.path.expanduser("~"), "/tmp", tempfile.gettempdir()}
    return {os.path.realpath(r) for r in roots}


def cmd_serve(a):
    d = os.path.realpath(a.dir)
    if not os.path.isdir(d):
        raise Fail("not a directory: %s" % a.dir)
    if d in refused_roots():
        raise Fail("refusing to serve %s itself: put the files in their own folder" % d)
    bind = a.bind or lan_ip()
    port = a.port
    if port is None:
        port = next((p for p in range(DEFAULT_PORT, DEFAULT_PORT + 50) if port_free(bind, p)), None)
        if port is None:
            raise Fail("no free port in %d-%d" % (DEFAULT_PORT, DEFAULT_PORT + 49))
    elif not port_free(bind, port):
        raise Fail("port %d is already in use on %s" % (port, bind))

    log = os.path.join(state_dir(), "%d.log" % port)
    args = [sys.executable, os.path.abspath(__file__), "_serve", d, "--port", str(port), "--bind", bind]
    if a.inject_fit:
        args.append("--inject-fit")
    with open(log, "ab") as lf:
        proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=lf, stderr=lf, start_new_session=True)
    for _ in range(50):
        if port_listening(bind, port):
            break
        if proc.poll() is not None:
            raise Fail("server exited at once; see %s" % log)
        time.sleep(0.1)
    else:
        raise Fail("server did not start listening on %s:%d; see %s" % (bind, port, log))

    url = "http://%s:%d/" % (bind, port)
    with open(os.path.join(state_dir(), "%d.json" % port), "w") as f:
        json.dump({"pid": proc.pid, "port": port, "bind": bind, "dir": d, "url": url, "log": log}, f)
    say("Serving %s" % d)
    say("URL:  %s<file>" % url)
    say("Log:  %s   (a GET from the device's IP there proves the cast loaded)" % log)
    say("PID:  %d   (stop it with: castctl.py stop --port %d)" % (proc.pid, port))
    return 0


def cmd_serve_child(a):
    """Runs in the background process started by `serve`."""
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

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

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/size":                       # the tv-fit beacon: logged, nothing to serve
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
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
    sys.stderr.write("serving %s on http://%s:%d/%s\n" % (a.dir, a.bind, a.port, " (tv-fit injected)" if fit else ""))
    sys.stderr.flush()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
    return 0


# ---------------------------------------------------------------- cast

def with_version(url, v=None):
    """Adds (or replaces) ?v=<n> so the receiver doesn't reuse a cached copy. Keeps the #fragment."""
    u = urlsplit(url)
    q = [(k, val) for k, val in parse_qsl(u.query, keep_blank_values=True) if k != "v"]
    q.append(("v", str(v if v is not None else int(time.time()))))
    return urlunsplit((u.scheme, u.netloc, u.path, urlencode(q), u.fragment))


def cmd_cast(a):
    url = with_version(a.url)
    wait = float(os.environ.get("CAST_STOP_WAIT", "2"))
    say("Stopping whatever DashCast session is running on %s" % a.device)
    run_catt(["-d", a.device, "stop"])            # a failed stop (nothing running) is fine
    time.sleep(wait)
    for attempt in (1, 2):
        say("Casting %s to %s (attempt %d)" % (url, a.device, attempt))
        code, out = run_catt(["-d", a.device, "cast_site", url], capture=False)
        if code == 0:
            say("Cast sent. Verify it in the server log: a GET from the device's IP within a few seconds.")
            return 0
        if attempt == 1 and "RequestTimeout" in out:
            say("The first cast timed out (common on a first cast); retrying once")
            continue
        last = (out.strip().splitlines() or ["no output"])[-1]
        raise Fail("cast_site failed: %s" % last)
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
    """PIDs with a TCP socket LISTENing on `port`. Never matches on command lines."""
    if shutil.which("lsof"):
        r = subprocess.run(["lsof", "-t", "-iTCP:%d" % port, "-sTCP:LISTEN"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        return {int(x) for x in r.stdout.split() if x.isdigit()}
    return _listening_pids_proc(port)


def kill_port(port):
    pids = listening_pids(port) - {os.getpid()}
    if not pids:
        say("Nothing is listening on port %d" % port)
        return
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    for _ in range(30):
        if not listening_pids(port):
            break
        time.sleep(0.1)
    else:
        raise Fail("port %d is still in use after SIGTERM to %s" % (port, sorted(pids)))
    try:
        os.remove(os.path.join(state_dir(), "%d.json" % port))
    except OSError:
        pass
    say("Stopped the server on port %d (pid %s)" % (port, ", ".join(map(str, sorted(pids)))))


def cmd_stop(a):
    if not a.device and a.port is None:
        raise Fail("give -d <device>, --port N, or both")
    failed = None
    if a.device:
        code, out = run_catt(["-d", a.device, "stop"], capture=False)
        if code == 0:
            say("Stopped the cast on %s" % a.device)
        else:
            failed = "catt stop exited %d" % code
    if a.port is not None:
        kill_port(a.port)
    if failed:
        raise Fail(failed)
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

    p = sub.add_parser("serve", help="serve a folder on the LAN in the background")
    p.add_argument("dir")
    p.add_argument("--port", type=int)
    p.add_argument("--bind", help="address to listen on (default: the LAN IP)")
    p.add_argument("--inject-fit", action="store_true", help="insert tv-fit.js into served .html files")
    p.set_defaults(fn=cmd_serve)

    p = sub.add_parser("_serve")                  # internal: the background server itself
    p.add_argument("dir")
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--bind", required=True)
    p.add_argument("--inject-fit", action="store_true")
    p.set_defaults(fn=cmd_serve_child)

    p = sub.add_parser("cast", help="stop, wait, cast_site with ?v=, retry once on timeout")
    p.add_argument("-d", "--device", required=True)
    p.add_argument("url")
    p.set_defaults(fn=cmd_cast)

    for name in ("info", "status"):
        p = sub.add_parser(name, help="catt %s" % name)
        p.add_argument("-d", "--device", required=True)
        p.set_defaults(fn=cmd_passthrough)

    p = sub.add_parser("stop", help="stop the cast and/or the server on a port")
    p.add_argument("-d", "--device")
    p.add_argument("--port", type=int)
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
