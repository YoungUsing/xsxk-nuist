# Windows / Android 跨平台重构方案

## 1. 目标

将当前的 Python、Flask、HTML 和 Windows WebView2 应用重构为能够在 Windows 和 Android
上独立运行的本地应用。

重构后的应用应满足：

- Windows 和 Android 均可独立完成登录、验证码识别、课程查询、校时、任务排队、提交和结果确认。
- 不依赖云端业务服务，不将账号、密码、Authorization Token 或教学班安全参数上传到第三方服务器。
- 支持校内直连、WebVPN 和双通道探测，并能在网络切换后恢复会话或给出明确提示。
- 尽可能共享 UI、数据模型、网络协议、业务规则和队列状态机。
- Android 在锁屏或退到后台时通过前台服务维持活动任务。
- Windows 使用正常的桌面窗口和后台调度，不再启动 Flask 或监听 localhost 端口。
- 保留打开校方官方选课页面以及从官方页面加入本地队列的能力。

## 2. 不作为目标

- 不以公共云服务代替本地选课执行器。
- 不追求 Windows 和 Android 100% 共用代码。生命周期、凭据存储、通知、后台服务和
  WebView 必须使用平台适配层。
- 不保证 Android 能完全绕过厂商的后台进程限制。应用应检测限制并向用户展示可操作的设置入口。
- 不继续兼容现有 Flask 内部 API。迁移期间可以使用测试夹具验证行为等价，但最终 UI 直接调用共享业务层。

## 3. 技术选型

采用 Kotlin Multiplatform 和 Compose Multiplatform：

| 能力 | 实现建议 |
| --- | --- |
| 跨平台 UI | Compose Multiplatform + Material 3 |
| 状态管理 | ViewModel/ScreenModel + StateFlow |
| 异步执行 | Kotlin Coroutines |
| HTTP | Ktor Client；必要时使用平台引擎适配 |
| WebSocket | Ktor WebSocket |
| 本地数据库 | SQLDelight |
| 序列化 | kotlinx.serialization |
| 时间 | kotlinx-datetime + 平台单调时钟适配 |
| OCR | 共用 ONNX 模型，分别接入 Windows/Android ONNX Runtime |
| Android 后台 | Foreground Service、AlarmManager、WakeLock |
| Windows 集成 | 桌面进程、系统托盘、DPAPI、WebView2 |
| Android 凭据 | Android Keystore |

选择 Kotlin 而不是在 Android 中嵌入 Python，主要是为了避免 Python 版本、原生 wheel、
`ddddocr`、后台生命周期和 APK 体积等问题。选择 Kotlin Multiplatform 而不是单纯 Flutter，
是因为精确定时、前台服务、WakeLock 和 WebView 请求拦截属于核心能力，使用 Kotlin 可减少
关键路径上的跨语言插件层。

依赖版本应在开始实现时统一锁定；本方案不预先记录具体版本，避免文档随生态更新失效。

## 4. 总体架构

```text
Compose UI
    |
    v
共享 ViewModel / StateFlow
    |
    v
Use Cases
    |- 登录与会话
    |- 课程和批次
    |- 队列与备选组
    |- 校时与提交
    `- 官方页面会话
    |
    v
Repositories / Services
    |- Ktor HTTP/WebSocket
    |- SQLDelight
    |- OCR
    |- CredentialStore
    `- PlatformScheduler
```

UI 不再通过本机 HTTP API 调用业务逻辑。ViewModel 调用 Use Case，Use Case 通过 Repository
访问网络、数据库和平台能力。

建议的源码结构：

```text
composeApp/src/
├── commonMain/
│   ├── ui/
│   │   ├── login/
│   │   ├── courses/
│   │   ├── queue/
│   │   ├── selected/
│   │   ├── settings/
│   │   └── components/
│   ├── domain/
│   │   ├── model/
│   │   └── usecase/
│   ├── data/
│   │   ├── remote/
│   │   ├── local/
│   │   └── repository/
│   └── platform/
├── androidMain/
│   ├── service/
│   ├── webview/
│   ├── notifications/
│   └── security/
└── desktopMain/
    ├── webview/
    ├── tray/
    ├── security/
    └── packaging/
```

## 5. UI 方案

主要页面使用共享 Compose UI：

- 登录：账号密码或 Token、直连/WebVPN/双通道选择、连接状态。
- 课程：批次、类别、关键字、分页或增量加载、课程详情、加入队列。
- 队列：任务组、备选顺序、目标时间、通道、状态、失败原因和取消操作。
- 已选课程：当前选中结果和刷新状态。
- 设置：网络、后台运行、日志、安全和诊断。
- 官方页面：使用平台 WebView 嵌入校方页面。

