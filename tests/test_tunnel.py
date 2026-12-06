import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import tunnel  # noqa: E402


def env(**kw):
    base = {k: v for k, v in os.environ.items() if k not in ("TUNNEL", "PUBLIC_URL", "ADMIN_LOCAL_ONLY", "NGROK_DOMAIN")}
    base.update(kw)
    return mock.patch.dict(os.environ, base, clear=True)


class TunnelTests(unittest.TestCase):
    def test_mode_normalisation(self):
        for raw, want in (("", "none"), ("none", "none"), ("NGROK", "ngrok"), ("cloudflare", "cloudflare"),
                          ("quick", "cloudflare-quick"), ("trycloudflare", "cloudflare-quick"),
                          ("cloudflare-quick", "cloudflare-quick"), ("bogus", "none")):
            with env(TUNNEL=raw):
                self.assertEqual(tunnel.mode(), want, raw)

    def test_admin_is_locked_to_local_only_when_a_tunnel_is_active(self):
        with env():
            self.assertFalse(tunnel.admin_local_only())
        with env(TUNNEL="ngrok"):
            self.assertTrue(tunnel.admin_local_only())
        with env(TUNNEL="ngrok", ADMIN_LOCAL_ONLY="false"):
            self.assertFalse(tunnel.admin_local_only())
        with env(ADMIN_LOCAL_ONLY="true"):
            self.assertTrue(tunnel.admin_local_only())

    def test_internet_traffic_is_recognised_by_forwarding_headers(self):
        self.assertTrue(tunnel.via_internet({"x-forwarded-for": "1.2.3.4"}))
        self.assertTrue(tunnel.via_internet({"cf-connecting-ip": "1.2.3.4"}))
        self.assertTrue(tunnel.via_internet({"x-forwarded-host": "x.ngrok.app"}))
        self.assertFalse(tunnel.via_internet({"host": "localhost:8080", "authorization": "Basic x"}))

    def test_quick_tunnel_url_is_read_from_the_cloudflared_log(self):
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as fh:
            fh.write("INF Requesting new quick Tunnel\nINF |  https://old-name-here.trycloudflare.com  |\n"
                     "INF |  https://brave-green-fox-1.trycloudflare.com  |\nINF api.trycloudflare.com ignored\n")
        self.addCleanup(os.remove, fh.name)
        with env(TUNNEL="cloudflare-quick"), mock.patch.object(tunnel, "QUICK_LOG", fh.name):
            self.assertEqual(tunnel.public_url(), "https://brave-green-fox-1.trycloudflare.com")

    def test_public_url_override_and_missing_log(self):
        with env(TUNNEL="cloudflare", PUBLIC_URL="https://db.example.com/"):
            self.assertEqual(tunnel.public_url(), "https://db.example.com")
        with env(TUNNEL="cloudflare-quick"), mock.patch.object(tunnel, "QUICK_LOG", os.path.join(tempfile.gettempdir(), "nope.log")):
            self.assertIsNone(tunnel.public_url())
        with env():
            self.assertIsNone(tunnel.public_url())


if __name__ == "__main__":
    unittest.main()
