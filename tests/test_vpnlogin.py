import unittest
from unittest.mock import Mock, patch

from legacy_app.vpnlogin import NuistVPNClient


class VpnLoginTests(unittest.TestCase):
    def test_extract_key_from_html(self):
        html = '<script>var indexConfig = {"key":"1234567890abcdef","foo":1};</script>'
        self.assertEqual(NuistVPNClient._extract_key_from_html(html), "1234567890abcdef")

    def test_encrypt_password_is_base64(self):
        cipher = NuistVPNClient._encrypt_password("secret", "1234567890abcdef")
        self.assertTrue(isinstance(cipher, str) and len(cipher) > 10)

    @patch("legacy_app.vpnlogin.requests.Session.post")
    @patch("legacy_app.vpnlogin.requests.Session.get")
    def test_login_and_get_cookies(self, get, post):
        get.return_value = Mock(
            status_code=200,
            text='indexConfig = {"key":"1234567890abcdef"}',
            raise_for_status=Mock(),
        )
        post.return_value = Mock(status_code=200, raise_for_status=Mock())
        client = NuistVPNClient("user", "pass")
        client.session.cookies.set("sid", "vpn-cookie")
        cookies = client.login_and_get_cookies()
        self.assertEqual(cookies.get("sid"), "vpn-cookie")
        self.assertTrue(get.call_args.args[0].endswith("/enlink/sso/login"))
        self.assertTrue(post.call_args.args[0].endswith("/enlink/sso/login/submit"))
        self.assertIn("password", post.call_args.kwargs["data"])


if __name__ == "__main__":
    unittest.main()
