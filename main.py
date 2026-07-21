import logging
import os
import secrets
import threading
from typing import Any, Optional

from flask import Flask, jsonify, render_template, request, session

from captcha import solve_captcha
from logging_config import redact, setup_logging, should_log_access
from nuist_xsxk_api import (
    SUPPORTED_TEACHING_CLASS_TYPES,
    XsxkTransport,
    addClass,
    deleteClass,
    getCaptcha,
    getList,
    getTeachingClassTypes,
    login,
    login_with_token,
    refreshBatchList,
    reset_transport,
    use_transport,
)
from queue_manager import QueueManager


app = Flask(__name__)
app.secret_key = os.environ.get("XSXK_SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

logger = logging.getLogger("xsxk.app")
queue_manager = QueueManager()
_auth_contexts: dict[str, dict[str, Any]] = {}
_auth_lock = threading.RLock()


def _boolish(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "vpn", "webvpn"}
    return False


def _build_transport(use_vpn: bool = False) -> XsxkTransport:
    return XsxkTransport(use_vpn=use_vpn)


def _activate_context_transport(context: Optional[dict[str, Any]]):
    if not context:
        return use_transport(None)
    transport = context.get("transport")
    if not isinstance(transport, XsxkTransport):
        transport = _build_transport(False)
        context["transport"] = transport
    return use_transport(transport)


def _call_with_context(context: Optional[dict[str, Any]], func, *args, **kwargs):
    token = _activate_context_transport(context)
    try:
        return func(*args, **kwargs)
    finally:
        reset_transport(token)


def _json_object() -> Optional[dict[str, Any]]:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def _auth_context() -> Optional[dict[str, Any]]:
    sid = session.get("sid")
    if not isinstance(sid, str):
        return None
    with _auth_lock:
        return _auth_contexts.get(sid)


def _set_auth_context(
    token: str,
    student: dict[str, Any],
    transport: Optional[XsxkTransport] = None,
) -> dict[str, Any]:
    sid = secrets.token_urlsafe(24)
    context = {
        "token": token,
        "student": _student_view(student),
        "categories": {},
        "transport": transport or _build_transport(False),
        "use_vpn": bool(getattr(transport, "use_vpn", False)),
    }
    with _auth_lock:
        previous = session.get("sid")
        if isinstance(previous, str):
            _auth_contexts.pop(previous, None)
        _auth_contexts[sid] = context
    session["sid"] = sid
    return context


def _clear_auth_context() -> None:
    sid = session.get("sid")
    if isinstance(sid, str):
        with _auth_lock:
            _auth_contexts.pop(sid, None)
    session.clear()


def _student_view(student: Any) -> dict[str, Any]:
    if not isinstance(student, dict):
        return {}
    fields = ("XM", "XH", "YXMC", "ZYMC", "schoolClassName", "ZXF", "YXXF")
    result = {field: student.get(field) for field in fields}
    batches = []
    for batch in student.get("electiveBatchList") or []:
        if not isinstance(batch, dict):
            continue
        batches.append(
            {
                key: batch.get(key)
                for key in (
                    "code",
                    "name",
                    "canSelect",
                    "noSelectReason",
                    "beginTime",
                    "endTime",
                    "schoolTermName",
                    "typeCode",
                    "typeName",
                    "tacticCode",
                    "tacticName",
                )
            }
        )
    result["electiveBatchList"] = batches
    return result


def _owner(context: dict[str, Any]) -> Optional[str]:
    owner = (context.get("student") or {}).get("XH")
    return owner if isinstance(owner, str) and owner else None


def _require_auth():
    context = _auth_context()
    if not context or not _owner(context):
        return None, (jsonify({"success": False, "error": "未登录"}), 401)
    return context, None


def _find_batch(context: dict[str, Any], batch_id: str) -> Optional[dict[str, Any]]:
    return next(
        (
            batch
            for batch in (context.get("student") or {}).get("electiveBatchList", [])
            if batch.get("code") == batch_id
        ),
        None,
    )


def _valid_int(value: Any, minimum: int, maximum: int) -> Optional[int]:
    if isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if minimum <= parsed <= maximum else None



def _auto_login_with_ocr(
    loginname: str,
    password: str,
    *,
    use_vpn: bool,
    max_attempts: int = 5,
) -> tuple[dict[str, Any], XsxkTransport]:
    """Establish optional WebVPN, then fetch/solve captcha and login locally.

    WebVPN SSO itself needs no captcha; only the course-system login does.
    """
    transport = _build_transport(use_vpn)
    token = use_transport(transport)
    try:
        if use_vpn:
            try:
                transport.establish_vpn(loginname, password)
            except Exception as exc:
                raise ConnectionError(f"WebVPN 登录失败: {exc}") from exc

        last_error: Optional[Exception] = None
        for attempt in range(1, max_attempts + 1):
            try:
                captcha_data, captcha_uuid = getCaptcha()
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "captcha fetch failed attempt=%s/%s vpn=%s err=%s",
                    attempt,
                    max_attempts,
                    use_vpn,
                    exc,
                )
                continue
            captcha_text = solve_captcha(captcha_data)
            if not captcha_text:
                last_error = RuntimeError("验证码自动识别失败")
                logger.info(
                    "captcha ocr empty attempt=%s/%s vpn=%s",
                    attempt,
                    max_attempts,
                    use_vpn,
                )
                continue
            try:
                login_result = login(loginname, password, captcha_text, captcha_uuid)
            except Exception as exc:
                last_error = exc
                message = str(exc)
                if "验证码" in message:
                    logger.info(
                        "login captcha rejected attempt=%s/%s vpn=%s",
                        attempt,
                        max_attempts,
                        use_vpn,
                    )
                    continue
                raise
            auth_token = login_result.get("token")
            student = login_result.get("student")
            if not isinstance(auth_token, str) or not isinstance(student, dict):
                raise ValueError("登录响应缺少令牌或学生信息")
            logger.info(
                "auto login ok xh=%s vpn=%s attempts=%s",
                student.get("XH") if isinstance(student, dict) else None,
                use_vpn,
                attempt,
            )
            return login_result, transport
        raise RuntimeError(
            str(last_error) if last_error else "自动登录失败（验证码多次识别未通过）"
        )
    finally:
        reset_transport(token)


