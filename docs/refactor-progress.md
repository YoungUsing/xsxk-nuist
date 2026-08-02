# 跨平台重构进度

更新时间：2026-08-02

## 当前基线

- 工作分支：`refactor`
- 已同步 `origin/main` 至 `55655a7`
- Kotlin 2.0.21、Compose Multiplatform 1.7.1、Ktor 3.0.1、SQLDelight 2.0.2
- Gradle Wrapper 8.10.2 使用腾讯云分发镜像，插件和 Maven 依赖优先使用阿里云镜像
- 构建 JDK 必须使用 17

## 已完成

- 使用脱敏 HTTP/HTML 夹具建立 Python 行为基线
- 创建 Kotlin Multiplatform 工程和共享 Compose UI
- 实现账号密码、Token、直连、WebVPN 和双通道登录流程
- 实现课程、批次、教学班类别、已选课程和验证码接口
- 实现 Ktor HTTP、Cookie、WebSocket、AES ECB/CBC 和 WebVPN SSO
- 实现共享队列状态机、服务端校时和 WebSocket 结果解析
- 接通队列 UI 与执行引擎：提前刷新安全参数、定时提交、重试和轮询确认
- 使用 SQLDelight 保存加密任务快照
- Windows 使用 DPAPI，Android 使用 Keystore 保护任务快照
- 重启时将提交中的任务恢复为仅确认状态，避免重复提交
- 实现桌面 Navigation Rail 和紧凑窗口布局，移动端使用底部导航
- 完成 Android SDK Platform 35、Build-Tools 35 和 Platform-Tools 环境配置
- 修正 Android 构建工具版本选择，首次生成 Debug APK
- 将共享仓库、队列存储、ViewModel 和执行协程提升到应用级 `AppRuntime`
- Android 接入 Foreground Service、队列通知、AlarmManager 唤醒和最后阶段限时 WakeLock
- Android 增加通知权限请求、精确闹钟降级策略和本地数据备份排除规则
- Windows 接入系统托盘、活动任务关闭确认、隐藏后后台执行和队列终态通知
- Android 设置页增加精确闹钟、电池优化和后台限制诊断及系统设置入口
- SQLDelight 增加 schema v1 到 v2 迁移验证，并拒绝打开高于当前支持版本的桌面数据库
- 设置页显示无法读取的任务快照数量，并支持仅清理这些快照
- 规范 Android 自适应图标资源目录并补齐主题图标配置，清理 Compose 方向图标弃用警告
- Android 增加隔离的官方选课 WebView：仅允许选课站与指定 WebVPN 路径，禁止外域资源、明文与 SSL 降级；原生队列 Bridge 不暴露 Token，要求批次与课程类别，并在返回原生队列前核对当前上下文
- 队列引擎支持编辑任务配置（`updateJobConfig`），仅限等待/准备/重试等待状态，并随首包偏移重新计算目标时间
- 队列引擎支持备选组：入队时可将任务添加为现有活跃任务的下一备选，自动分配组 ID 与备选优先级，同组选中后取消其余备选
- 队列 UI 补齐：加入队列对话框（独立任务或追加备选、通道、尝试次数、随机/等间隔、最小/最大间隔、首包偏移、目标时间预览）、编辑对话框、任务行展示备选组链、目标时间、尝试进度和间隔配置
- 课程列表补齐分页（上一页/下一页、页码与总数），行内展开课程详情（课程号、教学班、地点、容量），并显示已满标识

## 已验证

```powershell
uv run python -m unittest discover -s tests -v
.\gradlew.bat :composeApp:desktopTest --offline --max-workers=64
.\gradlew.bat :composeApp:verifyCommonMainAppDatabaseMigration --offline --max-workers=8 --no-daemon
.\gradlew.bat :composeApp:assembleDebug -PenableAndroid=true --max-workers=8 --no-daemon
.\gradlew.bat :composeApp:lintDebug -PenableAndroid=true --max-workers=8 --no-daemon
```

