import os
import json
import time
import threading
import requests
from datetime import datetime
from flask import Flask, render_template, request, jsonify, session
from nuist_xsxk_api import (
    getSRVTime, getCaptcha, login, refreshBatchList, getList, addClass
)

app = Flask(__name__)
app.secret_key = os.urandom(24)

# ---------- 全局状态 ----------
user_token = None
login_info = {}
grab_task = None
task_running = False
log_messages = []
MAX_LOG = 100

def add_log(msg: str, level: str = "info"):
    """添加日志"""
    timestamp = datetime.now().strftime("%H:%M:%S")
    log_messages.append(f"[{timestamp}] [{level.upper()}] {msg}")
    if len(log_messages) > MAX_LOG:
        log_messages.pop(0)

def clear_logs():
    log_messages.clear()

def get_time_offset():
    """返回服务器时间戳与本地时间戳的差值（毫秒）"""
    srv_ts, online = getSRVTime()
    if srv_ts is None:
        return None, None
    local_ts = int(time.time() * 1000)
    offset = srv_ts - local_ts
    return offset, srv_ts

def fetch_batch_list_from_server():
    """主动从服务器获取批次列表（备用）"""
    global user_token
    if not user_token:
        return []
    try:
        # 根据实际抓包调整此 URL
        url = "https://xsxk.nuist.edu.cn/xsxk/elective/batch/list"
        headers = {"Authorization": user_token}
        resp = requests.get(url, headers=headers, timeout=5)
        if resp.status_code == 200:
            data = resp.json()
            if data.get('code') == 200:
                return data.get('data', [])
    except Exception as e:
        add_log(f"获取批次列表失败: {e}", "warning")
    return []

def grab_course_task(authorization, batch_id, clazz_type, clazz_id, secret_val, target_time_str, offset_ms):
    """抢课后台任务，使用固定偏移量"""
    global task_running
    task_running = True
    add_log(f"抢课任务启动，目标时间: {target_time_str}，偏移量: {offset_ms} ms")

    try:
        target_dt = datetime.strptime(target_time_str, "%Y-%m-%d %H:%M:%S")
    except:
        add_log("目标时间格式错误，任务终止", "error")
        task_running = False
        return

    # 等待到达目标时间（基于本地时间 + 偏移量）
    while task_running:
        now_srv = int(time.time() * 1000) + offset_ms
        target_srv = int(target_dt.timestamp() * 1000)

        if now_srv >= target_srv:
            add_log(f"已达到目标时间，开始发送选课请求")
            break
        else:
            wait_ms = target_srv - now_srv
            time.sleep(min(wait_ms / 1000, 0.5))

    if not task_running:
        add_log("任务被手动停止", "warning")
        return

    # 循环发送选课请求
    success = False
    retry_count = 0
    max_retries = 100

    while task_running and not success and retry_count < max_retries:
        retry_count += 1
        add_log(f"第 {retry_count} 次尝试选课...")
        try:
            resp = addClass(authorization, batch_id, clazz_type, clazz_id, secret_val)
            if resp is None:
                add_log("请求失败，网络错误或超时", "error")
                time.sleep(0.3)
                continue
            if resp.status_code != 200:
                add_log(f"HTTP {resp.status_code}，稍后重试", "warning")
                time.sleep(0.5)
                continue
            data = resp.json()
            code = data.get("code")
            msg = data.get("msg", "")
            if code == 200:
                add_log(f"✅ 选课成功！服务器返回: {msg}", "success")
                success = True
                break
            else:
                add_log(f"选课失败: {msg} (code={code})", "warning")
                time.sleep(0.4 if "频繁" not in msg else 1.0)
        except Exception as e:
            add_log(f"请求异常: {str(e)}", "error")
            time.sleep(0.5)

    if success:
        add_log("🎉 抢课成功！任务结束。")
    elif not task_running:
        add_log("任务已停止")
    else:
        add_log("达到最大重试次数，任务终止", "warning")

    task_running = False

# ---------- Flask 路由 ----------
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/get_captcha', methods=['POST'])
def api_get_captcha():
    try:
        captcha_b64, uuid = getCaptcha()
        # 去除可能存在的 data:image 前缀
        if ',' in captcha_b64 and captcha_b64.startswith('data:image'):
            captcha_b64 = captcha_b64.split(',', 1)[1]
        session['captcha_uuid'] = uuid
        return jsonify({'success': True, 'captcha': captcha_b64, 'uuid': uuid})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/login', methods=['POST'])
def api_login():
    global user_token, login_info
    data = request.json
    loginname = data.get('loginname')
    password = data.get('password')
    captcha = data.get('captcha')
    uuid = data.get('uuid') or session.get('captcha_uuid')

    if not all([loginname, password, captcha, uuid]):
        return jsonify({'success': False, 'error': '参数不完整'})

    try:
        result = login(loginname, password, captcha, uuid)
        # 提取 token（兼容多种字段名）
        token = None
        if isinstance(result, dict):
            token = result.get('token') or result.get('accessToken') or result.get('access_token')
            if not token and 'data' in result and isinstance(result['data'], dict):
                token = result['data'].get('token') or result['data'].get('accessToken') or result['data'].get('access_token')
        if not token:
            print("登录返回数据结构:", json.dumps(result, indent=2, ensure_ascii=False))
            return jsonify({'success': False, 'error': '登录返回数据中未找到 token'})

        user_token = token
        login_info = result
        add_log(f"用户 {loginname} 登录成功")
        return jsonify({'success': True, 'token': token, 'data': result})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/logout', methods=['POST'])
