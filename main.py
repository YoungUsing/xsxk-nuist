import base64
import json
import re
import time
from flask import Flask, render_template, request, jsonify, session
from nuist_xsxk_api import (
    getCaptcha,
    login,
    refreshBatchList,
    getList,
    addClass,
    getSRVTime,   # 时间获取函数
)

app = Flask(__name__)
app.secret_key = 'your-secret-key-change-in-production'

def extract_token_from_login_data(login_data):
    return login_data.get('token')

@app.route('/')
def index():
    return render_template('index.html')

# ---------- 获取服务器时间（含在线人数）----------
@app.route('/api/server_time', methods=['GET'])
def api_server_time():
    try:
        ts, online = getSRVTime()
        if ts is None:
            return jsonify({'success': False, 'error': '获取时间失败'}), 500
        # 返回服务器时间戳（毫秒）和在线人数
        return jsonify({
            'success': True,
            'server_time': ts,
            'online_count': online,
            'local_time': int(time.time() * 1000)   # 本地毫秒时间，用于前端计算偏移
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

# ---------- 验证码 ----------
@app.route('/api/captcha', methods=['POST'])
def api_captcha():
    try:
        captcha_b64, uuid = getCaptcha()
        session['captcha_uuid'] = uuid
        return jsonify({'success': True, 'captcha': captcha_b64, 'uuid': uuid})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

# ---------- 登录 ----------
@app.route('/api/login', methods=['POST'])
def api_login():
    data = request.json
    loginname = data.get('loginname')
    password = data.get('password')
    captcha = data.get('captcha')
    uuid = data.get('uuid')

    if not all([loginname, password, captcha, uuid]):
        return jsonify({'success': False, 'error': '缺少必要参数'}), 400

    try:
        login_result = login(loginname, password, captcha, uuid)
        token = extract_token_from_login_data(login_result)
        session['auth_token'] = token
        session['student'] = login_result.get('student')
        return jsonify({'success': True, 'data': login_result})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

# ---------- 刷新批次 ----------
@app.route('/api/refresh_batch', methods=['POST'])
def api_refresh_batch():
    token = session.get('auth_token')
    if not token:
        return jsonify({'success': False, 'error': '未登录'}), 401

    data = request.json
    batch_id = data.get('batchId')
    if not batch_id:
        return jsonify({'success': False, 'error': '缺少 batchId'}), 400

    result = refreshBatchList(token, batch_id)
    if result.get('success'):
        if 'data' in result and 'student' in result['data']:
            session['student'] = result['data']['student']
        return jsonify(result)
    else:
        return jsonify(result), 500

# ---------- 获取课程列表（支持多种教学班类型）----------
@app.route('/api/courses', methods=['POST'])
def api_courses():
    token = session.get('auth_token')
    if not token:
        return jsonify({'success': False, 'error': '未登录'}), 401

    data = request.json
    batch_id = data.get('batchId')
    teaching_class_type = data.get('teachingClassType', 'XGKC')
    page_size = data.get('pageSize', 100)

    if not batch_id:
        return jsonify({'success': False, 'error': '缺少 batchId'}), 400

    try:
        courses = getList(token, batch_id, teaching_class_type, page_size)
        if courses is None:
            return jsonify({'success': False, 'error': '请求课程列表失败'}), 500
        return jsonify({'success': True, 'data': courses})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

# ---------- 选课 ----------
@app.route('/api/add_course', methods=['POST'])
def api_add_course():
    token = session.get('auth_token')
    if not token:
        return jsonify({'success': False, 'error': '未登录'}), 401

    data = request.json
    batch_id = data.get('batchId')
    clazz_type = data.get('clazzType')
    clazz_id = data.get('clazzId')
    secret_val = data.get('secretVal')

    if not all([batch_id, clazz_type, clazz_id, secret_val]):
        return jsonify({'success': False, 'error': '缺少必要参数'}), 400

    try:
        resp = addClass(token, batch_id, clazz_type, clazz_id, secret_val)
        if resp is None:
            return jsonify({'success': False, 'error': '请求失败'}), 500
        try:
            result = resp.json()
            return jsonify({'success': resp.status_code == 200, 'data': result})
        except:
            return jsonify({'success': False, 'error': resp.text}), resp.status_code
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

# ---------- 状态 ----------
@app.route('/api/status', methods=['GET'])
def api_status():
    token = session.get('auth_token')
    student = session.get('student')
    if token and student:
        return jsonify({
            'logged_in': True,
            'student': student,
            'token_preview': token[:20] + '...'
        })
    else:
        return jsonify({'logged_in': False})

@app.route('/api/logout', methods=['POST'])
def api_logout():
    session.clear()
    return jsonify({'success': True})

if __name__ == '__main__':
    app.run(debug=True, port=5000)