import sys
import os
import json

# 添加项目根目录到 Python 路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from legacy_app import nuist_xsxk_api

def extract_batch_info(data):
    """从返回的数据中提取批次信息"""
    if not data or "student" not in data:
        return None
    
    student_data = data["student"]
    batch_list = student_data.get("electiveBatchList", [])
    
    print("\n批次信息:")
    print("-" * 50)
    for i, batch in enumerate(batch_list, 1):
        print(f"{i}. 批次名称: {batch.get('name')}")
        print(f"   批次代码: {batch.get('code')}")
        print(f"   批次类型: {batch.get('typeName')}")
        print(f"   是否可选: {'是' if batch.get('canSelect') == '1' else '否'}")
        print(f"   开始时间: {batch.get('beginTime')}")
        print(f"   结束时间: {batch.get('endTime')}")
        if batch.get("noSelectReason"):
            print(f"   不可选原因: {batch.get('noSelectReason')}")
        print("-" * 30)
    
    return batch_list

def main():
    
    # 从用户输入获取参数
    try:
        # 获取Authorization token
        auth_token = input("请输入Authorization token (或按Enter使用默认值): ").strip()
        # 获取批次ID
        batch_id = input("请输入批次ID (或按Enter使用默认值): ").strip()
        # 发送请求
        result = nuist_xsxk_api.refreshBatchList(auth_token, batch_id)
        
        if result["success"]:
            data = result["data"]
            
            # 打印返回的数据
            print("\n返回的完整数据:")
            print("=" * 50)
            print(json.dumps(data, ensure_ascii=False, indent=2))
            
            # 提取并打印批次信息
            extract_batch_info(data)
        else:
            print(f"\n请求失败: {result.get('error', '未知错误')}")
            
    except KeyboardInterrupt:
        print("\n用户中断操作")
        sys.exit(0)
    except Exception as e:
        print(f"发生未知错误: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
