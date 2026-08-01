# 使用示例:
import sys
import os

# 添加项目根目录到 Python 路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from legacy_app import nuist_xsxk_api


# 使用示例
if __name__ == "__main__":
    # 示例参数（请替换为实际值）
    auth_token = "Bearer your_token_here"  # 认证令牌
    batch_id = "20231101"  # 批次ID
    course_type = "1"  # 课程类型
    course_id = "C001"  # 课程ID
    secret_value = "abc123"  # 安全验证值
    
    # 调用函数
    result = nuist_xsxk_api.addClass(auth_token,batch_id,course_type,course_id,secret_value)
    
    # code == 200 仅表示请求已进入校方队列，不代表最终选中。
    print(f"已提交: {result['submitted']}")
    print(f"业务码: {result['code']}")
    print(f"消息: {result['message']}")
