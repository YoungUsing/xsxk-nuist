import sys
import os

# 添加项目根目录到 Python 路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from legacy_app import nuist_xsxk_api

# 使用示例
if __name__ == "__main__":
    # 基本使用
    timestamp, count = nuist_xsxk_api.getSRVTime()
    
    if timestamp and count:
        print(f"当前时间戳: {timestamp}")
        print(f"在线人数: {count}")
        
        # 如果需要，可以将时间戳转换为可读格式
        from datetime import datetime
        dt = datetime.fromtimestamp(timestamp / 1000)  # 注意：时间戳是毫秒级的
        print(f"格式化时间: {dt.strftime('%Y-%m-%d %H:%M:%S')}")
    else:
        print("获取时间信息失败")
