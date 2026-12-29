"""lan-cast's castctl.py, with a fake `catt` on PATH that records its arguments.

Nothing here talks to a real Cast device or to the network beyond 127.0.0.1.

    python3 -m unittest discover plugins/cast/tests
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "skills", "lan-cast", "scripts")
CASTCTL = os.path.join(SCRIPTS, "castctl.py")
sys.path.insert(0, SCRIPTS)
import castctl  # noqa: E402

SCAN = textwrap.dedent("""\
    Scanning Chromecasts...
    10.0.0.11 - Living Room TV - Google Inc. Chromecast
    10.0.0.12 - Office Display - Google Inc. Google Nest Hub
    10.0.0.13 - Old Hub - Google Inc. Google Home Hub
    10.0.0.14 - Kitchen speaker - Google Inc. Google Nest Mini
    10.0.0.15 - Bedroom - Google Inc. Google Home
    10.0.0.16 - Stereo - Google Inc. Chromecast Audio
    10.0.0.11 - Whole house - Google Inc. Google Cast Group
    10.0.0.17 - Den - Google Inc. Nest Audio
    10.0.0.18 - TV - with - dashes - Google Inc. Google TV Streamer
""")

FAKE_CATT = textwrap.dedent("""\
    #!%s
    import json, os, sys
    with open(os.environ["FAKE_CATT_LOG"], "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\\n")
    flag = os.environ.get("FAKE_CATT_TIMEOUT_ONCE", "")
    if "cast_site" in sys.argv and flag and os.path.exists(flag):
        os.remove(flag)
        print("Casting ...")
        print("pychromecast.error.RequestTimeout: Execution of start app 84912283 timed out after 10.0 s.")
        sys.exit(1)
    if "cast_site" in sys.argv and os.environ.get("FAKE_CATT_FAIL"):
        print("Error: device not found")
        sys.exit(1)
    if sys.argv[-1:] == ["stop"] and os.environ.get("FAKE_CATT_STOP_FAIL"):
        print("Error: device unreachable")
        sys.exit(2)
    if sys.argv[1:] == ["scan"]:
        sys.stdout.write(os.environ.get("FAKE_CATT_SCAN", ""))
    sys.exit(0)
