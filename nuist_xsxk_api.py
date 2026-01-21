##时间获取开始
import requests
import json
from typing import Optional, Tuple
from requests.exceptions import RequestException

def getSRVTime() -> Tuple[Optional[int], Optional[int]]:
    """
    获取选课系统时间戳和在线人数
    
    Returns:
        Tuple[Optional[int], Optional[int]]: (时间戳, 在线人数)
        如果获取失败，返回 (None, None)
    """
    url = "https://xsxk.nuist.edu.cn/xsxk/web/now"
    
    try:
        # 发送POST请求
        response = requests.post(url, timeout=10)
        response.raise_for_status()  # 检查HTTP状态码
        
        # 解析JSON响应
        result = response.json()
        
        # 检查返回的code和msg
        if result.get("code") == 200 and result.get("msg") == "操作成功":
            data = result.get("data", {})
            current_time = data.get("currentTime")
            online_count = data.get("onlineCount")
            
            # 验证数据类型
            if isinstance(current_time, (int, float)) and isinstance(online_count, int):
                return int(current_time), online_count
            else:
                print(f"数据类型错误: currentTime={current_time}, onlineCount={online_count}")
                return None, None
        else:
            print(f"API返回错误: code={result.get('code')}, msg={result.get('msg')}")
            return None, None
            
    except RequestException as e:
        print(f"网络请求失败: {e}")
        return None, None
    except json.JSONDecodeError as e:
        print(f"JSON解析失败: {e}")
        return None, None
    except Exception as e:
        print(f"未知错误: {e}")
        return None, None

#时间获取终止

#验证码获取开始

import requests
import json
from typing import Union, Dict, Any

def getCaptcha():
    """
    获取验证码和UUID
    返回值:
        tuple: (captcha, uuid) - 验证码图片的base64数据和UUID
    异常:
        Exception: 当请求失败或响应码不为200时抛出
    """
    url = "https://xsxk.nuist.edu.cn/xsxk/auth/captcha"
    try:
        # 发送POST请求
        response = requests.post(url)
        
        # 检查HTTP状态码
        response.raise_for_status()
        
        # 解析JSON响应
        data = response.json()
        
        # 检查业务状态码
        if (data.get("code") == 200) and (data.get("msg") == "操作成功"):
            # 提取captcha和uuid
            captcha = data.get("data", {}).get("captcha")
            uuid = data.get("data", {}).get("uuid")
            if captcha and uuid:
                return captcha, uuid
            else:
                raise Exception("响应数据中缺少captcha或uuid")
        else:
            # 从响应中获取错误信息，如果msg不存在则使用默认消息
            error_msg = data.get("msg", "操作失败")
            raise Exception(f"获取验证码失败: {error_msg}")
            
    except requests.exceptions.RequestException as e:
        raise Exception(f"网络请求失败: {str(e)}")
    except json.JSONDecodeError as e:
        raise Exception(f"响应数据解析失败: {str(e)}")
    except Exception as e:
        raise Exception(f"获取验证码时发生错误: {str(e)}")

#验证码获取终止

#登录相关开始

import requests
import re
import base64
import json
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from typing import Dict, Optional, Any

def aes_ecb_encrypt(text: str, key: str) -> str:
    """
    AES-ECB加密
    """
    # 将key和text转换为bytes
    key_bytes = key.encode('utf-8')
    text_bytes = text.encode('utf-8')
    
    # 创建AES ECB加密器
    cipher = AES.new(key_bytes, AES.MODE_ECB)
    
    # 使用PKCS7填充
    padded_text = pad(text_bytes, AES.block_size)
    
    # 加密
    encrypted = cipher.encrypt(padded_text)
    
    # 返回base64编码
    return base64.b64encode(encrypted).decode('utf-8')

