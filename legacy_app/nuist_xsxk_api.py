import base64
import json
import re
import time
from contextvars import ContextVar
from typing import Any, Optional, Tuple

import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

from legacy_app.vpnlogin import DEFAULT_WEBVPN_PREFIX, NuistVPNClient


DIRECT_BASE_URL = "https://xsxk.nuist.edu.cn/xsxk"
WEBVPN_BASE_URL = DEFAULT_WEBVPN_PREFIX
BASE_URL = DIRECT_BASE_URL
REQUEST_TIMEOUT = 10
TIME_SYNC_TIMEOUT = 2
_transport: ContextVar[Optional["XsxkTransport"]] = ContextVar("xsxk_transport", default=None)
SUPPORTED_TEACHING_CLASS_TYPES = {
    "XGKC",
    "FANKC",
    "ALLKC",
    "FAWKC",
    "TJKC",
    "CXKC",
    "TYKC",
}
RETRYABLE_MESSAGES = ("暂未开始", "系统繁忙", "稍后", "队列拥堵", "请求频繁", "超时")
AUTH_MESSAGES = ("未登录", "登录失效", "认证失败", "token失效", "token过期")


class XsxkTransport:
    """HTTP transport for direct campus access or WebVPN."""

    def __init__(self, use_vpn: bool = False, session: Optional[requests.Session] = None) -> None:
        self.use_vpn = bool(use_vpn)
        self.base_url = WEBVPN_BASE_URL if self.use_vpn else DIRECT_BASE_URL
        self.session = session or requests.Session()
        self.vpn_client: Optional[NuistVPNClient] = None

    def url(self, path: str) -> str:
        path = path if path.startswith("/") else f"/{path}"
        if self.use_vpn:
            return f"{self.base_url}{path}?enlink-vpn"
        return f"{self.base_url}{path}"

    def request(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        kwargs.setdefault("timeout", REQUEST_TIMEOUT)
        return self.session.request(method, self.url(path), **kwargs)

    def get(self, path: str, **kwargs: Any) -> requests.Response:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> requests.Response:
        return self.request("POST", path, **kwargs)

    def establish_vpn(self, username: str, password: str) -> None:
        client = NuistVPNClient(username=username, password=password)
        cookies = client.login_and_get_cookies()
        self.session.cookies.update(cookies)
        self.vpn_client = client
        self.session.get(self.base_url, timeout=REQUEST_TIMEOUT)


def get_transport() -> XsxkTransport:
    current = _transport.get()
    return current if current is not None else XsxkTransport(use_vpn=False)


def use_transport(transport: Optional[XsxkTransport]):
    return _transport.set(transport)


def reset_transport(token) -> None:
    _transport.reset(token)


def _browser_headers() -> dict[str, str]:
    transport = get_transport()
    origin = transport.base_url.rsplit("/xsxk", 1)[0]
    return {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Origin": origin,
        "Referer": f"{transport.base_url}/elective/index.html",
    }


def _safe_json(response: requests.Response) -> Optional[dict[str, Any]]:
    try:
        result = response.json()
    except (requests.exceptions.JSONDecodeError, json.JSONDecodeError, ValueError):
        return None
    return result if isinstance(result, dict) else None


def getSRVTime() -> Tuple[Optional[int], Optional[int]]:
    try:
        response = get_transport().post("/web/now", timeout=TIME_SYNC_TIMEOUT)
        response.raise_for_status()
        result = _safe_json(response)
        if not result or result.get("code") != 200:
            return None, None
        data = result.get("data") or {}
        current_time = data.get("currentTime")
        online_count = data.get("onlineCount")
        if isinstance(current_time, (int, float)) and isinstance(online_count, int):
            return int(current_time), online_count
    except requests.RequestException:
        pass
    return None, None


def getCaptcha() -> tuple[str, str]:
    try:
        response = get_transport().post("/auth/captcha")
        response.raise_for_status()
    except requests.RequestException as exc:
        raise ConnectionError(f"获取验证码失败: {exc}") from exc

    content_type = (response.headers.get("Content-Type") or "").lower()
    body_prefix = (response.text or "")[:80].lstrip().lower()
    if "text/html" in content_type or body_prefix.startswith("<!doctype") or body_prefix.startswith("<html"):
        vpn_hint = "（若使用 WebVPN，请先完成 VPN 登录再获取验证码）" if get_transport().use_vpn else ""
        raise ValueError(f"验证码接口返回了网页而非 JSON{vpn_hint}")

    result = _safe_json(response)
    if not result:
        raise ValueError("验证码响应不是有效 JSON")
    if result.get("code") != 200:
        raise RuntimeError(result.get("msg") or "获取验证码失败")
    data = result.get("data") or {}
    captcha = data.get("captcha")
    uuid = data.get("uuid")
    if not isinstance(captcha, str) or not captcha or not isinstance(uuid, str) or not uuid:
        raise ValueError("验证码响应缺少图片或 UUID")
    # data URI or raw base64 both accepted by OCR path
    if "base64" not in captcha.lower() and len(captcha) < 32:
        raise ValueError("验证码图片数据异常")
    return captcha, uuid


def aes_ecb_encrypt(text: str, key: str) -> str:
    key_bytes = key.encode("utf-8")
    if len(key_bytes) not in (16, 24, 32):
        raise ValueError("AES 密钥长度无效")
    cipher = AES.new(key_bytes, AES.MODE_ECB)
    encrypted = cipher.encrypt(pad(text.encode("utf-8"), AES.block_size))
    return base64.b64encode(encrypted).decode("ascii")


def get_aes_key() -> str:
    headers = _browser_headers()
    headers["Accept"] = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
    try:
        response = get_transport().get("/profile/index.html", headers=headers)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise ConnectionError(f"获取 AES 密钥失败: {exc}") from exc

    match = re.search(
        r"loginVue\.loginForm\.aesKey\s*=\s*['\"]([^'\"]+)['\"]", response.text
    )
    if not match:
        raise ValueError("未在登录页面找到 AES 密钥")
    key = match.group(1)
    if len(key.encode("utf-8")) not in (16, 24, 32):
        raise ValueError("登录页面返回的 AES 密钥长度无效")
    return key


def login(loginname: str, password: str, captcha: str, uuid: str) -> dict[str, Any]:
    if not all(isinstance(value, str) and value for value in (loginname, password, captcha, uuid)):
        raise ValueError("登录参数不完整")

    data = {
        "loginname": loginname,
        "password": aes_ecb_encrypt(password, get_aes_key()),
        "captcha": captcha,
        "uuid": uuid,
    }
    headers = _browser_headers()
    headers["Content-Type"] = "application/x-www-form-urlencoded"
    headers["Referer"] = f"{get_transport().base_url}/profile/index.html"
    try:
        response = get_transport().post("/auth/login", headers=headers, data=data)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise ConnectionError(f"登录请求失败: {exc}") from exc

    result = _safe_json(response)
    if not result:
        raise ValueError("登录响应不是有效 JSON")
    if result.get("code") != 200:
        raise RuntimeError(result.get("msg") or "登录失败")
    login_data = result.get("data")
    if not isinstance(login_data, dict) or not login_data.get("token"):
        raise ValueError("登录响应缺少令牌")
    return login_data


def _parse_profile_batch_id(html: str) -> Optional[str]:
    if not isinstance(html, str) or not html:
        return None
    marker = "var batch"
    marker_index = html.find(marker)
    if marker_index < 0:
        # Some pages use "var batch =" with flexible spacing.
        match = re.search(r"var\s+batch\s*=", html)
        if not match:
            return None
        marker_index = match.start()
    object_index = html.find("{", marker_index)
    if object_index < 0:
        return None
    try:
        batch, _ = json.JSONDecoder().raw_decode(html[object_index:])
    except json.JSONDecodeError:
        return None
    if not isinstance(batch, dict):
        return None
    code = batch.get("code")
    return code if isinstance(code, str) and code else None


def login_with_token(auth_token: str) -> dict[str, Any]:
    """Resume a session from an existing Authorization token (skip password login)."""
    if not isinstance(auth_token, str) or not auth_token.strip():
        raise ValueError("令牌不能为空")
    token = auth_token.strip()
    headers = _browser_headers()
    headers["Authorization"] = token
    headers["Content-Type"] = "application/x-www-form-urlencoded"

    batch_id = None
    profile_headers = _browser_headers()
    profile_headers["Accept"] = (
        "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
    )
    try:
        profile_response = get_transport().get(
            "/profile/index.html", headers=profile_headers
        )
        profile_response.raise_for_status()
        batch_id = _parse_profile_batch_id(profile_response.text)
    except requests.RequestException:
        # Profile prefetch is best-effort; /elective/user may still succeed.
        pass

    data = {"batchId": batch_id} if batch_id else {}
    try:
        response = get_transport().post("/elective/user", headers=headers, data=data)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise ConnectionError(f"令牌登录失败: {exc}") from exc

    result = _safe_json(response)
    if not result:
        raise ValueError("令牌登录响应不是有效 JSON")
    if result.get("code") != 200:
        raise RuntimeError(result.get("msg") or "令牌无效或已过期")
    payload = result.get("data")
    if not isinstance(payload, dict):
        raise ValueError("令牌登录响应缺少用户数据")
    student = payload.get("student")
    if not isinstance(student, dict):
        raise ValueError("令牌登录响应缺少学生信息")
    if not student.get("XH"):
        raise ValueError("令牌登录响应缺少学号")
    merged = {k: v for k, v in payload.items() if k != "student"}
    merged["token"] = token
    merged["student"] = student
    return merged


def refreshBatchList(auth_token: str, batch_id: str) -> dict[str, Any]:
    headers = _browser_headers()
    headers.update(
        {
            "Authorization": auth_token,
            "Content-Type": "application/x-www-form-urlencoded",
        }
    )
    try:
        response = get_transport().post(
            "/elective/user",
            headers=headers,
            data={"batchId": batch_id},
        )
    except requests.RequestException as exc:
        return {"success": False, "error": f"刷新批次失败: {exc}"}

    result = _safe_json(response)
    if not result:
        return {
            "success": False,
            "error": "刷新批次响应不是有效 JSON",
            "http_status": response.status_code,
        }
    success = response.ok and result.get("code") == 200
    return {
        "success": success,
        "data": result.get("data") if success else None,
        "error": None if success else (result.get("msg") or "刷新批次失败"),
        "code": result.get("code"),
        "http_status": response.status_code,
    }


def getList(
    authorization_token: str,
    batch_id: str,
    teaching_class_type: str,
    page_number: int = 1,
    page_size: int = 100,
    clazz_id: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    headers = _browser_headers()
    headers.update(
        {
            "Authorization": authorization_token,
            "batchid": batch_id,
            "Content-Type": "application/json",
        }
    )
    payload: dict[str, Any] = {
        "teachingClassType": teaching_class_type,
        "pageNumber": page_number,
        "pageSize": page_size,
        "orderBy": "",
        "campus": "01",
        "SFYX": "2",
    }
    if clazz_id:
        payload["JXBID"] = clazz_id
    try:
        response = get_transport().post(
            "/elective/clazz/list",
            headers=headers,
            json=payload,
        )
        response.raise_for_status()
    except requests.RequestException:
        return None
    return _safe_json(response)


def _remote_result(response: requests.Response) -> dict[str, Any]:
    result = _safe_json(response)
    if result is None:
        return {
            "success": False,
            "submitted": False,
            "retryable": response.status_code in {408, 425, 429} or response.status_code >= 500,
            "auth_expired": response.status_code in {401, 403},
            "code": None,
            "message": "校方响应不是有效 JSON",
            "data": None,
            "http_status": response.status_code,
        }

    code = result.get("code")
    message = str(result.get("msg") or "")
    submitted = response.ok and code == 200
    auth_expired = response.status_code in {401, 403} or any(
        marker.lower() in message.lower() for marker in AUTH_MESSAGES
    )
    retryable = (
        not auth_expired
        and not submitted
        and (
            response.status_code in {408, 425, 429}
            or response.status_code >= 500
            or any(marker in message for marker in RETRYABLE_MESSAGES)
        )
    )
    return {
        "success": submitted,
        "submitted": submitted,
        "retryable": retryable,
        "auth_expired": auth_expired,
        "code": code,
        "message": message or ("提交成功" if submitted else "提交失败"),
        "data": result.get("data"),
        "http_status": response.status_code,
    }


def addClass(
    authorization: str,
    batchid: str,
    clazz_type: str,
    clazz_id: str,
    secret_val: str,
    selection_options: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    headers = _browser_headers()
    headers.update(
        {
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": authorization,
            "batchid": batchid,
        }
    )
    data = {"clazzType": clazz_type, "clazzId": clazz_id, "secretVal": secret_val}
    for key in ("chooseVolunteer", "testClazzId", "needBook"):
        value = (selection_options or {}).get(key)
        if isinstance(value, str) and value:
            data[key] = value
    try:
        response = get_transport().post(
            "/elective/clazz/add",
            headers=headers,
            data=data,
        )
    except requests.RequestException as exc:
        return {
            "success": False,
            "submitted": False,
            "retryable": True,
            "auth_expired": False,
            "code": None,
            "message": f"选课请求失败: {exc}",
            "data": None,
            "http_status": None,
        }
    return _remote_result(response)


def deleteClass(
    authorization: str,
    batchid: str,
    clazz_type: str,
    clazz_id: str,
    secret_val: str,
) -> dict[str, Any]:
    headers = _browser_headers()
    headers.update(
        {
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": authorization,
            "batchid": batchid,
        }
    )
    data = {"clazzType": clazz_type, "clazzId": clazz_id, "secretVal": secret_val}
    try:
        response = get_transport().post(
            "/elective/clazz/del",
            headers=headers,
            data=data,
        )
    except requests.RequestException as exc:
        return {
            "success": False,
            "submitted": False,
            "retryable": True,
            "auth_expired": False,
            "code": None,
            "message": f"退选请求失败: {exc}",
            "data": None,
            "http_status": None,
        }
    return _remote_result(response)


def getSelectedClasses(authorization: str, batchid: str) -> dict[str, Any]:
    headers = _browser_headers()
    headers.update(
        {
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": authorization,
            "batchid": batchid,
        }
    )
    try:
        response = get_transport().post(
            "/elective/select", headers=headers, data={}
        )
    except requests.RequestException as exc:
        return {
            "success": False,
            "retryable": True,
            "auth_expired": False,
            "code": None,
            "message": f"查询已选课程失败: {exc}",
            "data": None,
            "http_status": None,
        }
    result = _remote_result(response)
    result["success"] = response.ok and result.get("code") == 200
    result["submitted"] = False
    return result


def getTeachingClassTypes(authorization: str, batchid: str) -> list[dict[str, str]]:
    headers = _browser_headers()
    headers.update(
        {
            "Authorization": authorization,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
    )
    try:
        response = get_transport().get(
            "/elective/grablessons",
            headers=headers,
            cookies={"Authorization": authorization},
            params={"batchId": batchid},
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise ConnectionError(f"获取课程类别失败: {exc}") from exc

    marker = "grablessonsVue.lcParam.currentBatch"
    marker_index = response.text.find(marker)
    if marker_index < 0:
        raise ValueError("选课页面缺少当前批次配置")
    object_index = response.text.find("{", marker_index)
    if object_index < 0:
        raise ValueError("当前批次配置格式无效")
    try:
        current_batch, _ = json.JSONDecoder().raw_decode(response.text[object_index:])
    except json.JSONDecodeError as exc:
        raise ValueError("无法解析当前批次配置") from exc
    if not isinstance(current_batch, dict) or current_batch.get("code") != batchid:
        raise ValueError("校方页面返回的当前批次与请求不一致")

    menu_list = current_batch.get("menuList")
    if not isinstance(menu_list, list):
        raise ValueError("当前批次缺少课程类别")
    result = []
    for item in menu_list:
        if not isinstance(item, dict):
            continue
        type_code = item.get("teachingClassType")
        display_name = item.get("displayName")
        if type_code in SUPPORTED_TEACHING_CLASS_TYPES and isinstance(display_name, str):
            result.append({"teachingClassType": type_code, "displayName": display_name})
    if not result:
        raise ValueError("当前批次没有本应用支持的课程类别")
    return result


def findClassById(payload: Any, clazz_id: str) -> Optional[dict[str, Any]]:
    if isinstance(payload, dict):
        if payload.get("JXBID") == clazz_id:
            return payload
        for key in ("data", "rows", "tcList"):
            match = findClassById(payload.get(key), clazz_id)
            if match:
                return match
    elif isinstance(payload, list):
        for item in payload:
            match = findClassById(item, clazz_id)
            if match:
                return match
    return None


def server_time_measurement() -> dict[str, Any]:
    started = time.time() * 1000
    server_time, online_count = getSRVTime()
    finished = time.time() * 1000
    if server_time is None:
        return {"success": False}
    midpoint = (started + finished) / 2
    return {
        "success": True,
        "server_time": int(server_time),
        "online_count": online_count,
        "local_midpoint": midpoint,
        "uncertainty_ms": int((finished - started) / 2),
    }