- Python：142 个测试通过
- Kotlin Desktop：37 个测试通过（含队列配置与备选组 10 个新增测试）
- SQLDelight schema v1 到 v2 迁移验证通过
- SQLDelight + Windows DPAPI 加密快照往返测试通过
- Compose Desktop 登录页已在宽窗口和 430 px 紧凑窗口中实际渲染检查
- Compose Desktop 已在 Windows 完成托盘版冷启动和进程运行检查
- Android Debug APK 使用 JDK 17.0.15 和 SDK 35 构建通过
- Android Lint 为 0 错误；仅保留锁定 `targetSdk = 35` 的版本提示
- Debug APK 已在 Android 36 x86_64 模拟器安装并完成 Activity 冷启动检查
- Windows 分发镜像尚未复验：Compose 自动下载 WiX 时被本机 GitHub 证书吊销检查阻断

## 功能对齐检查表（旧 Web UI → Compose UI）

| 能力 | 旧 Web UI | Compose UI | 备注 |
| --- | --- | --- | --- |
| 登录：账号密码 / Token | ✅ | ✅ | 分段控件切换 |
| 通道：直连 / WebVPN / 双通道 | ✅ | ✅ | 分段控件切换 |
| 验证码输入与刷新 | ✅ | ✅ | OCR 延期，仅手动 |
| 校时状态展示 | ✅ | ❌ | 计划未要求，可选 |
| 课程：批次 / 类别 / 关键字 | ✅ | ✅ | 关键字为客户端过滤 |
| 课程：分页 | ✅ | ✅ | 今次补齐 |
| 课程：课程详情 | ✅（弹窗） | ✅（行内展开） | 今次补齐 |
| 课程：满员/冲突标识 | ✅ | 部分（仅满员） | 冲突等脱敏夹具确认字段 |
| 体育课卡片视图 | ✅ | ❌ | 计划未要求，可选 |
| 队列：添加/编辑配置 | ✅ | ✅ | 今次补齐 |
| 队列：备选组与顺序 | ✅ | ✅ | 今次补齐 |
| 队列：目标时间 / 通道 / 状态 / 失败原因 | ✅ | ✅ | 今次补齐 |
| 已选：列表与刷新 | ✅ | ✅ | |
| 已选：退选 | ✅ | ❌ | 等待夹具确认字段 |
| 设置：网络/后台/日志/安全/诊断 | ❌ | ✅ | 新 UI 更完善（后台诊断） |
| 官方页面：加入队列桥 | ✅ | 部分（Android） | Windows 等 WebView2 封装 |

## 下一步

1. 已选课程页补齐退选能力：需要校方已选列表返回 secretVal/clazzType 的脱敏夹具确认字段后再实现，避免臆测协议。
2. 课程冲突标识：等待脱敏夹具包含 SFCT/SFYM 等冲突字段后，在解析层补充并联动行/卡片高亮。
3. 为 Android 官方页面 Bridge 补充与真实官方页面 DOM 的联调，并在脱敏模拟页面复验课程参数传递。
4. 为 Windows 寻找经过验证的 JVM WebView2 封装后，再实现对应官方页面集成。
5. 在 Android 实体设备完成通知授权、锁屏、进程重启、网络切换和任务恢复测试。
6. 在 WiX 可用的 Windows 环境复验分发镜像，并用脱敏模拟会话检查活动任务托盘交互。
7. 后续按需研究 ONNX OCR；Android 当前保留验证码图片、刷新和手动输入路径。

## Android 环境

推荐 SDK 路径：

```text
C:\Users\<用户名>\AppData\Local\Android\Sdk
```

仓库根目录的 `local.properties` 不提交到 Git：

```properties
sdk.dir=C\:\\Users\\<用户名>\\AppData\\Local\\Android\\Sdk
```

首次构建：

```powershell
$env:JAVA_HOME="JDK 17 安装目录"
.\gradlew.bat :composeApp:assembleDebug -PenableAndroid=true --max-workers=64
```

## 安全约束

- 不要提交 `.env`、`local.properties`、真实 Token、密码、Cookie 或教学班安全参数。
- 测试夹具必须继续使用 `REDACTED_*` 值。
- 不要在真实联调中提交有效教学班；先使用只读接口和固定无效参数验证失败路径。