""") % sys.executable


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class CastctlTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        bindir = os.path.join(self.tmp, "bin")
        os.mkdir(bindir)
        catt = os.path.join(bindir, "catt")
        with open(catt, "w") as f:
            f.write(FAKE_CATT)
        os.chmod(catt, 0o755)
        self.log = os.path.join(self.tmp, "catt.log")
        self.flag = os.path.join(self.tmp, "timeout-once")
        self.runtime = os.path.join(self.tmp, "run")
        os.makedirs(os.path.join(self.runtime, "lan-cast"))
        # in-process calls (castctl.read_record, ...) must see the same state dir as the CLI
        old = os.environ.get("XDG_RUNTIME_DIR")
        os.environ["XDG_RUNTIME_DIR"] = self.runtime
        self.addCleanup(lambda: os.environ.__setitem__("XDG_RUNTIME_DIR", old) if old is not None
                        else os.environ.pop("XDG_RUNTIME_DIR", None))
        self.env = dict(os.environ,
                        PATH=bindir + os.pathsep + os.environ.get("PATH", ""),
                        FAKE_CATT_LOG=self.log, FAKE_CATT_TIMEOUT_ONCE=self.flag, FAKE_CATT_SCAN=SCAN,
                        CAST_STOP_WAIT="0", XDG_RUNTIME_DIR=self.runtime,
                        CAST_VENV=os.path.join(self.tmp, "venv"))

    def run_ctl(self, *args, env=None):
        return subprocess.run([sys.executable, CASTCTL] + list(args), env=env or self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30)

    def catt_calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(line) for line in f]

    # -- cast -----------------------------------------------------------------

    def test_cast_external_url_is_passed_verbatim(self):
        url = "http://media.example/watch?v=clip&poll=1#4"
        r = self.run_ctl("cast", "-d", "Living Room TV", url)
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = self.catt_calls()
        self.assertEqual(calls[0], ["-d", "Living Room TV", "stop"])
        self.assertEqual(calls[1], ["-d", "Living Room TV", "cast_site", url])
        self.assertEqual(len(calls), 2)
        self.assertIn("not verified", r.stdout)
        self.assertIn("ask the viewer", r.stdout)

    def test_cast_media_uses_catt_cast_and_asks_about_playback(self):
        url = "http://media.example/clip.mp4?sig=a%2Bb&exp=1"
        r = self.run_ctl("cast", "-d", "TV", url, "--media")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.catt_calls()[1], ["-d", "TV", "cast", url])
        self.assertIn("shows and plays", r.stdout)

    def test_cast_busts_cache_only_for_a_url_served_here(self):
        port, _ = self.serve("own")
        url = "http://127.0.0.1:%d/index.html?v=clip&poll=1#4" % port
        r = self.run_ctl("cast", "-d", "TV", url)
        self.assertEqual(r.returncode, 0, r.stderr)
        sent = self.catt_calls()[1][3]
        self.assertRegex(sent, r"^http://127\.0\.0\.1:%d/index\.html\?v=clip&poll=1&_cast=\d+#4$" % port)
        self.assertIn("Verify in the server log", r.stdout)

    def test_cast_bust_flag_opts_in_for_external_urls(self):
        r = self.run_ctl("cast", "-d", "TV", "http://h.example/p", "--bust")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(self.catt_calls()[1][3], r"^http://h\.example/p\?_cast=\d+$")

    def test_cast_retries_once_on_request_timeout(self):
        open(self.flag, "w").close()
        r = self.run_ctl("cast", "-d", "TV", "http://127.0.0.1:8765/x.html")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([c[2] for c in self.catt_calls()], ["stop", "cast_site", "cast_site"])
        self.assertIn("retrying once", r.stdout)

    def test_cast_does_not_retry_other_failures(self):
        env = dict(self.env, FAKE_CATT_FAIL="1")
        r = self.run_ctl("cast", "-d", "TV", "http://127.0.0.1:8765/x.html", env=env)
        self.assertEqual(r.returncode, 1)
        self.assertEqual([c[2] for c in self.catt_calls()], ["stop", "cast_site"])
        self.assertIn("castctl: cast_site failed: Error: device not found", r.stderr)

    def test_with_cache_bust_keeps_query_and_fragment_verbatim(self):
        b = castctl.with_cache_bust
        self.assertEqual(b("http://h/tv?v=1&poll=1#2", 7), "http://h/tv?v=1&poll=1&_cast=7#2")
        self.assertEqual(b("http://h/tv#2", 7), "http://h/tv?_cast=7#2")
        self.assertEqual(b("http://h/tv?", 7), "http://h/tv?_cast=7")
        self.assertEqual(b("http://h/a%20b?q=a+b&s=%2F", 7), "http://h/a%20b?q=a+b&s=%2F&_cast=7")

    # -- devices --------------------------------------------------------------

    def test_devices_json_marks_audio_models_not_screens(self):
        r = self.run_ctl("devices", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        devs = {d["name"]: d for d in json.loads(r.stdout)}
        screens = {n for n, d in devs.items() if d["screen"]}
        self.assertEqual(screens, {"Living Room TV", "Office Display", "Old Hub", "TV - with - dashes"})
        for name in ("Kitchen speaker", "Bedroom", "Stereo", "Whole house", "Den"):
            self.assertFalse(devs[name]["screen"], name)
        self.assertEqual(devs["Living Room TV"]["ip"], "10.0.0.11")
        self.assertEqual(devs["TV - with - dashes"]["model"], "Google Inc. Google TV Streamer")

    # -- ensure ---------------------------------------------------------------

    def test_ensure_finds_catt_on_path_without_installing(self):
        r = self.run_ctl("ensure")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(os.path.join(self.tmp, "bin", "catt"), r.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "venv")))

    def test_commands_fail_with_one_line_when_catt_missing(self):
        env = dict(self.env, PATH=os.path.dirname(sys.executable))
        r = self.run_ctl("info", "-d", "TV", env=env)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.strip().count("\n"), 0)
        self.assertIn("run `castctl.py ensure`", r.stderr)

    # -- serve / stop ---------------------------------------------------------

    def test_share_dir_refuses_tmp_home_and_root(self):
        # In-process, with Popen replaced: if the refusal ever broke, nothing would be served.
        def no_spawn(*a, **kw):
            raise AssertionError("serve tried to start a server for a refused folder")
        real = castctl.subprocess.Popen
        castctl.subprocess.Popen = no_spawn
        self.addCleanup(setattr, castctl.subprocess, "Popen", real)
        for d in ("/tmp", os.path.expanduser("~"), "/"):
            a = castctl.build_parser().parse_args(["serve", d, "--share-dir", "--bind", "127.0.0.1", "--port", "1"])
            with self.assertRaises(castctl.Fail) as e:
                castctl.cmd_serve(a)
            self.assertIn("refusing to share", str(e.exception))

    def test_serve_a_folder_needs_share_dir(self):
        d = os.path.join(self.tmp, "folder")
        os.mkdir(d)
        r = self.run_ctl("serve", d, "--bind", "127.0.0.1", "--port", str(free_port()))
        self.assertEqual(r.returncode, 1)
        self.assertIn("--share-dir", r.stderr)

    def serve(self, name, share_dir=False):
        d = os.path.join(self.tmp, name)
        os.makedirs(os.path.join(d, "img"))
        with open(os.path.join(d, "index.html"), "w") as f:
            f.write('<html><head><link rel="stylesheet" href="s.css"></head><body><p>%s</p>'
                    '<img src="img/a.svg"><a href="https://other.example/x">x</a></body></html>' % name)
        with open(os.path.join(d, "s.css"), "w") as f:
            f.write("body { background: url('img/bg.svg') }")
        for n in ("img/a.svg", "img/bg.svg", "other.txt", "img/unused.svg"):
            with open(os.path.join(d, n), "w") as f:
                f.write(n)
        port = free_port()
        target = d if share_dir else os.path.join(d, "index.html")
        args = ["serve", target, "--bind", "127.0.0.1", "--port", str(port), "--inject-fit"]
        r = self.run_ctl(*(args + (["--share-dir"] if share_dir else [])))
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.runtime, "lan-cast", "%d.json" % port)) as f:
            rec = json.load(f)
        self.addCleanup(self._kill, rec["pid"])
        return port, rec["pid"]

    def get(self, port, path, method="GET"):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            e.close()
            return e.code, ""

    @staticmethod
    def _kill(pid):
        try:
            os.kill(pid, 15)
        except ProcessLookupError:
            pass

    @staticmethod
    def alive(pid):
        """The server was started by castctl (not by us), so it is never our zombie to reap."""
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        try:
            with open("/proc/%d/stat" % pid) as f:
                return f.read().split(") ", 1)[1][0] != "Z"
        except OSError:
            return True

    def wait_dead(self, pid):
        for _ in range(30):
            if not self.alive(pid):
                return True
            time.sleep(0.1)
        return False

    def test_serve_file_shares_only_the_page_and_what_it_references(self):
        port, _ = self.serve("single")
        self.assertEqual(self.get(port, "/index.html")[0], 200)
        self.assertEqual(self.get(port, "/img/a.svg")[0], 200)
        self.assertEqual(self.get(port, "/s.css")[0], 200)
        self.assertEqual(self.get(port, "/img/bg.svg")[0], 200)        # referenced from the CSS
        for path in ("/other.txt", "/img/unused.svg", "/", "/img/", "/../catt.log"):
            self.assertEqual(self.get(port, path)[0], 404, path)
        self.assertEqual(self.get(port, "/other.txt", "HEAD")[0], 404)

    def test_share_dir_shares_the_sibling(self):
        port, _ = self.serve("whole", share_dir=True)
        self.assertEqual(self.get(port, "/other.txt"), (200, "other.txt"))

    def test_serve_injects_fit_and_writes_an_ownership_record(self):
        port, pid = self.serve("a")
        html = self.get(port, "/index.html")[1]
        self.assertIn('id="lan-cast-tv-fit"', html)
        self.assertLess(html.find("lan-cast-tv-fit"), html.rfind("</body>"))
        with open(os.path.join(self.tmp, "a", "index.html")) as f:
            self.assertNotIn("tv-fit", f.read())           # the file on disk is untouched
        rec = castctl.read_record(port)
        self.assertEqual((rec["kind"], rec["pid"], rec["bind"], rec["port"]), ("lan-cast", pid, "127.0.0.1", port))
        self.assertTrue(rec["start_time"])

    def test_stop_server_stops_only_the_recorded_server(self):
        port_a, pid_a = self.serve("a")
        port_b, pid_b = self.serve("b")
        r = self.run_ctl("stop", "--server", str(port_a))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Stopped the lan-cast server on port %d (pid %d)" % (port_a, pid_a), r.stdout)
        self.assertTrue(self.wait_dead(pid_a))
        self.assertIsNone(castctl.read_record(port_a))
        self.assertTrue(self.alive(pid_b))
        self.assertTrue(castctl.port_listening("127.0.0.1", port_b))
        self.assertEqual(self.catt_calls(), [])           # no -d: catt isn't touched

    def foreign_listener(self):
        """A listener this skill didn't start (a child of the test, like someone else's server)."""
        port = free_port()
        p = subprocess.Popen([sys.executable, "-c", "import socket,time;s=socket.socket();"
                              "s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);"
                              "s.bind(('127.0.0.1',%d));s.listen();time.sleep(60)" % port])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        for _ in range(50):
            if castctl.port_listening("127.0.0.1", port):
                break
            time.sleep(0.05)
        return port, p

    def write_rec(self, port, **rec):
        with open(os.path.join(self.runtime, "lan-cast", "%d.json" % port), "w") as f:
            json.dump(dict({"kind": "lan-cast", "bind": "127.0.0.1", "port": port}, **rec), f)

    def test_stop_refuses_without_a_record(self):
        port, p = self.foreign_listener()
        r = self.run_ctl("stop", "--server", str(port))
        self.assertEqual(r.returncode, 1)
        self.assertIn("no ownership record", r.stderr)
        self.assertIsNone(p.poll())                       # still running: nothing was signalled

    def test_stop_refuses_a_stale_record_and_removes_it(self):
        port, p = self.foreign_listener()
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        self.write_rec(port, pid=dead.pid, start_time="proc:1")
        r = self.run_ctl("stop", "--server", str(port))
        self.assertEqual(r.returncode, 1)
        self.assertIn("stale record", r.stderr)
        self.assertIsNone(p.poll())
        self.assertIsNone(castctl.read_record(port))

    def test_stop_refuses_a_reused_pid_with_another_start_time(self):
        port, p = self.foreign_listener()
        self.write_rec(port, pid=p.pid, start_time="proc:1")      # same PID, different process
        r = self.run_ctl("stop", "--server", str(port))
        self.assertEqual(r.returncode, 1)
        self.assertIn("different process", r.stderr)
        self.assertIsNone(p.poll())

    def test_stop_refuses_when_a_replacement_listener_holds_the_port(self):
        port, p = self.foreign_listener()
        bystander = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(60)"])
        self.addCleanup(bystander.wait)
        self.addCleanup(bystander.kill)
        # The recorded server is alive and genuine, but it isn't the one listening any more.
        self.write_rec(port, pid=bystander.pid, start_time=castctl.proc_start_time(bystander.pid))
        r = self.run_ctl("stop", "--server", str(port))
        self.assertEqual(r.returncode, 1)
        self.assertIn("is not the process listening", r.stderr)
        self.assertIsNone(p.poll())
        self.assertIsNone(bystander.poll())

    def test_stop_still_stops_the_server_when_the_device_stop_fails(self):
        port, pid = self.serve("d")
        env = dict(self.env, FAKE_CATT_STOP_FAIL="1")
        r = self.run_ctl("stop", "-d", "TV", "--server", str(port), env=env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("catt stop exited 2", r.stderr)
        self.assertTrue(self.wait_dead(pid))

    def test_stop_still_stops_the_server_when_catt_is_missing(self):
        port, pid = self.serve("e")
        env = dict(self.env, PATH=os.path.dirname(sys.executable))
        r = self.run_ctl("stop", "-d", "TV", "--server", str(port), env=env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("run `castctl.py ensure`", r.stderr)
        self.assertTrue(self.wait_dead(pid))

    def test_listening_pids_proc_fallback_finds_the_server(self):
        port, pid = self.serve("c")
        self.assertIn(pid, castctl._listening_pids_proc(port))

    def test_stop_needs_a_device_or_a_server(self):
        r = self.run_ctl("stop")
        self.assertEqual(r.returncode, 1)
        self.assertIn("give -d <device>, --server PORT, or both", r.stderr)


if __name__ == "__main__":
    unittest.main()
