import copy
import json
import logging
import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

from flask import Flask, Response, jsonify, render_template, request, session

from legacy_app.captcha import solve_captcha
from legacy_app.logging_config import redact, setup_logging, should_log_access
from legacy_app.nuist_xsxk_api import (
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
from legacy_app.queue_manager import QueueManager
from legacy_app.school_websocket import SchoolWebSocketClient


def _app_root() -> Path:
    """Project root, or PyInstaller extraction dir when frozen."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent


app = Flask(
    __name__,
    template_folder=str(_app_root() / "templates"),
    static_folder=str(_app_root() / "assets"),
    static_url_path="/assets",
)
app.secret_key = os.environ.get("XSXK_SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

logger = logging.getLogger("xsxk.app")
queue_manager = QueueManager()
_auth_contexts: dict[str, dict[str, Any]] = {}
_auth_lock = threading.RLock()
COURSE_CACHE_MAX_ENTRIES = 100

_OFFICIAL_PROXY_PREFIXES = ("profile/", "elective/", "volunteer/", "web/")
_OFFICIAL_TEXT_TYPES = ("text/html", "text/css", "javascript")
_OFFICIAL_SELECT_BUTTON_RE = re.compile(
    r'(?P<button><el-button\b[^>]*@click="selectCourse\((?P<item>scope\.row|jxb)\)"[^>]*>'
    r"\s*选择\s*</el-button>)",
    re.IGNORECASE,
)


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


def _official_proxy_path(path: str) -> Optional[str]:
    normalized = path.strip().lstrip("/")
    if not normalized or ".." in normalized.split("/"):
        return None
    return normalized if normalized.startswith(_OFFICIAL_PROXY_PREFIXES) else None


def _inject_official_queue_controls(text: str) -> str:
    if "xsxk-local-queue-button" in text:
        return text

    def add_queue_button(match: re.Match[str]) -> str:
        item = match.group("item")
        queue_button = (
            '\n<el-button class="xsxk-local-queue-button" size="mini" type="warning" '
            'plain round v-if="window.__xsxkCanQueue('
            f"{item}, teachingClassType, lcParam.currentBatch, sysParam)\" "
            '@click.stop.prevent="window.__xsxkAddQueue('
            f"{item}, teachingClassType, lcParam.currentBatch, $event)\">"
            "加入队列</el-button>"
        )
        return match.group("button") + queue_button

    return _OFFICIAL_SELECT_BUTTON_RE.sub(add_queue_button, text)


def _official_queue_bootstrap(channels: list[str]) -> str:
    supported = json.dumps(sorted(SUPPORTED_TEACHING_CLASS_TYPES), ensure_ascii=True)
    channel_data = json.dumps(channels, ensure_ascii=True)
    return f"""
(function() {{
    var supportedTypes = {supported};
    var queueChannels = {channel_data};
    var pending = {{}};

    function value(value) {{
        return value === undefined || value === null ? '' : String(value);
    }}

    function notify(type, message) {{
        var app = window.grablessonsVue;
        if (app && typeof app.$message === 'function') {{
            app.$message({{
                type: type,
                message: message,
                duration: window.messageTime || 3000,
                showClose: true
            }});
        }} else if (window.console) {{
            (type === 'error' ? console.error : console.log)(message);
        }}
    }}

    function chooseQueueMode(context, callback) {{
        var resolved = false;
        function resolve(value) {{
            if (resolved) return;
            resolved = true;
            callback(value);
        }}
        var request = new XMLHttpRequest();
        request.open('GET', '/api/queue', true);
        request.onreadystatechange = function() {{
            if (request.readyState !== 4) return;
            var result = {{}};
            try {{ result = JSON.parse(request.responseText || '{{}}'); }} catch (error) {{}}
            if (request.status < 200 || request.status >= 300 || !result.success) {{
                notify('error', result.error || '读取队列失败');
                resolve(null);
                return;
            }}
            var active = {{waiting: true, preparing: true, submitting: true, retry_wait: true, submitted: true}};
            var allJobs = result.jobs || [];
            var jobs = allJobs.filter(function(job) {{
                return active[job.status] && value(job.batchId) === value(context.batch.code) &&
                    value(job.clazzId) !== context.clazzId;
            }});
            var seen = {{}};
            var choices = [];
            jobs.forEach(function(job) {{
                var key = value(job.alternativeGroupId) || value(job.batchId) + ':' + value(job.clazzId);
                if (seen[key]) return;
                seen[key] = true;
                var members = [];
                allJobs.forEach(function(candidate) {{
                    var candidateKey = value(candidate.alternativeGroupId) ||
                        value(candidate.batchId) + ':' + value(candidate.clazzId);
                    if (candidateKey !== key) return;
                    if (members.some(function(member) {{ return value(member.clazzId) === value(candidate.clazzId); }})) return;
                    members.push(candidate);
                }});
                members.sort(function(left, right) {{
                    return Number(left.alternativePriority || 0) - Number(right.alternativePriority || 0);
                }});
                var labels = members.map(function(member) {{
                    var course = value(member.courseName) + ' · ' + value(member.teacher);
                    if (!value(member.alternativeGroupId)) return course;
                    return Number(member.alternativePriority || 0) > 0
                        ? '第 ' + value(member.alternativePriority) + ' 备选：' + course
                        : '主选：' + course;
                }});
                choices.push({{id: value(job.id), label: labels.join(' → ')}});
            }});
            if (!choices.length) {{
                resolve('');
                return;
            }}

            var existing = document.getElementById('xsxk-queue-mode-dialog');
            if (existing) {{
                notify('warning', '请先完成当前添加操作');
                resolve(null);
                return;
            }}
            var wrapper = document.createElement('div');
            wrapper.id = 'xsxk-queue-mode-dialog';
            wrapper.className = 'el-message-box__wrapper';
            wrapper.style.zIndex = '3000';
            wrapper.innerHTML = '<div class="el-message-box"><div class="el-message-box__header">' +
                '<div class="el-message-box__title"><span>添加到队列</span></div></div>' +
                '<div class="el-message-box__content"><div class="el-message-box__message"><p>添加方式</p></div>' +
                '<select class="el-input__inner xsxk-queue-mode-select"></select></div>' +
                '<div class="el-message-box__btns"><button type="button" class="el-button el-button--default xsxk-mode-cancel">' +
                '<span>取消</span></button><button type="button" class="el-button el-button--default el-button--primary xsxk-mode-confirm">' +
                '<span>添加</span></button></div></div>';
            var select = wrapper.querySelector('.xsxk-queue-mode-select');
            var direct = document.createElement('option');
            direct.value = '';
            direct.textContent = '直接添加（独立任务）';
            select.appendChild(direct);
            choices.forEach(function(choice) {{
                var option = document.createElement('option');
                option.value = choice.id;
                option.textContent = '添加为“' + choice.label + '”的下一备选';
                select.appendChild(option);
            }});
            function close(value) {{
                if (wrapper.parentNode) wrapper.parentNode.removeChild(wrapper);
                resolve(value);
            }}
            wrapper.querySelector('.xsxk-mode-cancel').onclick = function() {{ close(null); }};
            wrapper.querySelector('.xsxk-mode-confirm').onclick = function() {{ close(select.value); }};
            document.body.appendChild(wrapper);
            select.focus();
        }};
        request.onerror = function() {{
            notify('error', '读取队列失败：网络错误');
            resolve(null);
        }};
        request.send();
    }}

    function needsSchoolOptions(course, batch, system) {{
        return value(batch.typeCode) === '01' || value(course.hasTest) === '1' ||
            !!(system && value(system.needBook) === '1' && value(batch.canSelectBook) === '1');
    }}

    function setButtonDisabled(button, disabled) {{
        if (!button) return;
        button.disabled = disabled;
        button.classList[disabled ? 'add' : 'remove']('is-disabled');
    }}

    function release(context) {{
        if (!context) return;
        delete pending[context.clazzId];
        setButtonDisabled(context.button, false);
        if (context.confirmLabel) context.confirmLabel.textContent = context.originalConfirmLabel;
    }}

    function setQueueDialogLabel(context) {{
        var app = window.grablessonsVue;
        if (!app || typeof app.$nextTick !== 'function') return;
        app.$nextTick(function() {{
            if (app.__xsxkQueueContext !== context) return;
            var dialogs = document.querySelectorAll('.el-dialog__wrapper');
            for (var index = dialogs.length - 1; index >= 0; index--) {{
                if (dialogs[index].offsetWidth === 0) continue;
                var label = dialogs[index].querySelector('.el-dialog__footer .el-button--primary span');
                if (!label) continue;
                context.confirmLabel = label;
                context.originalConfirmLabel = label.textContent;
                label.textContent = '加入队列';
                break;
            }}
        }});
    }}

    function ensureQueueBridge(app) {{
        if (app.__xsxkQueueBridgeInstalled) return;
        var originalAddCourse = app.addCourse;
        app.addCourse = function(options) {{
            var context = app.__xsxkQueueContext;
            if (!context) return originalAddCourse.apply(app, arguments);
            if (context.submitting) {{
                notify('warning', '该教学班正在加入队列');
                return;
            }}
            sendQueue(context, options || {{}});
        }};
        if (typeof app.$watch === 'function') {{
            app.$watch('dialogParam.canSelectParam.showCanSelected', function(visible) {{
                var context = app.__xsxkQueueContext;
                if (!visible && context && !context.submitting) {{
                    app.__xsxkQueueContext = null;
                    release(context);
                }}
            }});
        }}
        app.__xsxkQueueBridgeInstalled = true;
    }}

    function sendQueue(context, options) {{
        context.submitting = true;
        var completed = false;
        function finish(result, status, networkError) {{
            if (completed) return;
            completed = true;
            var app = window.grablessonsVue;
            if (status >= 200 && status < 300 && result.success) {{
                if (app && app.__xsxkQueueContext === context) {{
                    app.__xsxkQueueContext = null;
                    app.dialogParam.canSelectParam.showCanSelected = false;
                }}
                release(context);
                var count = (result.jobs || [result.job]).filter(Boolean).length;
                var suffix = count > 1 ? '（' + count + ' 条链路）' : '';
                notify('success', '已加入队列：' + value(context.course.KCM || context.course.JXBMC || '未知课程') + suffix);
                return;
            }}
            context.submitting = false;
            var ownsDialog = !!(app && app.__xsxkQueueContext === context);
            var dialogVisible = !!(ownsDialog && app.dialogParam.canSelectParam.showCanSelected);
            if (!dialogVisible) {{
                if (ownsDialog) app.__xsxkQueueContext = null;
                release(context);
            }}
            notify('error', networkError ? '加入队列失败：网络错误' : (result.error || '加入队列失败'));
        }}

        var request = new XMLHttpRequest();
        request.open('POST', '/api/queue', true);
        request.setRequestHeader('Content-Type', 'application/json');
        request.onreadystatechange = function() {{
            if (request.readyState !== 4 || request.status === 0) return;
            var result = {{}};
            try {{ result = JSON.parse(request.responseText || '{{}}'); }} catch (error) {{}}
            finish(result, request.status, false);
        }};
        request.onerror = function() {{ finish({{}}, 0, true); }};
        request.send(JSON.stringify({{
            batchId: value(context.batch.code),
            clazzType: value(context.clazzType),
            clazzId: context.clazzId,
            secretVal: value(context.course.secretVal),
            courseName: value(context.course.KCM || context.course.JXBMC || '未知课程'),
            teacher: value(context.course.SKJS || context.course.SKJSZC || '未知教师'),
            chooseVolunteer: value(options.chooseVolunteer),
            testClazzId: value(options.testClazzId),
            needBook: value(options.needBook),
            alternativeToJobId: value(context.alternativeToJobId),
            channels: queueChannels
        }}));
    }}

    window.__xsxkCanQueue = function(course, clazzType, batch, system) {{
        if (!course || !batch || supportedTypes.indexOf(value(clazzType)) < 0) return false;
        if (!value(course.JXBID) || !value(course.secretVal) || value(course.SFYX) === '1') return false;
        if (['01', '02'].indexOf(value(batch.tacticCode)) < 0) return false;
        return true;
    }};

    window.__xsxkAddQueue = function(course, clazzType, batch, event) {{
        var app = window.grablessonsVue;
        var system = app && app.sysParam;
        if (!window.__xsxkCanQueue(course, clazzType, batch, system)) return;
        var clazzId = value(course.JXBID);
        if (pending[clazzId]) {{
            notify('warning', '该教学班正在加入队列');
            return;
        }}
        var context = {{
            batch: batch,
            button: event && event.currentTarget,
            clazzId: clazzId,
            clazzType: clazzType,
            course: course,
            submitting: false
        }};
        pending[clazzId] = true;
        setButtonDisabled(context.button, true);
        chooseQueueMode(context, function(alternativeToJobId) {{
            if (alternativeToJobId === null) {{
                release(context);
                return;
            }}
            context.alternativeToJobId = alternativeToJobId;
            if (needsSchoolOptions(course, batch, system)) {{
                if (!app || typeof app.selectCourse !== 'function') {{
                    release(context);
                    notify('error', '校方选择配置不可用');
                    return;
                }}
                ensureQueueBridge(app);
                if (app.__xsxkQueueContext) release(app.__xsxkQueueContext);
                app.__xsxkQueueContext = context;
                app.selectCourse(course);
                app.dialogParam.canSelectParam.title = '加入队列';
                setQueueDialogLabel(context);
                return;
            }}
            sendQueue(context, {{}});
        }});
    }};
}})();
"""


def _rewrite_official_text(
    text: str,
    content_type: str,
    transport: XsxkTransport,
    session_values: Optional[dict[str, Any]] = None,
    queue_channels: Optional[list[str]] = None,
) -> str:
    roots = {
        "https://xsxk.nuist.edu.cn/xsxk",
        "http://xsxk.nuist.edu.cn/xsxk",
        transport.base_url.rstrip("/"),
    }
    for root in sorted(roots, key=len, reverse=True):
        text = text.replace(root, "/official")
        escaped_root = root.replace("/", r"\/")
        text = text.replace(escaped_root + r"\/", "/official/")
        text = text.replace(escaped_root, "/official")
    text = text.replace("/xsxk/", "/official/")
    text = text.replace(r"\/xsxk\/", "/official/")
    if "text/html" in content_type:
        if queue_channels is not None:
            text = _inject_official_queue_controls(text)
        marker = "<head>"
        statements = ["sessionStorage.setItem('token','local-proxy')"]
        for key, value in (session_values or {}).items():
            serialized = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            serialized = serialized.replace("<", r"\u003c").replace(">", r"\u003e")
            statements.append(
                f"sessionStorage.setItem({json.dumps(key)},JSON.stringify({serialized}))"
            )
        statements.append("document.cookie='Authorization=local-proxy;path=/official'")
        if queue_channels is not None:
            statements.append(_official_queue_bootstrap(queue_channels))
        bootstrap = f"<script>{';'.join(statements)};</script>"
        if marker in text:
            text = text.replace(marker, marker + bootstrap, 1)
        else:
            text = bootstrap + text
    return text


def _proxy_official_response(context: dict[str, Any], official_path: str) -> Response:
    transport = context.get("transport")
    if not isinstance(transport, XsxkTransport):
        transport = _build_transport(False)
        context["transport"] = transport
    headers = {
        "Accept": request.headers.get("Accept", "*/*"),
        "Accept-Language": request.headers.get("Accept-Language", "zh-CN,zh;q=0.9"),
        "Authorization": context["token"],
        "User-Agent": request.headers.get("User-Agent", "Mozilla/5.0"),
        "Origin": transport.base_url.rsplit("/xsxk", 1)[0],
        "Referer": f"{transport.base_url}/elective/index.html",
    }
    content_type = request.headers.get("Content-Type")
    if content_type:
        headers["Content-Type"] = content_type
    batch_id = request.headers.get("batchId")
    if batch_id:
        headers["batchId"] = batch_id
    active = use_transport(transport)
    try:
        upstream = transport.request(
            request.method,
            f"/{official_path}",
            headers=headers,
            params=list(request.args.items(multi=True)),
            data=request.get_data(),
            cookies={"Authorization": context["token"]},
            allow_redirects=False,
        )
    finally:
        reset_transport(active)

    response_type = upstream.headers.get("Content-Type", "application/octet-stream")
    body = upstream.content
    if any(kind in response_type.lower() for kind in _OFFICIAL_TEXT_TYPES):
        encoding = upstream.encoding or "utf-8"
        text = body.decode(encoding, errors="replace")
        session_values = None
        if official_path == "elective/grablessons":
            batch = _find_batch(context, request.args.get("batchId", ""))
            session_values = {
                "user": context.get("official_user") or {},
                "currentBatch": batch or {},
            }
        body = _rewrite_official_text(
            text,
            response_type.lower(),
            transport,
            session_values,
            _context_channels(context) if official_path == "elective/grablessons" else None,
        ).encode(encoding)

    response = Response(body, status=upstream.status_code, content_type=response_type)
    for name in ("Cache-Control", "ETag", "Last-Modified"):
        if name in upstream.headers and "text/html" not in response_type.lower():
            response.headers[name] = upstream.headers[name]
    location = upstream.headers.get("Location")
    if location:
        response.headers["Location"] = _rewrite_official_text(location, "text/plain", transport)
    if "text/html" in response_type.lower():
        response.headers["Cache-Control"] = "no-store"
    return response


def _auth_context() -> Optional[dict[str, Any]]:
    sid = session.get("sid")
    if not isinstance(sid, str):
        return None
    with _auth_lock:
        return _auth_contexts.get(sid)


def _course_cache_key(
    batch_id: str, class_type: str, page_number: int, page_size: int
) -> tuple[str, str, int, int]:
    return batch_id, class_type, page_number, page_size


def _store_course_cache(
    context: dict[str, Any],
    key: tuple[str, str, int, int],
    courses: dict[str, Any],
) -> None:
    entry = {
        "data": copy.deepcopy(courses),
        "cached_at": int(time.time() * 1000),
    }
    with _auth_lock:
        cache = context.setdefault("course_cache", {})
        cache.pop(key, None)
        cache[key] = entry
        while len(cache) > COURSE_CACHE_MAX_ENTRIES:
            cache.pop(next(iter(cache)))


def _load_course_cache(
    context: dict[str, Any], key: tuple[str, str, int, int]
) -> Optional[dict[str, Any]]:
    with _auth_lock:
        entry = context.get("course_cache", {}).get(key)
        return copy.deepcopy(entry) if isinstance(entry, dict) else None


def _stop_context_websocket(context: Optional[dict[str, Any]]) -> None:
    if not isinstance(context, dict):
        return
    client = context.pop("websocket", None)
    if callable(getattr(client, "stop", None)):
        client.stop()


def _start_context_websocket(
    context: dict[str, Any], *, force: bool = False
) -> Optional[SchoolWebSocketClient]:
    if app.testing and not force:
        return None
    owner = _owner(context)
    auth_token = context.get("token")
    transport = context.get("transport")
    if not owner or not isinstance(auth_token, str) or not isinstance(transport, XsxkTransport):
        return None

    _stop_context_websocket(context)
    client = SchoolWebSocketClient(
        owner,
        auth_token,
        transport,
        on_success=lambda clazz_id, _course_name, message, _data: (
            queue_manager.confirm_from_websocket(owner, clazz_id, message)
        ),
    )
    context["websocket"] = client
    client.start()
    return client


def _context_websocket_status(context: dict[str, Any]) -> dict[str, Any]:
    client = context.get("websocket")
    if callable(getattr(client, "status", None)):
        return client.status()
    return {
        "enabled": not app.testing,
        "connected": False,
        "channel": context.get("primary") or (
            "vpn" if context.get("use_vpn") else "direct"
        ),
        "last_error": None,
        "last_message_at": None,
    }


def _parse_channels(data: Optional[dict[str, Any]], *, default_vpn: bool = False) -> list[str]:
    """Ordered unique channels: direct and/or vpn."""
    if not isinstance(data, dict):
        return ["vpn"] if default_vpn else ["direct"]
    channels: list[str] = []
    raw = data.get("channels") or data.get("links")
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str) and raw.strip():
        items = re.split(r"[,|\s]+", raw.strip())
    else:
        items = []
        if "useVpn" in data or "use_vpn" in data:
            items = ["vpn" if _boolish(data.get("useVpn", data.get("use_vpn"))) else "direct"]
    for item in items:
        name = str(item).strip().lower()
        if name in {"direct", "直连"}:
            channels.append("direct")
        elif name in {"vpn", "webvpn"}:
            channels.append("vpn")
    if not channels:
        channels = ["vpn"] if default_vpn else ["direct"]
    ordered: list[str] = []
    for name in channels:
        if name not in ordered:
            ordered.append(name)
    return ordered


def _channel_label(channel: str) -> str:
    return "WebVPN" if channel == "vpn" else "直连"


def _set_auth_context(
    token: str,
    student: dict[str, Any],
    transport: Optional[XsxkTransport] = None,
    *,
    channels: Optional[list[str]] = None,
    transports: Optional[dict[str, XsxkTransport]] = None,
    primary: Optional[str] = None,
) -> dict[str, Any]:
    """Bind one school token to one or more HTTP transports.

    School auth tokens are single-active: never login twice for dual mode.
    """
    sid = secrets.token_urlsafe(24)
    primary_transport = transport or _build_transport(False)
    primary_channel = primary or (
        "vpn" if getattr(primary_transport, "use_vpn", False) else "direct"
    )
    channel_list = list(channels or [primary_channel])
    transport_map = dict(transports or {})
    transport_map.setdefault(primary_channel, primary_transport)
    context = {
        "token": token,
        "student": _student_view(student),
        "official_user": {
            "name": student.get("XM"),
            "grade": student.get("NJ"),
            "major": student.get("major"),
            "majorName": student.get("ZYMC"),
            "college": student.get("college"),
            "collegeName": student.get("YXMC"),
            "gender": student.get("gender"),
        },
        "categories": {},
        "course_cache": {},
        "transport": transport_map.get(primary_channel, primary_transport),
        "use_vpn": primary_channel == "vpn",
        "primary": primary_channel,
        "channels": channel_list,
        "transports": transport_map,
    }
    with _auth_lock:
        previous = session.get("sid")
        if isinstance(previous, str):
            _stop_context_websocket(_auth_contexts.pop(previous, None))
        _auth_contexts[sid] = context
    session["sid"] = sid
    try:
        _start_context_websocket(context)
    except Exception as exc:
        logger.warning("school websocket start failed xh=%s err=%s", _owner(context), exc)
    return context


def _context_channels(context: dict[str, Any]) -> list[str]:
    channels = context.get("channels")
    if isinstance(channels, list) and channels:
        return [str(item) for item in channels]
    return ["vpn" if context.get("use_vpn") else "direct"]


def _context_public_links(context: dict[str, Any]) -> dict[str, Any]:
    channels = _context_channels(context)
    primary = context.get("primary") or ("vpn" if context.get("use_vpn") else "direct")
    return {
        "channels": channels,
        "primary": primary,
        "labels": [_channel_label(item) for item in channels],
        "dual": len(channels) > 1,
    }


def _establish_channel_transports(
    channels: list[str],
    *,
    username: Optional[str] = None,
    password: Optional[str] = None,
) -> dict[str, XsxkTransport]:
    transports: dict[str, XsxkTransport] = {}
    for channel in channels:
        use_vpn = channel == "vpn"
        transport = _build_transport(use_vpn)
        if use_vpn:
            if not (
                isinstance(username, str)
                and username.strip()
                and isinstance(password, str)
                and password
            ):
                raise ValueError("WebVPN 需要学号和密码建立 VPN 会话")
            token = use_transport(transport)
            try:
                transport.establish_vpn(username.strip(), password)
            finally:
                reset_transport(token)
        transports[channel] = transport
    return transports


def _password_login_once(
    loginname: str,
    password: str,
    channels: list[str],
) -> tuple[str, dict[str, Any], dict[str, XsxkTransport], str]:
    """Single school login + multi transport bind (shared token)."""
    if not channels:
        raise ValueError("请至少选择一条访问链路")
    transports = _establish_channel_transports(
        channels, username=loginname, password=password
    )
    # Prefer logging in on direct when available; token is shared afterward.
    primary = "direct" if "direct" in transports else "vpn"
    primary_transport = transports[primary]
    token = use_transport(primary_transport)
    try:
        # Reuse OCR login but transport already prepared; avoid second VPN establish
        # by calling getCaptcha/login on the active transport only.
        last_error: Optional[Exception] = None
        login_result: Optional[dict[str, Any]] = None
        for attempt in range(1, 6):
            try:
                captcha_data, captcha_uuid = getCaptcha()
            except Exception as exc:
                last_error = exc
                continue
            captcha_text = solve_captcha(captcha_data)
            if not captcha_text:
                last_error = RuntimeError("验证码自动识别失败")
                continue
            try:
                login_result = login(loginname, password, captcha_text, captcha_uuid)
                break
            except Exception as exc:
                last_error = exc
                if "验证码" in str(exc):
                    continue
                raise
        if not login_result:
            raise RuntimeError(
                str(last_error) if last_error else "自动登录失败（验证码多次识别未通过）"
            )
    finally:
        reset_transport(token)

    auth_token = login_result.get("token")
    student = login_result.get("student")
    if not isinstance(auth_token, str) or not isinstance(student, dict):
        raise ValueError("登录响应缺少令牌或学生信息")
    return auth_token, student, transports, primary


def _clear_auth_context() -> None:
    sid = session.get("sid")
    if isinstance(sid, str):
        with _auth_lock:
            context = _auth_contexts.pop(sid, None)
        _stop_context_websocket(context)
    session.clear()


def shutdown_app_runtime() -> None:
    """Stop process-owned sessions and background work before desktop exit."""
    with _auth_lock:
        contexts = list(_auth_contexts.values())
        _auth_contexts.clear()
    for context in contexts:
        _stop_context_websocket(context)
    queue_manager.cancel_all_active()
    queue_manager.shutdown(wait=False)


def _student_view(student: Any) -> dict[str, Any]:
    if not isinstance(student, dict):
        return {}
    fields = (
        "XM",
        "XH",
        "YXMC",
        "ZYMC",
        "schoolClassName",
        "ZXF",
        "YXXF",
        "gender",
    )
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


def _retry_configuration(data: dict[str, Any]) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    max_attempts = _valid_int(data.get("maxAttempts", 10), 1, 10)
    interval_mode_raw = data.get("intervalMode") or data.get("interval_mode") or "random"
    interval_mode = QueueManager._normalize_interval_mode(interval_mode_raw)
    min_interval = _valid_int(data.get("minIntervalMs", 10), 10, 5000)
    default_max = min_interval if interval_mode == "fixed" else 500
    max_interval = _valid_int(data.get("maxIntervalMs", default_max), 10, 5000)
    first_offset = _valid_int(
        data.get("firstOffsetMs", data.get("first_offset_ms", 0)),
        -60_000,
        60_000,
    )
    if first_offset is None:
        return None, "首请求偏移无效（-60000~60000 ms）"
    if None in (max_attempts, min_interval, max_interval):
        return None, "重试参数无效"
    if interval_mode == "fixed":
        max_interval = min_interval
    elif min_interval > max_interval:
        return None, "随机间隔下限不能大于上限"
    return {
        "max_attempts": max_attempts,
        "interval_mode": interval_mode,
        "min_interval_ms": min_interval,
        "max_interval_ms": max_interval,
        "first_offset_ms": first_offset,
    }, None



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


@app.route("/official/<path:path>", methods=["GET", "POST"])
def official_proxy(path: str):
    context, error = _require_auth()
    if error:
        return error
    official_path = _official_proxy_path(path)
    if not official_path:
        return jsonify({"success": False, "error": "官方页面路径无效"}), 404
    if request.method == "GET" and official_path == "elective/grablessons":
        batch_id = request.args.get("batchId", "")
        if not batch_id or not _find_batch(context, batch_id):
            return jsonify({"success": False, "error": "批次不存在"}), 400
    try:
        return _proxy_official_response(context, official_path)
    except Exception as exc:
        logger.warning("official proxy failed path=%s err=%s", official_path, exc)
        return jsonify({"success": False, "error": f"打开官方页面失败: {exc}"}), 502


@app.route("/api/server_time", methods=["GET"])
def api_server_time():
    context = _auth_context()
    token = _activate_context_transport(context)
    samples = _valid_int(request.args.get("samples"), 1, 7)
    try:
        snapshot = queue_manager.clock.snapshot(force=False, samples=samples)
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
    channels = _parse_channels(data, default_vpn=False)
    if not (
        isinstance(loginname, str)
        and loginname.strip()
        and isinstance(password, str)
        and password
    ):
        return jsonify({"success": False, "error": "请填写学号和密码"}), 400
    if not channels:
        return jsonify({"success": False, "error": "请至少选择直连或 WebVPN"}), 400
    try:
        auth_token, student, transports, primary = _password_login_once(
            loginname.strip(), password, channels
        )
        context = _set_auth_context(
            auth_token,
            student,
            transport=transports[primary],
            channels=list(transports.keys()),
            transports=transports,
            primary=primary,
        )
        session.pop("captcha_uuid", None)
        session.pop("pending_use_vpn", None)
        links = _context_public_links(context)
        logger.info(
            "login ok xh=%s channels=%s primary=%s mode=password shared_token=1",
            context["student"].get("XH"),
            links["channels"],
            primary,
        )
        return jsonify(
            {
                "success": True,
                "data": {
                    "student": context["student"],
                    "use_vpn": links["primary"] == "vpn",
                    "links": links,
                },
                "student": context["student"],
                "use_vpn": links["primary"] == "vpn",
                "links": links,
            }
        )
    except Exception as exc:
        message = str(exc)
        logger.warning(
            "login failed mode=password channels=%s err=%s", channels, message
        )
        return jsonify({"success": False, "error": message}), 401


@app.route("/api/login_token", methods=["POST"])
def api_login_token():
    data = _json_object()
    if data is None:
        return jsonify({"success": False, "error": "请求体必须是 JSON 对象"}), 400
    auth_token = data.get("token") or data.get("authorization")
    channels = _parse_channels(data, default_vpn=False)
    if not isinstance(auth_token, str) or not auth_token.strip():
        return jsonify({"success": False, "error": "令牌不能为空"}), 400
    if not channels:
        return jsonify({"success": False, "error": "请至少选择直连或 WebVPN"}), 400
    username = data.get("loginname") or data.get("username") or data.get("xh")
    password = data.get("password")
    try:
        transports = _establish_channel_transports(
            channels, username=username, password=password
        )
        primary = "direct" if "direct" in transports else "vpn"
        token = use_transport(transports[primary])
        try:
            login_result = login_with_token(auth_token.strip())
        finally:
            reset_transport(token)
        school_token = login_result.get("token")
        student = login_result.get("student")
        if not isinstance(school_token, str) or not isinstance(student, dict):
            raise ValueError("令牌登录响应缺少令牌或学生信息")
        context = _set_auth_context(
            school_token,
            student,
            transport=transports[primary],
            channels=list(transports.keys()),
            transports=transports,
            primary=primary,
        )
        session.pop("captcha_uuid", None)
        session.pop("pending_use_vpn", None)
        links = _context_public_links(context)
        logger.info(
            "login ok xh=%s channels=%s primary=%s mode=token shared_token=1",
            context["student"].get("XH"),
            links["channels"],
            primary,
        )
        return jsonify(
            {
                "success": True,
                "data": {
                    "student": context["student"],
                    "use_vpn": links["primary"] == "vpn",
                    "links": links,
                },
                "student": context["student"],
                "use_vpn": links["primary"] == "vpn",
                "links": links,
            }
        )
    except Exception as exc:
        logger.warning("login failed mode=token channels=%s err=%s", channels, exc)
        return jsonify({"success": False, "error": str(exc)}), 401


@app.route("/api/status", methods=["GET"])
def api_status():
    context = _auth_context()
    if not context or not _owner(context):
        return jsonify({"logged_in": False})
    links = _context_public_links(context)
    return jsonify(
        {
            "logged_in": True,
            "student": context["student"],
            "use_vpn": links["primary"] == "vpn",
            "links": links,
            "websocket": _context_websocket_status(context),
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

    cache_key = _course_cache_key(batch_id, class_type, page_number, page_size)
    courses = _call_with_context(
        context, getList, context["token"], batch_id, class_type, page_number, page_size
    )
    if isinstance(courses, dict) and courses.get("code") == 200:
        _store_course_cache(context, cache_key, courses)
        return jsonify({"success": True, "data": courses, "cached": False})

    cached = _load_course_cache(context, cache_key)
    if cached is not None:
        reason = courses.get("msg") if isinstance(courses, dict) else None
        logger.warning(
            "courses refresh failed; using cache xh=%s batch=%s type=%s page=%s size=%s reason=%s",
            _owner(context),
            batch_id,
            class_type,
            page_number,
            page_size,
            reason or "request failed",
        )
        return jsonify(
            {
                "success": True,
                "data": cached["data"],
                "cached": True,
                "cached_at": cached["cached_at"],
                "warning": "实时刷新失败，已显示缓存课程",
            }
        )

    if courses is None:
        return jsonify({"success": False, "error": "请求课程列表失败"}), 502
    return (
        jsonify({"success": False, "error": courses.get("msg") or "课程列表请求失败"}),
        502,
    )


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
    alternative_to_job_id = data.get("alternativeToJobId")
    if alternative_to_job_id not in (None, "") and (
        not isinstance(alternative_to_job_id, str)
        or len(alternative_to_job_id) > 64
    ):
        return jsonify({"success": False, "error": "备选任务参数无效"}), 400
    selection_options: dict[str, str] = {}
    for key, max_length in (
        ("chooseVolunteer", 20),
        ("testClazzId", 200),
        ("needBook", 1),
    ):
        raw = data.get(key)
        if raw in (None, ""):
            continue
        if not isinstance(raw, (str, int)) or isinstance(raw, bool):
            return jsonify({"success": False, "error": "附加选课参数无效"}), 400
        normalized = str(raw)
        if not normalized or len(normalized) > max_length:
            return jsonify({"success": False, "error": "附加选课参数无效"}), 400
        selection_options[key] = normalized
    if "needBook" in selection_options and selection_options["needBook"] not in {"0", "1"}:
        return jsonify({"success": False, "error": "教材选择参数无效"}), 400
    retry_config, retry_error = _retry_configuration(data)
    if retry_error:
        return jsonify({"success": False, "error": retry_error}), 400
    batch = _find_batch(context, batch_id) if isinstance(batch_id, str) else None
    if not batch or not batch.get("beginTime"):
        return jsonify({"success": False, "error": "批次不存在或缺少开始时间"}), 400
    categories = context["categories"].get(batch_id)
    if categories is None:
        try:
            categories = _call_with_context(
                context, getTeachingClassTypes, context["token"], batch_id
            )
        except Exception as exc:
            return jsonify({"success": False, "error": f"获取课程类别失败: {exc}"}), 502
        context["categories"][batch_id] = categories
    allowed = {item["teachingClassType"] for item in categories}
    if clazz_type not in allowed or clazz_type not in SUPPORTED_TEACHING_CLASS_TYPES:
        return jsonify({"success": False, "error": "课程类别不可用"}), 400
    if not all(isinstance(value, str) and value for value in (clazz_id, secret_val)):
        return jsonify({"success": False, "error": "教学班参数不完整"}), 400
    if not all(isinstance(value, str) and len(value) <= 200 for value in (course_name, teacher)):
        return jsonify({"success": False, "error": "课程显示信息无效"}), 400
    requested = _parse_channels(data, default_vpn=bool(context.get("use_vpn")))
    available = set(_context_channels(context))
    selected = [channel for channel in requested if channel in available]
    if not selected:
        # fall back to all logged-in channels when client omits valid selection
        selected = _context_channels(context)
    transports_map = (
        context.get("transports") if isinstance(context.get("transports"), dict) else {}
    )
    shared_token = context.get("token")
    if not isinstance(shared_token, str) or not shared_token:
        return jsonify({"success": False, "error": "会话缺少登录令牌"}), 401

    jobs = []
    errors = []
    link_group_id = secrets.token_hex(16) if len(selected) > 1 else None
    for channel in selected:
        transport = transports_map.get(channel) or context.get("transport")
        try:
            job = queue_manager.add_job(
                owner=owner,
                auth_token=shared_token,
                batch_id=batch_id,
                batch_begin_time=batch["beginTime"],
                clazz_type=clazz_type,
                clazz_id=clazz_id,
                secret_val=secret_val,
                course_name=course_name,
                teacher=teacher,
                **retry_config,
                selection_options=selection_options,
                alternative_to_job_id=alternative_to_job_id or None,
                link_group_id=link_group_id,
                transport=transport,
                channel=channel,
            )
            jobs.append(job)
        except ValueError as exc:
            errors.append(f"{_channel_label(channel)}: {exc}")
    if link_group_id:
        queue_manager.finalize_link_group(owner, link_group_id)
    if not jobs:
        logger.warning(
            "queue create rejected xh=%s clazz=%s err=%s", owner, clazz_id, errors
        )
        return jsonify({"success": False, "error": "；".join(errors) or "任务创建失败"}), 409
    logger.info(
        "queue create xh=%s jobs=%s course=%s clazz=%s channels=%s shared_token=1",
        owner,
        [job.get("id") for job in jobs],
        course_name,
        clazz_id,
        selected,
    )
    return (
        jsonify(
            {
                "success": True,
                "job": jobs[0],
                "jobs": jobs,
                "channels": selected,
                "errors": errors or None,
            }
        ),
        201,
    )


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


@app.route("/api/queue/<job_id>", methods=["PATCH"])
def api_queue_update(job_id: str):
    context, error = _require_auth()
    if error:
        return error
    data = _json_object()
    if data is None:
        return jsonify({"success": False, "error": "请求体必须是 JSON 对象"}), 400
    retry_config, retry_error = _retry_configuration(data)
    if retry_error:
        return jsonify({"success": False, "error": retry_error}), 400
    try:
        job = queue_manager.update_job_config(_owner(context), job_id, **retry_config)
    except KeyError:
        return jsonify({"success": False, "error": "任务不存在"}), 404
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 409
    return jsonify({"success": True, "job": job})


@app.route("/api/queue/clear", methods=["POST"])
def api_queue_clear():
    context, error = _require_auth()
    if error:
        return error
    return jsonify({"success": True, **queue_manager.clear_jobs(_owner(context))})




@app.route("/api/switch_transport", methods=["POST"])
def api_switch_transport():
    """Hot-switch access channels after login without re-login.

    School Authorization token stays shared. Adding WebVPN only establishes the
    VPN session; it does not call /auth/login again (which would invalidate the
    current token).
    """
    context, error = _require_auth()
    if error:
        return error
    data = _json_object()
    if data is None:
        return jsonify({"success": False, "error": "请求体必须是 JSON 对象"}), 400

    current = _context_channels(context)
    if "channels" in data or "links" in data:
        desired = _parse_channels(data, default_vpn=False)
    elif "useVpn" in data or "use_vpn" in data:
        # Legacy single-target toggle: replace current set with one channel.
        desired = ["vpn" if _boolish(data.get("useVpn", data.get("use_vpn"))) else "direct"]
    else:
        desired = list(current)

    if not desired:
        return jsonify({"success": False, "error": "请至少选择直连或 WebVPN"}), 400

    current_set = set(current)
    desired_set = set(desired)
    to_add = [c for c in desired if c not in current_set]
    to_remove = [c for c in current if c not in desired_set]

    student = context.get("student") or {}
    loginname = data.get("loginname") or data.get("username") or student.get("XH")
    password = data.get("password")
    auth_token = context.get("token")
    if not isinstance(auth_token, str) or not auth_token:
        return jsonify({"success": False, "error": "会话缺少登录令牌"}), 401

    transports_map = (
        dict(context.get("transports"))
        if isinstance(context.get("transports"), dict)
        else {}
    )
    if not transports_map and isinstance(context.get("transport"), XsxkTransport):
        transports_map[current[0] if current else "direct"] = context["transport"]

    if not to_add and not to_remove:
        links = _context_public_links(context)
        return jsonify(
            {
                "success": True,
                "unchanged": True,
                "use_vpn": links["primary"] == "vpn",
                "links": links,
                "student": context.get("student"),
                "updated_jobs": 0,
                "cancelled_jobs": 0,
                "message": "链路未变化",
            }
        )

    # Adding VPN needs credentials for SSO only (no captcha / no school re-login).
    if "vpn" in to_add:
        if not isinstance(loginname, str) or not loginname.strip():
            return jsonify({"success": False, "error": "添加 WebVPN 需要学号"}), 400
        if not isinstance(password, str) or not password.strip():
            return (
                jsonify(
                    {
                        "success": False,
                        "error": "添加 WebVPN 需要密码以建立 VPN 会话",
                        "need_password": True,
                    }
                ),
                400,
            )

    try:
        for channel in to_add:
            use_vpn = channel == "vpn"
            transport = _build_transport(use_vpn)
            if use_vpn:
                token = use_transport(transport)
                try:
                    transport.establish_vpn(loginname.strip(), password.strip())
                finally:
                    reset_transport(token)
            # Optional light probe: ensure token still works on the new transport.
            probe = use_transport(transport)
            try:
                login_with_token(auth_token)
            except Exception as exc:
                raise ConnectionError(
                    f"{_channel_label(channel)} 探测失败: {exc}"
                ) from exc
            finally:
                reset_transport(probe)
            transports_map[channel] = transport

        for channel in to_remove:
            transports_map.pop(channel, None)

        primary = "direct" if "direct" in desired else "vpn"
        if primary not in transports_map and desired:
            primary = desired[0]
        context["channels"] = list(desired)
        context["transports"] = transports_map
        context["primary"] = primary
        context["use_vpn"] = primary == "vpn"
        context["transport"] = transports_map.get(primary) or context.get("transport")
        # Keep student/token; categories stay valid (same school session).

        websocket_client = context.get("websocket")
        if callable(getattr(websocket_client, "update_connection", None)):
            websocket_client.update_connection(auth_token, context["transport"])

        owner = _owner(context)
        rebind_result = {"updated": 0, "cancelled": 0}
        if owner:
            rebind_result = queue_manager.rebind_transport(
                owner,
                transports=transports_map,
                auth_token=auth_token,
                remove_channels=to_remove,
            )
        links = _context_public_links(context)
        labels = "+".join(links["labels"])
        logger.info(
            "switch transport xh=%s channels=%s add=%s remove=%s jobs=%s",
            owner,
            desired,
            to_add,
            to_remove,
            rebind_result,
        )
        return jsonify(
            {
                "success": True,
                "use_vpn": links["primary"] == "vpn",
                "links": links,
                "student": context.get("student"),
                "updated_jobs": rebind_result.get("updated", 0),
                "cancelled_jobs": rebind_result.get("cancelled", 0),
                "message": f"链路已更新为 {labels}",
            }
        )
    except Exception as exc:
        logger.warning(
            "switch transport failed xh=%s desired=%s err=%s",
            student.get("XH"),
            desired,
            exc,
        )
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


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _public_url(host: str, port: int) -> str:
    browse_host = "127.0.0.1" if host in {"0.0.0.0", "::", "[::]"} else host
    if ":" in browse_host and not browse_host.startswith("["):
        browse_host = f"[{browse_host}]"
    return f"http://{browse_host}:{port}/"


def _open_browser_when_ready(url: str, host: str, port: int, timeout: float = 15.0) -> None:
    """Open the default browser after the local HTTP server accepts connections."""
    import socket
    import time
    import webbrowser

    probe_host = "127.0.0.1" if host in {"0.0.0.0", "::", "[::]"} else host
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection((probe_host, port), timeout=0.5):
                break
        except OSError:
            time.sleep(0.15)
    else:
        logger.warning("browser open skipped; server not ready url=%s", url)
        return
    try:
        if not webbrowser.open(url, new=1, autoraise=True):
            logger.warning("browser open returned false url=%s", url)
            return
        logger.info("opened browser url=%s", url)
    except Exception as exc:
        logger.warning("browser open failed url=%s err=%s", url, exc)


if __name__ == "__main__":
    from waitress import serve

    setup_logging()
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    threads = int(os.environ.get("WAITRESS_THREADS", "4"))
    open_browser = _env_flag("XSXK_OPEN_BROWSER", default=True)
    url = _public_url(host, port)
    logger.info(
        "starting xsxk-nuist host=%s port=%s threads=%s access_log=%s log_file=%s open_browser=%s",
        host,
        port,
        threads,
        os.environ.get("XSXK_ACCESS_LOG", "1"),
        os.environ.get("XSXK_LOG_FILE") or "-",
        open_browser,
    )
    if open_browser:
        threading.Thread(
            target=_open_browser_when_ready,
            args=(url, host, port),
            name="open-browser",
            daemon=True,
        ).start()
    serve(app, host=host, port=port, threads=threads)