@app.after_request
def _log_request(response):
    try:
        path = request.path or ""
        method = request.method or ""
        status = response.status_code
        if should_log_access(method, path, status):
            owner = "-"
            context = _auth_context()
            if context:
                owner = _owner(context) or "-"
            logger.info(
                "http %s %s -> %s owner=%s",
                method,
                path,
                status,
                owner,
            )
    except Exception:
        logger.exception("access log failed")
    return response


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/server_time", methods=["GET"])
def api_server_time():
    context = _auth_context()
    token = _activate_context_transport(context)
    samples = _valid_int(request.args.get("samples"), 1, 7)
    try:
        snapshot = queue_manager.clock.snapshot(force=True, samples=samples)
    finally:
        reset_transport(token)
    if not snapshot["success"]:
        logger.warning("server_time sync failed")
        return jsonify({"success": False, "error": "获取服务器时间失败"}), 502
    return jsonify(snapshot)


@app.route("/api/captcha", methods=["POST"])
def api_captcha():
    """Fetch captcha.

    WebVPN must be established before /auth/captcha, otherwise the portal returns
    an HTML error page and OCR fails. Credentials are only used for VPN SSO.
    """
    data = _json_object() or {}
    use_vpn = _boolish(data.get("useVpn") or data.get("use_vpn"))
    transport = _build_transport(use_vpn)
    token = use_transport(transport)
    try:
        if use_vpn:
            username = data.get("loginname") or data.get("username") or data.get("xh")
            password = data.get("password")
            if not (
                isinstance(username, str)
                and username.strip()
                and isinstance(password, str)
                and password
            ):
                return (
                    jsonify(
                        {
                            "success": False,
                            "error": "WebVPN 获取验证码前请先填写学号和密码",
                            "need_credentials": True,
                        }
                    ),
                    400,
                )
            try:
                transport.establish_vpn(username.strip(), password)
            except Exception as exc:
                raise ConnectionError(f"WebVPN 登录失败: {exc}") from exc
        captcha_data, uuid = getCaptcha()
        session["captcha_uuid"] = uuid
        session["pending_use_vpn"] = use_vpn
        recognized = solve_captcha(captcha_data)
        if not recognized:
            logger.info("captcha ocr empty use_vpn=%s", use_vpn)
        return jsonify(
            {
                "success": True,
                "captcha": captcha_data,
                "recognized": recognized,
                "use_vpn": use_vpn,
            }
        )
    except Exception as exc:
        logger.warning("captcha failed use_vpn=%s err=%s", use_vpn, exc)
        return jsonify({"success": False, "error": str(exc)}), 502
    finally:
        reset_transport(token)