按窗口宽度提供自适应布局：

| 尺寸 | 导航 | 内容布局 |
| --- | --- | --- |
| Android 竖屏 | 底部导航 | 单列列表、底部弹层 |
| Android 横屏/平板 | Navigation Rail | 双列或主从布局 |
| Windows | 左侧导航 | 多列、详情侧栏或对话框 |

共享的 ViewModel 暴露不可变 `StateFlow<UiState>`。Compose 只展示状态并发送用户事件，
不直接发网络请求，也不自行维护任务线程。

现有 HTML 页面仅作为功能和视觉参考，不继续作为主界面运行时。迁移映射如下：

- Bootstrap 表单转换为 Compose 输入框、复选框和分段控件。
- Modal 转换为 `AlertDialog` 或 `ModalBottomSheet`。
- Toast 转换为 `Snackbar`。
- JavaScript 定时刷新转换为 Repository 状态流。
- `/api/*` 请求转换为 ViewModel 对 Use Case 的直接调用。

## 6. 官方页面

官方页面保留为平台 WebView，因为志愿级别、教材、实验班等复杂交互由校方页面维护，
不适合全部复制到本地 UI。

```text
OfficialPageScreen
├── Android：系统 WebView
└── Windows：WebView2
        |
        v
OfficialRequestInterceptor
├── 域名和路径白名单
├── 注入 Authorization/Cookie
├── 直连/WebVPN 地址转换
├── HTML/JavaScript/CSS 响应重写
└── “加入队列”脚本和原生桥
```

不能只在首次 `loadUrl` 时添加请求头，因为校方页面还会发起脚本、样式、XHR 和接口请求。
Android 使用 `WebViewClient` 请求拦截，Windows 使用 WebView2 请求拦截；两端将允许的请求交给
共享 `OfficialPageSession` 发出，并将响应返回 WebView。

安全约束：

- 真实 Token 只保存在 Kotlin 会话内存和受保护的凭据存储中。
- 页面需要 Token 占位时只注入无效的 `local-proxy`，不向 JavaScript 暴露真实 Token。
- WebView 只允许校方直连域名和经过校验的 WebVPN 域名、路径。
- 不忽略 TLS 证书错误。
- JavaScript Bridge 只提供加入队列等窄接口，不提供 Token 读取、任意文件访问或任意代码执行。
- Bridge 收到的数据必须重新解析、限定长度并校验批次、教学班和课程类型。
- 外部链接交由系统浏览器处理。

注入的“加入队列”按钮通过原生 Bridge 传递教学班参数，随后直接调用共享 Queue Use Case，
不再请求 `/api/queue`。校方页面改版可能导致注入选择器失效，因此原生课程列表始终是主要入口，
官方页面是处理复杂校方交互的补充入口。

## 7. 网络和会话

每个登录上下文持有独立 Session：

- Authorization Token。
- Cookie Store。
- 当前用户和批次。
- 直连与 WebVPN Transport。
- WebSocket 连接。
- 最近一次可靠校时结果。

网络层继续支持：

- 直连：设备直接访问校方选课域名。
- WebVPN：设备本地完成 VPN SSO 和选课系统登录。
- 双通道：只登录一次选课系统，共享 Token，分别测量通道并选择提交通道。

设备网络发生变化时：

1. 暂停新的非必要请求。
2. 关闭或重建连接池和 WebSocket。
3. 重新探测直连与 WebVPN。
4. 重新校时。
5. 对会话做低风险有效性检查。
6. 恢复任务，或将任务置为需要用户处理的状态。

## 8. 队列和后台调度

队列状态机放在共享代码中，平台仅负责唤醒和维持执行环境。

建议调度流程：

```text
任务保存到数据库
    |
较远阶段使用系统调度等待
    |
目标前 30 到 60 秒启动活跃执行阶段
    |
检查网络、会话和批次并重新校时
    |
最后阶段使用单调时钟精细等待
    |
本地直接提交
    |
WebSocket 优先确认，轮询兜底
    |
持久化终态并通知用户
```

Android：

- 有活动任务时使用 Foreground Service 并显示常驻通知。
- 距离目标较远时使用 AlarmManager 唤醒，不长期忙等。
- 进入最后阶段后按需持有局部 WakeLock。
- 引导用户授予必要的精确闹钟能力并关闭针对本应用的电池优化。
- 展示系统限制检测结果，不宣称能够绕过厂商进程管理。

Windows：

- 桌面进程内运行共享调度器。
- 关闭窗口时如有活动任务，应确认是隐藏到托盘还是取消任务并退出。
- 系统睡眠、网络恢复和时间变化后必须重新校时，不能直接沿用旧偏移。

## 9. OCR

