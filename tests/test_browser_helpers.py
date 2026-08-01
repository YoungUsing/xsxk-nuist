import os
import unittest
from unittest.mock import patch

from legacy_app import main


class BrowserHelperTests(unittest.TestCase):
    def test_public_url_maps_bind_all(self):
        self.assertEqual(main._public_url("0.0.0.0", 5000), "http://127.0.0.1:5000/")
        self.assertEqual(main._public_url("127.0.0.1", 5000), "http://127.0.0.1:5000/")

    def test_env_flag_default_and_parse(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("XSXK_OPEN_BROWSER", None)
            self.assertTrue(main._env_flag("XSXK_OPEN_BROWSER", True))
            self.assertFalse(main._env_flag("XSXK_OPEN_BROWSER", False))
            os.environ["XSXK_OPEN_BROWSER"] = "0"
            self.assertFalse(main._env_flag("XSXK_OPEN_BROWSER", True))
            os.environ["XSXK_OPEN_BROWSER"] = "yes"
            self.assertTrue(main._env_flag("XSXK_OPEN_BROWSER", False))


if __name__ == "__main__":
    unittest.main()
