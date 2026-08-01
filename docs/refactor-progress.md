# 跨平台重构进度

更新时间：2026-08-01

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

## 已验证

```powershell
uv run python -m unittest discover -s tests -v
.\gradlew.bat :composeApp:desktopTest --offline --max-workers=64
.\gradlew.bat :composeApp:assembleDebug -PenableAndroid=true --max-workers=8 --no-daemon
```

- Python：142 个测试通过
- Kotlin Desktop：14 个测试通过
- SQLDelight + Windows DPAPI 加密快照往返测试通过
- Compose Desktop 登录页已在宽窗口和 430 px 紧凑窗口中实际渲染检查
- Android Debug APK 使用 JDK 17.0.15 和 SDK 35 构建通过

## 下一步

1. 将队列执行器提升到应用级生命周期，并接入 Android Foreground Service、通知、AlarmManager 和 WakeLock。
2. 接入 Windows 托盘、关闭行为和后台调度。
3. 接入 ONNX OCR，并保留当前手动验证码降级路径。
4. 实现 Android WebView 和 Windows WebView2 的官方页面请求拦截与队列 Bridge。
5. 增加 SQLDelight schema 迁移和损坏快照诊断 UI。
6. 完成 Android 锁屏、进程重启、网络切换和任务恢复测试。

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
