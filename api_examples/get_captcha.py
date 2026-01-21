# 使用示例:get_captcha()
import nuist_xsxk_api

try:
    captcha, uuid = nuist_xsxk_api.get_captcha()
    print(f"UUID: {uuid}")
    print(f"验证码base64数据长度: {len(captcha)}")
    
except Exception as e:
    print(f"错误: {e}")