@app.route("/api/login", methods=["POST"])
def api_login():
    data = _json_object()
    if data is None:
        return jsonify({"success": False, "error": "请求体必须是 JSON 对象"}), 400
    loginname = data.get("loginname")
    password = data.get("password")
    use_vpn = _boolish(data.get("useVpn") if "useVpn" in data else False)
    if not (
        isinstance(loginname, str)
        and loginname.strip()
        and isinstance(password, str)
        and password
    ):
        return jsonify({"success": False, "error": "请填写学号和密码"}), 400
    try:
        login_result, transport = _auto_login_with_ocr(
            loginname.strip(),
            password,
            use_vpn=use_vpn,
        )
        auth_token = login_result["token"]
        student = login_result["student"]
        context = _set_auth_context(auth_token, student, transport=transport)
        session.pop("captcha_uuid", None)
        session.pop("pending_use_vpn", None)
        logger.info(
            "login ok xh=%s vpn=%s mode=password",
            context["student"].get("XH"),
            use_vpn,
        )
        return jsonify(
            {
                "success": True,
                "data": {"student": context["student"], "use_vpn": use_vpn},
                "student": context["student"],
                "use_vpn": use_vpn,
            }
        )
    except Exception as exc:
        message = str(exc)
        logger.warning("login failed mode=password vpn=%s err=%s", use_vpn, message)
        return jsonify({"success": False, "error": message}), 401


@app.route("/api/login_token", methods=["POST"])
def api_login_token():
    data = _json_object()
    if data is None:
        return jsonify({"success": False, "error": "请求体必须是 JSON 对象"}), 400
    auth_token = data.get("token") or data.get("authorization")
    use_vpn = _boolish(
        data.get("useVpn") if "useVpn" in data else session.get("pending_use_vpn")
    )
    if not isinstance(auth_token, str) or not auth_token.strip():
        return jsonify({"success": False, "error": "令牌不能为空"}), 400

    transport = _build_transport(use_vpn)
    token = use_transport(transport)
    try:
        if use_vpn:
            # Token login still needs a live WebVPN cookie tunnel when off-campus.
            username = data.get("loginname") or data.get("username") or data.get("xh")
            password = data.get("password")
            if not (
                isinstance(username, str)
                and username.strip()
                and isinstance(password, str)
                and password
            ):
                return (
                    jsonify(
                        {
                            "success": False,
                            "error": "WebVPN 令牌登录需要同时提供学号和密码以建立 VPN 会话",
                        }
                    ),
                    400,
                )
            try:
                transport.establish_vpn(username.strip(), password)
            except Exception as exc:
                raise ConnectionError(f"WebVPN 登录失败: {exc}") from exc

        login_result = login_with_token(auth_token.strip())
        school_token = login_result.get("token")
        student = login_result.get("student")
        if not isinstance(school_token, str) or not isinstance(student, dict):
            raise ValueError("令牌登录响应缺少令牌或学生信息")
        context = _set_auth_context(school_token, student, transport=transport)
        session.pop("captcha_uuid", None)
        session.pop("pending_use_vpn", None)
        logger.info(
            "login ok xh=%s vpn=%s mode=token token=%s",
            context["student"].get("XH"),
            use_vpn,
            redact(school_token),
        )
        return jsonify(
            {
                "success": True,
                "data": {"student": context["student"], "use_vpn": use_vpn},
                "student": context["student"],
                "use_vpn": use_vpn,
            }
        )
    except Exception as exc:
        logger.warning("login failed mode=token vpn=%s err=%s", use_vpn, exc)
        return jsonify({"success": False, "error": str(exc)}), 401
    finally:
        reset_transport(token)


@app.route("/api/status", methods=["GET"])
def api_status():
    context = _auth_context()
    if not context or not _owner(context):
        return jsonify({"logged_in": False})
    return jsonify(
        {
            "logged_in": True,
            "student": context["student"],
            "use_vpn": bool(context.get("use_vpn")),
        }
    )


