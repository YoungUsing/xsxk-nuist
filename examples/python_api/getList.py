
# 使用示例
import sys
import os

# 添加项目根目录到 Python 路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import json
from legacy_app import nuist_xsxk_api

if __name__ == "__main__":
    # 示例参数
    auth_token = "your_authorization_token_here"
    batch_id = "your_batchid_here"
    class_type = "your_teaching_class_type_here"
    
    # 调用函数
    result = nuist_xsxk_api.getList(auth_token, batch_id, class_type)
    
    if result:
        print("请求成功!")
        print(f"响应数据: {json.dumps(result, ensure_ascii=False, indent=2)}")
