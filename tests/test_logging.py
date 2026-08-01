import logging
import unittest
from unittest.mock import patch

from legacy_app import main
from legacy_app.logging_config import redact, should_log_access, setup_logging


class LoggingConfigTests(unittest.TestCase):
    def test_should_log_access_filters_noisy_gets(self):
        self.assertFalse(should_log_access("GET", "/api/queue", 200))
        self.assertFalse(should_log_access("GET", "/api/status", 200))
        self.assertTrue(should_log_access("GET", "/api/status", 401))
        self.assertTrue(should_log_access("POST", "/api/login", 200))

    def test_redact_keeps_edges(self):
        self.assertEqual(redact("abcdefghij"), "abcd…ghij")
        self.assertEqual(redact(""), "-")

    def test_setup_logging_is_idempotent(self):
        setup_logging("INFO")
        setup_logging("WARNING")
        self.assertTrue(logging.getLogger().handlers)


class MainLoggingTests(unittest.TestCase):
    def setUp(self):
        main.app.config.update(TESTING=True)
        main._auth_contexts.clear()
        self.client = main.app.test_client()

    def test_login_logs_without_secrets(self):
        with patch.object(main, "getCaptcha", return_value=("img", "uuid")), \
             patch.object(main, "solve_captcha", return_value="abcd"), \
             patch.object(main, "login", return_value={"token": "secrettokenvalue", "student": {
            "XM": "测", "XH": "0001", "electiveBatchList": []
        }}), patch.object(main.logger, "info") as info:
            result = self.client.post(
                "/api/login",
                json={"loginname": "0001", "password": "secret-pass"},
            )
        self.assertEqual(result.status_code, 200)
        joined = " ".join(str(call) for call in info.call_args_list)
        self.assertIn("login ok", joined)
        self.assertNotIn("secret-pass", joined)
        self.assertNotIn("secrettokenvalue", joined)


if __name__ == "__main__":
    unittest.main()
