# xsxk-nuist

南信大选课系统的本地 Web UI，支持自动识别验证码、动态课程类别、课程分页和进程内定时任务。

## 运行

```powershell
uv sync --frozen
uv run python main.py
```

默认由 Waitress WSGI 服务器监听 `http://127.0.0.1:5000`。可通过 `FLASK_HOST`、`FLASK_PORT` 和 `WAITRESS_THREADS` 调整监听地址、端口和线程数。长期运行前建议设置随机且稳定的 `XSXK_SECRET_KEY`。

## Token 登录

登录卡片可切换到「Token」模式：粘贴校方 `Authorization` 令牌即可跳过验证码恢复会话（类似 airline233 的 `--skip-login`）。

- 令牌只存在于当前进程内存，不会写入磁盘
- 直连时只需 Token
- 校外勾选 WebVPN 时，仍需额外提供学号/密码用于建立 VPN 通道，选课侧继续用 Token

## WebVPN（校外）

登录页可勾选「通过 WebVPN 访问（校外）」：

1. 先走 `client.vpn.nuist.edu.cn` SSO（AES-128-CBC 密码提交）
2. 再经 WebVPN 前缀访问选课接口（路径追加 `?enlink-vpn`）
3. 登录态会绑定该传输通道，课程查询、选课、退选、队列任务都复用同一会话

校内直连时无需勾选。WebVPN 链路参考并适配了 [airline233/nuist-xsxk](https://github.com/airline233/nuist-xsxk) 的实现。

## 定时任务

任务由 Flask 进程执行，因此刷新或关闭页面不会取消任务。关闭或重启 Flask 会清空全部任务，登录令牌和教学班安全参数不会写入磁盘。

校方接受选课请求后，任务状态先变为“已提交”；只有在已选课程列表中确认对应教学班后才显示“已选中”。

## 真实联调

在被 Git 忽略的 `.env` 中设置：

```dotenv
username=学号
pwd=密码
```

运行：

```powershell
uv run python scripts/live_smoke.py
```

脚本不会输出账号、密码、令牌或学生信息。它只读取时间、批次、类别和课程，并使用固定无效教学班参数验证失败响应，不会提交真实课程。

## 测试

```powershell
uv run python -m unittest discover -s tests -v
```
