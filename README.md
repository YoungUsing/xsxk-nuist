# xsxk-nuist

南信大选课系统的本地 Web UI，支持本地 OCR 自动处理验证码（界面不展示）、动态课程类别、课程分页和进程内定时任务。

## 运行

```powershell
uv sync --frozen
uv run python -m legacy_app.main
```

默认由 Waitress WSGI 服务器监听 `http://127.0.0.1:5000`。可通过 `FLASK_HOST`、`FLASK_PORT` 和 `WAITRESS_THREADS` 调整监听地址、端口和线程数。长期运行前建议设置随机且稳定的 `XSXK_SECRET_KEY`。

## 日志（模拟选课 / 联调）

启动后默认输出到终端：

```powershell
uv run python -m legacy_app.main
```

常用环境变量：

| 变量 | 默认 | 说明 |
|------|------|------|
| `XSXK_LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` |
| `XSXK_LOG_FILE` | 空 | 若设置则额外写入该文件（UTF-8） |
| `XSXK_ACCESS_LOG` | `1` | `0` 关闭 HTTP 访问日志 |

示例（模拟选课建议落盘）：

```powershell
$env:XSXK_LOG_LEVEL="INFO"
$env:XSXK_LOG_FILE="logs/mock-select.log"
New-Item -ItemType Directory -Force logs | Out-Null
uv run python -m legacy_app.main
```

日志会记录：启动参数、登录/Token 登录、选课/退选结果、队列创建与提交、任务终态。令牌只打印前后各 4 位，不会输出密码或完整 token。轮询类 GET（`/api/queue`、`/api/status`、`/api/server_time`）在 2xx 时默认不写访问日志，避免刷屏。


## 自动校时

- 后端对 `/web/now` 做 3 次采样，保留半 RTT 最小的一次
- 有活跃任务时后台自动校时；开抢前 30s 内改为单样本，最后 10s 停止校时并沿用最近一次可靠偏移，避免拥堵或超时阻塞发包
- 课程列表按登录会话和分页条件缓存；实时刷新失败时自动显示最近一次匹配的缓存结果

## Token 登录

登录卡片可切换到「Token」模式：粘贴校方 `Authorization` 令牌即可跳过验证码恢复会话。

- 令牌只存在于当前进程内存，不会写入磁盘
- 直连时只需 Token
- 校外勾选 WebVPN 时，仍需额外提供学号/密码用于建立 VPN 通道，选课侧继续用 Token

登录后可点击「打开官方选课页面」，按当前批次在新标签页打开校方原版选课界面。
页面通过本地受限代理复用当前登录 Token；真实 Token 只保留在 Flask 进程内存中，不会
写入跳转 URL、页面源码或浏览器存储。

代理页面会在符合条件的校方「选择」按钮旁显示「加入队列」。需要另选志愿级别、实验班
或教材的课程会继续使用校方选择弹窗，确认后将完整参数保存到本地队列。

## 访问链路（直连 / WebVPN / 双选）

登录时可勾选：

- **直连**：校内或能直达选课站时
- **WebVPN**：校外
- **两者都勾**：只做一次选课登录（共享同一 `Authorization` Token），同时建立两条 HTTP 传输；入队时分别校时，只选择估算服务器时间更早的链路发包，另一条链路不提交

注意：校方同一账号重复登录会使旧 Token 失效，因此双链路**不会**登录两次。

## WebVPN（校外）

登录页可勾选「通过 WebVPN 访问（校外）」：

1. 先走 `client.vpn.nuist.edu.cn` SSO（AES-128-CBC 密码提交，**无需验证码**）
2. 本地自动拉取选课验证码并 OCR，再登录选课系统
3. 经 WebVPN 前缀访问选课接口（路径追加 `?enlink-vpn`）
4. 登录态绑定该传输通道，课程查询、选课、退选、队列任务复用同一会话

校内直连时无需勾选。

## 定时任务

任务由 Flask 进程执行，因此刷新或关闭页面不会取消任务。关闭或重启 Flask 会清空全部任务，登录令牌和教学班安全参数不会写入磁盘。

队列支持：

- **随机间隔**：在最小/最大 ms 间采样重试间隔
- **等间隔**：固定使用设定的间隔 ms
- **首请求偏移**：相对批次开始时间的首包偏移（-60000–60000 ms；负值提前、正值延后），便于抢跑/错峰或对齐校时误差
- **备选组**：入队时可直接添加为独立任务，或追加为已有组的下一备选。只有主选采用的链路明确失败或被取消后才启动第一备选，后续备选按相同规则依次启动；`待确认`、登录失效或需人工确认不会误触发备选。任一教学班确认选中后，其他备选自动取消

