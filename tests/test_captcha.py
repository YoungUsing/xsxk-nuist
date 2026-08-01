import unittest
from unittest.mock import Mock, patch

from legacy_app import captcha


class CaptchaTests(unittest.TestCase):
    def test_valid_four_character_result(self):
        ocr = Mock()
        ocr.classification.return_value = "aB12"
        with patch.object(captcha, "_get_ocr", return_value=ocr):
            result = captcha.solve_captcha("data:image/png;base64,iVBORw0KGgo=")
        self.assertEqual(result, "aB12")

    def test_invalid_result_returns_none(self):
        ocr = Mock()
        ocr.classification.return_value = "too-long"
        with patch.object(captcha, "_get_ocr", return_value=ocr):
            result = captcha.solve_captcha("aGVsbG8=")
        self.assertIsNone(result)

    def test_invalid_base64_raises(self):
        with self.assertRaises(ValueError):
            captcha.solve_captcha("not base64")


if __name__ == "__main__":
    unittest.main()
