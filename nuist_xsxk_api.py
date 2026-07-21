import base64
import json
import re
import time
from typing import Any, Optional, Tuple

import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad


BASE_URL = "https://xsxk.nuist.edu.cn/xsxk"
REQUEST_TIMEOUT = 10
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


def _browser_headers() -> dict[str, str]:
    return {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Origin": "https://xsxk.nuist.edu.cn",
        "Referer": f"{BASE_URL}/elective/index.html",
    }


def _safe_json(response: requests.Response) -> Optional[dict[str, Any]]:
    try:
        result = response.json()
    except (requests.exceptions.JSONDecodeError, json.JSONDecodeError, ValueError):
        return None
    return result if isinstance(result, dict) else None


def getSRVTime() -> Tuple[Optional[int], Optional[int]]:
    try:
        response = requests.post(f"{BASE_URL}/web/now", timeout=REQUEST_TIMEOUT)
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
        response = requests.post(f"{BASE_URL}/auth/captcha", timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise ConnectionError(f"获取验证码失败: {exc}") from exc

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
        response = requests.get(
            f"{BASE_URL}/profile/index.html", headers=headers, timeout=REQUEST_TIMEOUT
        )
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
    headers["Referer"] = f"{BASE_URL}/profile/index.html"
    try:
        response = requests.post(
            f"{BASE_URL}/auth/login", headers=headers, data=data, timeout=REQUEST_TIMEOUT
        )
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


def refreshBatchList(auth_token: str, batch_id: str) -> dict[str, Any]:
    headers = _browser_headers()
    headers.update(
        {
            "Authorization": auth_token,
            "Content-Type": "application/x-www-form-urlencoded",
        }
    )
    try:
        response = requests.post(
            f"{BASE_URL}/elective/user",
            headers=headers,
            data={"batchId": batch_id},
            timeout=REQUEST_TIMEOUT,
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
        response = requests.post(
            f"{BASE_URL}/elective/clazz/list",
            headers=headers,
            json=payload,
            timeout=REQUEST_TIMEOUT,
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
        response = requests.post(
            f"{BASE_URL}/elective/clazz/add",
            headers=headers,
            data=data,
            timeout=REQUEST_TIMEOUT,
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
        response = requests.post(
            f"{BASE_URL}/elective/clazz/del",
            headers=headers,
            data=data,
            timeout=REQUEST_TIMEOUT,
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
        response = requests.post(
            f"{BASE_URL}/elective/select", headers=headers, data={}, timeout=REQUEST_TIMEOUT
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
        response = requests.get(
            f"{BASE_URL}/elective/grablessons",
            headers=headers,
            cookies={"Authorization": authorization},
            params={"batchId": batchid},
            timeout=REQUEST_TIMEOUT,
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
