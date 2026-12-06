"""Tests for the Pinggy / localhost.run SSH tunnel runner.

The live test talks to the real services and is skipped unless RUN_LIVE_TUNNEL_TESTS=1:
    RUN_LIVE_TUNNEL_TESTS=1 python -m unittest tests.test_ssh_tunnel -v
"""
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.request
from http.server import BaseHTTPRequestHandler

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app import ssh_tunnel, tunnel  # noqa: E402

PINGGY_BANNER = ("\x1b[32mAllocated port 3\x1b[0m\nhttps://dashboard.pinggy.io\n"
                 "You are not authenticated.\n"
                 "https://abcde-1-2-3-4.free.pinggy.net\nhttps://fghij-1-2-3-4.run.pinggy-free.link\n")
LHR_BANNER = ("Welcome to localhost.run!\nTo set up and manage custom domains go to https://admin.localhost.run/\n"
              "https://localhost.run/docs/\n\nabc123def456.app.lhr.life tunneled with tls termination, "
              "https://abc123def456.app.lhr.life\ncreate an account ... https://localhost.run/docs/forever-free/\n")


class ExtractUrlTests(unittest.TestCase):
    def test_pinggy_skips_its_own_site_and_returns_the_tunnel(self):
        self.assertEqual(ssh_tunnel.extract_url(PINGGY_BANNER, "pinggy"), "https://abcde-1-2-3-4.free.pinggy.net")

    def test_localhost_run_skips_admin_and_docs_links(self):
        self.assertEqual(ssh_tunnel.extract_url(LHR_BANNER, "localhost-run"), "https://abc123def456.app.lhr.life")

    def test_no_url_yet(self):
        self.assertIsNone(ssh_tunnel.extract_url("Welcome\nhttps://localhost.run/docs/\n", "localhost-run"))
        self.assertIsNone(ssh_tunnel.extract_url("", "pinggy"))

    def test_lookalike_hosts_are_not_treated_as_the_providers_own(self):
        self.assertEqual(ssh_tunnel.extract_url("https://evilpinggy.io/x https://real.example.net", "pinggy"),
                         "https://evilpinggy.io")


class ModeTests(unittest.TestCase):
    def test_aliases_and_admin_lock(self):
        for raw, want in (("pinggy", "pinggy"), ("PINGGY", "pinggy"), ("localhost.run", "localhost-run"),
                          ("localhostrun", "localhost-run"), ("lhr", "localhost-run")):
            with unittest.mock.patch.dict(os.environ, {"TUNNEL": raw}):
                self.assertEqual(tunnel.mode(), want)
                self.assertTrue(tunnel.admin_local_only())

    def test_url_file_is_read_and_validated(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "u")
            with unittest.mock.patch.object(tunnel, "SSH_URL_FILE", path), \
                    unittest.mock.patch.dict(os.environ, {"TUNNEL": "pinggy"}, clear=False):
                os.environ.pop("PUBLIC_URL", None)
                self.assertIsNone(tunnel.public_url())
                open(path, "w").write("javascript:alert(1)\n")
                self.assertIsNone(tunnel.public_url(), "only https URLs are ever shown")
                open(path, "w").write("https://x.free.pinggy.net\n")
                self.assertEqual(tunnel.public_url(), "https://x.free.pinggy.net")

    def test_tunnel_traffic_is_recognised_by_the_address_it_arrived_on(self):
        self.assertTrue(tunnel.via_internet({}, ("127.0.0.2", 8080)))
        self.assertFalse(tunnel.via_internet({}, ("127.0.0.1", 8080)))
        self.assertFalse(tunnel.via_internet({"host": "localhost"}, ("172.17.0.2", 8080)))
        self.assertTrue(tunnel.via_internet({"x-forwarded-for": "1.1.1.1"}, ("172.17.0.2", 8080)))


class AsyncsshContractTests(unittest.TestCase):
    """The runner relies on two private asyncssh methods; fail loudly if an upgrade changes them."""

    def test_private_hooks_still_exist(self):
        import inspect
        from asyncssh.channel import SSHClientChannel
        self.assertTrue(inspect.iscoroutinefunction(SSHClientChannel._make_request))
        params = inspect.signature(SSHClientChannel._send_request).parameters
        self.assertIn("want_reply", params)
        self.assertIs(params["want_reply"].default, False)

    def test_shell_request_is_sent_without_waiting_for_a_reply(self):
        import asyncio
        from asyncssh.channel import SSHClientChannel
        original = SSHClientChannel._make_request
        self.addCleanup(setattr, SSHClientChannel, "_make_request", original)
        ssh_tunnel._allow_shell_without_reply()

        class Fake:
            _send_chan = 1
            sent = []

            def _send_request(self, request, *args, want_reply=False):
                self.sent.append((request, want_reply))

        result = asyncio.run(SSHClientChannel._make_request(Fake(), b"shell"))
        self.assertTrue(result)
        self.assertEqual(Fake.sent, [(b"shell", False)])


@unittest.skipUnless(os.environ.get("RUN_LIVE_TUNNEL_TESTS") == "1", "set RUN_LIVE_TUNNEL_TESTS=1 to hit the real services")
class LiveTunnelTests(unittest.TestCase):
    PORT = 18997

    def _serve(self):
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *a):
                pass

        socketserver.TCPServer.allow_reuse_address = True
        srv = socketserver.TCPServer(("127.0.0.1", self.PORT), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)

    def _run(self, provider):
        self._serve()
        with tempfile.TemporaryDirectory() as d:
            url_file = os.path.join(d, "url")
            proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "app", "ssh_tunnel.py"), provider,
                                     "127.0.0.1", str(self.PORT), url_file],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.addCleanup(proc.kill)
            deadline = time.time() + 40
            while time.time() < deadline and not os.path.exists(url_file):
                time.sleep(0.5)
            self.assertTrue(os.path.exists(url_file), f"{provider}: no public URL within 40 s")
            url = open(url_file).read().strip()
            self.assertTrue(url.startswith("https://"), url)
            for _ in range(10):
                try:
                    body = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "t"}), timeout=15).read()
                    self.assertEqual(body, b"ok")
                    return
                except Exception:
                    time.sleep(2)
            self.fail(f"{provider}: public URL never answered")

    def test_pinggy(self):
        self._run("pinggy")

    def test_localhost_run(self):
        self._run("localhost-run")


if __name__ == "__main__":
    unittest.main()
