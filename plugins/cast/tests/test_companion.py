"""cast-present's companion server, run in-process on 127.0.0.1 with a random port.

    python3 -m unittest discover plugins/cast/tests
"""
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PLUGIN, "skills", "cast-present", "scripts"))
import companion  # noqa: E402

DECK = os.path.join(HERE, "fixtures", "deck", "deck.html")
TOKEN = "test-token"
LOG = []                 # the server's log lines, captured instead of written to stderr


def setUpModule():
    real = companion.Handler.log_message

    def capture(self, fmt, *args):
        LOG.append(fmt % args)
    companion.Handler.log_message = capture

    def restore():
        companion.Handler.log_message = real
    unittest.addModuleCleanup(restore)


class Server:
    """A companion on 127.0.0.1:<random>, serving in a thread."""

    def __init__(self, deck=DECK, **kw):
        kw.setdefault("token", TOKEN)
        self.httpd = companion.make_server(deck, "127.0.0.1", 0, **kw)
        self.app = self.httpd.app
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, args=(0.05,), daemon=True)
        self.thread.start()

    def close(self):
        self.app.stopping = True
        self.httpd.shutdown()
        self.httpd.server_close()

    def request(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            data = json.dumps(body).encode() if isinstance(body, dict) else body
            c.request(method, path, body=data, headers=headers or {})
            r = c.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            c.close()

    def get(self, path):
        return self.request("GET", path)

    def cmd(self, body, token=TOKEN, via="header"):
        headers = {"Content-Type": "application/json"}
        path = "/api/cmd"
        if token is not None and via == "header":
            headers["X-Cast-Token"] = token
        if token is not None and via == "query":
            path += "?k=" + token
        return self.request("POST", path, body, headers)

    def state(self):
        return json.loads(self.get("/api/state")[2])


class CompanionTest(unittest.TestCase):
    def setUp(self):
        self.s = Server()
        self.addCleanup(self.s.close)

    # -- deck parsing ---------------------------------------------------------

    def test_deck_has_8_slides_with_fallback_titles(self):
        code, _, body = self.s.get("/api/deck")
        self.assertEqual(code, 200)
        d = json.loads(body)
        self.assertEqual(d["title"], "Cast fixture deck")
        self.assertEqual([s["title"] for s in d["slides"]], [
            "Casting a deck to a TV",                      # h1
            "The server owns the clock",                   # h2
            "Phones drive, TVs follow",                    # h2
            "Agenda",                                      # aria-label
            "Next stops at the last slide",                # .big
            "A plain first paragraph carries the title",   # first <p> after .over
            "Beat 5",                                      # .over only
            "Slide 8",                                     # nothing at all
        ])
        self.assertEqual(d["slides"][4]["notes"], "")
        self.assertTrue(d["slides"][2]["notes"].startswith("The phone sends"))
        self.assertNotIn("static", d)                      # the allowlist stays on the server

    # -- navigation -----------------------------------------------------------

    def test_next_on_last_slide_stays_there(self):
        self.assertEqual(self.s.cmd({"action": "go", "n": 8})[0], 200)
        code, _, body = self.s.cmd({"action": "next"})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["slide"], 7)
        self.assertEqual(self.s.state()["slide"], 7)

    def test_prev_on_first_slide_stays_there(self):
        self.assertEqual(json.loads(self.s.cmd({"action": "prev"})[2])["slide"], 0)

    def test_tick_past_last_slide_loops_to_first(self):
        self.s.cmd({"action": "speed", "seconds": 2})
        self.s.cmd({"action": "go", "n": 8})
        self.s.cmd({"action": "play"})                     # restarts the 2 s timer on slide 8
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline and self.s.state()["slide"] != 0:
            time.sleep(0.1)
        st = self.s.state()
        self.assertEqual(st["slide"], 0)
        self.assertTrue(st["playing"])

    # -- token ----------------------------------------------------------------

    def test_cmd_without_token_is_403_and_logs_one_line(self):
        del LOG[:]
        code, _, body = self.s.cmd({"action": "next"}, token=None)
        self.assertEqual(code, 403)
        self.assertIn("token", json.loads(body)["error"])
        self.assertEqual([x for x in LOG if x.startswith("cmd")], ["cmd refused: missing or wrong token"])
        self.assertEqual(self.s.state()["slide"], 0)       # nothing moved

    def test_cmd_with_wrong_token_is_403(self):
        self.assertEqual(self.s.cmd({"action": "next"}, token="nope")[0], 403)

    def test_cmd_with_header_token_is_200(self):
        code, _, body = self.s.cmd({"action": "next"}, via="header")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["slide"], 1)

    def test_cmd_with_query_token_is_200(self):
        code, _, body = self.s.cmd({"action": "next"}, via="query")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["slide"], 1)

    def test_short_url_redirects_to_tokenised_remote(self):
        code, headers, _ = self.s.get("/r")
        self.assertEqual(code, 302)
        self.assertEqual(headers["Location"], "/remote?k=" + TOKEN)

    def test_random_token_per_run(self):
        a = companion.App(DECK, 15, False)
        b = companion.App(DECK, 15, False)
        self.assertGreaterEqual(len(a.token), 16)
        self.assertNotEqual(a.token, b.token)

    def test_read_only_endpoints_need_no_token(self):
        for path in ("/tv", "/remote", "/api/deck", "/api/state", "/size?w=959&h=539"):
            self.assertIn(self.s.get(path)[0], (200, 204), path)

    # -- static allowlist -----------------------------------------------------

    def test_referenced_file_is_served(self):
        code, headers, body = self.s.get("/img.svg")
        self.assertEqual(code, 200)
        self.assertIn("svg", headers["Content-Type"])
        self.assertIn(b"<svg", body)

    def test_unreferenced_sibling_is_404(self):
        self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(DECK), "secret.txt")))
        self.assertEqual(self.s.get("/secret.txt")[0], 404)

    def test_paths_outside_the_folder_are_404(self):
        for path in ("/../test_companion.py", "/..%2Ftest_companion.py", "/%2e%2e/test_companion.py"):
            self.assertEqual(self.s.get(path)[0], 404, path)

    def test_no_static_serves_nothing(self):
        s = Server(serve_static=False)
        self.addCleanup(s.close)
        for path in ("/img.svg", "/secret.txt", "/../test_companion.py"):
            self.assertEqual(s.get(path)[0], 404, path)

    def test_allowlist_follows_css_url_and_deck_edits(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copy(os.path.join(os.path.dirname(DECK), "img.svg"), tmp)
        with open(os.path.join(tmp, "other.svg"), "w") as f:
            f.write("<svg xmlns='http://www.w3.org/2000/svg'/>")
        deck = os.path.join(tmp, "deck.html")
        with open(deck, "w") as f:
            f.write('<style>.x{background:url("img.svg")}</style>'
                    '<section class="slide"><h2>One</h2></section></body>')
        s = Server(deck=deck)
        self.addCleanup(s.close)
        self.assertEqual(s.get("/img.svg")[0], 200)        # CSS url() in a <style> block
        self.assertEqual(s.get("/other.svg")[0], 404)
        with open(deck, "w") as f:
            f.write('<section class="slide"><h2>One</h2><img src="other.svg"></section></body>')
        os.utime(deck, (time.time() + 5, time.time() + 5))  # a new mtime, even on coarse clocks
        self.assertEqual(s.get("/other.svg")[0], 200)      # re-collected on change
        self.assertEqual(s.get("/img.svg")[0], 404)

    # -- protocol -------------------------------------------------------------

    def test_unknown_action_is_400(self):
        code, _, body = self.s.cmd({"action": "dance"})
        self.assertEqual(code, 400)
        self.assertIn("unknown action", json.loads(body)["error"])

    def test_bad_json_is_400(self):
        self.assertEqual(self.s.cmd(b"{not json")[0], 400)

    def test_sse_sends_retry_and_state_at_once(self):
        c = http.client.HTTPConnection("127.0.0.1", self.s.port, timeout=5)
        self.addCleanup(c.close)
        c.request("GET", "/api/events")
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Content-Type"), "text/event-stream")
        lines = [r.fp.readline().decode().rstrip("\n") for _ in range(5)]
        self.assertEqual(lines[0], "retry: 1000")
        self.assertEqual(lines[2], "event: state")
        self.assertTrue(lines[3].startswith("data: "))
        self.assertEqual(json.loads(lines[3][6:])["count"], 8)

    def test_tv_page_injects_fit_and_client_before_body_end(self):
        code, _, body = self.s.get("/tv")
        html = body.decode()
        self.assertEqual(code, 200)
        fit, client, end = html.find('id="companion-tv-fit"'), html.find('id="companion-tv-client"'), html.rfind("</body>")
        self.assertTrue(0 < fit < client < end)
        with open(DECK, encoding="utf-8") as f:
            self.assertNotIn("companion-tv", f.read())     # the file on disk is untouched

    def test_tv_fit_is_the_same_in_both_skills(self):
        a = os.path.join(PLUGIN, "skills", "lan-cast", "scripts", "tv-fit.js")
        b = os.path.join(PLUGIN, "skills", "cast-present", "scripts", "tv-fit.js")
        with open(a, "rb") as fa, open(b, "rb") as fb:
            self.assertEqual(fa.read(), fb.read(), "tv-fit.js copies drifted apart")


class OwnershipTest(unittest.TestCase):
    """The companion as a real process: it writes the ownership record lan-cast's stop checks."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = dict(os.environ, XDG_RUNTIME_DIR=self.tmp)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.rec = os.path.join(self.tmp, "lan-cast", "%d.json" % self.port)
        self.proc = subprocess.Popen(
            [sys.executable, os.path.join(PLUGIN, "skills", "cast-present", "scripts", "companion.py"),
             DECK, "--bind", "127.0.0.1", "--port", str(self.port), "--token", TOKEN],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(self.proc.wait)
        self.addCleanup(lambda: self.proc.poll() is None and self.proc.kill())
        self.addCleanup(self.proc.stdout.close)
        for _ in range(100):
            if os.path.exists(self.rec):
                break
            time.sleep(0.05)

    def test_start_writes_a_record_with_its_own_pid_and_sigterm_removes_it(self):
        with open(self.rec) as f:
            rec = json.load(f)
        self.assertEqual((rec["kind"], rec["pid"], rec["bind"], rec["port"]),
                         ("cast-present", self.proc.pid, "127.0.0.1", self.port))
        self.assertTrue(rec["start_time"])
        self.proc.terminate()
        self.proc.wait(timeout=5)
        self.assertFalse(os.path.exists(self.rec))

    def test_lan_cast_stop_server_stops_the_companion(self):
        castctl = os.path.join(PLUGIN, "skills", "lan-cast", "scripts", "castctl.py")
        r = subprocess.run([sys.executable, castctl, "stop", "--server", str(self.port)], env=self.env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Stopped the cast-present server on port %d" % self.port, r.stdout)
        self.assertIsNotNone(self.proc.wait(timeout=5))
        self.assertFalse(os.path.exists(self.rec))


if __name__ == "__main__":
    unittest.main()