def get_aes_key() -> str:
    """
    从网页获取AES密钥
    """
    url = "https://xsxk.nuist.edu.cn/xsxk/profile/index.html"
    
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
        'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
    }
    
    try:
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        
        # 使用正则表达式提取aesKey
        # 匹配 loginVue.loginForm.aesKey = 'xxxx' 格式
        pattern = r"loginVue\.loginForm\.aesKey\s*=\s*['\"]([^'\"]+)['\"]"
        match = re.search(pattern, response.text)
        
        if match:
            aes_key = match.group(1)
            print(f"成功获取AES密钥: {aes_key}")
            return aes_key
        else:
            raise ValueError("未找到AES密钥，请检查网页结构")
            
    except requests.RequestException as e:
        raise ConnectionError(f"获取AES密钥失败: {e}")
    except Exception as e:
        raise ValueError(f"解析AES密钥失败: {e}")

def login(loginname: str, password: str, captcha: str, uuid: str) -> Dict[str, Any]:
    """
    登录函数
    
    Args:
        loginname: 登录名（学号）
        password: 密码
        captcha: 验证码
        uuid: 验证码UUID
    
    Returns:
        登录成功返回data部分，失败抛出异常
        
    Raises:
        ConnectionError: 网络连接错误
        ValueError: 参数错误或解析失败
        Exception: 登录失败，包含错误信息
    """
    
    # 1. 获取AES密钥
    print("正在获取AES密钥...")
    aes_key = get_aes_key()
    
    # 2. 加密密码
    print("正在加密密码...")
    encrypted_password = aes_ecb_encrypt(password, aes_key)
    
    # 3. 准备请求数据
    login_url = "https://xsxk.nuist.edu.cn/xsxk/auth/login"
    
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'application/json, text/plain, */*',
        'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
        'Content-Type': 'application/x-www-form-urlencoded',
        'Origin': 'https://xsxk.nuist.edu.cn',
        'Referer': 'https://xsxk.nuist.edu.cn/xsxk/profile/index.html',
    }
    
    data = {
        'loginname': loginname,
        'password': encrypted_password,
        'captcha': captcha,
        'uuid': uuid
    }
    
    # 4. 发送登录请求
    print("正在发送登录请求...")
    try:
        response = requests.post(login_url, headers=headers, data=data, timeout=10)
        response.raise_for_status()
        
        # 解析响应
        result = response.json()
        print(f"响应状态码: {result.get('code')}")
        print(f"响应消息: {result.get('msg')}")
        
        # 检查登录结果
        if result.get('code') == 200:
            data = result.get('data')
            if data is not None:
                print("登录成功！")
                return data
            else:
                raise Exception("登录失败: 响应数据为空")
        else:
            error_msg = result.get('msg', '未知错误')
            raise Exception(f"登录失败: {error_msg}")
            
    except requests.RequestException as e:
        raise ConnectionError(f"网络请求失败: {e}")
    except json.JSONDecodeError:
        raise ValueError("响应不是有效的JSON格式")
    except Exception as e:
        raise e
    
#登录相关终止

#刷新选课批次列表开始
import requests
import json

