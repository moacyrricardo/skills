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
        os.mkdir(self.runtime)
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

    def test_cast_stops_then_cast_site_with_version(self):
        r = self.run_ctl("cast", "-d", "Living Room TV", "http://127.0.0.1:8765/page.html#3")
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = self.catt_calls()
        self.assertEqual(calls[0], ["-d", "Living Room TV", "stop"])
        self.assertEqual(calls[1][:3], ["-d", "Living Room TV", "cast_site"])
        self.assertRegex(calls[1][3], r"^http://127\.0\.0\.1:8765/page\.html\?v=\d+#3$")
        self.assertEqual(len(calls), 2)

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

    def test_with_version_replaces_an_existing_v(self):
        self.assertEqual(castctl.with_version("http://h/tv?v=1&poll=1#2", 7), "http://h/tv?poll=1&v=7#2")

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

    def test_serve_refuses_tmp_home_and_root(self):
        # In-process, with Popen replaced: if the refusal ever broke, nothing would be served.
        def no_spawn(*a, **kw):
            raise AssertionError("serve tried to start a server for a refused folder")
        real = castctl.subprocess.Popen
        castctl.subprocess.Popen = no_spawn
        self.addCleanup(setattr, castctl.subprocess, "Popen", real)
        for d in ("/tmp", os.path.expanduser("~"), "/"):
            a = castctl.build_parser().parse_args(["serve", d, "--bind", "127.0.0.1", "--port", "1"])
            with self.assertRaises(castctl.Fail) as e:
                castctl.cmd_serve(a)
            self.assertIn("refusing to serve", str(e.exception))

    def serve(self, name):
        d = os.path.join(self.tmp, name)
        os.mkdir(d)
        with open(os.path.join(d, "index.html"), "w") as f:
            f.write("<html><body><p>%s</p></body></html>" % name)
        port = free_port()
        r = self.run_ctl("serve", d, "--bind", "127.0.0.1", "--port", str(port), "--inject-fit")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.runtime, "lan-cast", "%d.json" % port)) as f:
            pid = json.load(f)["pid"]
        self.addCleanup(self._kill, pid)
        return port, pid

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

    def test_serve_injects_fit_and_stop_port_kills_only_that_listener(self):
        port_a, pid_a = self.serve("a")
        port_b, pid_b = self.serve("b")
        html = urllib.request.urlopen("http://127.0.0.1:%d/index.html" % port_a, timeout=5).read().decode()
        self.assertIn('id="lan-cast-tv-fit"', html)
        self.assertLess(html.find("lan-cast-tv-fit"), html.rfind("</body>"))
        with open(os.path.join(self.tmp, "a", "index.html")) as f:
            self.assertNotIn("tv-fit", f.read())           # the file on disk is untouched

        r = self.run_ctl("stop", "--port", str(port_a))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Stopped the server on port %d (pid %d)" % (port_a, pid_a), r.stdout)
        for _ in range(30):
            if not self.alive(pid_a):
                break
            time.sleep(0.1)
        self.assertFalse(self.alive(pid_a))
        self.assertTrue(self.alive(pid_b))
        self.assertTrue(castctl.port_listening("127.0.0.1", port_b))
        self.assertEqual(self.catt_calls(), [])           # no -d: catt isn't touched

    def test_listening_pids_proc_fallback_matches_lsof(self):
        port, pid = self.serve("c")
        self.assertIn(pid, castctl._listening_pids_proc(port))

    def test_stop_needs_a_device_or_a_port(self):
        r = self.run_ctl("stop")
        self.assertEqual(r.returncode, 1)
        self.assertIn("give -d <device>, --port N, or both", r.stderr)


if __name__ == "__main__":
    unittest.main()
