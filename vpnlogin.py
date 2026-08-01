"""NUIST WebVPN SSO client.

Portions derived from airline233/Nuist-xsxk.
Copyright 2025-2026 airline233. Licensed under Apache-2.0.
Modified in 2026 by YoungUsing for this project's transport abstraction,
typing, error handling, and packaging. See LICENSES/Apache-2.0.txt and
THIRD_PARTY_NOTICES.md.

Adapted VPN login flow:
1) GET /enlink/sso/login and extract indexConfig.key
2) POST /enlink/sso/login/submit with AES-128-CBC password
"""
from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from typing import Optional

import requests
from Crypto.Cipher import AES
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/127.0.0.0 Safari/537.36"
)
DEFAULT_VPN_BASE = "https://client.vpn.nuist.edu.cn"
DEFAULT_WEBVPN_PREFIX = (
    "https://client.vpn.nuist.edu.cn/https/"
    "webvpn3315a96df5a2811a49489fcebfe8b135dece10c6255d04cc36c652f60ee89b3a/xsxk"
)


def _pkcs7_pad(data: bytes, block_size: int = 16) -> bytes:
    pad_len = block_size - (len(data) % block_size)
    return data + bytes([pad_len]) * pad_len


@dataclass
class NuistVPNClient:
    username: str
    password: str
    base_url: str = DEFAULT_VPN_BASE
    timeout: int = 20
    user_agent: str = DEFAULT_UA
    session: requests.Session = field(default_factory=requests.Session, init=False)
    _current_key: Optional[str] = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self.session.headers.update(
            {
                "User-Agent": self.user_agent,
                "Accept": (
                    "text/html,application/xhtml+xml,application/xml;q=0.9,"
                    "image/avif,image/webp,*/*;q=0.8"
                ),
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Connection": "keep-alive",
                "Upgrade-Insecure-Requests": "1",
            }
        )
        retry = Retry(
            total=3,
            backoff_factor=0.4,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET", "POST"),
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    def login_and_get_cookies(self) -> dict[str, str]:
        self._ensure_key()
        self._post_credentials()
        return {cookie.name: cookie.value for cookie in self.session.cookies}

    def _ensure_key(self) -> str:
        if self._current_key:
            return self._current_key
        response = self.session.get(f"{self.base_url}/enlink/sso/login", timeout=self.timeout)
        response.raise_for_status()
        key = self._extract_key_from_html(response.text)
        if not key:
            raise ValueError("Failed to extract VPN SSO key from login page")
        self._current_key = key
        return key

    def _post_credentials(self) -> None:
        assert self._current_key is not None
        key = self._current_key
        headers = {
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Origin": self.base_url,
            "Referer": f"{self.base_url}/enlink/sso/login",
            "X-Requested-With": "XMLHttpRequest",
            "User-Agent": self.user_agent,
        }
        form = {
            "username": self.username,
            "password": self._encrypt_password(self.password, key),
            "token": key,
            "language": "zh-CN,zh;q=0.9,en;q=0.8",
        }
        response = self.session.post(
            f"{self.base_url}/enlink/sso/login/submit",
            data=form,
            headers=headers,
            timeout=self.timeout,
        )
        response.raise_for_status()

    @staticmethod
    def _extract_key_from_html(html: str) -> Optional[str]:
        object_match = re.search(r"indexConfig\s*=\s*\{.*?\}", html, re.DOTALL)
        if not object_match:
            return None
        key_match = re.search(
            r"['\"]key['\"]\s*:\s*['\"]([^'\"\\]+)['\"]", object_match.group(0)
        )
        return key_match.group(1) if key_match else None

    @staticmethod
    def _encrypt_password(plaintext: str, key_str: str) -> str:
        key_bytes = key_str.encode("utf-8")
        iv_bytes = key_str[::-1].encode("utf-8")
        if len(key_bytes) != 16 or len(iv_bytes) != 16:
            raise ValueError("Expected a 16-byte AES-128 key and IV")
        cipher = AES.new(key_bytes, AES.MODE_CBC, iv=iv_bytes)
        ciphertext = cipher.encrypt(_pkcs7_pad(plaintext.encode("utf-8"), 16))
        return base64.b64encode(ciphertext).decode("utf-8")