@app.route("/api/refresh_batch", methods=["POST"])
def api_refresh_batch():
    context, error = _require_auth()
    if error:
        return error
    data = _json_object()
    if data is None:
        return jsonify({"success": False, "error": "请求体必须是 JSON 对象"}), 400
    batch_id = data.get("batchId")
    if not isinstance(batch_id, str) or not batch_id:
        return jsonify({"success": False, "error": "缺少 batchId"}), 400
    if not _find_batch(context, batch_id):
        return jsonify({"success": False, "error": "批次不存在"}), 400

    result = _call_with_context(context, refreshBatchList, context["token"], batch_id)
    if not result.get("success"):
        return jsonify(result), 502
    try:
        categories = _call_with_context(
            context, getTeachingClassTypes, context["token"], batch_id
        )
    except Exception as exc:
        return (
            jsonify({"success": False, "error": str(exc), "teachingClassTypes": []}),
            502,
        )

    student = (result.get("data") or {}).get("student")
    if isinstance(student, dict):
        context["student"] = _student_view(student)
    context["categories"][batch_id] = categories
    response_data = result.get("data") or {}
    response_data["student"] = context["student"]
    response_data["teachingClassTypes"] = categories
    return jsonify({"success": True, "data": response_data})


@app.route("/api/courses", methods=["POST"])
def api_courses():
    context, error = _require_auth()
    if error:
        return error
    data = _json_object()
    if data is None:
        return jsonify({"success": False, "error": "请求体必须是 JSON 对象"}), 400
    batch_id = data.get("batchId")
    class_type = data.get("teachingClassType")
    page_number = _valid_int(data.get("pageNumber", 1), 1, 100_000)
    page_size = _valid_int(data.get("pageSize", 50), 1, 100)
    if not isinstance(batch_id, str) or not _find_batch(context, batch_id):
        return jsonify({"success": False, "error": "批次不存在"}), 400
    allowed = {
        item["teachingClassType"] for item in context["categories"].get(batch_id, [])
    }
    if not isinstance(class_type, str) or class_type not in allowed:
        return jsonify({"success": False, "error": "课程类别不可用"}), 400
    if page_number is None or page_size is None:
        return jsonify({"success": False, "error": "分页参数无效"}), 400

    courses = _call_with_context(
        context, getList, context["token"], batch_id, class_type, page_number, page_size
    )
    if courses is None:
        return jsonify({"success": False, "error": "请求课程列表失败"}), 502
    if courses.get("code") != 200:
        return (
            jsonify({"success": False, "error": courses.get("msg") or "课程列表请求失败"}),
            502,
        )
    return jsonify({"success": True, "data": courses})


@app.route("/api/add_course", methods=["POST"])
def api_add_course():
    context, error = _require_auth()
    if error:
        return error
    data = _json_object()
    if data is None:
        return jsonify({"success": False, "error": "请求体必须是 JSON 对象"}), 400
    values = [data.get(key) for key in ("batchId", "clazzType", "clazzId", "secretVal")]
    if not all(isinstance(value, str) and value for value in values):
        return jsonify({"success": False, "error": "选课参数不完整"}), 400
    result = _call_with_context(context, addClass, context["token"], *values)
    status = 200 if result.get("submitted") else 409
    logger.info(
        "add_course xh=%s batch=%s type=%s clazz=%s submitted=%s code=%s msg=%s",
        _owner(context),
        values[0],
        values[1],
        values[2],
        result.get("submitted"),
        result.get("code"),
        result.get("message"),
    )
    return jsonify(result), status


