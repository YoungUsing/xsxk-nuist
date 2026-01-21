# 使用示例:
import sys
import os

# 添加项目根目录到 Python 路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import nuist_xsxk_api


# 使用示例
if __name__ == "__main__":
    # 示例参数（请替换为实际值）
    auth_token = "Bearer your_token_here"  # 认证令牌
    batch_id = "20231101"  # 批次ID
    course_type = "1"  # 课程类型
    course_id = "C001"  # 课程ID
    secret_value = "abc123"  # 安全验证值
    
    # 调用函数
    result = nuist_xsxk_api.addClass(
        authorization=auth_token,
        batchid=batch_id,
        clazz_type=course_type,
        clazz_id=course_id,
        secret_val=secret_value
    )
    
    # 处理响应
    if result is not None:
        print(f"状态码: {result.status_code}")
        print(f"响应内容: {result.text}")
        
        # 如果是JSON响应，可以这样解析
        try:
            json_response = result.json()
            print(f"JSON响应: {json_response}")
        except:
            pass