校方接受选课请求后，任务状态先变为“已提交”。登录后后端会同时连接校方 WebSocket，
使用当前会话 Cookie（包含 `Authorization`）完成握手，并每 5 秒发送一次 `hi` 心跳。
收到校方“选课成功”消息后会立即把对应教学班标记为“已选中”，页面弹出成功提示；原有
已选课程列表轮询仍作为断线或消息丢失时的兜底确认。直连与 WebVPN 会自动使用对应的
`wss://` 地址，调整主链路后 WebSocket 也会重连。

## 致谢与开源许可

特别感谢 [airline233/Nuist-xsxk](https://github.com/airline233/Nuist-xsxk)：本项目的
WebVPN 登录与传输流程，以及校方 WebSocket 的连接地址、Cookie 鉴权、心跳、重连和选课结果处理，
均参考其实现并在此基础上进行了重构与适配。

相关派生实现主要位于 [`vpnlogin.py`](legacy_app/vpnlogin.py) 和
[`school_websocket.py`](legacy_app/school_websocket.py)。原始工作版权归 airline233 所有，并依据
[Apache License 2.0](LICENSES/Apache-2.0.txt) 使用；具体来源、修改范围和版权声明见
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。本项目其余原创代码依据根目录的
[MIT License](LICENSE) 发布。第三方依赖仍分别适用其各自的许可证。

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

## 独立程序（Windows / macOS / Linux）

发布页可下载各平台单文件可执行程序（无需安装 Python）：

1. 打开 [Releases](https://github.com/YoungUsing/xsxk-nuist/releases)
2. 下载对应平台文件并运行
   - Windows: `xsxk-nuist-v0.1.6-windows-x64.exe`
   - Windows 浏览器 WebUI: `xsxk-nuist-v0.1.6-windows-x64-webui.exe`
   - macOS (Apple Silicon): `xsxk-nuist-v0.1.6-macos-arm64`
   - Linux x64: `xsxk-nuist-v0.1.6-linux-x64`
3. 标准 Windows 版在内置 WebView2 窗口中运行，不弹控制台或外部浏览器；若缺少 WebView2，程序会引导安装
4. 文件名带 `-webui` 的 Windows 版以及 macOS / Linux 版会用默认浏览器打开 `http://127.0.0.1:5000`（可用环境变量 `XSXK_OPEN_BROWSER=0` 关闭）

本地自行打包：

```powershell
# Windows（仓库根目录）
.\scripts\build-python.ps1
```

Windows 构建使用 `desktop` 可选依赖，同时生成内置窗口版和浏览器 WebUI 版。开发时仍可运行
`uv run python -m legacy_app.main` 使用浏览器模式；两种模式共享同一套页面和 API。

```bash
# macOS / Linux（仓库根目录）
bash scripts/build-python.sh
```

打标签后 GitHub Actions 会自动构建并发布：

```bash
git tag v0.1.6
git push origin v0.1.6
```

## 仓库结构

- `composeApp/`：Kotlin Multiplatform 与 Compose 应用源码
- `legacy_app/`：迁移期间保留的 Python 应用、模板和静态资源
- `examples/python_api/`：Python API 调用示例
- `packaging/pyinstaller/`：旧 Python 应用的 PyInstaller 配置
- `scripts/`：构建、联调和诊断脚本
- `tests/`：Python 行为基线与回归测试
- `docs/`：跨平台重构方案和进度记录

仓库根目录只保留 Gradle、Python 项目元数据、许可证和通用入口文档。

## 跨平台重构

Windows / Android 本地独立应用的技术选型、架构、迁移步骤与验收标准见
[跨平台重构方案](docs/refactor-plan.md)，当前实现和接续步骤见
[重构进度](docs/refactor-progress.md)。

当前 Compose Desktop 开发版需要 JDK 17：

```powershell
$env:JAVA_HOME="JDK 17 安装目录"
.\gradlew.bat :composeApp:run --max-workers=64
.\gradlew.bat :composeApp:desktopTest --max-workers=64
```

Android 构建需要安装 Android SDK Platform 35、Build-Tools 35 和 Command-line Tools，并在
`local.properties` 中设置 `sdk.dir`：

```powershell
.\gradlew.bat :composeApp:assembleDebug -PenableAndroid=true --max-workers=64
```
