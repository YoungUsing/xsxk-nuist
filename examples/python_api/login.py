# 使用示例
import sys
import os

# 添加项目根目录到 Python 路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from legacy_app import nuist_xsxk_api
def main():
    # 示例数据 - 实际使用时需要替换为真实数据
    loginname = ""  # 学号
    password = ""  # 密码
    captcha = "rkxt"  # 验证码（需要手动获取）
    uuid = "Z0pgZTh1ELJbKOayYdWNTaL+FFrM9oS1/3exy6euKS6F7oAG+29dR560UOSmbyVSYkXoz6WJUZ/xWp9NFFHF9A=="  # 验证码UUID
    
    try:
        # 调用登录函数
        login_data = nuist_xsxk_api.login(loginname, password, captcha, uuid)
        
        # 打印登录结果
        print("\n登录成功数据:")
        print(f"Token: {login_data.get('token')}")
        
        student_info = login_data.get('student', {})
        if student_info:
            print(f"姓名: {student_info.get('XM')}")
            print(f"学号: {student_info.get('XH')}")
            print(f"学院: {student_info.get('YXMC')}")
            print(f"专业: {student_info.get('ZYMC')}")
            print(f"班级: {student_info.get('schoolClassName')}")
            
        # 可以进一步处理选课批次信息
        elective_batches = student_info.get('electiveBatchList', [])
        if elective_batches:
            print(f"\n可用选课批次 ({len(elective_batches)}个):")
            for i, batch in enumerate(elective_batches, 1):
                print(f"{i}. {batch.get('name')} - {batch.get('canSelect') == '1' and '可选' or '不可选'}")
        
    except ConnectionError as e:
        print(f"网络错误: {e}")
    except ValueError as e:
        print(f"参数错误: {e}")
    except Exception as e:
        print(f"登录失败: {e}")

if __name__ == "__main__":
    main()
