import os
import sys
from pathlib import Path

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from legacy_app.captcha import solve_captcha  # noqa: E402
from legacy_app.nuist_xsxk_api import (  # noqa: E402
    addClass,
    getCaptcha,
    getList,
    getSelectedClasses,
    getSRVTime,
    getTeachingClassTypes,
    login,
    refreshBatchList,
)


def passed(stage: str, detail: str = "") -> None:
    suffix = f" ({detail})" if detail else ""
    print(f"PASS: {stage}{suffix}")


def fail(stage: str, detail: str) -> None:
    print(f"FAIL: {stage} ({detail})")


def main() -> int:
    # Windows exposes USERNAME by default and treats environment keys case-insensitively.
    load_dotenv(ROOT / ".env", override=True)
    username = os.getenv("username")
    password = os.getenv("pwd")
    if not username or not password:
        fail("环境变量", ".env 中缺少 username 或 pwd")
        return 2

    server_time, online = getSRVTime()
    if server_time is None:
        fail("服务器时间", "校方时间接口不可用")
        return 1
    passed("服务器时间", f"online_count_type={type(online).__name__}")

    login_data = None
    for attempt in range(1, 4):
        try:
            captcha_data, captcha_uuid = getCaptcha()
            captcha_text = solve_captcha(captcha_data)
            if not captcha_text:
                fail("验证码识别", f"第 {attempt} 次结果格式无效")
                continue
            login_data = login(username, password, captcha_text, captcha_uuid)
            passed("自动验证码与登录", f"attempt={attempt}")
            break
        except Exception as exc:
            message = str(exc)
            if "验证码" not in message:
                fail("登录", type(exc).__name__)
                return 1
    if not login_data:
        fail("自动验证码与登录", "3 次尝试均未成功")
        return 1

    token = login_data.get("token")
    student = login_data.get("student") or {}
    batches = [
        batch
        for batch in student.get("electiveBatchList", [])
        if batch.get("canSelect") == "1" and batch.get("code")
    ]
    if not batches:
        fail("批次", "当前没有可用批次")
        return 1
    batch = batches[0]

    refreshed = refreshBatchList(token, batch["code"])
    if not refreshed.get("success"):
        fail("刷新批次", refreshed.get("error") or "未知错误")
        return 1
    passed("刷新批次")

    try:
        categories = getTeachingClassTypes(token, batch["code"])
    except Exception as exc:
        fail("动态课程类别", type(exc).__name__)
        return 1
    passed("动态课程类别", f"count={len(categories)}")

    category = categories[0]["teachingClassType"]
    courses = getList(token, batch["code"], category, 1, 10)
    if not courses or courses.get("code") != 200:
        fail("课程列表第一页", "校方未返回业务成功")
        return 1
    data = courses.get("data") or {}
    total = int(data.get("total") or 0)
    passed("课程列表第一页", f"total_type={type(data.get('total')).__name__}")
    if total > 10:
        second_page = getList(token, batch["code"], category, 2, 10)
        if not second_page or second_page.get("code") != 200:
            fail("课程列表第二页", "分页请求失败")
            return 1
        passed("课程列表第二页")

    selected = getSelectedClasses(token, batch["code"])
    if not selected.get("success"):
        fail("已选课程", selected.get("message") or "查询失败")
        return 1
    passed("已选课程")

    negative = addClass(
        token,
        batch["code"],
        category,
        "__xsxk_invalid_clazz__",
        "__xsxk_invalid_secret__",
    )
    if negative.get("submitted"):
        fail("无效课程负测", "校方意外接受了固定无效参数")
        return 1
    passed("无效课程负测", f"business_code={negative.get('code')!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