不在新应用中嵌入 `ddddocr` Python 包。选择或导出一个符合当前验证码场景的 ONNX 模型，
模型文件由两端共用：

- Android 接入 ONNX Runtime Android。
- Windows 接入 ONNX Runtime JVM 或原生绑定。
- 共享代码处理 Base64、输入校验、结果格式验证和重试规则。
- 平台层只负责模型加载和推理。

在确定模型前，必须用脱敏验证码样本建立离线准确率测试。OCR 失败时应允许重新获取验证码，
并预留用户手动输入的降级路径。

## 10. 数据与安全

SQLDelight 持久化：

- 任务、备选组和状态变更。
- 批次和课程的短期缓存。
- 非敏感设置和诊断信息。
- 任务恢复所需但不包含明文密码的数据。

敏感数据处理：

- Android 使用 Keystore；Windows 使用 DPAPI。
- 密码默认只在登录流程中短期存在，不写普通数据库和日志。
- Token 是否跨重启保存应由显式设置控制，并说明风险。
- 教学班安全参数若必须持久化，应加密且随任务终态及时清理。
- 日志继续脱敏，不记录密码、完整 Token、Cookie、学生信息或完整请求体。

## 11. 分阶段实施

### 阶段一：行为基线

- 为当前 Python 版本补齐登录、通道选择、课程解析、校时、队列状态机和官方页面重写的行为测试。
- 保存脱敏的 HTTP 响应夹具，作为 Kotlin 实现的离线输入。
- 明确现有 API 字段、错误分类和任务状态转换。

### 阶段二：共享核心

- 创建 Kotlin Multiplatform 工程。
- 实现数据模型、Ktor Transport、Cookie/Token 会话和 WebVPN。
- 移植课程、校时、队列和 WebSocket 逻辑。
- 使用响应夹具做跨实现一致性测试，禁止在单元测试中提交真实选课请求。

### 阶段三：Compose 主界面

- 实现登录、课程、队列、已选和设置页面。
- 完成 Android、平板和 Windows 的自适应布局。
- 接入数据库、错误提示和日志导出。

### 阶段四：平台运行时

- Android：前台服务、通知、Alarm、WakeLock、网络监听和 Keystore。
- Windows：托盘、关闭行为、DPAPI、WebView2 和安装包。
- 验证睡眠、锁屏、网络切换和进程重启后的任务行为。

### 阶段五：官方页面与 OCR

- 实现两端 WebView 请求拦截和共享官方页面 Session。
- 移植响应重写及加入队列 Bridge。
- 接入 ONNX OCR，并用脱敏样本验证准确率和性能。

### 阶段六：真实联调与替换

- 先进行只读登录、批次、课程和校时联调。
- 使用固定无效教学班参数验证失败响应，不提交真实课程。
- 在获得明确确认后进行最小范围的真实提交验证。
- 达到验收标准后，停止向旧 Python 桌面程序增加功能，并安排迁移和归档。

## 12. 验收标准

- Windows 和 Android 可以分别安装并在无 Python、Flask 和外部业务服务器的情况下启动。
- 两端可以完成直连和 WebVPN 登录、课程查询与本地 OCR。
- Android 锁屏后活动任务仍由前台服务管理，应用清楚展示系统限制和运行状态。
- 网络切换不会使用失效的校时结果盲目提交。
- 任务重启恢复后不会重复提交已确认成功的课程。
- WebSocket 断开时能够使用轮询确认并给出可诊断状态。
- 官方页面能够加载其脚本、样式和接口请求，并可将受支持的课程加入本地队列。
- 真实 Token 不出现在 WebView JavaScript、URL、普通数据库或日志中。
- Windows 和 Android 的共享业务测试使用相同夹具并得到等价结果。

## 13. 主要风险

| 风险 | 应对方式 |
| --- | --- |
| Android 厂商清理后台进程 | 前台服务、系统限制检测、用户提示和最终阶段 WakeLock |
| 校方页面改版导致注入失效 | 原生课程页作为主入口，集中维护选择器和响应重写测试 |
| WebVPN 地址或协议变化 | Transport 隔离、脱敏响应夹具和独立联调测试 |
| OCR 模型在移动端体积或速度不合适 | 模型量化、延迟加载、样本基准和手动输入降级 |
| 双通道共享 Token 行为变化 | 明确会话不变量，每次提交前做轻量有效性检查 |
| 平台计时行为不同 | 使用单调时钟抽象，系统唤醒只负责进入最终执行阶段 |

本方案的核心边界是：业务和状态机跨平台共享，操作系统能力通过小型平台适配层提供；
主要 UI 使用 Compose，官方复杂交互使用受限 WebView；所有选课请求始终从用户当前设备本地发出。