def api_logout():
    global user_token, login_info
    user_token = None
    login_info = {}
    session.clear()
    add_log("已退出登录")
    return jsonify({'success': True})

@app.route('/api/server_time', methods=['GET'])
def api_server_time():
    offset, srv_ts = get_time_offset()
    online = None
    if srv_ts:
        _, online = getSRVTime()
    local_ts = int(time.time() * 1000)
    return jsonify({
        'success': offset is not None,
        'server_time': srv_ts,
        'local_time': local_ts,
        'offset_ms': offset,
        'online_count': online
    })

@app.route('/api/batches', methods=['GET'])
def api_get_batches():
    global user_token, login_info
    if not user_token:
        return jsonify({'success': False, 'error': '请先登录'})

    batches = []
    # 1. 从 login_info 提取
    if login_info:
        data_part = login_info.get('data') or login_info
        batch_list = data_part.get('batchList') or data_part.get('batches') or []
        for b in batch_list:
            batches.append({
                'id': b.get('id') or b.get('batchId'),
                'name': b.get('name') or b.get('batchName') or str(b.get('id'))
            })
    # 2. 若没有，主动请求
    if not batches:
        server_batches = fetch_batch_list_from_server()
        for b in server_batches:
            batches.append({
                'id': b.get('id') or b.get('batchId'),
                'name': b.get('name') or b.get('batchName') or str(b.get('id'))
            })

    if batches:
        return jsonify({'success': True, 'batches': batches})
    else:
        return jsonify({'success': False, 'error': '未找到可用批次，请手动输入'})

@app.route('/api/refresh_batch', methods=['POST'])
def api_refresh_batch():
    global user_token
    if not user_token:
        return jsonify({'success': False, 'error': '请先登录'})
    data = request.json
    batch_id = data.get('batchId')
    if not batch_id:
        return jsonify({'success': False, 'error': '缺少 batchId'})
    try:
        result = refreshBatchList(user_token, batch_id)
        if result.get('success'):
            add_log(f"批次 {batch_id} 刷新成功")
            return jsonify({'success': True, 'data': result.get('data')})
        else:
            return jsonify({'success': False, 'error': result.get('error')})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/get_courses', methods=['POST'])
def api_get_courses():
    global user_token
    if not user_token:
        return jsonify({'success': False, 'error': '请先登录'})
    data = request.json
    batch_id = data.get('batchId')
    teaching_class_type = data.get('teachingClassType', '')
    page_size = data.get('pageSize', 100)
    if not batch_id:
        return jsonify({'success': False, 'error': '缺少 batchId'})
    try:
        result = getList(user_token, batch_id, teaching_class_type, page_size)
        if result and result.get('code') == 200:
            rows = result.get('data', {}).get('rows', [])
            add_log(f"获取课程列表成功，共 {len(rows)} 门")
            return jsonify({'success': True, 'data': result.get('data')})
        else:
            error_msg = result.get('msg') if result else '请求失败'
            return jsonify({'success': False, 'error': error_msg})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/start_grab', methods=['POST'])
def api_start_grab():
    global user_token, grab_task, task_running
    if task_running:
        return jsonify({'success': False, 'error': '已有抢课任务正在运行'})
    if not user_token:
        return jsonify({'success': False, 'error': '请先登录'})

    data = request.json
    required = ['batchId', 'clazzType', 'clazzId', 'secretVal', 'targetTime', 'offsetMs']
    if not all(k in data for k in required):
        return jsonify({'success': False, 'error': '参数不完整'})

    clear_logs()
    offset_ms = int(data['offsetMs'])

    grab_task = threading.Thread(
        target=grab_course_task,
        args=(
            user_token,
            data['batchId'],
            data['clazzType'],
            data['clazzId'],
            data['secretVal'],
            data['targetTime'],
            offset_ms
        ),
        daemon=True
    )
    grab_task.start()
    return jsonify({'success': True, 'message': '抢课任务已启动'})

@app.route('/api/stop_grab', methods=['POST'])
def api_stop_grab():
    global task_running
    if task_running:
        task_running = False
        add_log("收到停止指令，正在终止...")
        return jsonify({'success': True})
    else:
        return jsonify({'success': False, 'error': '没有运行中的任务'})

@app.route('/api/logs', methods=['GET'])
def api_logs():
    return jsonify({'logs': log_messages, 'running': task_running})

@app.route('/api/status', methods=['GET'])
def api_status():
    return jsonify({
        'logged_in': user_token is not None,
        'task_running': task_running,
        'login_info': login_info if user_token else None
    })

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)