def refreshBatchList(auth_token, batch_id):
    """
    发送POST请求到指定接口
    
    Args:
        auth_token: 授权token
        batch_id: 批次ID
    """
    # 请求URL
    url = "https://xsxk.nuist.edu.cn/xsxk/elective/user"
    
    # 设置请求头，包含Authorization
    headers = {
        "Authorization": auth_token,
        "Content-Type": "application/x-www-form-urlencoded",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://xsxk.nuist.edu.cn",
        "Referer": "https://xsxk.nuist.edu.cn/xsxk/elective/index.html"
    }
    
    # 请求体，包含batchid参数
    # 根据您的需求调整请求体格式，这里假设需要传入batchid
    payload = "batchId=" + batch_id

    try:
        print(f"发送POST请求到: {url}")
        print(f"Authorization Token: {auth_token[:20]}...")
        print(f"批次ID: {batch_id}")
        
        # 发送POST请求
        response = requests.post(
            url, 
            headers=headers, 
            data=payload,
            timeout=10
        )
        # 检查响应状态码
        if response.status_code == 200:
            # 解析JSON响应
            response_data = response.json()
            
            # 检查返回的code是否为200
            if response_data.get("code") == 200:
                # 返回data字段
                data = response_data.get("data", {})
                return {
                    "success": True,
                    "data": data,
                    "raw_response": response_data
                }
            else:
                error_msg = f"请求失败，返回码: {response_data.get('code')}, 消息: {response_data.get('msg')}"
                return {
                    "success": False,
                    "error": error_msg,
                    "raw_response": response_data
                }
        else:
            error_msg = f"HTTP请求失败，状态码: {response.status_code}"
            return {
                "success": False,
                "error": error_msg,
                "raw_response": response.text
            }
            
    except requests.exceptions.Timeout:
        error_msg = "请求超时"
        print(error_msg)
        return {
            "success": False,
            "error": error_msg
        }
    except requests.exceptions.RequestException as e:
        error_msg = f"请求发生异常: {e}"
        print(error_msg)
        return {
            "success": False,
            "error": error_msg
        }
    except json.JSONDecodeError as e:
        error_msg = f"JSON解析错误: {e}"
        print(error_msg)
        print(f"响应内容: {response.text}")
        return {
            "success": False,
            "error": error_msg,
            "raw_response": response.text
        }


#刷新选课批次列表终止

#获取课程列表开始
import requests
import json

def getList(authorization_token, batch_id, teaching_class_type, page_size=100):
    """
    获取课程列表
    
    参数:
    authorization_token: 认证token
    batch_id: 批次ID
    teaching_class_type: 教学班类型
    page_number: 页码，默认为1
    page_size: 每页大小，默认为100
    
    返回:
    响应结果
    """
    # 请求URL
    url = "https://xsxk.nuist.edu.cn/xsxk/elective/clazz/list"
    
    # 请求头
    headers = {
        "authorization": authorization_token,
        "batchid": batch_id,
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    
    # 请求体
    payload = {
        "teachingClassType": teaching_class_type,
        "pageNumber": 1,
        "pageSize": page_size,
        "orderBy": "",
        "campus": "01",
        "SFYX": "2"
    }
    
    try:
        # 发送POST请求
        response = requests.post(
            url=url,
            headers=headers,
            data=json.dumps(payload),  # 将字典转换为JSON字符串
            timeout=10
        )
        
        # 返回响应结果
        response.raise_for_status()  # 如果响应状态码不是200，将抛出异常
        return response.json()
        
    except requests.exceptions.RequestException as e:
        print(f"请求失败: {e}")
        return None
    except json.JSONDecodeError as e:
        print(f"JSON解析失败: {e}")
        return None

#获取课程列表终止

#提交选课请求开始
import requests

def addClass(authorization, batchid, clazz_type, clazz_id, secret_val):
    """
    添加选修课程
    
    Parameters:
    -----------
    authorization : str
        认证令牌
    batchid : str
        批次ID
    clazz_type : str
        课程类型
    clazz_id : str
        课程ID
    secret_val : str
        安全验证值
    """
    
    # 请求URL
    url = "https://xsxk.nuist.edu.cn/xsxk/elective/clazz/add"
    
    # 请求头
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Authorization": authorization
    }
    
    # 请求参数
    params = {
        "batchid": batchid
    }
    
    # 请求体数据
    data = {
        "clazzType": clazz_type,
        "clazzId": clazz_id,
        "secretVal": secret_val
    }
    
    try:
        # 发送POST请求
        response = requests.post(
            url=url,
            headers=headers,
            params=params,
            data=data,
            timeout=10  # 设置超时时间
        )
        
        # 返回响应结果
        return response
        
    except requests.exceptions.RequestException as e:
        print(f"请求发生错误: {e}")
        return None

#提交选课请求终止