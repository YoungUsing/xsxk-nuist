import base64
import re
import threading
from typing import Optional


_ocr = None
_ocr_lock = threading.Lock()
_classification_lock = threading.Lock()
_CAPTCHA_PATTERN = re.compile(r"^[A-Za-z0-9]{4}$")


def _get_ocr():
    global _ocr
    if _ocr is None:
        with _ocr_lock:
            if _ocr is None:
                import ddddocr

                _ocr = ddddocr.DdddOcr(show_ad=False)
    return _ocr


def decode_captcha_image(captcha_data: str) -> bytes:
    if not isinstance(captcha_data, str) or not captcha_data:
        raise ValueError("验证码图片为空")
    payload = captcha_data.split(",", 1)[-1]
    try:
        return base64.b64decode(payload, validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("验证码图片不是有效 Base64") from exc


def solve_captcha(captcha_data: str) -> Optional[str]:
    image = decode_captcha_image(captcha_data)
    try:
        with _classification_lock:
            value = str(_get_ocr().classification(image)).strip()
    except Exception:
        return None
    return value if _CAPTCHA_PATTERN.fullmatch(value) else None
