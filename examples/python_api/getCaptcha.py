# 使用示例:get_captcha()
import sys
import os

# 添加项目根目录到 Python 路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from legacy_app import nuist_xsxk_api

try:
    captcha, uuid = nuist_xsxk_api.getCaptcha()
    print(f"UUID: {uuid}")
    print(f"验证码base64数据长度: {len(captcha)}")
    
except Exception as e:
    print(f"错误: {e}")