@app.route("/api/delete_course", methods=["POST"])
def api_delete_course():
    context, error = _require_auth()
    if error:
        return error
    data = _json_object()
    if data is None:
        return jsonify({"success": False, "error": "请求体必须是 JSON 对象"}), 400
    batch_id = data.get("batchId")
    class_type = data.get("clazzType")
    clazz_id = data.get("clazzId")
    secret_val = data.get("secretVal")
    values = [batch_id, class_type, clazz_id, secret_val]
    if not all(isinstance(value, str) and value for value in values):
        return jsonify({"success": False, "error": "退选参数不完整"}), 400
    batch = _find_batch(context, batch_id)
    if not batch:
        return jsonify({"success": False, "error": "批次不存在"}), 400
    if batch.get("canSelect") != "1":
        return jsonify({"success": False, "error": "当前批次不可操作"}), 400
    tactic_code = str(batch.get("tacticCode") or "")
    if tactic_code and tactic_code not in {"01", "03"}:
        return jsonify({"success": False, "error": "当前批次策略不支持退选"}), 400
    allowed = {
        item["teachingClassType"]
        for item in context["categories"].get(batch_id, [])
    }
    if class_type not in allowed:
        return jsonify({"success": False, "error": "课程类别不可用"}), 400
    result = _call_with_context(
        context, deleteClass, context["token"], batch_id, class_type, clazz_id, secret_val
    )
    status = 200 if result.get("submitted") else 409
    logger.info(
        "delete_course xh=%s batch=%s type=%s clazz=%s submitted=%s code=%s msg=%s",
        _owner(context),
        batch_id,
        class_type,
        clazz_id,
        result.get("submitted"),
        result.get("code"),
        result.get("message"),
    )
    return jsonify(result), status


@app.route("/api/queue", methods=["GET", "POST"])
def api_queue():
    context, error = _require_auth()
    if error:
        return error
    owner = _owner(context)
    if request.method == "GET":
        return jsonify({"success": True, "jobs": queue_manager.list_jobs(owner)})

    data = _json_object()
    if data is None:
        return jsonify({"success": False, "error": "请求体必须是 JSON 对象"}), 400
    batch_id = data.get("batchId")
    clazz_type = data.get("clazzType")
    clazz_id = data.get("clazzId")
    secret_val = data.get("secretVal")
    course_name = data.get("courseName", "未知课程")
    teacher = data.get("teacher", "未知教师")
    max_attempts = _valid_int(data.get("maxAttempts", 10), 1, 10)
    interval_mode_raw = data.get("intervalMode") or data.get("interval_mode") or "random"
    interval_mode = QueueManager._normalize_interval_mode(interval_mode_raw)
    min_interval = _valid_int(data.get("minIntervalMs", 10), 10, 5000)
    default_max = min_interval if interval_mode == "fixed" else 500
    max_interval = _valid_int(
        data.get("maxIntervalMs", default_max),
        10,
        5000,
    )
    first_offset = _valid_int(data.get("firstOffsetMs", data.get("first_offset_ms", 0)), -60_000, 60_000)
    batch = _find_batch(context, batch_id) if isinstance(batch_id, str) else None
    allowed = {
        item["teachingClassType"]
        for item in context["categories"].get(batch_id, [])
    }
    if not batch or not batch.get("beginTime"):
        return jsonify({"success": False, "error": "批次不存在或缺少开始时间"}), 400
    if clazz_type not in allowed or clazz_type not in SUPPORTED_TEACHING_CLASS_TYPES:
        return jsonify({"success": False, "error": "课程类别不可用"}), 400
    if not all(isinstance(value, str) and value for value in (clazz_id, secret_val)):
        return jsonify({"success": False, "error": "教学班参数不完整"}), 400
    if not all(isinstance(value, str) and len(value) <= 200 for value in (course_name, teacher)):
        return jsonify({"success": False, "error": "课程显示信息无效"}), 400
    if first_offset is None:
        return jsonify({"success": False, "error": "首请求偏移无效（-60000~60000 ms）"}), 400
    if None in (max_attempts, min_interval, max_interval):
        return jsonify({"success": False, "error": "重试参数无效"}), 400
    if interval_mode == "fixed":
        max_interval = min_interval
    elif min_interval > max_interval:
        return jsonify({"success": False, "error": "随机间隔下限不能大于上限"}), 400
    try:
        job = queue_manager.add_job(
            owner=owner,
            auth_token=context["token"],
            batch_id=batch_id,
            batch_begin_time=batch["beginTime"],
            clazz_type=clazz_type,
            clazz_id=clazz_id,
            secret_val=secret_val,
            course_name=course_name,
            teacher=teacher,
            max_attempts=max_attempts,
            min_interval_ms=min_interval,
            max_interval_ms=max_interval,
            first_offset_ms=first_offset,
            interval_mode=interval_mode,
            transport=context.get("transport"),
        )
    except ValueError as exc:
        logger.warning(
            "queue create rejected xh=%s clazz=%s err=%s",
            owner,
            clazz_id,
            exc,
        )
        return jsonify({"success": False, "error": str(exc)}), 409
    logger.info(
        "queue create xh=%s job=%s course=%s clazz=%s start=%s attempts=%s mode=%s interval=%s-%sms offset=%sms vpn=%s",
        owner,
        job.get("id"),
        course_name,
        clazz_id,
        batch.get("beginTime"),
        max_attempts,
        interval_mode,
        min_interval,
        max_interval,
        first_offset,
        bool(context.get("use_vpn")),
    )
    return jsonify({"success": True, "job": job}), 201


