import requests
import json
from typing import Union, Dict, Any

# 进阶版：带回调函数的版本

def get_captcha():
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