@app.route("/api/queue/<job_id>", methods=["DELETE"])
def api_queue_delete(job_id: str):
    context, error = _require_auth()
    if error:
        return error
    try:
        cancelled = queue_manager.cancel_job(_owner(context), job_id)
    except KeyError:
        return jsonify({"success": False, "error": "任务不存在"}), 404
    return jsonify({"success": True, "cancelled": cancelled})


@app.route("/api/queue/clear", methods=["POST"])
def api_queue_clear():
    context, error = _require_auth()
    if error:
        return error
    return jsonify({"success": True, **queue_manager.clear_jobs(_owner(context))})




@app.route("/api/switch_transport", methods=["POST"])
def api_switch_transport():
    context, error = _require_auth()
    if error:
        return error
    data = _json_object()
    if data is None:
        return jsonify({"success": False, "error": "请求体必须是 JSON 对象"}), 400
    use_vpn = _boolish(data.get("useVpn") if "useVpn" in data else True)
    password = data.get("password")
    if not isinstance(password, str) or not password.strip():
        return jsonify({"success": False, "error": "切换链路需要密码确认"}), 400
    student = context.get("student") or {}
    loginname = student.get("XH")
    if not isinstance(loginname, str) or not loginname:
        return jsonify({"success": False, "error": "当前会话缺少学号"}), 400
    if bool(context.get("use_vpn")) == use_vpn:
        return jsonify(
            {
                "success": True,
                "use_vpn": use_vpn,
                "unchanged": True,
                "message": "已在目标链路上",
            }
        )

    try:
        login_result, transport = _auto_login_with_ocr(
            loginname,
            password.strip(),
            use_vpn=use_vpn,
        )
        auth_token = login_result["token"]
        new_student = login_result["student"]
        context["token"] = auth_token
        context["student"] = _student_view(new_student)
        context["transport"] = transport
        context["use_vpn"] = use_vpn
        # Categories are batch-scoped; force reload after switch.
        context["categories"] = {}
        owner = _owner(context)
        updated_jobs = 0
        if owner:
            updated_jobs = queue_manager.rebind_transport(
                owner, transport, auth_token=auth_token
            )
        logger.info(
            "switch transport xh=%s vpn=%s jobs=%s",
            owner,
            use_vpn,
            updated_jobs,
        )
        return jsonify(
            {
                "success": True,
                "use_vpn": use_vpn,
                "student": context["student"],
                "updated_jobs": updated_jobs,
                "message": "已切换到 WebVPN" if use_vpn else "已切换到直连",
            }
        )
    except Exception as exc:
        logger.warning("switch transport failed xh=%s vpn=%s err=%s", loginname, use_vpn, exc)
        return jsonify({"success": False, "error": str(exc)}), 502


@app.route("/api/logout", methods=["POST"])
def api_logout():
    context = _auth_context()
    if not context:
        session.clear()
        return jsonify({"success": True})
    owner = _owner(context)
    data = _json_object() or {}
    action = data.get("queueAction")
    if queue_manager.has_active_jobs(owner) and action not in {"cancel", "keep"}:
        return (
            jsonify({"success": False, "requires_queue_action": True}),
            409,
        )
    cancelled = queue_manager.cancel_all(owner) if action == "cancel" else 0
    logger.info("logout xh=%s action=%s cancelled=%s", owner, action, cancelled)
    _clear_auth_context()
    return jsonify({"success": True, "cancelled": cancelled})


if __name__ == "__main__":
    from waitress import serve

    setup_logging()
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    threads = int(os.environ.get("WAITRESS_THREADS", "4"))
    logger.info(
        "starting xsxk-nuist host=%s port=%s threads=%s access_log=%s log_file=%s",
        host,
        port,
        threads,
        os.environ.get("XSXK_ACCESS_LOG", "1"),
        os.environ.get("XSXK_LOG_FILE") or "-",
    )
    serve(app, host=host, port=port, threads=threads)
